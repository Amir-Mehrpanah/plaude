// The agent rows' life and the mouse on them and in the input, as Claude Code 2.1.354
// answered the same input in a private tmux (120x35, fake API).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { App } from '../src/app.js';
import { strip } from '../src/ansi.js';
import { parseKeys } from '../src/keys.js';
import { replaySteps } from '../src/replay.js';
import { INTERRUPTED } from '../src/agentrows.js';

const cfg = fs.mkdtempSync(path.join(os.tmpdir(), 'tui-rows-'));
process.env.CLAUDE_CONFIG_DIR = cfg; // no settings or history of the user's
test.after(() => fs.rmSync(cfg, { recursive: true, force: true }));

function setup(t) {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: 1e6 });
  const out = { columns: 120, rows: 35, data: '', write(s) { out.data += s; } };
  const app = new App({ cwd: cfg, fullscreen: true, stdout: out, threadModel: { poll() {} } });
  const calls = [];
  app.engine = { q: { stopTask: async id => { calls.push('stop ' + id); }, interrupt: async () => { calls.push('interrupt'); } } };
  app.render = () => app.draw();
  const sys = (subtype, id, more) => app.onMessage({ type: 'system', subtype, task_id: id, ...more });
  const s = { app, out, calls,
    start: (...ids) => { for (const id of ids) sys('task_started', id, { description: id, subagent_type: 'general-purpose', task_type: 'local_agent' }); },
    end: (id, status, more = {}) => { sys('task_updated', id, { patch: { status: status === 'stopped' ? 'killed' : status } }); sys('task_notification', id, { status, ...more }); },
    keys: k => { for (const x of parseKeys(k)) app.onKey(x); },
    tick: ms => t.mock.timers.tick(ms),
    screen: () => app._prev,
    rows: () => app._prev.map(strip).filter(l => /[◯●] general-purpose/.test(l)),
    names: () => s.rows().map(l => /general-purpose  (\S+)/.exec(l)[1]).join(),
    y: id => app._prev.findIndex(l => strip(l).includes(`general-purpose  ${id} `)) + 1,
    click: (x, y, b = 0) => s.keys(`\x1b[<${b};${x};${y}M\x1b[<${b};${x};${y}m`),
    text: () => app.lines.flatMap(l => l.render(120)).filter(Boolean) };
  app.draw();
  return s;
}
const UP = '\x1b[A', DOWN = '\x1b[B', ESC = '\x1b[27;1;27~';

test('completed goes at once, failed and stopped after 30 s; the record stays', t => {
  const s = setup(t); s.start('fast', 'fail', 'slow');
  s.end('fast', 'completed'); s.end('fail', 'failed');
  assert.equal(s.names(), 'slow,fail');
  assert.match(s.rows()[1], /failed · 0s$/, 'no token count when there is none');
  s.tick(29900); assert.equal(s.names(), 'slow,fail');
  s.tick(200); assert.equal(s.names(), 'slow', 'gone without any other event');
  s.keys(DOWN + DOWN + 'x'); assert.deepEqual(s.calls, ['stop slow']);
  s.tick(1000); s.end('slow', 'stopped'); assert.match(s.rows()[0], /^❯ ◯ .*stopped · 30s/);
  s.tick(28900); assert.equal(s.names(), 'slow', 'counted from the x');
  s.tick(200); assert.equal(s.names(), '');
  assert.equal(s.app.focus, 'input');
  assert.equal(s.app.agents.size, 3);
  assert.ok(!s.screen().some(l => strip(l).includes('to manage')));
});

test('the selection stays on its agent; when that row goes, the main position has it', t => {
  const s = setup(t); s.start('a', 'b', 'c'); // listed c, b, a
  s.keys(DOWN + DOWN + DOWN); assert.match(s.rows()[1], /^❯ ◯ general-purpose  b/);
  s.end('c', 'completed'); assert.match(s.rows()[0], /^❯ ◯ general-purpose  b/);
  s.end('b', 'completed'); assert.deepEqual([s.app.focus, s.app.agentSel, s.names()], ['agents', -1, 'a']);
  s.end('a', 'completed'); assert.equal(s.app.focus, 'input');
});

test('x clears an ended row and selects the next; a late notification still reaches the chat', t => {
  const s = setup(t); s.start('a', 'b');
  s.keys(DOWN + DOWN + 'xx'); assert.equal(s.names(), 'a'); assert.match(s.rows()[0], /^❯/);
  s.end('b', 'stopped'); assert.ok(s.text().some(l => strip(l) === '● Agent "b" was stopped by user'));
});

test('an open transcript keeps its row, time frozen, until it is left', t => {
  const s = setup(t); s.start('a', 'b');
  s.click(30, s.y('a')); s.click(30, s.y('a')); assert.equal(s.app.viewing, 'a');
  s.tick(9000); s.end('a', 'completed'); s.tick(45000); s.app.draw();
  assert.match(s.rows()[1], /^  ● general-purpose  a +9s · ↑ 0 tokens$/, 'no "completed" on it');
  s.keys(ESC); assert.deepEqual([s.app.viewing, s.names()], ['main', 'b']);
  assert.deepEqual(s.calls, []);
});

test('Escape in a running agent\'s transcript stops it, also with a draft or a busy chat; the next one goes back', t => {
  const s = setup(t); s.start('a'); s.app.busy = true;
  const hint = () => s.screen().some(l => strip(l).includes('esc to stop'));
  s.click(30, s.y('a')); assert.ok(hint()); s.keys('hey' + ESC);
  assert.deepEqual([s.calls.join(), s.app.viewing, s.app.editor.text], ['stop a', 'a', 'hey']);
  assert.match(s.rows()[0], /stopped · 0s/); assert.ok(!hint());
  assert.ok(s.screen().includes(INTERRUPTED));
  s.tick(33000); s.keys(ESC); assert.deepEqual([s.app.viewing, s.names()], ['main', 'a'], 'the 30 s start on leaving');
  s.keys(ESC); assert.deepEqual(s.calls, ['stop a', 'interrupt']);
  s.tick(30100); assert.equal(s.names(), '');
});

test('hover: grey behind the row under the pointer, up to the last two columns', t => {
  const s = setup(t); s.start('a', 'b');
  const y = s.y('b'), at = () => s.screen()[y - 1], move = (x, r) => s.keys(`\x1b[<35;${x};${r}M`);
  move(30, y); assert.ok(at().startsWith('\x1b[48;5;236m  ')); assert.equal(strip(at()).length, 118);
  assert.ok(!s.screen()[y].includes('48;5;236'));
  move(119, y); assert.ok(!at().includes('48;5;236'));
  move(1, y + 1); assert.ok(s.screen()[y].includes('48;5;236'));
  s.click(1, y + 1); // viewed: bold, and the grey goes on after each bold part
  assert.equal(s.screen()[y].match(/\x1b\[0m\x1b\[48;5;236m/g).length, 3);
  move(30, 5); assert.ok(!s.screen()[y].includes('48;5;236'));
  assert.ok(s.out.data.includes('\x1b[?1003h'));
});

test('a click on a row acts on release on that row, with the left button', t => {
  const s = setup(t); s.start('a', 'b'); const y = s.y('b');
  s.keys(`\x1b[<0;30;${y}M`); assert.equal(s.app.viewing, 'main');
  s.keys(`\x1b[<0;30;${y + 1}m`); assert.equal(s.app.viewing, 'main', 'released on another row');
  s.click(30, y, 2); s.click(30, y, 1); assert.equal(s.app.viewing, 'main');
  s.keys(`\x1b[<0;30;${y}M\x1b[<0;34;${y}m`); assert.deepEqual([s.app.viewing, s.app.focus], ['b', 'input']);
  s.keys(DOWN + '\r'); assert.equal(s.app.viewing, 'main', 'Enter on the viewed agent is the way back');
  s.keys(DOWN + DOWN); s.click(30, y + 1); assert.deepEqual([s.app.focus, s.app.agentSel, s.app.viewing], ['agents', 1, 'a']);
  s.app.view('main'); s.app.openPrompt(['h'], 'q', [{ label: 'x', r: () => 1 }], () => {});
  for (let r = 1; r <= 35; r++) s.click(30, r);
  assert.equal(s.app.viewing, 'main', 'nothing under a question');
});

test('a click in the input puts the cursor on that cell', t => {
  const s = setup(t), e = s.app.editor;
  const lines = ['first line here', 'word '.repeat(30) + 'wrapped', 'wide 你好世界 end', 'x'.repeat(150), 'last'];
  e.set(lines.join('\n')); s.app.draw();
  const y = s.screen().findIndex(l => strip(l).startsWith('❯ first')) + 1;
  const start = i => lines.slice(0, i).join('\n').length + (i ? 1 : 0);
  // x, row, line of the text, column in it
  for (const [x, row, i, c] of [[7, 0, 0, 4], [43, 0, 0, 15], [6, 1, 1, 3], [118, 1, 1, 114], [120, 1, 1, 114], [9, 2, 1, 121], [93, 2, 1, 157],
    [8, 3, 2, 5], [9, 3, 2, 5], [10, 3, 2, 6], [11, 3, 2, 6], [16, 3, 2, 9], [17, 3, 2, 10], [118, 4, 3, 115], [119, 4, 3, 116], [6, 6, 4, 3]]) {
    s.click(x, y + row); assert.equal(e.pos, start(i) + c, `click ${x},${row}`);
  }
  const at = e.pos;
  for (const [x, row, b] of [[1, 0], [2, 1], [5, -1], [5, 7], [5, 0, 1], [5, 0, 2]]) s.click(x, y + row, b);
  s.keys(`\x1b[<0;5;${y}M\x1b[<32;9;${y}M\x1b[<0;9;${y}m`);
  assert.equal(e.pos, at, 'gutter, borders, other buttons and a drag leave it');
  s.click(5, y, 16); assert.equal(e.pos, 2, 'ctrl+click is a click');
});

test('a click in the input: column for Up, shell mode, a scrolled input, focus back from the list', t => {
  const s = setup(t), e = s.app.editor;
  const y = text => s.screen().findIndex(l => strip(l).slice(2).trimEnd() === text) + 1;
  e.set('abcdefgh\nab\nabcdefgh'); s.app.draw();
  s.click(9, y('ab')); s.keys(UP); assert.equal(e.pos, 2, 'the column is the cursor\'s, not the click\'s');
  e.set('!echo hi'); s.app.draw();
  s.click(3, y('echo hi')); assert.equal(e.pos, 1); s.click(40, y('echo hi')); assert.equal(e.pos, 8);
  s.click(1, y('echo hi')); assert.equal(e.pos, 8);
  e.set(Array.from({ length: 21 }, (_, i) => `tall ${i}`).join('\n')); s.app.draw();
  s.click(6, y('tall 12')); assert.equal(e.pos, e.text.indexOf('tall 12') + 3);
  s.start('a'); e.set('hello world'); s.app.focus = 'agents'; s.app.agentSel = 0; s.app.draw();
  s.click(30, 5); assert.equal(s.app.focus, 'agents', 'a click in the chat changes nothing');
  s.click(6, y('hello world')); assert.deepEqual([s.app.focus, e.pos], ['input', 3]);
});

const REASON = 'Agent terminated early due to an API error: API Error: 400';
test('the transcript\'s line about an agent\'s end, live and resumed', t => {
  const s = setup(t); s.start('a', 'b', 'c');
  s.end('a', 'completed', { usage: { total_tokens: 1, duration_ms: 9100 }, summary: 'x' });
  s.end('b', 'failed', { summary: REASON }); s.end('c', 'stopped', { summary: 'x' });
  const want = ['\x1b[38;5;114m●\x1b[39m Agent "a" finished\x1b[38;5;248m · 9s\x1b[39m', `\x1b[38;5;211m●\x1b[39m Agent "b" failed: ${REASON}`, '\x1b[38;5;220m●\x1b[39m Agent "c" was stopped by user'];
  assert.deepEqual(s.text(), want);
  const note = (status, summary, rest = '') => ({ type: 'user', message: { role: 'user', content: `<task-notification>\n<status>${status}</status>\n<summary>${summary}</summary>${rest}\n</task-notification>` } });
  const f = path.join(cfg, 'projects', cfg.replace(/[^a-zA-Z0-9]/g, '-'), 'r1.jsonl');
  fs.mkdirSync(path.dirname(f), { recursive: true });
  const entries = [note('completed', 'Agent "a" finished', '<usage><duration_ms>9100</duration_ms></usage>'), note('failed', `Agent "b" failed: ${REASON}`),
    note('killed', 'Agent "c" was stopped by user'), note('completed', 'Background command "ls" completed')];
  fs.writeFileSync(f, entries.map(e => JSON.stringify(e)).join('\n'));
  assert.equal(replaySteps(entries).length, 3);
  s.app.lines = []; s.app.replay('r1'); assert.deepEqual(s.text(), want);
});

// The reply while it is written: src/stream.js, and app.js around it. The step tables are
// what Claude Code 2.1.354 showed after each piece (fake API, private tmux, 120 columns).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'stream-'));
process.env.CLAUDE_CONFIG_DIR = tmp();
process.env.CLAUDE_TUI_ENGINE = '/bin/true';

const { strip, marking } = await import('../src/ansi.js');
const { md: plain } = await import('../src/md.js');
const md = (...a) => marking(() => plain(...a)); // with the marks select.js reads, as in the chat
const { LiveText } = await import('../src/stream.js');
const { App } = await import('../src/app.js');
const { selectedText } = await import('../src/select.js');

const see = (t, w = 118) => { t.lines(w); t.refresh(); return t.rows.map(strip); };
// steps: [piece, rows seen after it (null: as before), spinner still there]
function steps(list) {
  const t = new LiveText();
  let want = [];
  for (const [piece, rows, spin = false] of list) {
    t.add(piece); want = rows ?? want;
    assert.deepEqual(see(t), want, JSON.stringify(piece));
    assert.equal(!t.quiet, spin, `spinner after ${JSON.stringify(piece)}`);
  }
}
const HEAD = ['┌─────┬─────┐', '│  A  │  B  │', '├─────┼─────┤', '│ 1   │ 2   │'];

test('a line shows once it ends; markers of list items at once; quotes letter by letter', () => {
  const list = ['one two', '', 'three four', 'five', '', 'Heading', ''];
  steps([['one two', [], true], ['\n', ['one two']], ['\nthree', null], [' four\n', ['one two', '', 'three four']], ['five', null], ['\n\n', list.slice(0, 4)],
    ['# Hea', null], ['ding\n', list.slice(0, 6)], ['- it', [...list, '-']], ['em\n', [...list, '- item']], ['- item b', [...list, '- item', '-']], ['\n\n', [...list, '- item', '- item b']]]);
  steps([['- x\n  - ne', ['- x', '  -']], ['st\n', ['- x', '  - nest']], ['1', null], ['.', null], [' a', ['- x', '  - nest', '1.']]]);
  steps([['> - a', ['▎ - a'], true], ['b\n', ['▎ - ab']], ['\n- x\n', ['▎ - ab', '', '- x']], ['  > q', null], ['r\n', ['▎ - ab', '', '- x', '▎ qr']]]);
});

test('a long paragraph shows row by row, before any newline', () => {
  const t = new LiveText();
  t.add('aaaa bbbb cc'); assert.deepEqual(see(t, 10), ['aaaa bbbb']);
  t.add('cc dddd ee'); assert.deepEqual(see(t, 10), ['aaaa bbbb', 'cccc dddd']);
  assert.equal(t.quiet, false);
});

test('open bold, fence and table', () => {
  steps([['Bold that **runs', [], true], [' on\nover a line ', ['Bold that **runs on']], ['break** and ends', ['Bold that runs on']],
    ['.\n\n```python\ndef', ['Bold that runs on', 'over a line break and ends.']]]);
  // the closing fence without its newline hides the last line for a moment, in Claude Code too
  steps([['```js', [], true], ['\nlet a', []], [';\n', ['let a;']], ['let b;', null], ['\n', ['let a;', 'let b;']], ['```', ['let a;']], ['\n\n', ['let a;', 'let b;']]]);
  // nothing of a table before its first finished row
  steps([['| A | B |', [], true], ['\n', [], true], ['|--', [], true], ['-|---|', [], true], ['\n', [], true], ['| 1 | 2', [], true], [' |', [], true],
    ['\n', [...HEAD, '└─────┴─────┘']], ['| 3 |', null], [' 4 |\n', [...HEAD, '├─────┼─────┤', '│ 3   │ 4   │', '└─────┴─────┘']]]);
  steps([['intro\n', ['intro']], ['| A | B |\n', ['intro', '| A | B |']], ['|---|---|\n', ['intro']], ['| 1 | 2 |\n', ['intro', '', ...HEAD, '└─────┴─────┘']]]);
});

const SAMPLES = [1, 2, 3].map(n => fs.readFileSync(new URL(`../docs/captures/md/reply-${n}.md`, import.meta.url), 'utf8').trim());
SAMPLES.push('a\r\nb\r\n\r\n- c\r\n\r\nd', 'x\n| a | b |\n|---|---|\n| 1 | 2 |\n\n#tag\n#\ny\n\n<!-- a\n\nb -->\n\nz', '- a\n\n  b\n\n      c\n- d\n\ne\n===\n1. f\n\n1. g\n\n---\n    h\n\n    i\nj');

test('however it is cut, it ends as the whole reply does, and each step as one layout of its text', () => {
  let seed = 7; const rnd = n => (seed = (seed * 1103515245 + 12345) & 0x7fffffff) % n;
  for (const s of SAMPLES) for (const w of [78, 42]) for (const most of [1, 9, 60]) {
    if (most === 1 && s.length > 1500) continue;
    const t = new LiveText();
    for (let i = 0; i < s.length;) {
      const n = 1 + rnd(most); t.add(s.slice(i, i + n)); i += n;
      const got = see(t, w), once = new LiveText();
      once.add(s.slice(0, i)); assert.deepEqual(got, see(once, w), JSON.stringify(s.slice(0, i).slice(-60)));
    }
    // A sample may end in a table without rows, held back until the reply is finished.
    t.add('\n\nEnd.\n'); see(t, w);
    assert.deepEqual(t.rows, md(s + '\n\nEnd.', w));
    assert.deepEqual((t.lines(30), t.rows), md(s + '\n\nEnd.', 30), 'a new width');
  }
});

test('a long reply: finished blocks are not laid out again, a slow layout waits longer', () => {
  const t = new LiveText();
  t.add(Array.from({ length: 2000 }, (_, i) => `Row ${i} of **many**.`).join('\n\n')); see(t);
  assert.ok(t.raw.length < 100, `${t.raw.length} characters are left to lay out`);
  t.cost = 100; t.at = 1000;
  assert.equal(t.due(1000), 800); assert.equal(t.due(5000), 0);
  t.cost = 1; assert.equal(t.due(1000), 50);
});

// ---- the app
function mk(opts = {}) {
  const out = { data: '', columns: 80, rows: 24, write(s) { this.data += s; } };
  const app = new App({ cwd: tmp(), fullscreen: true, stdout: out, stdin: {}, threadModel: { poll() {} }, ...opts });
  app.render = () => app.draw();
  const ev = event => app.onMessage({ type: 'stream_event', event });
  const grow = s => { ev({ type: 'content_block_delta', delta: { type: 'text_delta', text: s } }); app.live?.text.refresh(); app.draw(); };
  const open = () => { app.beginTurn(); ev({ type: 'message_start' }); ev({ type: 'content_block_start', content_block: { type: 'text' } }); };
  const finish = (text, uuid) => app.onMessage({ type: 'assistant', uuid, message: { content: [{ type: 'text', text }] } });
  const rows = () => (app._prev || []).map(l => strip(l).trimEnd());
  return { app, out, ev, grow, open, finish, rows, body: () => app.frame(80, 24).body.map(l => strip(l).trimEnd()) };
}
const count = (rows, s) => rows.filter(l => l.includes(s)).length;

test('App: the reply grows, then the finished one takes its place', () => {
  const { app, grow, open, finish, body } = mk();
  open();
  assert.ok(!body().includes('●'));
  grow('First'); assert.ok(body().includes('●')); assert.equal(count(body(), '… ('), 1, 'the spinner');
  grow(' line.\n\nSec'); assert.ok(body().includes('● First line.'));
  assert.equal(count(body(), '… ('), 0, 'no spinner beside growing text'); assert.equal(count(body(), 'Sec'), 0);
  app.transcriptMode = true; assert.equal(count(body(), 'First line.'), 0, 'ctrl+o has finished messages only'); app.transcriptMode = false;
  const before = body();
  finish('First line.\n\nSecond.');
  assert.equal(app.live, null); assert.equal(count(body(), 'First line.'), 1);
  assert.equal(body().indexOf('● First line.'), before.indexOf('● First line.'));
  assert.equal(count(body(), 'Second.'), 1); assert.equal(count(body(), '… ('), 1);
  app.onMessage({ type: 'result', subtype: 'success' });
  assert.equal(count(body(), 'First line.'), 1);
});

test('App: a subagent\'s text and a request sent again', () => {
  const { app, ev, grow, open, body } = mk();
  open();
  app.onMessage({ type: 'stream_event', parent_tool_use_id: 't', event: { type: 'content_block_delta', delta: { type: 'text_delta', text: 'agent\n' } } });
  assert.equal(app.live, null);
  grow('half a reply\n'); ev({ type: 'message_start' });
  assert.equal(count(body(), 'half'), 0);
});

test('App: interrupted, the partial line stays, once', () => {
  for (const sent of [true, false]) { // with and without the engine's own message for it
    const { app, grow, open, finish, body } = mk();
    open(); grow('Whole line.\n\nPart of a li');
    if (sent) finish('Whole line.\n\nPart of a li');
    app.onMessage({ type: 'user', message: { content: [{ type: 'text', text: '[Request interrupted by user]' }] } });
    app.onMessage({ type: 'result', subtype: 'error_during_execution', terminal_reason: 'aborted_streaming' });
    const b = body(), i = b.indexOf('  Part of a li');
    assert.equal(count(b, 'Whole line.'), 1); assert.equal(count(b, 'Part of a li'), 1);
    assert.match(b[i + 2], /Interrupted/);
  }
});

test('App: scrolled up, the view stays still while the reply grows and when it ends', () => {
  const { app, grow, open, finish, rows } = mk();
  const text = n => Array.from({ length: n }, (_, i) => `Line ${i + 1}.`).join('\n\n');
  app.pushUser('go'); open(); grow(text(30) + '\n');
  app.scrollBy(5); app.draw();
  const view = () => rows().slice(0, app.avail - 1), was = view();
  assert.ok(was.some(l => /Line \d/.test(l)));
  grow(text(60).slice(text(30).length + 1) + '\n');
  assert.deepEqual(view(), was); assert.ok(rows().some(l => l.includes('Jump to bottom')), 'not a new message yet');
  finish(text(60)); app.draw();
  assert.deepEqual(view(), was); assert.ok(rows().some(l => l.includes('1 new message')));
});

test('App: growing text can be selected; its wrapped rows copy as one, also once it is finished', () => {
  const { app, grow, open, finish, rows } = mk();
  const text = 'word '.repeat(30).trim();
  open(); grow(text + '\n\nNext.\n');
  const y = rows().findIndex(l => l.startsWith('● word')) + 1;
  app.onMouse({ b: 0, x: 1, y }); app.onMouse({ b: 32, x: 80, y: y + 1 }); app.onMouse({ b: 0, x: 80, y: y + 1, up: true });
  assert.equal(selectedText(app), text);
  grow('\nMore.\n'); assert.equal(selectedText(app), text);
  finish(text + '\n\nNext.\n\nMore.'); app.draw();
  assert.equal(selectedText(app), text);
});

test('App: inline mode prints the reply to the scrollback once, when it is finished', () => {
  const { app, out, grow, open, finish } = mk({ fullscreen: false });
  app.draw(); open(); grow('Only line.\n');
  assert.equal(app.printed, 3, 'the header alone is committed');
  out.data = ''; finish('Only line.'); app.draw();
  assert.ok(app.printed > 3); assert.ok(out.data.includes('Only line.'));
  out.data = ''; app.draw(); assert.ok(!out.data.includes('Only line.'));
});

test('App: a thread shows the growing reply of its own turn, and no gap before the transcript has it', async () => {
  const { app, grow, open, finish, body } = mk();
  const f = path.join(tmp(), 'main.jsonl'), at = new Date().toISOString();
  const write = (...es) => fs.appendFileSync(f, es.map(e => JSON.stringify(e) + '\n').join(''));
  write({ type: 'user', uuid: 'u1', timestamp: at, message: { content: 'ask' } });
  const view = thread => ({ session: 's', transcript: f, turns: [{ uuid: 'u1', at: Date.now() / 1000, thread }], threads: { 1: { label: 'a', turns: ['u1'], agents: [] }, 2: { label: 'b', turns: [], agents: [] } } });
  app.tabs.setView(view(1)); app.tabs.select(1);
  open(); grow('Growing line.\n'); await app._threadBuild;
  assert.equal(count(body(), 'Growing line.'), 1); assert.equal(count(body(), '… ('), 0);
  finish('Growing line.', 'a1'); await app._threadBuild;
  assert.equal(count(body(), 'Growing line.'), 1, 'finished, not in the transcript yet');
  write({ type: 'assistant', uuid: 'a1', timestamp: at, message: { content: [{ type: 'text', text: 'Growing line.' }] } });
  app._threadChecked = 0; app.draw(); await app._threadBuild;
  assert.equal(app.said.length, 0); assert.equal(count(body(), 'Growing line.'), 1);
  // another thread's turn
  app.tabs.select(2); grow('More.\n'); await app._threadBuild;
  assert.equal(count(body(), 'More.'), 0); assert.equal(count(body(), '… ('), 1);
});

// Selecting with the mouse and what is copied, as Claude Code 2.1.354 answered the same
// input in a private tmux (120x35, fake API, clipboard tools stubbed).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { App } from '../src/app.js';
import { strip, marking, unmark, wrap } from '../src/ansi.js';
import { md } from '../src/md.js';
import { gutters, highlight } from '../src/select.js';
import { blockRows, optionRows } from '../src/promptrows.js';
import { askScreen, renderAsk } from '../src/ask.js';
import { copyText } from '../src/clipboard.js';
import { parseKeys } from '../src/keys.js';
import { writeGlobalConfig } from '../src/settings.js';

const cfg = fs.mkdtempSync(path.join(os.tmpdir(), 'tui-select-'));
process.env.CLAUDE_CONFIG_DIR = cfg; // no settings or history of the user's
delete process.env.SSH_CONNECTION;
test.after(() => fs.rmSync(cfg, { recursive: true, force: true }));
const G = path.join(cfg, '.claude.json');

const MD = ['Some words that go on.', '', '- item two', '  - nested item', '', '> a quoted line', '', '| Name | Count |', '|---|---:|', '| alpha | 1 |', '',
  '```python', 'def f(x):', '    # comment', '    return "s" + str(x)', '```', '', 'Wide: 你好世界 🚀 café. End.'].join('\n');
function setup(t, { text = MD, global = {} } = {}) {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout', 'setInterval'], now: 1e6 });
  fs.writeFileSync(G, JSON.stringify(global));
  const out = { columns: 120, rows: 35, data: '', write(s) { out.data += s; } }, copied = [];
  const app = new App({ cwd: cfg, fullscreen: true, stdout: out, threadModel: { poll() {} }, clipboard: x => copied.push(x) });
  const calls = [];
  app.engine = { q: { stopTask: async () => {}, interrupt: async () => { calls.push('interrupt'); } } };
  app.render = () => app.draw();
  const s = { app, out, copied, calls,
    keys: k => { for (const x of parseKeys(k)) app.onKey(x); },
    m: (b, x, y, up) => s.keys(`\x1b[<${b};${x};${y}${up ? 'm' : 'M'}`),
    drag: (x0, y0, x1, y1, rel = true) => { t.mock.timers.tick(1000); s.m(0, x0, y0); s.m(32, x1, y1); if (rel) s.m(0, x1, y1, true); return copied.at(-1); },
    click: (x, y, n = 1) => { t.mock.timers.tick(1000); for (let i = 0; i < n; i++) { s.m(0, x, y); s.m(0, x, y, true); } return copied.at(-1); },
    tick: ms => t.mock.timers.tick(ms),
    screen: () => app._prev.map(unmark),
    y: x => app._prev.findIndex(l => strip(l).includes(x)) + 1,
    // the highlighted rows, [ ] around what is highlighted
    hl: () => app._prev.map(l => { let on = false, r = '';
      for (const p of l.split(/(\x1b\[[\d;]*m)/)) { const c = /^\x1b\[([\d;]*)m$/.exec(p);
        if (!c) { r += strip(p); continue; }
        const want = c[1] === '48;5;24' ? true : /^0?$|^4[89]/.test(c[1]) ? false : on;
        if (want !== on && !(on && l.startsWith('\x1b[48;5;24m', l.indexOf(p) + p.length))) r += want ? '[' : ']';
        on = want; }
      return r.replaceAll('][', ''); }).filter(r => r.includes('[') && /\[.*\]/.test(r)).map(r => r.trimEnd()),
    note: () => s.screen().map(strip).find(l => / char/.test(l)) };
  if (text) app.pushText(text, { md: true, reply: true });
  app.draw();
  return s;
}
const UP = '\x1b[A', ESC = '\x1b[27;1;27~', BS = '\x7f', CTRL_C = '\x03';

test('a drag highlights live and copies on release', t => {
  const s = setup(t), y = s.y('Wide:');
  s.drag(3, y, 15, y, false);
  assert.deepEqual([s.hl(), s.copied], [['  [Wide: 你好世界] 🚀 café. End.'], []]);
  s.m(0, 15, y, true);
  assert.deepEqual(s.copied, ['Wide: 你好世界']);
  assert.equal(s.note(), ' '.repeat(58) + 'copied 10 chars to clipboard · turn off auto-copy in /config');
  s.tick(3900); s.app.draw(); assert.ok(s.note()); s.tick(200); s.app.draw(); assert.ok(!s.note());
  assert.equal(s.hl().length, 1, 'the highlight stays');
  assert.equal(s.drag(10, y, 13, y), '好世', 'a wide character is in if its first half is');
  assert.equal(s.drag(13, y, 10, y), '好世', 'backwards');
  assert.ok(!s.out.data.includes('\x1b]777'), 'no mark reaches the terminal');
});

test('copied text: no gutter or bar, code indentation and table borders kept', t => {
  const s = setup(t), y = s.y.bind(s);
  assert.equal(s.drag(3, y('def f'), 12, y('return')), 'def f(x):\n    # comment\n    return');
  assert.deepEqual(s.hl().map(l => l.replace(/ {20,}/, '~')), ['  [def f(x):~]', '  [    # comment~]', '  [    return] "s" + str(x)']);
  assert.equal(s.drag(1, y('item two'), 12, y('a quoted')), '- item two\n  - nested item\n\na quoted');
  assert.match(s.hl().at(-1), /^ {2}▎ \[a quoted\] line/);
  assert.equal(s.drag(3, y('Name'), 21, y('alpha')), '│ Name  │ Count │\n├───────┼───────┤\n│ alpha │     1 │');
  assert.equal(s.drag(1, y('Some') - 1, 6, y('Some')), '\nSome');
  const n = s.copied.length;
  s.drag(1, y('def f'), 2, y('def f')); s.drag(60, y('def f'), 70, y('def f')); s.click(5, y('def f'));
  assert.equal(s.copied.length, n, 'gutter, blanks and a click copy nothing');
});

test('rows joined by a soft wrap are one line again, with the spaces that were there', t => {
  const long = 'aa '.repeat(38) + 'bbb  double', hard = 'x'.repeat(150);
  const s = setup(t, { text: [long, '', '- ' + 'listed words '.repeat(14) + 'tail', '', '> ' + 'quoted words '.repeat(14) + 'done', '', '```', hard, '```'].join('\n') });
  const y = s.y('aa aa');
  assert.equal(s.drag(3, y, 60, y + 1), long);
  assert.equal(s.drag(3, s.y('- listed'), 100, s.y('tail')), '- ' + 'listed words '.repeat(14) + 'tail');
  assert.equal(s.drag(3, s.y('quoted'), 100, s.y('done')), 'quoted words '.repeat(14) + 'done');
  assert.equal(s.drag(3, s.y('xxx'), 100, s.y('xxx') + 1), hard);
  assert.equal(s.click(20, s.y('tail'), 3), 'listed words '.repeat(5) + 'tail', 'one row, without its indent');
  const row = 'aa '.repeat(38) + 'bbb'; assert.equal(s.click(20, y, 3), row + ' ', 'a wrapped row keeps the blanks it was wrapped at, up to the edge');
  assert.equal(s.drag(3, y, 119, y), row); assert.equal(s.drag(3, y, 120, y), row + ' ');
  s.app.lines = []; s.app.pushUser('wordy12  '.repeat(20) + 'tail'); s.app.draw(); assert.equal(s.click(20, s.y('❯ wordy12'), 3), '❯ ' + 'wordy12  '.repeat(13));
  s.app.lines = []; s.app.pushUser('user prompt with many words '.repeat(7) + 'end\n  indented'); s.app.draw();
  assert.equal(s.drag(1, s.y('❯ user'), 40, s.y('indented')), '❯ ' + 'user prompt with many words '.repeat(7) + 'end\n    indented');
  for (const w of [7, 20, 40]) assert.deepEqual([wrap, md].map(f => marking(() => f(long + '\n' + hard, w)).map(unmark)), [wrap, md].map(f => f(long + '\n' + hard, w)));
});

test('a prompt\'s wrapped rows are joined too, with the bar of the first only', t => {
  const s = setup(t, { text: '' }), words = 'word '.repeat(40) + 'END';
  const all = rows => { s.app.lines = []; s.app.push({ render: () => rows }); s.app.draw(); s.app.scroll = 0; const y = s.y('word'); return s.drag(1, y, 120, y + rows.length - 1); };
  const rows = f => marking(f);
  assert.equal(all(rows(() => blockRows(words + '\n\tnext', 120))), ` │ ${words}\n │         next`);
  assert.equal(all(rows(() => optionRows(1, words, true, 120))), ` ❯ 1. ${words}`);
  const ask = askScreen({ questions: [{ question: words, header: 'Pick', options: [{ label: words }, { label: 'Two' }] }] });
  assert.equal(all(rows(() => renderAsk(ask, 120).slice(3, 7))), `  │ ${words}\n  ❯ 1. ${words}`);
});

test('gutters: replies, results, summary and logo have one, prompts and tool calls do not', () => {
  const rows = ['', ' ▐▛███▛█   Claude Code', '▝▜██████▀  Opus', '', '❯ hi', '  there', '', '\x1b[38;5;114m●\x1b[39m \x1b[1mBash\x1b[0m(ls)', '  ⎿  a', '     b', '',
    '● Text', '', '  more', '', '✻ Baked for 1s', '', '❯ x'];
  assert.deepEqual(gutters(rows, 0, rows.length - 1), [0, 9, 9, 0, 0, 0, 0, 0, 5, 5, 0, 2, 2, 2, 0, 2, 0, 0]);
  assert.deepEqual(gutters(rows, 12, 13), [2, 2]);
  assert.deepEqual(gutters(rows, 12, 13, new Set([13])), [0, 0]);
});

test('highlight: colours go on, other backgrounds and the cursor give way and come back', () => {
  assert.equal(highlight('\x1b[48;5;236mab\x1b[7mc\x1b[0md', 1, 2), '\x1b[48;5;236ma\x1b[48;5;24m\x1b[27mb\x1b[7m\x1b[48;5;24m\x1b[27mc\x1b[0m\x1b[48;5;24m\x1b[27m\x1b[0md');
  assert.equal(strip(highlight('ab', 0, 5)), 'ab    ');
});

test('double click: the word; triple: the row; dragging on goes by words or rows', t => {
  const s = setup(t, { text: 'path /usr/lib/foo-bar_baz.txt foo.bar(baz) x=1,2 https://example.com/a?b=c#(d). it\'s e-mail@host.org ((a)) 你好abc\n\nlast   line' });
  const y = s.y('path'), row = strip(s.screen()[y - 1]), at = x => row.indexOf(x) + 1;
  for (const [x, want] of [['/usr', '/usr/lib/foo-bar_baz.txt'], ['.txt', '/usr/lib/foo-bar_baz.txt'], ['foo.bar(', 'foo.bar'], ['(baz', '('], ['baz)', 'baz'], ['=1', '='], ['1,2', '1'],
    ['example', 'https://example.com/a?b=c#(d)'], ["'s", "'"], ['e-mail', 'e-mail'], ['@', '@'], ['((', '(('], ['你', '你好abc']]) assert.equal(s.click(at(x), y, 2), want, x);
  const n = s.copied.length;
  s.click(8, y + 2, 2); assert.deepEqual([s.hl(), s.copied.length], [['  last[   ]line'], n], 'blanks are picked, not copied');
  s.click(1, y, 2); assert.deepEqual(s.hl(), []);
  assert.equal(s.click(9, y, 3), row.trim().slice(2));
  s.tick(1000); s.m(0, 8, y); s.m(0, 8, y, true); s.m(0, 8, y); s.m(32, 38, y); s.m(0, 38, y, true);
  assert.equal(s.copied.at(-1), '/usr/lib/foo-bar_baz.txt foo.bar');
  s.tick(1000); s.m(0, 38, y); s.m(0, 38, y, true); s.m(0, 38, y); s.m(32, 8, y); s.m(0, 8, y, true);
  assert.equal(s.copied.at(-1), '/usr/lib/foo-bar_baz.txt foo.bar');
  s.tick(1000); s.m(0, 8, y); s.m(0, 8, y, true); s.tick(600); s.m(0, 8, y); s.m(0, 8, y, true);
  assert.deepEqual(s.hl(), [], 'too slow for a double click');
});

test('what clears the highlight and what keeps it', t => {
  const s = setup(t), y = s.y('Wide:'), sel = () => s.drag(3, y, 6, y), on = () => s.hl().length === 1;
  sel(); s.click(40, 2); assert.ok(!on());
  sel(); s.keys('typed'); assert.ok(!on()); assert.equal(s.app.editor.text, 'typed');
  sel(); s.keys(BS); assert.ok(!on()); assert.equal(s.app.editor.text, 'type', 'a selection in the chat is not deleted');
  sel(); s.keys(CTRL_C); assert.ok(!on()); assert.equal(s.app.editor.text, 'type', 'ctrl+c only clears');
  sel(); s.keys(ESC); assert.ok(on(), 'Escape keeps it'); s.tick(3000); s.app.draw(); assert.ok(on()); assert.equal(s.app.editor.text, 'type');
  sel(); s.keys('\x1b[<64;20;10M'); assert.ok(on());
  sel(); s.keys('\x1b[6~'); assert.ok(on());
  sel(); s.keys('\x1b[200~p\x1b[201~'); assert.ok(on());
  sel(); s.m(1, 30, 5); s.m(1, 30, 5, true); assert.ok(on()); s.m(2, 30, 5); assert.ok(!on());
  sel(); s.app.busy = true; s.keys(ESC); assert.ok(on()); assert.deepEqual(s.calls, ['interrupt']); s.app.busy = false;
  sel(); s.keys('\x0f'); assert.ok(!on(), 'another screen');
  sel(); s.keys('j'); assert.ok(on(), 'ctrl+o scrolls'); s.keys('?'); assert.ok(!on()); s.keys('?'); sel(); s.keys('q'); assert.ok(!on());
  sel(); s.out.columns = 100; s.app.draw(); assert.ok(!on());
});

test('Escape keeps the selection, so ctrl+c after it does not empty the draft', t => {
  const s = setup(t), y = s.y('Wide:'), e = s.app.editor;
  s.keys('typed'); s.drag(3, y, 15, y); s.keys(ESC);
  assert.deepEqual(s.hl(), ['  [Wide: 你好世界] 🚀 café. End.']);
  s.keys(CTRL_C); assert.deepEqual([e.text, s.hl(), s.copied.length], ['typed', [], 1]);
  s.keys(CTRL_C); assert.equal(e.text, '', 'with nothing selected it does');
  e.set('hello brave one'); s.app.draw(); s.click(10, s.y('❯ '), 2); s.keys(ESC);
  s.keys(BS); assert.equal(e.text, 'hello  one');
});

test('Escape out of ctrl+o or ctrl+r: the same cells stay lit; out of a prompt only the chat\'s', t => {
  const s = setup(t, { text: 'line\n\n'.repeat(20) + MD }), cells = () => s.app._prev.flatMap((l, i) => (l.includes('\x1b[48;5;24m') ? [i + 1] : []));
  s.keys('\x0f'); const y = s.y('Wide:'); s.drag(3, y - 1, 7, y); assert.deepEqual(cells(), [y - 1, y]);
  s.keys(ESC); assert.ok(!s.app.transcriptMode); assert.notEqual(s.y('Wide:'), y); assert.deepEqual(cells(), [y - 1, y]);
  s.keys('z'); assert.deepEqual(cells(), []); s.keys(BS);
  s.keys('\x12'); s.drag(5, 20, 9, 20); assert.deepEqual(cells(), [20]); s.keys(ESC); assert.ok(!s.app.search); assert.deepEqual(cells(), [20]);
  s.app.configPanel(); s.app.draw(); s.drag(5, s.y('Copy on select'), 8, s.y('Copy on select')); assert.equal(cells().length, 1);
  for (let i = 0; i < 3 && s.app.prompt; i++) s.keys(ESC);
  assert.ok(!s.app.prompt); assert.deepEqual(cells(), [], 'gone with the panel');
  const ask = () => { s.app.prompt = { render: () => ['Sure?', '  Yes'], sel: 0, options: [{ label: 'Yes', r: () => 1 }], done: () => { s.app.prompt = null; } }; s.app.draw(); };
  ask(); s.drag(3, s.y('Yes'), 6, s.y('Yes')); assert.equal(cells().length, 1); s.keys(ESC); assert.ok(!s.app.prompt); assert.deepEqual(cells(), []);
  ask(); s.drag(3, s.y('Wide:'), 6, s.y('Wide:')); s.keys(ESC); assert.ok(!s.app.prompt); assert.match(s.hl()[0], /\[Wide\]:/);
});

test('shift with the arrows, home and end, and shift+click move the end', t => {
  const s = setup(t), y = s.y('Wide:');
  s.drag(3, y, 5, y); const n = s.copied.length;
  s.keys('\x1b[1;2D'); assert.match(s.hl()[0], /\[Wi\]de/); s.keys('\x1b[1;2C\x1b[1;2C'); assert.match(s.hl()[0], /\[Wide\]:/);
  s.keys('\x1b[1;2A'); assert.equal(s.hl().length, 2); s.keys('\x1b[1;2B\x1b[1;2F'); assert.match(s.hl()[0], /\[Wide.*End\. *\]/);
  assert.equal(s.copied.length, n);
  s.keys(CTRL_C); assert.match(s.copied.at(-1), /^Wide.*End\.$/, 'ctrl+c copies what is not copied yet');
  s.drag(3, y, 5, y); s.m(4, 7, y); s.m(4, 7, y, true); assert.equal(s.copied.at(-1), 'Wide:');
  s.drag(3, y, 5, y); s.keys('\x1b[27;6;67~'); assert.equal(s.copied.length, n + 5, 'ctrl+shift+c copies'); assert.deepEqual(s.hl(), []);
});

test('the selection moves with its text; held at an edge, the chat scrolls', t => {
  const s = setup(t, { text: Array.from({ length: 60 }, (_, i) => `line ${i}.`).join('\n\n') });
  const y = s.y('line 58.');
  s.drag(3, y, 9, y); s.keys('\x1b[<64;20;10M'); s.app.draw();
  assert.equal(s.y('line 58.'), y + 1); assert.match(s.hl()[0], /\[line 58\]/);
  assert.ok(!s.screen().some(l => l.includes('ctrl+end')), 'no label over a selection');
  s.app.pushText('new'); assert.equal(s.hl().length, 1);
  s.keys('\x1b[1;5F'); const y2 = s.y('line 59.'), top = s.app._drawn.start;
  s.drag(9, y2, 9, 1, false); s.tick(500); assert.equal(s.app._drawn.start, top - 20, 'two rows every 50 ms');
  s.tick(20000); s.m(0, 9, 1, true); const at = s.app._drawn.start; s.tick(500); assert.equal(s.app._drawn.start, at);
  assert.ok(s.copied.at(-1).includes('line 0.\n\nline 1.')); assert.ok(s.copied.at(-1).endsWith('line 59'));
  s.drag(3, 10, 9, 32, false); s.tick(500); assert.equal(s.app._drawn.start, at + 20); s.m(0, 9, 32, true);
});

test('in the input: a drag copies, Backspace deletes it, typing does not', t => {
  const s = setup(t), e = s.app.editor, y = () => s.y('❯ ');
  e.set('hello brave 你好吗 tail'); s.app.draw();
  assert.equal(s.drag(3, y(), 8, y()), 'hello'); assert.match(s.hl()[0], /^❯ \[hello \]brave/);
  s.keys('Z'); assert.deepEqual([e.text, s.hl()], ['hello brave 你好吗 tailZ', []]);
  assert.equal(s.click(5, y(), 2), 'hello'); s.keys(BS); assert.deepEqual([e.text, e.pos], [' brave 你好吗 tailZ', 0]);
  s.drag(12, y(), 10, y()); s.keys('\x1b[3~'); assert.equal(e.text, ' brave 吗 tailZ');
  assert.equal(s.drag(1, y(), 9, y()), '❯\u00a0 brave');
  s.click(5, y(), 3); s.keys('\x17'); assert.equal(e.text, '');
  e.set('one two\nthree four'); s.app.draw();
  assert.equal(s.drag(6, y(), 8, y() + 1), ' two\n  three'); s.keys(BS); assert.deepEqual([e.text, e.pos], ['onefour', 3]);
  s.drag(5, y(), 5, y() + 2); s.keys(BS); assert.equal(e.text, 'onfour', 'partly outside: a plain Backspace');
  s.click(4, y()); assert.equal(e.pos, 1, 'a click still sets the cursor');
});

test('agent rows, a thread tab, an agent\'s transcript, ctrl+o; ctrl+r copies nothing', async t => {
  const s = setup(t);
  s.app.onMessage({ type: 'system', subtype: 'task_started', task_id: 'a', description: 'look', subagent_type: 'general-purpose', task_type: 'local_agent' });
  const row = s.y('general-purpose');
  s.drag(5, row, 19, row); assert.equal(s.app.viewing, 'main', 'a drag on a row is not a click'); assert.equal(s.copied.at(-1), 'general-purpose');
  s.click(30, row); assert.equal(s.app.viewing, 'a');
  assert.equal(s.drag(1, s.y('❯ look'), 6, s.y('❯ look')), '❯ look');
  s.app.view('main'); s.keys('\x0f');
  assert.equal(s.drag(3, s.y('Wide:'), 6, s.y('Wide:')), 'Wide'); s.keys(UP); assert.ok(!s.note()); s.keys('q');
  const n = s.copied.length;
  s.keys('\x12'); s.drag(5, 25, 40, 27); assert.ok(s.hl().length); assert.equal(s.copied.length, n);
  s.keys(ESC); s.app.tabs.setView({ threads: { 1: { label: 'x', turns: [], agents: [] } } }); s.app.tabs.select(1);
  s.app._threadCache.set(1, { cols: 120, view: s.app.tabs.view, lines: ['', '● a reply', '  goes on'], marks: [{ row: 0, n: 3, key: {} }] }); s.app._threadChecked = Date.now(); s.app.draw();
  assert.equal(s.drag(1, s.y('a reply'), 9, s.y('goes on')), 'a reply\ngoes on');
});

test('the message: one char, the hint five times and once for all sessions, over /config, over ssh', t => {
  const s = setup(t, { global: { numStartups: 7, keep: { me: 1 } } }), y = s.y('Wide:'), tail = / · turn off auto-copy/;
  s.drag(3, y, 4, y); s.drag(4, y, 3, y); s.tick(1000); s.m(0, 3, y); s.m(32, 4, y); s.m(32, 3, y); s.m(0, 3, y, true);
  assert.match(s.note(), /copied 1 char to clipboard/);
  for (let i = 0; i < 2; i++) { s.drag(3, y, 5, y); assert.match(s.note(), tail); }
  s.drag(3, y, 5, y); assert.equal(s.note(), ' '.repeat(91) + 'copied 3 chars to clipboard'); s.tick(2100); s.app.draw(); assert.ok(!s.note());
  assert.deepEqual(JSON.parse(fs.readFileSync(G)), { numStartups: 7, keep: { me: 1 }, tipsHistory: { 'auto-copy-config-hint': 7 } });
  s.app.copyHints = undefined; s.drag(3, y, 5, y); assert.doesNotMatch(s.note(), tail);
  process.env.SSH_CONNECTION = '1'; const tmux = process.env.TMUX;
  try {
    process.env.TMUX = 'x'; s.drag(3, y, 5, y); assert.match(s.note(), /copied 3 chars to tmux buffer · paste with prefix \+ \]$/);
    delete process.env.TMUX; s.drag(3, y, 5, y); assert.match(s.note(), /^ {2}sent 3 chars via OSC 52 · .*…$/);
  } finally { delete process.env.SSH_CONNECTION; if (tmux === undefined) delete process.env.TMUX; else process.env.TMUX = tmux; }
  s.app.configPanel(); s.app.draw(); s.drag(3, 3, 8, 3); assert.match(s.note(), /^▔+ copied \d+ chars to clipboard ▔+$/);
});

test('the message takes the place of a notice about workflows', t => {
  const s = setup(t), y = s.y('Wide:');
  s.app.workflows.notice('Dynamic workflows dialog dismissed');
  s.drag(3, y, 6, y);
  assert.match(s.note(), /^ +copied 4 chars to clipboard/);
  assert.ok(!s.screen().some(l => l.includes('dismissed')));
});

test('/config: "Copy on select" off leaves copying to ctrl+c', t => {
  const s = setup(t, { global: { keep: 1 } });
  s.app.configPanel(); s.keys('copy on\r '); s.keys(ESC); s.app.draw();
  assert.deepEqual(JSON.parse(fs.readFileSync(G)), { keep: 1, copyOnSelect: false });
  assert.ok(!fs.existsSync(path.join(cfg, 'settings.json')));
  const y = s.y('Wide:');
  s.drag(3, y, 6, y); assert.deepEqual([s.copied, s.hl().length], [[], 1]);
  s.keys(CTRL_C); assert.deepEqual([s.copied, s.hl()], [['Wide'], []]);
  fs.writeFileSync(G, '{broken'); s.app.configPanel(); s.keys('copy on\r ');
  assert.equal(fs.readFileSync(G, 'utf8'), '{broken', 'an unreadable file is left as it is');
});

test('.claude.json is written under Claude Code\'s lock; one left behind does not stop it', () => {
  const lock = G + '.lock', read = () => JSON.parse(fs.readFileSync(G));
  fs.writeFileSync(G, '{"a":1}'); fs.mkdirSync(lock);
  // The other process changes the file, then lets go.
  const other = spawn(process.execPath, ['-e', `setTimeout(() => { const fs = require('fs'); fs.writeFileSync(${JSON.stringify(G)}, '{"a":2}'); fs.rmdirSync(${JSON.stringify(lock)}); }, 50)`]);
  writeGlobalConfig({ b: 1 }); assert.deepEqual(read(), { a: 2, b: 1 }); assert.ok(!fs.existsSync(lock)); other.unref();
  fs.mkdirSync(lock); fs.utimesSync(lock, 1, 1); writeGlobalConfig({ b: 2 }); assert.equal(read().b, 2); assert.ok(!fs.existsSync(lock));
  fs.mkdirSync(lock); writeGlobalConfig({ b: 3 }); assert.equal(read().b, 3); assert.ok(fs.existsSync(lock), 'a held one is not ours to remove'); fs.rmdirSync(lock);
});

test('where the text goes: OSC 52, twice in tmux with its buffer, xclip but not over ssh', () => {
  const go = env => { let w = ''; const ran = []; copyText('é', { write: x => { w += x; } }, env, (c, a, x) => ran.push([c, ...a, x].join(' '))); return [w, ran]; };
  const osc = '\x1b]52;c;w6k=\x07', x = process.platform === 'darwin' ? ['pbcopy é'] : ['xclip -selection clipboard é', 'xclip -selection primary é'];
  assert.deepEqual(go({}), [osc, x]);
  assert.deepEqual(go({ TMUX: 'x' }), [osc + `\x1bPtmux;\x1b${osc}\x1b\\`, ['tmux load-buffer -w - é', ...x]]);
  assert.deepEqual(go({ SSH_CONNECTION: 'x' }), [osc, []]);
});

// Editing keys and drafts, as captured from Claude Code 2.1.354 on the fake API in a private
// tmux (test/parity/driver.py): src/undo.js, src/drafts.js, src/suspend.js, src/editor.js.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { Editor } from '../src/editor.js';
import { Undo, wordBefore, wordAfter } from '../src/undo.js';
import { Vim } from '../src/vim.js';
import { parseKeys } from '../src/keys.js';
import { shortcutRows } from '../src/drafts.js';
import { suspend, SUSPENDED } from '../src/suspend.js';
import { strip } from '../src/ansi.js';

const cfg = process.env.CLAUDE_CONFIG_DIR = fs.mkdtempSync(path.join(os.tmpdir(), 'tui-drafts-'));
process.env.EDITOR = 'nano';
delete process.env.VISUAL;
test.after(() => fs.rmSync(cfg, { recursive: true, force: true }));
const { App } = await import('../src/app.js');

const tick = () => new Promise(r => setImmediate(r));
const ed = (text = '', history = []) => { const e = new Editor(history); e.text = text; e.pos = text.length; return e; };
const press = (e, s) => { for (const k of parseKeys(s)) e.key(k); return e.text.slice(0, e.pos) + '|' + e.text.slice(e.pos); };
const [LEFT, UP, DOWN, UNDO] = ['\x1b[D', '\x1b[A', '\x1b[B', '\x1f'];

test('alt+b/f and ctrl+arrows go by runs of letters and digits, CJK by the dictionary', () => {
  const text = "foo.bar/baz-qux_x 你好世界 don't 3.14 a--b  c";
  const stops = (key, from) => { const e = ed(text); e.pos = from; const out = []; for (let p = -1; p !== e.pos;) { p = e.pos; press(e, key); if (e.pos !== p) out.push(e.pos); } return out; };
  const at = s => text.indexOf(s);
  for (const k of ['\x1bb', '\x1b[1;5D', '\x1b[1;3D']) assert.deepEqual(stops(k, text.length),
    [at('c', 40) && text.length - 1, at('b  c'), at('a--b'), at('14'), at('3.14'), at("t 3"), at('don'), at('世界'), at('你好'), at('x 你'), at('qux'), at('baz'), at('bar'), 0], JSON.stringify(k));
  assert.deepEqual(stops('\x1bf', at('baz')).slice(0, 4), [at('-qux'), at('_x'), at(' 你'), at('世界')]);
  assert.deepEqual(stops('\x1b[1;5C', at('a--b')), [at('--b'), at('  c'), text.length]);
});

test('alt+backspace and alt+d take a word part, ctrl+w up to a space', () => {
  assert.equal(press(ed('see foo.bar/baz'), '\x1b\x7f'), 'see foo.bar/|');
  assert.equal(press(ed('see foo.bar/baz'), '\x17'), 'see |');
  assert.equal(press(ed('one two three'), '\x01\x1bd'), '| two three');
  assert.equal(press(ed('!ls -la'), '\x1bb\x1bb\x1bb'), '!|ls -la');
});

test('ctrl+y pastes what was deleted in a row as one; alt+y goes through the ones before', () => {
  assert.equal(press(ed('aa bb cc'), '\x17\x17\x17\x19'), 'aa bb cc|');
  assert.equal(press(ed('aa bb cc'), `\x17${LEFT}\x17\x05\x19`), 'aa  bb|', 'moving in between starts another');
  assert.equal(press(ed('aa bb cc'), '\x1bb\x1b\x7f\x1bd\x19'), 'aa bb cc|', 'before and behind the cursor');
  const e = ed();
  press(e, 'aaa\x15bbb\x15ccc\x15\x19');
  assert.equal(e.text, 'ccc');
  assert.equal(press(e, '\x1by'), 'bbb|'); assert.equal(press(e, '\x1by'), 'aaa|'); assert.equal(press(e, '\x1by'), 'ccc|');
  assert.equal(press(e, 'z\x1by'), 'cccz|', 'only right after a paste');
  const long = ed('ab'); press(long, '\x01\x0b\x0b\x19'); assert.equal(long.text, 'ab');
});

test('undo: groups of typing, words, cuts and pastes', async () => {
  const run = async (e, ...steps) => { for (const s of steps) { press(e, s); await tick(); } return e; };
  const undone = (e, n) => Array.from({ length: n }, () => press(e, UNDO));
  assert.deepEqual(undone(await run(ed(), ...'one two  three. x'), 5), ['one two  three. |', 'one two  |', 'one |', '|', '|']);
  assert.deepEqual(undone(await run(ed(), 'one two', ' three'), 2), ['|', '|'], 'text that came at once is one');
  assert.deepEqual(undone(await run(ed(), 'aaa bbb', '\x17', 'x'), 3), ['aaa |', 'aaa bbb|', '|']);
  assert.deepEqual(undone(await run(ed(), 'abcdef', '\x7f', '\x7f', 'x'), 1), ['|'], 'backspace belongs to the typing');
  assert.deepEqual(undone(await run(ed(), '\x1b[200~pasted bit\x1b[201~', 'abc', '\x1b[200~more\x1b[201~'), 3), ['pasted bitabc|', 'pasted bit|', '|']);
  assert.deepEqual(undone(await run(ed('one two three d'), '\x17', '\x17', '\x17'), 2), ['one two three |', 'one two three d|'], 'one character first, then words');
  const u = new Undo(), s = t => ({ text: t, pos: t.length });
  u.record(s(''), 'a', 'type', 5000); u.record(s('a'), 'ab', 'type', 5900); u.record(s('ab'), 'abc', 'type', 6001);
  assert.equal(u.back('abc').text, 'ab'); assert.equal(u.back('ab').text, ''); assert.equal(u.back(''), null);
});

test('history: label, changes kept while walking it, a draft cleared with ctrl+c', () => {
  const saved = [], e = ed('my draft', ['one', 'two', 'one', 'three']), label = () => e.view().history;
  e.save = t => saved.push(t);
  assert.equal(label(), '');
  press(e, UP); assert.deepEqual([e.text, label()], ['three', 'History 4/4']);
  press(e, UP); assert.deepEqual([e.text, label()], ['one', 'History 3/4']);
  press(e, '\x01Z'); assert.deepEqual([e.text, label()], ['Zone', '']);
  press(e, UP); assert.deepEqual([e.text, label()], ['two', 'History 2/4']);
  press(e, DOWN); assert.deepEqual([e.text, e.pos, label()], ['Zone', 0, 'History 3/4']);
  press(e, DOWN + DOWN); assert.deepEqual([e.text, label()], ['my draft', '']);

  e.setAside(); assert.equal(e.text, ''); assert.deepEqual(saved, []);
  press(e, 'x' + UP); assert.equal(e.text, 'three', 'not over something typed');
  press(e, DOWN + '\x05\x15' + UP); assert.deepEqual([e.text, label()], ['my draft', '']);
  press(e, UP); assert.deepEqual([e.text, label()], ['three', 'History 4/4']);
  e.setAside(); assert.equal(e.aside, null, 'a prompt from the history is there already');
  press(e, UNDO); assert.equal(e.text, 'three');

  e.put({ text: 'first', pos: 5 }); e.setAside(); press(e, 'second'); e.setAside(); assert.deepEqual(saved, [], 'ctrl+c keeps it in memory');
  press(e, 'third'); e.discard(); assert.deepEqual(saved, ['third']);
  press(e, UP); assert.deepEqual([e.text, label()], ['third', 'History 7/7']);
  e.put({ text: '   ', pos: 3 }); e.setAside(); assert.equal(e.aside, null);
  press(e, 'first'); e.commit(); assert.deepEqual(e.history.slice(-3), ['second', 'third', 'first'], 'sent after all'); assert.deepEqual(saved, ['third', 'first']);
  press(e, UNDO); assert.equal(e.text, '', 'undo does not go back past a message sent');
});

test('history: only what is sent or cleared with Escape is saved, and not twice in a row', () => {
  const saved = [], e = ed(), cc = t => { press(e, t); e.setAside(); }, esc = t => { press(e, t); e.discard(); }, send = t => { press(e, t); e.commit(); };
  e.save = t => saved.push(t);
  send('B1'); esc('B1'); assert.deepEqual(saved, ['B1']);
  cc('AA'); send('B2'); esc('AA'); assert.deepEqual(e.history, ['B1', 'B2', 'AA']);
  cc('CC'); esc('CC'); esc('CC'); send('CC'); assert.deepEqual(saved, ['B1', 'B2', 'AA', 'CC']);
  cc('Z'); send('CC'); assert.deepEqual(e.history, ['B1', 'B2', 'AA', 'CC', 'Z']); assert.equal(saved.length, 4);
  cc('EE'); esc('FF'); send('EE');
  assert.deepEqual(saved, ['B1', 'B2', 'AA', 'CC', 'FF', 'EE']); assert.deepEqual(e.history, ['B1', 'B2', 'AA', 'CC', 'Z', 'FF', 'EE']);
  const next = ed('', ['P']); next.save = t => saved.push(t); // a later session writes its first one in any case
  press(next, 'P'); next.commit(); press(next, 'P'); next.commit(); press(next, UP + UP);
  assert.equal(saved.at(-1), 'P'); assert.equal(saved.length, 7); assert.equal(next.view().history, 'History 1/2');
});

test('word steps look only at the text near the cursor', () => {
  const s = 'word foo.bar 你好世界。', long = s.repeat(6000), seen = [];
  const { segment } = Intl.Segmenter.prototype;
  Intl.Segmenter.prototype.segment = function (t) { seen.push(t.length); return segment.call(this, t); };
  try {
    assert.equal(wordBefore(long, long.length), long.length - 3); assert.equal(wordAfter(long, 0), 4);
    assert.equal(wordAfter('ab  cd', 2), 6); assert.equal(wordBefore('ab  ', 4), 0); assert.equal(wordAfter('ab . ', 2), 5);
  } finally { Intl.Segmenter.prototype.segment = segment; }
  assert.ok(Math.max(...seen) < 10, String(seen));
});

test('vim: $ then k and j keep to the ends of the lines; ctrl+_ undoes a NORMAL command', () => {
  const e = ed('long first line\nab\nanother long one\nmid size'), v = new Vim(e);
  const go = s => { for (const k of parseKeys(s)) if (!v.key(k)) e.key(k); return e.text.slice(e.text.lastIndexOf('\n', e.pos - 1) + 1, e.pos + 1); };
  go('\x1b'); go('$');
  assert.deepEqual([go('k'), go('k'), go('k'), go('j'), go('j')], ['another long one', 'ab', 'long first line', 'ab', 'another long one']);
  assert.equal(go('hj'), 'mid size'); assert.equal(go('k'), 'another long on');
  go('0D'); assert.ok(!e.text.includes('another')); go(UNDO); assert.ok(e.text.includes('another long one'));
});

function start(more = {}) {
  const out = { columns: 120, rows: 35, s: '', write(s) { this.s += s; } };
  const app = new App({ cwd: cfg, fullscreen: true, stdout: out, stdin: {}, threadModel: { poll() {} }, onExit: () => { app.left = true; }, ...more });
  app.sent = []; app.engine = { q: { interrupt: async () => {} }, close() {}, send: c => app.sent.push(c) };
  app.render = () => {};
  const keys = s => { for (const k of parseKeys(s)) app.onKey(k); app.draw(); };
  const rows = () => app._prev.map(l => strip(l).trimEnd());
  // The row above the input, its top border, its text and the last row.
  const area = () => { const r = rows(), i = r.findLastIndex(l => l.startsWith('❯')); return [r[i - 2].trim(), r[i - 1].replace(/─{4,}/, '…'), r[i], r.at(-1).trim()]; };
  app.draw();
  return { app, keys, rows, area };
}
const RULE = '…', MODE = '⏸ manual mode on (shift+tab to cycle)';

test('App: ctrl+c clears a draft and Up brings it back; twice within 0.8 s leaves, and so does ctrl+d', t => {
  t.mock.timers.enable({ apis: ['Date'], now: 1e12 });
  const { app, keys, area } = start();
  keys('draft one\x03'); assert.deepEqual(area(), ['', RULE, '❯', 'ctrl+c again to exit']);
  t.mock.timers.tick(801); app.draw(); assert.equal(area()[3], MODE);
  keys(UP); assert.equal(area()[2], '❯ draft one');
  keys('\x03'); t.mock.timers.tick(900); keys('\x03'); assert.ok(!app.left);
  t.mock.timers.tick(900); keys('\x04'); assert.equal(area()[3], 'ctrl+d again to exit'); assert.ok(!app.left);
  keys('\x04'); assert.ok(app.left);
  const b = start(); b.keys('two\x03\x03'); assert.ok(b.app.left);
});

test('App: Escape twice clears a draft into the history', t => {
  t.mock.timers.enable({ apis: ['Date'], now: 1e12 });
  const { app, keys, area } = start();
  keys('my draft\x1b'); assert.deepEqual(area(), ['esc again to clear', RULE, '❯ my draft', MODE]);
  t.mock.timers.tick(900); app.draw(); assert.equal(area()[0], '');
  keys('\x1b'); assert.equal(area()[2], '❯ my draft', 'too late: it asks again');
  t.mock.timers.tick(300); keys('\x1b'); assert.deepEqual(area().slice(0, 3), ['', RULE, '❯']);
  assert.match(fs.readFileSync(path.join(cfg, 'history.jsonl'), 'utf8'), /"display":"my draft"/);
  keys(UP); assert.equal(area()[1], '─── History 1/1 …');
});

test('App: a draft cleared with ctrl+c is not written to history.jsonl', () => {
  const file = path.join(cfg, 'history.jsonl'); fs.rmSync(file, { force: true });
  const { app, keys, area } = start();
  keys('sent one\r'); app.busy = false; keys('cleared A\x03'); keys('cleared B\x03'); keys('sent two\r'); app.busy = false; keys('esc C\x1b\x1b');
  assert.deepEqual(fs.readFileSync(file, 'utf8').trim().split('\n').map(l => JSON.parse(l).display), ['sent one', 'sent two', 'esc C']);
  keys(UP + UP + UP); assert.deepEqual(area().slice(1, 3), ['─── History 3/5 …', '❯ cleared B']);
  const next = start(); next.keys(UP + UP); assert.deepEqual(next.area().slice(1, 3), ['─── History 2/3 …', '❯ sent two']);
});

test('App: ctrl+s stashes and brings back; sending a message brings it back too', () => {
  const { app, keys, area } = start();
  keys(`stash me${LEFT}${LEFT}\x13`); assert.deepEqual(area().slice(0, 3), ['draft stashed', RULE, '❯']);
  keys('abc\x15'); assert.equal(area()[0], 'ctrl+y to paste deleted text · draft stashed');
  app.drafts.note = null;
  keys('\x13'); assert.deepEqual(area().slice(0, 3), ['', RULE, '❯ stash me']); assert.equal(app.editor.pos, 6);
  app.editor.insert(app.editor.pastes.add({ type: 'image', mime: 'image/png', data: 'x' }));
  keys('\x13hello\r'); assert.deepEqual(app.sent, ['hello'], 'without the image of the stash');
  assert.deepEqual([area()[0], area()[2], app.editor.pastes.images(app.editor.text).length], ['draft restored', '❯ stash [Image #1]me', 1]);
});

test('App: hints for ctrl+y, ctrl+r and ctrl+g', () => {
  const { app, keys, area } = start();
  keys('ab\x15'); assert.equal(area()[0], '', 'two characters are not worth it');
  keys('abc\x15'); assert.equal(area()[0], 'ctrl+y to paste deleted text');
  keys('a\nb'); assert.equal(app.drafts.note.text, 'ctrl+g to edit in nano');
  app.editor.history = ['one', 'two']; app.editor.clear(); app.drafts.note = null;
  keys(UP); assert.equal(area()[0], ''); keys(UP); assert.deepEqual(area().slice(0, 2), ['ctrl+r to search history', '─── History 1/2 …']);
});

test('App: ctrl+g edits the draft, which undo takes back', () => {
  const { app, keys } = start();
  app.handOver = (cmd, args) => { assert.equal(cmd, 'nano'); fs.appendFileSync(args.at(-1), ' and more\n'); };
  keys('text\x07'); assert.equal(app.editor.text, 'text and more');
  keys(UNDO); assert.equal(app.editor.text, 'text');
});

test('App: the ctrl+g note is there again after the editor, for a draft of several lines', t => {
  t.mock.timers.enable({ apis: ['Date'], now: 1e12 });
  const { app, keys } = start(), note = 'ctrl+g to edit in nano', row = () => (app.draw(), app.drafts.line(120) && strip(app.drafts.line(120)).trim());
  app.handOver = (cmd, args) => fs.appendFileSync(args.at(-1), '\nadded');
  keys('a\nb'); assert.equal(row(), note);
  t.mock.timers.tick(6000); keys('x'); assert.equal(row(), '');
  keys('\x07'); assert.equal(row(), note);
  keys(UNDO); assert.equal(row(), note); assert.equal(app.editor.text, 'a\nbx');
  t.mock.timers.tick(6000); assert.equal(row(), '');
  app.handOver = () => {}; keys('\x07'); assert.equal(row(), note, 'also when nothing was changed');
});

test('App: `?` shows the shortcuts in place of the rows under the input', () => {
  const { app, keys, rows, area } = start();
  const open = () => rows().some(l => l.includes('! for shell mode'));
  keys('?'); assert.ok(open()); assert.equal(app.editor.text, ''); assert.ok(!rows().some(l => l.includes('manual mode')));
  keys('?'); assert.ok(!open());
  keys('?\x1b'); assert.ok(!open());
  keys('?a'); assert.ok(!open()); assert.equal(area()[2], '❯ a');
  keys('?'); assert.equal(area()[2], '❯ a?');
});

test('the shortcuts at the widths captured', () => {
  const at = (cols, o = { short: true }) => shortcutRows(cols, o).map(strip);
  assert.deepEqual(at(120), [
    '  ! for shell mode        esc twice to clear input           ctrl+shift+_ to undo',
    '  / for commands          shift+tab to cycle modes           ctrl+z to suspend',
    '  @ for file paths        ctrl+o to see full transcript      ctrl+v to paste images',
    '  /btw for side question  ctrl+t to toggle tasks             alt+p to switch model',
    '  shift+← to select text  \\ then enter to add a line         ctrl+s to stash prompt',
    '  ctrl+] to open the                                         ctrl+g to edit in $EDITOR',
    '  link at the cursor                                         /keybindings to customize']);
  assert.deepEqual(at(80).slice(3, 7), [
    '  /btw for side         ctrl+t to toggle tasks         alt+p to switch model',
    '  question              \\ then enter to add a line     ctrl+s to stash prompt',
    '  shift+← to select                                    ctrl+g to edit in',
    '  text                                                 $EDITOR']);
  assert.deepEqual(at(60).slice(0, 3), [
    '  ! for shell     esc twice to clear     ctrl+shift+_ to',
    '  mode            input                  undo',
    '  / for commands  shift+tab to cycle     ctrl+z to suspend']);
  assert.ok(at(40).some(l => l.endsWith('/keybinding')));
  assert.equal(at(120, {})[4], '  shift+← to select text  backslash (\\) then enter to add a  ctrl+s to stash prompt');
  assert.match(at(120, { vim: true })[0], /shift\+tab to cycle modes/);
});

test('App: alt+p picks a model over the draft; what it says goes above the input or in the chat', async () => {
  const { app, keys, rows, area } = start();
  const models = [{ value: 'default', displayName: 'Default', resolvedModel: 'm-1' }, { value: 'opus', displayName: 'Opus', resolvedModel: 'm-1' }, { value: 'haiku', displayName: 'Haiku', resolvedModel: 'm-2' }];
  Object.assign(app.engine.q, { supportedModels: async () => models, setModel: async () => {} }); app.status.readContext = () => {};
  const pick = async s => { app.onKey(parseKeys('\x1bp')[0]); await tick(); assert.ok(app.prompt); keys(s); };
  keys('drf');
  await pick('\x1b'); assert.equal(app.lines.length, 0); assert.equal(area()[2], '❯ drf');
  await pick('s'); assert.equal(area()[0], 'Model set to Default (m-1) for this session only'); assert.equal(app.lines.length, 0);
  await pick(DOWN + DOWN + 's'); assert.ok(rows().includes('∷ Model set to haiku (m-2) for this session only')); assert.equal(area()[2], '❯ drf');
});

test('ctrl+z gives the terminal back and `fg` takes it again', () => {
  const raw = [], { app, keys } = start({ stdin: { setRawMode: v => raw.push(v) } });
  let seen; const before = process.listenerCount('SIGCONT');
  app.out.s = '';
  suspend(app, () => { seen = app.out.s; });
  for (const off of ['\x1b[?1000l', '\x1b[?1006l', '\x1b[?1003l', '\x1b[?1049l', '\x1b[?2004l', '\x1b[?25h', '\x1b[>4m']) assert.ok(seen.includes(off), JSON.stringify(off));
  assert.ok(seen.endsWith(`\n${SUSPENDED}\n`)); assert.deepEqual(raw, [false]);
  app.out.s = ''; process.emit('SIGCONT'); app.draw();
  for (const on of ['\x1b[?1049h', '\x1b[?2004h', '\x1b[?25l', '\x1b[>4;2m', '\x1b[?1000h', '\x1b[?1003h', 'Claude Code']) assert.ok(app.out.s.includes(on), JSON.stringify(on));
  assert.deepEqual(raw, [false, true]); assert.equal(process.listenerCount('SIGCONT'), before);
  keys('x'); assert.equal(app.editor.text, 'x');
});

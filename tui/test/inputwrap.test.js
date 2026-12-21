// Soft wrap of the prompt input. The expected rows and cursor places are what Claude
// Code 2.1.354 drew for the same keys, 40 columns wide unless said otherwise.
import test from 'node:test';
import assert from 'node:assert/strict';
import { Editor } from '../src/editor.js';
import { Vim } from '../src/vim.js';
import { inputWidth, wrapRows, viewport, viewportRows } from '../src/inputwrap.js';
import { inputBox, footer } from '../src/footer.js';
import { parseKeys } from '../src/keys.js';
import { width, strip } from '../src/ansi.js';

const mk = (text = '', { cols = 40, history = [] } = {}) => { const e = new Editor(history); e.width = inputWidth(cols); if (text) e.key({ paste: text }); return e; };
const press = (e, ...names) => { for (const n of names) e.key(n.startsWith('c-') ? { ctrl: true, name: n.slice(2) } : { name: n }); return e; };
const state = (e, over = {}) => ({ input: e.view(), focus: 'input', viewing: 'main', agents: new Map(), agentOrder: () => [], bashMode: e.text.startsWith('!'), ...over });
// The box without its borders; '{' stands before the cursor cell.
const box = (e, cols = 40, max) => inputBox(state(e), cols, max).slice(1, -1).map(l => strip(l.replace('\x1b[7m', '{')).trimEnd());
const FOX = 'the quick brown fox jumps over the lazy dog and runs away again to see the sleeping cat over there';

test('wraps at words with a two-column indent, and grows a row at a time', () => {
  assert.deepEqual(box(mk(FOX)), ['❯ the quick brown fox jumps over the', '  lazy dog and runs away again to see', '  the sleeping cat over there{']);
  assert.deepEqual(box(mk('a'.repeat(36))), ['❯ ' + 'a'.repeat(36) + '{']);
  assert.deepEqual(box(mk('a'.repeat(37))), ['❯ ' + 'a'.repeat(36), '  a{']);
  assert.deepEqual(box(mk('a'.repeat(30) + ' bbbbbb')), ['❯ ' + 'a'.repeat(30), '  bbbbbb{']);
});

test('a word longer than a row is cut; it starts on the row it is typed on unless a new one saves a row', () => {
  assert.deepEqual(box(mk(`abc ${'b'.repeat(60)} def`)), ['❯ abc ' + 'b'.repeat(32), '  ' + 'b'.repeat(28) + ' def{']);
  assert.deepEqual(box(mk(`abc ${'b'.repeat(72)} z`)), ['❯ abc', '  ' + 'b'.repeat(36), '  ' + 'b'.repeat(36), '  z{']);
});

test('spaces at a break are not drawn on the next row, and the cursor can stand in them', () => {
  const e = mk('a'.repeat(33) + '   x');
  assert.deepEqual(box(e), ['❯ ' + 'a'.repeat(33), '  x{']);
  assert.deepEqual(box(press(e, 'left', 'left')), ['❯ ' + 'a'.repeat(33) + '  {', '  x']);
  assert.deepEqual(box(mk('a'.repeat(36) + '    ')), ['❯ ' + 'a'.repeat(36), '  {']);
});

test('wide characters: no row over the width, cursor on whole characters', () => {
  assert.deepEqual(box(mk('x' + '日本語'.repeat(7))), ['❯ x' + '日本語'.repeat(5) + '日本', '  語日本語{']);
  const e = mk('日本語'.repeat(7) + '\nabc');
  assert.deepEqual(box(press(e, 'up'))[1], '  日{本語');
  const all = '👨‍👩‍👧 🇩🇪 ✅ ❤️ 🚀 👍🏽 x';
  assert.equal(width(all), 6 * 3 + 1);
  assert.equal(press(mk(all), 'backspace', 'backspace', 'backspace').text, '👨‍👩‍👧 🇩🇪 ✅ ❤️ 🚀 ');
  assert.equal(press(mk('👨‍👩‍👧🇩🇪'), 'left', 'left').pos, 0);
  assert.equal(press(mk('👍🏽x'), 'home', 'delete').text, 'x');
  for (const cols of [6, 9, 23, 40]) for (const l of inputBox(state(mk(`${all} ${FOX} ${'日本語'.repeat(9)}`, { cols })), cols)) assert.ok(width(l) <= cols);
});

test('Up/Down go by row and keep the column past shorter rows', () => {
  const e = mk('aaa bbb ccc ddd eee fff ggg hhh iii jjj\nsecond\n\nthe quick brown fox jumps over the lazy dog');
  const at = []; for (let i = 0; i < 5; i++) { press(e, 'up'); at.push(box(e).find(l => l.includes('{'))); }
  assert.deepEqual(at, ['  the quic{k brown fox jumps over the', '  {', '  second{', '  jjj{', '❯ aaa bbb {ccc ddd eee fff ggg hhh iii']);
  assert.deepEqual(box(press(mk('a'.repeat(72)), 'up'))[0], '❯ ' + 'a'.repeat(35) + '{a');
});

test('history only from the first and last row; Down restores the draft with the cursor at its start', () => {
  const e = mk('draft that is long enough to wrap around the row', { history: ['old one', 'the quick brown fox jumps over the lazy dog'] });
  press(e, 'up'); assert.equal(e.browsingHistory(), false);
  press(e, 'up'); assert.deepEqual(box(e), ['❯ the quick brown fox jumps over the', '  lazy dog{']);
  press(e, 'up'); assert.deepEqual(box(e), ['❯ the quic{k brown fox jumps over the', '  lazy dog']);
  press(e, 'up'); assert.equal(e.text, 'old one');
  press(e, 'down'); assert.equal(e.pos, 0);
  press(e, 'down'); assert.deepEqual(box(e)[1], '  {lazy dog');
  press(e, 'down'); assert.match(e.text, /^draft/); assert.equal(e.pos, 0); assert.equal(e.atLastRow(), false);
});

test('Home/End by row then on to the next one, ctrl+a/e by line', () => {
  const e = mk(FOX), row = () => box(e).findIndex(l => l.includes('{')), cur = () => box(e)[row()];
  press(e, 'home'); assert.equal(cur(), '  {the sleeping cat over there');
  press(e, 'home'); assert.equal(cur(), '  {lazy dog and runs away again to see');
  press(e, 'end'); assert.equal(cur(), '  lazy dog and runs away again to see{');
  press(e, 'c-a'); assert.equal(e.pos, 0);
  press(e, 'end', 'end'); assert.equal(row(), 1);
  press(e, 'c-e', 'c-e'); assert.equal(e.pos, FOX.length);
  const s = mk(`short ${'w'.repeat(35)} ${'v'.repeat(30)}`);
  press(s, 'up', 'up', 'end'); assert.equal(s.pos, 5);
  press(s, 'end'); assert.equal(s.pos, 6 + 35);
});

test('ctrl+u and ctrl+k delete within the row, or join lines at a line end', () => {
  const e = mk(FOX);
  press(e, 'c-u'); assert.ok(e.text.endsWith('again to see '));
  press(e, 'c-u'); assert.equal(e.text, 'the quick brown fox jumps over the ');
  press(e, 'c-u'); assert.equal(e.text, '');
  const k = mk(FOX.slice(0, 87)); press(k, 'up', 'up', 'c-k');
  assert.equal(k.text, 'the quick brown lazy dog and runs away again to see the sleeping cat');
  const j = mk('one two\nthree'); press(j, 'c-a', 'c-u'); assert.equal(j.text, 'one twothree');
  const l = mk('one two\nthree'); press(l, 'up', 'c-e', 'c-k'); assert.equal(l.text, 'one twothree');
});

test('wrapping never touches the text; a pasted tab becomes four spaces', () => {
  const e = mk();
  for (const k of parseKeys(FOX + '\x1b\r' + FOX + '\x1b[200~a\tb\x1b[201~')) e.key(k);
  box(e); press(e, 'up', 'up', 'home', 'down');
  assert.equal(e.text, FOX + '\n' + FOX + 'a    b');
  // the rows cover every character once, for any width
  const t = `${FOX}  \n\n   ${'z'.repeat(50)} 日本語日本語 👍🏽 end \n`;
  for (let w = 1; w < 60; w++) {
    let got = ''; const rows = wrapRows(t, w);
    for (const r of rows) got += t.slice(r.start, r.end) + (r.last && r !== rows.at(-1) ? '\n' : '');
    assert.equal(got, t);
  }
});

test('shell mode: the "!" is the prompt sign, the cursor stays behind it', () => {
  const e = mk('!echo the quick brown fox jumps over the lazy dog and runs');
  assert.deepEqual(box(e), ['! echo the quick brown fox jumps over', '  the lazy dog and runs{']);
  press(e, 'c-a'); assert.equal(e.pos, 1); press(e, 'left', 'home', 'up'); assert.equal(e.pos, 1);
  press(e, 'backspace'); assert.equal(e.text[0], 'e');
  const w = mk('!ls'); press(w, 'c-w'); assert.equal(w.text, '!');
  press(w, 'c-w', 'c-w'); assert.equal(w.text, '');
});

test('input taller than the screen: a window around the cursor, counts in the borders', () => {
  assert.deepEqual([16, 24, 41].map(viewportRows), [3, 7, 15]);
  assert.deepEqual(viewport(20, 13, 3), { from: 12, to: 15 });
  const e = mk(Array.from({ length: 20 }, (_, i) => `row ${i + 1}`).join('\n'));
  const draw = (cols = 40) => inputBox(state(e), cols, viewportRows(16)).map(l => strip(l.replace('\x1b[7m', '{')).trimEnd());
  assert.deepEqual(draw(), ['─── ↑ 17 more ' + '─'.repeat(26), '  row 18', '  row 19', '  row 20{', '─'.repeat(40)]);
  press(e, ...Array(6).fill('up'));
  assert.deepEqual(draw(), ['─── ↑ 12 more ' + '─'.repeat(26), '  row 13', '  row 14{', '  row 15', '─── ↓ 5 more ' + '─'.repeat(27)]);
  press(e, 'up', 'up', 'up', 'up', 'up');
  assert.equal(draw(14)[0], '─── ↑ 7 more ─'); assert.equal(draw(13)[0], '── ↑ 7 more ─'); assert.equal(draw(12)[0], ' ↑ 7 more ──'); assert.equal(draw(6)[0], ' ↑ 7 m');
});

test('footer: the input leaves room for the rows below it, fullscreen and inline', () => {
  const e = mk(FOX.repeat(12)); const st = { statusLine: ['S'], permissionMode: 'default', screenRows: 24 };
  const full = footer(state(e, { ...st, fullscreen: true }), 40).map(strip);
  assert.equal(full.length, 7 + 2 + 2); assert.match(full.at(-1), /manual mode on/); assert.equal(full.at(-2), '  S');
  const inline = footer(state(e, { ...st, fullscreen: false }), 40).map(strip);
  assert.equal(inline.length, 24 - 2); assert.match(inline.at(-1), /manual mode on/);
});

test('resize: the same cursor offset is drawn at the new width', () => {
  const e = mk(FOX.slice(0, 87)); press(e, 'up'); const pos = e.pos;
  e.width = inputWidth(25);
  assert.deepEqual(box(e, 25, 3), ['  jumps over the lazy', '  dog and run{s away', '  again to see the']);
  assert.equal(e.pos, pos);
});

test('vim: arrows go by row, j/k by line and on into the history', () => {
  const e = mk('the quick brown fox jumps over the lazy dog and runs\nab\n' + FOX.slice(0, 52), { history: ['hist one'] });
  const v = new Vim(e), key = (...ks) => { for (const k of ks) if (!v.key(k.length > 1 ? { name: k } : { name: k, seq: k })) e.key({ name: k }); };
  key('escape', 'k'); assert.equal(e.pos, 54);
  key('k'); assert.equal(e.pos, 51);
  key('up'); assert.equal(e.pos, 16);
  key('k'); assert.equal(e.text, 'hist one'); assert.equal(e.pos, 7);
  key('j'); assert.match(e.text, /^the quick/); assert.equal(e.pos, 0);
  key('down'); assert.equal(e.pos, 35);
  key('$'); assert.equal(e.pos, 51); key('0'); assert.equal(e.pos, 0);
  assert.ok(!/[jk0$]{2}/.test(e.text));
});

test('App: draw gives the editor its width, on a resize too, and a narrowed inline frame is erased whole', async t => {
  const { App } = await import('../src/app.js').catch(() => ({}));
  if (!App) return t.skip('app.js not importable (claude-agent-sdk not installed in this checkout)');
  const app = Object.create(App.prototype); let out = '';
  Object.assign(app, { opts: {}, out: { columns: 60, rows: 20, write: s => { out += s; } }, editor: new Editor(), fullscreen: false, viewing: 'main', tabs: { sel: 0, visible: () => false },
    liveHeight: 0, printed: 0, busy: false, frame: cols => ({ body: [''], foot: ['─'.repeat(cols), 'x', 'hint'] }) });
  app.draw(); assert.equal(app.editor.width, 56);
  app.out.columns = 34; out = ''; app.draw();
  assert.equal(app.editor.width, 30);
  assert.ok(out.startsWith('\x1b[4F\x1b[J'), JSON.stringify(out.slice(0, 12))); // '', border on two rows, x
});

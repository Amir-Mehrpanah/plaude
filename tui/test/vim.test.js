import test from 'node:test';
import assert from 'node:assert/strict';
import { Editor } from '../src/editor.js';
import { Vim } from '../src/vim.js';
import { parseKeys } from '../src/keys.js';

const mk = (text, pos) => { const e = new Editor(); e.set(text); if (pos !== undefined) e.pos = pos; const v = new Vim(e); return { e, v }; };
const type = (v, e, s) => { for (const c of s) { const k = c === '\x1b' ? { name: 'escape', seq: c } : { seq: c, name: c }; if (!v.key(k)) e.key(k); } };

test('vim: escape enters NORMAL and steps the cursor back', () => {
  const { e, v } = mk('abc');
  type(v, e, '\x1b'); assert.equal(v.mode, 'NORMAL'); assert.equal(e.pos, 2);
});

test('vim: Delete and the other ~ keys do nothing in NORMAL, modified or not', () => {
  const { e, v } = mk('foo bar', 2); v.mode = 'NORMAL';
  for (const s of ['3~', '3;2~', '3;3~', '3;5~', '1;3~', '4;5~', '5;5~']) for (const k of parseKeys('\x1b[' + s)) if (!v.key(k)) e.key(k);
  assert.equal(e.text, 'foo bar'); assert.equal(e.pos, 2);
});

test('vim: motions h l 0 $ w b e', () => {
  const { e, v } = mk('foo bar baz', 0); v.mode = 'NORMAL';
  type(v, e, 'w'); assert.equal(e.pos, 4);
  type(v, e, 'e'); assert.equal(e.pos, 6);
  type(v, e, 'b'); assert.equal(e.pos, 4);
  type(v, e, '$'); assert.equal(e.pos, 10);
  type(v, e, '0'); assert.equal(e.pos, 0);
  type(v, e, 'll'); assert.equal(e.pos, 2);
  type(v, e, 'h'); assert.equal(e.pos, 1);
});

test('vim: dw, x, u, cw, dd, p', () => {
  const { e, v } = mk('foo bar baz', 0); v.mode = 'NORMAL';
  type(v, e, 'dw'); assert.equal(e.text, 'bar baz');
  type(v, e, 'x'); assert.equal(e.text, 'ar baz');
  type(v, e, 'u'); assert.equal(e.text, 'bar baz');
  type(v, e, 'cwqux\x1b'); assert.equal(e.text, 'qux baz'); assert.equal(v.mode, 'NORMAL');
  type(v, e, 'yy'); assert.equal(v.reg, 'qux baz');
  type(v, e, 'dd'); assert.equal(e.text, '');
});

test('vim: insert entries i a A I o', () => {
  const { e, v } = mk('ab', 0); v.mode = 'NORMAL';
  type(v, e, 'aX\x1b'); assert.equal(e.text, 'aXb');
  type(v, e, 'AY\x1b'); assert.equal(e.text, 'aXbY');
  type(v, e, 'IZ\x1b'); assert.equal(e.text, 'ZaXbY');
  type(v, e, 'onew\x1b'); assert.equal(e.text, 'ZaXbY\nnew');
});

test('vim: D and C to end of line', () => {
  const { e, v } = mk('hello world', 6); v.mode = 'NORMAL';
  type(v, e, 'D'); assert.equal(e.text, 'hello ');
  const r = mk('hello world', 6); r.v.mode = 'NORMAL';
  type(r.v, r.e, 'Cthere'); assert.equal(r.e.text, 'hello there');
});

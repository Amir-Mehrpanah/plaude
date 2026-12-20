import test from 'node:test';
import assert from 'node:assert/strict';
import { parseKeys } from '../src/keys.js';
import { Editor } from '../src/editor.js';
import { prettyModel } from '../src/app.js';

test('key parser: arrows, shift+tab, modified enter, paste', () => {
  const k = parseKeys('\x1b[A\x1b[Z\x1b[13;2u\x1b\r\x1b[200~a\nb\x1b[201~x');
  assert.deepEqual(k.map(e => e.paste ?? e.name), ['up', 'tab', 'return', 'return', 'a\nb', 'x']);
  assert.ok(k[1].shift && k[2].shift && k[3].meta);
});

test('editor: multiline, history, word delete', () => {
  const e = new Editor(['old prompt']);
  for (const c of 'hello world') e.key({ seq: c, name: c });
  e.key({ name: 'w', ctrl: true });
  assert.equal(e.text, 'hello ');
  e.key({ name: 'return', shift: true });
  e.key({ seq: 'x', name: 'x' });
  assert.equal(e.text, 'hello \nx');
  e.clear();
  e.key({ name: 'up' });
  assert.equal(e.text, 'old prompt');
  e.key({ name: 'down' });
  assert.equal(e.text, '');
});

test('model display name', () => {
  assert.equal(prettyModel('claude-opus-5-5'), 'Opus 5.5');
  assert.equal(prettyModel('claude-sonnet-4-5-20250929'), 'Sonnet 4.5');
});

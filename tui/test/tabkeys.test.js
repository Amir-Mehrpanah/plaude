import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { parseKeys } from '../src/keys.js';
import { loadTabKeys, matchTabKey, parseSpec } from '../src/tabkeys.js';

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'tabkeys-'));
const hit = (bytes, keys) => parseKeys(bytes).map(k => matchTabKey(k, keys));

test('defaults: Alt+digit and Alt+l as the VS Code terminal sends them', () => {
  const keys = loadTabKeys(path.join(tmp(), 'none.json'));
  assert.deepEqual(hit('\x1b1\x1b9\x1bl', keys), [{ goto: 1 }, { goto: 9 }, { last: true }]);
});

test('defaults: Ctrl+Tab / Ctrl+digit in CSI-u and xterm forms', () => {
  const keys = loadTabKeys(path.join(tmp(), 'none.json'));
  assert.deepEqual(hit('\x1b[9;5u\x1b[49;5u\x1b[27;5;51~', keys), [{ last: true }, { goto: 1 }, { goto: 3 }]);
});

test('defaults leave ordinary keys alone', () => {
  const keys = loadTabKeys(path.join(tmp(), 'none.json'));
  // plain Tab (Ctrl+Tab in VS Code), Shift+Tab, digits, Alt+0, Ctrl+Left, Shift+Enter, l
  assert.deepEqual(hit('\t\x1b[Z1\x1b0\x1b[1;5D\x1b[13;2ul', keys), [null, null, null, null, null, null, null]);
  assert.equal(matchTabKey({ paste: '\x1b1' }, keys), null);
});

test('user file replaces an entry; string or list; bad entries keep defaults', () => {
  const d = tmp(); const f = path.join(d, 'tui-keys.json');
  fs.writeFileSync(f, JSON.stringify({ 'tab.last': 'ctrl+alt+b', 'tab.goto': 7 }));
  const keys = loadTabKeys(f);
  assert.deepEqual(hit('\x1bl\x1b\x02\x1b2', keys), [null, { last: true }, { goto: 2 }]);
  fs.writeFileSync(f, JSON.stringify({ 'tab.goto': ['shift+alt+{n}'] }));
  assert.deepEqual(hit('\x1b[50;4u\x1b2', loadTabKeys(f)), [{ goto: 2 }, null]);
  fs.writeFileSync(f, '{not json');
  assert.deepEqual(hit('\x1b1\x1bl', loadTabKeys(f)), [{ goto: 1 }, { last: true }]);
});

test('key spec parsing', () => {
  assert.deepEqual(parseSpec('Alt+L'), { ctrl: false, meta: true, shift: false, name: 'l' });
  assert.deepEqual(parseSpec('meta+ctrl+tab'), { ctrl: true, meta: true, shift: false, name: 'tab' });
  assert.equal(parseSpec('hyper+x'), null);
  assert.equal(parseSpec('alt+'), null);
});

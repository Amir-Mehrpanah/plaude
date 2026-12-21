import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { parseKeys } from '../src/keys.js';
import { loadTabKeys, mainKeyLabel, matchTabKey, parseSpec } from '../src/tabkeys.js';

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'tabkeys-'));
const hit = (bytes, keys) => parseKeys(bytes).map(k => matchTabKey(k, keys));

test('defaults: Alt+digit and Alt+` as ESC+key (VS Code terminal, tmux)', () => {
  const keys = loadTabKeys(path.join(tmp(), 'none.json'));
  assert.deepEqual(hit('\x1b1\x1b9\x1b`\x1b0', keys), [{ goto: 1 }, { goto: 9 }, { last: true }, { goto: 0 }]);
});

test('defaults: Alt+digit and Alt+` in CSI-u and xterm modifyOtherKeys forms', () => {
  const keys = loadTabKeys(path.join(tmp(), 'none.json'));
  assert.deepEqual(hit('\x1b[49;3u\x1b[96;3u\x1b[27;3;51~\x1b[27;3;96~', keys),
    [{ goto: 1 }, { last: true }, { goto: 3 }, { last: true }]);
});

test('defaults leave ordinary keys and Ctrl+Tab / Ctrl+digit alone', () => {
  const keys = loadTabKeys(path.join(tmp(), 'none.json'));
  // plain Tab (Ctrl+Tab in VS Code), Shift+Tab, digit, `, Alt+l, Ctrl+Left, Shift+Enter
  assert.deepEqual(hit('\t\x1b[Z1`\x1bl\x1b[1;5D\x1b[13;2u', keys), Array(7).fill(null));
  // Ctrl+Tab, Ctrl+1, Ctrl+3 where the terminal does send them (CSI-u, xterm)
  assert.deepEqual(hit('\x1b[9;5u\x1b[49;5u\x1b[27;5;51~', keys), [null, null, null]);
  assert.equal(matchTabKey({ paste: '\x1b1' }, keys), null);
});

test('config can still name Ctrl+Tab / Ctrl+digit', () => {
  const f = path.join(tmp(), 'tui-keys.json');
  fs.writeFileSync(f, JSON.stringify({ 'tab.last': ['ctrl+tab'], 'tab.goto': ['ctrl+{n}'] }));
  assert.deepEqual(hit('\x1b[9;5u\x1b[49;5u\x1b[27;5;51~\x1b1', loadTabKeys(f)), [{ last: true }, { goto: 1 }, { goto: 3 }, null]);
});

test('user file replaces an entry; string or list; bad entries keep defaults', () => {
  const d = tmp(); const f = path.join(d, 'tui-keys.json');
  fs.writeFileSync(f, JSON.stringify({ 'tab.last': 'ctrl+alt+b', 'tab.goto': 7 }));
  const keys = loadTabKeys(f);
  assert.deepEqual(hit('\x1b`\x1b\x02\x1b2', keys), [null, { last: true }, { goto: 2 }]);
  fs.writeFileSync(f, JSON.stringify({ 'tab.goto': ['shift+alt+{n}'] }));
  assert.deepEqual(hit('\x1b[50;4u\x1b2', loadTabKeys(f)), [{ goto: 2 }, null]);
  fs.writeFileSync(f, '{not json');
  assert.deepEqual(hit('\x1b1\x1b`', loadTabKeys(f)), [{ goto: 1 }, { last: true }]);
});

test('key spec parsing', () => {
  assert.deepEqual(parseSpec('Alt+`'), { ctrl: false, meta: true, shift: false, name: '`' });
  assert.deepEqual(parseSpec('meta+ctrl+tab'), { ctrl: true, meta: true, shift: false, name: 'tab' });
  assert.equal(parseSpec('hyper+x'), null);
  assert.equal(parseSpec('alt+'), null);
});

test('mainKeyLabel: the configured key to main, for the footer', () => {
  assert.equal(mainKeyLabel(loadTabKeys(path.join(tmp(), 'none.json'))), 'Alt+0');
  assert.equal(mainKeyLabel({ 'tab.goto': [parseSpec('ctrl+shift+{n}')] }), 'Ctrl+Shift+0');
  assert.equal(mainKeyLabel({ 'tab.goto': [] }), '');
});

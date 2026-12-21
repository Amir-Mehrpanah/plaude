import test from 'node:test';
import assert from 'node:assert/strict';
import { parseKeys, flushKeys } from '../src/keys.js';
import { EventEmitter } from 'node:events';
import { makeRestore, trapSignals, EXIT_SIGNALS } from '../src/term.js';
import { Editor } from '../src/editor.js';
import { prettyModel } from '../src/app.js';

test('key parser: arrows, shift+tab, modified enter, paste', () => {
  const k = parseKeys('\x1b[A\x1b[Z\x1b[13;2u\x1b\r\x1b[200~a\nb\x1b[201~x');
  assert.deepEqual(k.map(e => e.paste ?? e.name), ['up', 'tab', 'return', 'return', 'a\nb', 'x']);
  assert.ok(k[1].shift && k[2].shift && k[3].meta);
});

test('key parser: modifiers on the ~ keys (ctrl+PageUp is not PageUp)', () => {
  const name = k => ['ctrl', 'meta', 'shift'].filter(m => k[m]).concat(k.name).join('+');
  const seen = s => parseKeys(s).map(name).join(' ');
  assert.equal(seen('\x1b[5~\x1b[5;1~\x1b[5;2~\x1b[5;3~\x1b[5;5~\x1b[5;6~\x1b[6;7~'), 'pageup pageup shift+pageup meta+pageup ctrl+pageup ctrl+shift+pageup ctrl+meta+pagedown');
  assert.equal(seen('\x1b[1;5~\x1b[4;5~\x1b[7;3~\x1b[8;2~\x1b[3;5~\x1b[2;2~\x1b[15;5~'), 'ctrl+home ctrl+end meta+home shift+end ctrl+delete shift+insert ctrl+unknown');
});

test('editor: Delete, Home and End with modifiers; ctrl+Home/End leave the cursor alone', () => {
  const after = s => { const e = new Editor(); e.set('one two three'); e.pos = 5; for (const k of parseKeys(s)) e.key(k); return e.text.slice(0, e.pos) + '|' + e.text.slice(e.pos); };
  for (const m of ['', ';2', ';5', ';6']) assert.equal(after(`\x1b[3${m}~`), 'one t|o three', `delete ${m}`);
  for (const m of ['', ';2', ';3', ';4']) { assert.equal(after(`\x1b[1${m}~`), '|one two three', `home ${m}`); assert.equal(after(`\x1b[4${m}~`), 'one two three|', `end ${m}`); }
  for (const s of ['1;5~', '4;6~', '1;7~', '1;6H', '1;7H', '1;8F', '2~', '2;5~', '5;5~', '6;3~']) assert.equal(after('\x1b[' + s), 'one t|wo three', s);
});

test('key parser: a mouse report split across reads is one event', () => {
  const st = { paste: null };
  assert.deepEqual(parseKeys('a\x1b[<0;4;', st).map(k => k.name), ['a']);
  assert.equal(st.pend, '\x1b[<0;4;');
  const k = parseKeys('27M\x1b[<64;4;27M', st);
  assert.deepEqual(k.map(e => e.mouse), [{ b: 0, x: 4, y: 27, up: false }, { b: 64, x: 4, y: 27, up: false }]);
  assert.equal(st.pend, '');
  // split right after ESC, and after ESC [
  assert.deepEqual(parseKeys('\x1b', st), []);
  assert.deepEqual(parseKeys('[A', st).map(e => e.name), ['up']);
  assert.deepEqual(parseKeys('x\x1b[', st).map(e => e.name), ['x']);
  assert.deepEqual(parseKeys('<65;1;1M', st).map(e => e.mouse?.b), [65]);
});

test('key parser: a held lone Escape comes out on flush; half a report is dropped', () => {
  const st = { paste: null };
  assert.deepEqual(parseKeys('\x1b', st), []);
  assert.deepEqual(flushKeys(st).map(e => e.name), ['escape']);
  assert.deepEqual(flushKeys(st), []);
  parseKeys('\x1b[<0;4;', st);
  assert.deepEqual(flushKeys(st), []);
  assert.deepEqual(parseKeys('q', st).map(e => e.name), ['q']);
  // without a kept state nothing is held: a trailing ESC is Escape at once
  assert.deepEqual(parseKeys('\x1b').map(e => e.name), ['escape']);
});

test('key parser: a paste end marker split across reads closes the paste', () => {
  const st = { paste: null };
  assert.deepEqual(parseKeys('\x1b[200~ab\x1b[20', st), []);
  assert.deepEqual(flushKeys(st), []); // a paste in progress is never flushed
  assert.deepEqual(parseKeys('1~z', st).map(e => e.paste ?? e.name), ['ab', 'z']);
});

test('terminal restore: SIGTERM, SIGINT and SIGHUP all exit through it, once', () => {
  assert.deepEqual(EXIT_SIGNALS, ['SIGTERM', 'SIGINT', 'SIGHUP']);
  let written = ''; let raw = null; let cleared = 0;
  const restore = makeRestore({ out: { write: s => { written += s; } }, stdin: { setRawMode: v => { raw = v; } },
    fullscreen: true, onRestore: () => cleared++ });
  const proc = new EventEmitter(); const got = [];
  trapSignals(proc, s => { got.push(s); restore(); });
  for (const s of EXIT_SIGNALS) proc.emit(s);
  assert.deepEqual(got, EXIT_SIGNALS);
  assert.equal(cleared, 1);
  assert.ok(written.includes('\x1b[?1000l\x1b[?1006l') && written.includes('\x1b[?1049l') && written.includes('\x1b[?2004l'));
  assert.equal(written.match(/\?1000l/g).length, 1);
  assert.equal(raw, false);
  // a closed terminal (SIGHUP): the write throws, restore still finishes
  let raw2 = null;
  const r2 = makeRestore({ out: { write: () => { throw new Error('EIO'); } }, stdin: { setRawMode: v => { raw2 = v; } }, fullscreen: false });
  assert.equal(r2(), true); assert.equal(raw2, false);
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

import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { leftState, PaneSignal, LEFT_OPTION } from '../src/plaude.js';
import { Editor } from '../src/editor.js';

const app = (over = {}) => ({ prompt: null, search: null, transcriptMode: false, focus: 'input', editor: new Editor(), ...over });

test('leftState: empty prompt is home, text before the cursor is text', () => {
  const a = app();
  assert.equal(leftState(a), 'home');
  a.editor.insert('hi');
  assert.equal(leftState(a), 'text');
  a.editor.pos = 0; // cursor at the very start: <Left> would do nothing
  assert.equal(leftState(a), 'home');
  a.editor.set('one\n'); // start of a second row: text is before the cursor
  assert.equal(leftState(a), 'text');
});

test('leftState: anything that owns the keyboard is dialog', () => {
  assert.equal(leftState(app({ prompt: { options: [] } })), 'dialog');
  assert.equal(leftState(app({ search: { q: '' } })), 'dialog');
  assert.equal(leftState(app({ transcriptMode: true })), 'dialog');
  const typed = app({ prompt: { options: [] } }); typed.editor.insert('x');
  assert.equal(leftState(typed), 'dialog');
});

test('leftState: the agent list is home', () => {
  const a = app({ focus: 'agents' }); a.editor.insert('x');
  assert.equal(leftState(a), 'home');
});

function recorder() {
  const calls = [], pending = [];
  const run = (cmd, args, opts, cb) => { calls.push([cmd, ...args]); pending.push(cb); };
  const runSync = (cmd, args) => { calls.push([cmd, ...args]); };
  return { calls, pending, run, runSync };
}

test('PaneSignal: sets the pane option only on a change', () => {
  const r = recorder();
  const s = new PaneSignal({ pane: '%7', run: r.run, runSync: r.runSync });
  s.publish('home'); r.pending.shift()();
  s.publish('home');
  assert.deepEqual(r.calls, [['tmux', 'set-option', '-p', '-t', '%7', LEFT_OPTION, 'home']]);
});

test('PaneSignal: one call in flight, ending on the latest state', () => {
  const r = recorder();
  const s = new PaneSignal({ pane: '%7', run: r.run, runSync: r.runSync });
  s.publish('text'); s.publish('dialog'); s.publish('home');
  assert.equal(r.calls.length, 1);
  r.pending.shift()();
  assert.equal(r.calls.length, 2);
  assert.equal(r.calls[1].at(-1), 'home');
  r.pending.shift()();
  assert.equal(r.calls.length, 2);
});

test('PaneSignal: clear unsets; outside tmux nothing runs', () => {
  const r = recorder();
  new PaneSignal({ pane: '%3', run: r.run, runSync: r.runSync }).clear();
  assert.deepEqual(r.calls, [['tmux', 'set-option', '-p', '-u', '-t', '%3', LEFT_OPTION]]);
  const none = recorder();
  const s = new PaneSignal({ pane: '', run: none.run, runSync: none.runSync });
  s.publish('home'); s.clear();
  assert.deepEqual(none.calls, []);
});

const haveTmux = spawnSync('tmux', ['-V']).status === 0;
test('PaneSignal: a real tmux pane carries the state and loses it on clear', { skip: !haveTmux && 'no tmux' }, async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'tui-left-'));
  const sock = path.join(dir, 's');
  const t = (...a) => execFileSync('tmux', ['-S', sock, '-f', '/dev/null', ...a], { encoding: 'utf8' });
  t('new-session', '-d', '-s', 'plan-x', 'sleep 30');
  try {
    const pane = t('display-message', '-p', '-t', 'plan-x', '#{pane_id}').trim();
    const env = { ...process.env }; delete env.TMUX;
    const viaSock = (fn) => (cmd, args, ...rest) => fn(cmd, ['-S', sock, ...args], ...rest);
    const { execFile } = await import('node:child_process');
    const s = new PaneSignal({ pane, run: viaSock(execFile), runSync: viaSock(execFileSync) });
    const read = () => t('display-message', '-p', '-t', pane, `#{${LEFT_OPTION}}`).trim();
    s.publish('text');
    for (let i = 0; i < 50 && read() !== 'text'; i++) await new Promise(r => setTimeout(r, 20));
    assert.equal(read(), 'text');
    s.clear();
    assert.equal(read(), '');
  } finally {
    try { t('kill-server'); } catch {}
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

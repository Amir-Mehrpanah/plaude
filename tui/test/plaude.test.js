import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { leftState, PaneSignal, ShownThread, LEFT_OPTION, SEL_OPTION, TAB_OPTION } from '../src/plaude.js';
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

test('ShownThread: a chat opened or left is seen, once the pane says what is shown', () => {
  const r = recorder(), sel = new PaneSignal({ pane: '%7', run: r.run, option: SEL_OPTION });
  const calls = [], done = [], detached = [];
  const shown = new ShownThread({ pane: '%7', signals: [sel], run: (c, a, o, cb) => { calls.push(a.slice(1)); done.push(cb); },
    detach: (c, a, o) => { detached.push([a.slice(1), o.detached]); return { on() { return this; }, unref() {} }; } });
  const show = (sid, n) => { sel.publish(String(n)); shown.set(sid, n); };
  show(null, 0); show('s', 0); r.pending.shift()();
  assert.deepEqual(calls, [], 'main alone says nothing');
  show('s', 3); assert.deepEqual(calls, [], '@plaude_sel is not on the pane yet');
  r.pending.shift()(); assert.deepEqual(calls, [['seen', 's', '3']]);
  show('s', 2); show('s', 0); r.pending.shift()(); r.pending.shift()();
  assert.equal(calls.length, 1, 'one call at a time');
  done.shift()(); assert.deepEqual(calls[1], ['seen', 's', '3', '2'], 'what changed meanwhile, in one call');
  done.shift()(); assert.equal(calls.length, 2);
  show('s', 0); shown.close(); assert.deepEqual(detached, [], 'exit from main');
  show('s', 1); shown.close(); assert.deepEqual(detached, [[['seen', 's', '1'], true]], 'exit from a chat leaves it');
  new ShownThread({ pane: '', run: () => assert.fail() }).set('s', 1);
});

test('PaneSignal.mark: the tab per message, stale marks dropped, all unset on clear', () => {
  const r = recorder();
  const s = new PaneSignal({ pane: '%7', run: r.run, runSync: r.runSync, option: SEL_OPTION });
  s.mark('aaaaaaaaaaaa', 3, 1000);
  assert.deepEqual(r.calls, [['tmux', 'set-option', '-p', '-t', '%7', TAB_OPTION + 'aaaaaaaaaaaa', '3']]);
  s.mark('bad hash', 3); s.mark('cccccccccccc', 0);
  assert.equal(r.calls.length, 1, 'no mark for a bad hash or tab 0');
  s.mark('bbbbbbbbbbbb', 2, 1000 + 11 * 60e3);
  assert.deepEqual(r.calls[1], ['tmux', 'set-option', '-p', '-u', '-t', '%7', TAB_OPTION + 'aaaaaaaaaaaa', ';',
    'set-option', '-p', '-t', '%7', TAB_OPTION + 'bbbbbbbbbbbb', '2'], 'a mark older than 10 minutes goes');
  for (let i = 0; i < 25; i++) s.mark(i.toString(16).padStart(12, '0'), 1, 1000 + 11 * 60e3 + i);
  assert.equal(s.marks.length, 20, 'capped');
  r.calls.length = 0;
  s.clear();
  assert.equal(r.calls.length, 1);
  const unset = r.calls[0].filter(a => a.startsWith(TAB_OPTION));
  assert.equal(unset.length, 20);
  assert.ok(r.calls[0].join(' ').startsWith(`tmux set-option -p -u -t %7 ${SEL_OPTION} ; set-option -p -u -t %7 ${TAB_OPTION}`));
  assert.deepEqual(s.marks, []);
  const none = recorder();
  new PaneSignal({ pane: '', run: none.run, runSync: none.runSync }).mark('aaaaaaaaaaaa', 3);
  assert.deepEqual(none.calls, [], 'outside tmux nothing runs');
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
    s.mark('aaaaaaaaaaaa', 4);
    assert.equal(t('display-message', '-p', '-t', pane, `#{${TAB_OPTION}aaaaaaaaaaaa}`).trim(), '4');
    s.clear();
    assert.equal(read(), '');
    assert.equal(t('display-message', '-p', '-t', pane, `#{${TAB_OPTION}aaaaaaaaaaaa}`).trim(), '');
  } finally {
    try { t('kill-server'); } catch {}
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

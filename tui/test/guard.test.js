// Nothing is approved, ended or sent by accident: the keys and texts are those of stock
// Claude Code 2.1.354, captured with test/parity on the fake API (x:bashlate, x:longcmd, x:wf).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'guard-'));
test.after(() => fs.rmSync(dir, { recursive: true, force: true }));
process.env.CLAUDE_CONFIG_DIR = dir;
process.env.CLAUDE_TUI_ENGINE = '/bin/true';
const { strip } = await import('../src/ansi.js');
const { parseKeys } = await import('../src/keys.js');
const { App } = await import('../src/app.js');

const CTRL = { c: '\x03', d: '\x04', k: '\x0b', s: '\x13', u: '\x15', x: '\x18' };
const mk = (rows = 40, more = {}) => {
  const sent = [], stopped = [];
  const app = new App({ cwd: dir, fullscreen: true, stdout: { write() {}, columns: 100, rows }, stdin: {}, ...more });
  app.engine = { q: { stopTask: async id => stopped.push(id), interrupt: async () => {} }, send: c => sent.push(c), close() {} };
  const keys = s => parseKeys(s).forEach(k => app.onKey(k));
  const screen = () => { app.draw(); return app._prev.map(l => strip(l).trimEnd()); };
  const bash = (command = 'touch late.txt', o = {}) => app.askPermission('Bash', { command, description: 'd' }, o);
  return { app, sent, stopped, keys, screen, bash };
};
const settled = async p => (await Promise.race([p.then(r => r.behavior), new Promise(r => setTimeout(r, 5, 'open'))]));
const WORKFLOW = { script: "export const meta = {name:'demo',description:'Demo flow',phases:[{title:'One'}]}\nphase('One')\nawait agent('x')" };

test('a half-typed message keeps its keys when a permission prompt comes', async () => {
  for (const kind of ['bash', 'workflow']) {
    const { app, keys, screen, bash } = mk();
    keys('version ');
    const r = kind === 'bash' ? bash() : app.askPermission('Workflow', WORKFLOW, {});
    keys('1.2 is'); keys('\t\x1b[A\x1b[B');
    assert.equal(await settled(r), 'open'); assert.equal(app.editor.text, 'version 1.2 is');
    let s = screen();
    assert.ok(s.includes('  Send or clear your message to answer · ctrl+s to stash')); assert.ok(s.includes('❯ version 1.2 is'));
    assert.ok(!s.some(l => /❯ 1\. Yes/.test(l)), 'no option is selected'); assert.ok(s.some(l => /^ {3,4}1\. Yes/.test(l)));
    keys(CTRL.u); assert.ok(screen().includes('  You can answer in a moment'));
    keys('1'); assert.equal(await settled(r), 'open'); assert.equal(app.editor.text, '1', 'too soon: typed');
    keys(CTRL.u); screen(); app.prompt.free = 1; s = screen();
    assert.ok(s.some(l => /❯ 1\. Yes/.test(l))); assert.ok(!s.includes('❯'), 'the input is gone');
    keys('1'); assert.equal(await settled(r), 'allow', kind);
  }
});

test('Enter sends the message and leaves the prompt open', async () => {
  const { app, keys, bash } = mk();
  app.busy = true; keys('send this now');
  const r = bash();
  keys('\r'); assert.equal(await settled(r), 'open'); assert.equal(app.editor.text, ''); assert.equal(app.queued.length, 1);
  keys('\r1'); assert.equal(await settled(r), 'open', 'nor in the moment after');
});

test('Escape and ctrl+c refuse at once and keep the message', async () => {
  for (const k of ['\x1b', CTRL.c]) for (const flow of [false, true]) {
    const { app, keys, bash } = mk();
    keys('draft 2');
    const r = flow ? app.askPermission('Workflow', WORKFLOW, {}) : bash();
    keys(k); assert.equal(await settled(r), 'deny'); assert.equal(app.editor.text, 'draft 2'); assert.equal(app.prompt, null);
  }
});

test('ctrl+s puts the message away, and the answer does not bring it back', async () => {
  const { app, keys, screen, bash } = mk();
  keys('stash 2');
  const r = bash(); keys(CTRL.s); assert.equal(app.editor.text, '');
  assert.ok(screen().some(l => l.trim() === 'draft stashed')); app.prompt.free = 1; keys('1');
  assert.equal(await settled(r), 'allow'); assert.equal(app.editor.text, ''); assert.ok(screen().some(l => l.trim() === 'draft stashed'));
  keys('next\r'); assert.equal(app.editor.text, 'stash 2', 'back after the next message'); app.busy = false;
  // called off: the same
  for (const ask of [false, true]) {
    const stop = new AbortController(), o = { signal: stop.signal };
    if (ask) app.askPermission('AskUserQuestion', { questions: [{ question: 'Q?', header: 'H', options: [{ label: 'a' }] }] }, o); else bash('ls', o);
    keys(CTRL.s); stop.abort(); assert.equal(app.prompt, null); assert.equal(app.editor.text, ''); keys(CTRL.s); assert.equal(app.editor.text, 'stash 2');
  }
});

test('a prompt that waited its turn is held by what is typed when it shows', async () => {
  const { app, keys, screen, bash } = mk();
  const first = bash('ls'), second = bash('rm x');
  app.editor.set('draft'); // e.g. an agent's text given back
  keys('1'); assert.equal(await settled(first), 'allow'); screen();
  keys('1\r'); assert.equal(await settled(second), 'open');
});

test('a screen opened over a held prompt gives it back', async () => {
  const { app, keys, screen, bash } = mk();
  keys('x'); const r = bash(); screen();
  app.editor.clear(); app.workflows.open(); screen(); assert.ok(app.prompt.onKey);
  app.prompt.shut(); screen(); keys('1'); assert.equal(await settled(r), 'allow');
});

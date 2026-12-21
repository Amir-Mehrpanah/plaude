// One input sorted to a thread: the message goes as typed (the tab hint is hook
// context, hooks/tabhint.py), legacy hints are stripped, and the mismatch notice.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'route-'));
process.env.CLAUDE_CONFIG_DIR = tmp();
process.env.CLAUDE_TUI_ENGINE = '/bin/true';

const { strip } = await import('../src/ansi.js');
const { Route, stripTabHint } = await import('../src/route.js');
const { replaySteps } = await import('../src/replay.js');
const { loadTabKeys } = await import('../src/tabkeys.js');
const { App } = await import('../src/app.js');

const LEGACY = 'rename the helper\n\n<plaude-tab n="1">The user typed this on tab 1 (thread 1 "docs"). A hint for the sort step only; the sort decides the thread.</plaude-tab>';
const prompt = (uuid, at, thread) => ({ uuid, at, kind: 'prompt', thread });

test('route: a legacy <plaude-tab> note is stripped in replay', () => {
  assert.equal(stripTabHint(LEGACY), 'rename the helper');
  assert.equal(stripTabHint('plain'), 'plain');
  assert.deepEqual(replaySteps([{ type: 'user', message: { content: LEGACY } }]), [{ kind: 'user', text: 'rename the helper' }]);
});

test('route: a message sorted elsewhere leaves a notice on the tab typed on only', () => {
  const r = new Route();
  r.submitted(2, { turns: [prompt('old', 5, 1)] }, 25e3);
  assert.equal(r.check({ turns: [prompt('old', 5, 1)] }, 26e3), null, 'a turn known before the submit never matches');
  assert.equal(r.check({ turns: [prompt('old', 5, 1), prompt('d', 30, null)] }, 30e3), null, 'not sorted yet');
  assert.deepEqual(r.check({ turns: [prompt('old', 5, 1), prompt('d', 30, 3)] }, 31e3), { tab: 2, thread: 3 });
  assert.deepEqual(r.lines(2).map(strip), ['', '  → sorted to thread 3 · Alt+3']);
  assert.deepEqual(r.lines(0), [], 'only in the tab typed on');
  assert.deepEqual(r.lines(3), [], 'opening the sorted thread clears it');
  assert.deepEqual(r.lines(2), []);
  r.submitted(3, { turns: [] }, 40e3);
  assert.equal(r.check({ turns: [prompt('e', 41, 3)] }, 42e3), null, 'sorted where typed: no notice');
  r.submitted(0, { turns: [] }, 50e3);
  assert.equal(r.check({ turns: [prompt('f', 51, 4)] }, 52e3), null, 'tab 0 shows no notice');
  assert.equal(r.queue.length, 0);
});

test('route: two quick messages on different tabs each match their own turn', () => {
  const r = new Route();
  r.submitted(0, { turns: [] }, 100e3);   // typed on main, sorted to 4
  r.submitted(2, { turns: [] }, 100.5e3); // typed on tab 2, sorted to 2
  const view = { turns: [prompt('a', 100.1, 4), prompt('b', 101, 2)] };
  assert.equal(r.check(view, 102e3), null, "the earlier message's thread is not the later one's");
  assert.equal(r.notice, null);
  assert.equal(r.queue.length, 0);
  // The other way round: the tab-2 message is the one sorted elsewhere.
  const q = new Route();
  q.submitted(2, { turns: [] }, 100e3);
  q.submitted(0, { turns: [] }, 100.5e3);
  assert.equal(q.check({ turns: [prompt('a', 100.1, null)] }, 101e3), null, 'waits for the sort');
  assert.deepEqual(q.check({ turns: [prompt('a', 100.1, 5), prompt('b', 101, 2)] }, 102e3), { tab: 2, thread: 5 });
});

function app() {
  const a = new App({ cwd: tmp(), fullscreen: true, stdout: { columns: 80, rows: 24, write() {} },
    tabKeys: loadTabKeys(path.join(tmp(), 'none.json')), threadModel: { poll() {} }, selSignal: { publish() {} } });
  const sent = [];
  a.engine = { send: c => sent.push(c), close() {} };
  return { a, sent };
}
const VIEW = { session: 's', transcript: null, turns: [],
  threads: { 1: { label: 'docs', turns: [], agents: [] }, 3: { label: 'build', turns: [], agents: [] } } };

test('App: a prompt typed on tab 1 goes as typed, and a mismatch notice stays on tab 1', () => {
  const { a, sent } = app();
  a.threadModel.onView(VIEW);
  a.tabs.select(1);
  a.editor.set('tidy the build script');
  a.submit();
  assert.equal(sent[0], 'tidy the build script', 'no hint in the text');
  a.editor.set('/compact keep the plan');
  a.submit();
  assert.equal(a.route.queue.length, 1, 'a slash command waits for no sort');
  a.threadModel.onView({ ...VIEW, turns: [prompt('u9', Date.now() / 1000, 3)] });
  assert.equal(a.tabs.sel, 1, 'no auto-switch');
  const body = a.frame(80, 24).body.map(strip);
  assert.ok(body.includes('  → sorted to thread 3 · Alt+3'), body.join('\n'));
});

test('App: /clear forgets the pending submit', () => {
  const { a } = app();
  a.start = () => {};
  a.threadModel.onView(VIEW);
  a.tabs.select(1);
  a.editor.set('tidy the build script');
  a.submit();
  assert.equal(a.route.queue.length, 1);
  a.editor.set('/clear');
  a.submit();
  assert.equal(a.route.queue.length, 0);
  assert.equal(a.route.check({ ...VIEW, turns: [prompt('u9', Date.now() / 1000, 3)] }), null);
});

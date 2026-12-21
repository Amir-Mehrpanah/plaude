// One input sorted to a thread: the tab hint, its stripping, and the mismatch notice.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'route-'));
process.env.CLAUDE_CONFIG_DIR = tmp();
process.env.CLAUDE_TUI_ENGINE = '/bin/true';

const { strip } = await import('../src/ansi.js');
const { Route, tabHint, withTabHint, stripTabHint, sortedThread } = await import('../src/route.js');
const { replaySteps } = await import('../src/replay.js');
const { threadBlocks } = await import('../src/tabs.js');
const { loadTabKeys } = await import('../src/tabkeys.js');
const { App } = await import('../src/app.js');

test('route: the hint rides after the text, tab 0 adds none, stripping restores the text', () => {
  assert.equal(withTabHint('fix the build', 0, 'x'), 'fix the build');
  const s = withTabHint('fix the build', 2, 'build  tools');
  assert.ok(s.startsWith('fix the build\n\n<plaude-tab n="2">'));
  assert.match(s, /tab 2 \(thread 2 "build tools"\)/);
  assert.equal(stripTabHint(s), 'fix the build');
  const img = { type: 'image', source: {} };
  assert.deepEqual(withTabHint([img, { type: 'text', text: 'see this' }], 1).slice(-1), [{ type: 'text', text: tabHint(1) }]);
  assert.equal(stripTabHint('plain'), 'plain');
});

test('route: replay and thread tabs show the typed text without the hint', () => {
  const sent = withTabHint('rename the helper', 1, 'docs');
  const steps = replaySteps([{ type: 'user', message: { content: sent } }]);
  assert.deepEqual(steps, [{ kind: 'user', text: 'rename the helper' }]);
  const view = { transcript: '/x.jsonl', turns: [{ uuid: 'u1', at: 0, kind: 'prompt', thread: 1 }],
    threads: { 1: { label: 'docs', turns: ['u1'], agents: [] } } };
  const entries = [{ type: 'user', uuid: 'u1', timestamp: '2026-12-21T12:00:00Z', message: { content: [{ type: 'text', text: sent }] } }];
  const text = threadBlocks(view, 1, () => entries).flatMap(b => b.lines(80)).map(strip).join('\n');
  assert.match(text, /rename the helper/);
  assert.ok(!text.includes('plaude-tab'), text);
});

test('route: sortedThread takes the first prompt turn since the submit', () => {
  const view = { turns: [{ uuid: 'a', at: 5, kind: 'prompt', thread: 1 }, { uuid: 'b', at: 20, kind: 'handback', thread: 2 },
    { uuid: 'c', at: 21, kind: 'prompt', thread: null }, { uuid: 'd', at: 30, kind: 'prompt', thread: 3 }] };
  assert.equal(sortedThread(view, 10), null, 'not sorted yet');
  assert.equal(sortedThread(view, 25), 3);
  assert.equal(sortedThread(view, 0), 1);
  const r = new Route();
  r.submitted(2, 25e3);
  assert.equal(r.check({ turns: [] }, 26e3), null);
  assert.deepEqual(r.check(view, 31e3), { tab: 2, thread: 3 });
  assert.deepEqual(r.lines(2).map(strip), ['', '  → sorted to thread 3 · Alt+3']);
  assert.deepEqual(r.lines(0), [], 'only in the tab typed on');
  assert.deepEqual(r.lines(3), [], 'opening the sorted thread clears it');
  assert.deepEqual(r.lines(2), []);
  r.submitted(3, 25e3);
  assert.equal(r.check(view, 31e3), null, 'sorted where typed: no notice');
  r.submitted(0, 25e3);
  assert.equal(r.pending, null, 'tab 0 waits for nothing');
});

test('App: a prompt typed on tab 1 carries the hint, shows plain in main, and a mismatch notice stays on tab 1', () => {
  const view = { session: 's', transcript: null, turns: [],
    threads: { 1: { label: 'docs', turns: [], agents: [] }, 3: { label: 'build', turns: [], agents: [] } } };
  const app = new App({ cwd: tmp(), fullscreen: true, stdout: { columns: 80, rows: 24, write() {} },
    tabKeys: loadTabKeys(path.join(tmp(), 'none.json')), threadModel: { poll() {} }, selSignal: { publish() {} } });
  const sent = [];
  app.engine = { send: c => sent.push(c), close() {} };
  app.threadModel.onView(view);
  app.tabs.select(1);
  app.editor.set('tidy the build script');
  app.submit();
  assert.equal(stripTabHint(sent[0]), 'tidy the build script');
  assert.match(sent[0], /<plaude-tab n="1">[^<]*thread 1 "docs"/);
  const main = app.lines.flatMap(it => it.render(80)).map(strip).join('\n');
  assert.match(main, /tidy the build script/);
  assert.ok(!main.includes('plaude-tab'));
  const now = Date.now() / 1000;
  app.threadModel.onView({ ...view, turns: [{ uuid: 'u9', at: now, kind: 'prompt', thread: 3 }] });
  assert.equal(app.tabs.sel, 1, 'no auto-switch');
  const body = app.frame(80, 24).body.map(strip);
  assert.ok(body.includes('  → sorted to thread 3 · Alt+3'), body.join('\n'));
});

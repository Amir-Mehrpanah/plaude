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
const { Route, stripTabHint, promptHash } = await import('../src/route.js');
const { replaySteps } = await import('../src/replay.js');
const { loadTabKeys } = await import('../src/tabkeys.js');
const { App } = await import('../src/app.js');

const LEGACY = 'rename the helper\n\n<plaude-tab n="1">The user typed this on tab 1 (thread 1 "docs"). A hint for the sort step only; the sort decides the thread.</plaude-tab>';
const H = promptHash;
const prompt = (uuid, at, thread, text) => ({ uuid, at, kind: 'prompt', thread, h: text == null ? null : H(text) });
const slash = (uuid, at) => ({ uuid, at, kind: 'prompt', thread: null, h: H('/compact') });

test('route: a legacy <plaude-tab> note is stripped in replay', () => {
  assert.equal(stripTabHint(LEGACY), 'rename the helper');
  assert.equal(stripTabHint('plain'), 'plain');
  assert.deepEqual(replaySteps([{ type: 'user', message: { content: LEGACY } }]), [{ kind: 'user', text: 'rename the helper' }]);
});

test('promptHash: the shared vector (tests/test_threadview.py HASH_VECTOR)', () => {
  assert.equal(H('  fix the build\r\nplease \n'), '0b200b5248b5');
  assert.equal(H('caf\u00e9 \u2014 na\u00efve \u2713'), 'c92bca4dd06d');
  assert.equal(H([{ type: 'image', source: {} }, { type: 'text', text: 'fix the build\nplease' }]), '0b200b5248b5', 'images carry no text');
});

test('promptHash: lone surrogates hash as U+FFFD, escaped pairs join (tests/test_threadview.py SURROGATES)', () => {
  assert.equal(H('a\ud83db'), 'c3693aea616c');
  assert.equal(H('a\ude00b'), 'c3693aea616c');
  assert.equal(H('\ud83d\ude00'), '9c533688a979');
  assert.equal(H('x \u{1f600} y'), '9ee35b98d3b6');
});

test('route: a message sorted elsewhere leaves a notice on the tab typed on only', () => {
  const r = new Route();
  r.submitted(2, H('tidy the docs'), 25e3);
  assert.equal(r.check({ turns: [prompt('old', 5, 1, 'tidy the docs')] }, 26e3), null, 'a turn from before the submit never matches');
  assert.equal(r.check({ turns: [prompt('old', 5, 1, 'tidy the docs'), prompt('d', 30, null, 'tidy the docs')] }, 30e3), null, 'not sorted yet');
  assert.deepEqual(r.check({ turns: [prompt('old', 5, 1, 'tidy the docs'), prompt('d', 30, 3, 'tidy the docs')] }, 31e3), { tab: 2, thread: 3 });
  assert.deepEqual(r.lines(2).map(strip), ['', '  → sorted to thread 3 · Alt+3']);
  assert.deepEqual(r.lines(0), [], 'only in the tab typed on');
  assert.deepEqual(r.lines(3), [], 'opening the sorted thread clears it');
  assert.deepEqual(r.lines(2), []);
  r.submitted(3, H('one more'), 40e3);
  assert.equal(r.check({ turns: [prompt('e', 41, 3, 'one more')] }, 42e3), null, 'sorted where typed: no notice');
  r.submitted(0, H('from main'), 50e3);
  assert.equal(r.check({ turns: [prompt('f', 51, 4, 'from main')] }, 52e3), null, 'tab 0 shows no notice');
  assert.equal(r.pending.length, 0);
});

test('route: a message that gets no thread does not shift the next one', () => {
  const r = new Route();
  r.submitted(2, H('first message'), 100e3);
  r.submitted(2, H('second message'), 101e3);
  const view = { turns: [prompt('a', 100.1, null, 'first message'), prompt('b', 101.1, 5, 'second message')] };
  assert.deepEqual(r.check(view, 102e3), { tab: 2, thread: 5 }, 'the second message gets its own notice');
  assert.equal(r.pending.length, 0, 'the first is passed by (a later turn exists), silently');
  // The other way round: the first is sorted where typed, the second message never turns.
  const q = new Route();
  q.submitted(2, H('first message'), 100e3);
  q.submitted(2, H('second message'), 101e3);
  assert.equal(q.check({ turns: [prompt('a', 100.1, 2, 'first message')] }, 102e3), null);
  assert.equal(q.check({ turns: [prompt('a', 100.1, 2, 'first message'), prompt('x', 103, 7, 'something else')] }, 104e3), null,
    "another message's turn is never taken");
  assert.equal(q.pending.length, 1);
  assert.equal(q.check({ turns: [] }, 101e3 + 11 * 60e3), null);
  assert.equal(q.pending.length, 0, 'an unmatched entry expires silently');
  assert.equal(q.notice, null);
});

test('route: messages merged into one turn give no wrong notice', () => {
  const r = new Route();
  r.submitted(2, H('first message'), 100e3);
  r.submitted(4, H('second message'), 100.5e3);
  // Claude Code merged both sends into one prompt turn: its text hashes as neither.
  assert.equal(r.check({ turns: [prompt('m', 101, 4, 'first message\nsecond message')] }, 102e3), null);
  assert.equal(r.notice, null);
});

test('route: a slash-command turn in between takes nothing', () => {
  const r = new Route();
  r.submitted(2, H('fix the build'), 100e3);
  const view = { turns: [slash('s', 100.2), prompt('p', 101, null, 'fix the build')] };
  assert.equal(r.check(view, 101e3), null, 'the slash turn is not this message, which waits for its sort');
  assert.deepEqual(r.check({ turns: [slash('s', 100.2), prompt('p', 101, 6, 'fix the build')] }, 102e3), { tab: 2, thread: 6 });
});

test('route: two identical messages each take their own turn', () => {
  const r = new Route();
  r.submitted(1, H('again'), 100e3);
  r.submitted(3, H('again'), 100.5e3);
  const found = r.check({ turns: [prompt('a', 100.1, 1, 'again'), prompt('b', 101, 1, 'again')] }, 102e3);
  assert.deepEqual(found, { tab: 3, thread: 1 });
  assert.equal(r.pending.length, 0);
});

function app() {
  const marks = [];
  const a = new App({ cwd: tmp(), fullscreen: true, stdout: { columns: 80, rows: 24, write() {} },
    tabKeys: loadTabKeys(path.join(tmp(), 'none.json')), threadModel: { poll() {} },
    selSignal: { publish() {}, mark: (h, tab) => marks.push([h, tab]) } });
  const sent = [];
  a.engine = { send: c => sent.push(c), close() {} };
  return { a, sent, marks };
}
const VIEW = { session: 's', transcript: null, turns: [],
  threads: { 1: { label: 'docs', turns: [], agents: [] }, 3: { label: 'build', turns: [], agents: [] } } };

test('App: a prompt typed on tab 1 goes as typed, and a mismatch notice stays on tab 1', () => {
  const { a, sent, marks } = app();
  a.threadModel.onView(VIEW);
  a.tabs.select(1);
  a.editor.set('tidy the build script');
  a.submit();
  assert.equal(sent[0], 'tidy the build script', 'no hint in the text');
  assert.deepEqual(marks, [[H('tidy the build script'), 1]]);
  a.editor.set('/compact keep the plan');
  a.submit();
  assert.equal(a.route.pending.length, 1, 'a slash command waits for no sort');
  assert.equal(marks.length, 1, 'and records no tab');
  a.threadModel.onView({ ...VIEW, turns: [prompt('u9', Date.now() / 1000, 3, 'tidy the build script')] });
  assert.equal(a.tabs.sel, 1, 'no auto-switch');
  const body = a.frame(80, 24).body.map(strip);
  assert.ok(body.includes('  → sorted to thread 3 · Alt+3'), body.join('\n'));
});

test('App: the tab is recorded at submit, even when the prompt waits and the user switches tab', () => {
  const { a, sent, marks } = app();
  a.threadModel.onView(VIEW);
  a.busy = true; // a turn is running: the send queues
  a.tabs.select(3);
  a.editor.set('tidy the build script');
  a.submit();
  a.tabs.select(0);
  assert.deepEqual(sent, [[{ type: 'text', text: 'tidy the build script' }]], 'the engine keeps it until the turn is over');
  assert.deepEqual(marks, [[H('tidy the build script'), 3]], 'the tab typed on, not the one shown at send');
  a.editor.set('on main');
  a.busy = false;
  a.submit();
  assert.equal(marks.length, 1, 'tab 0 records nothing');
});

test('App: /clear forgets the pending submit', () => {
  const { a } = app();
  a.start = () => {};
  a.threadModel.onView(VIEW);
  a.tabs.select(1);
  a.editor.set('tidy the build script');
  a.submit();
  assert.equal(a.route.pending.length, 1);
  a.busy = false; // while a turn runs it waits
  a.editor.set('/clear');
  a.submit();
  assert.equal(a.route.pending.length, 0);
  assert.equal(a.route.check({ ...VIEW, turns: [prompt('u9', Date.now() / 1000, 3, 'tidy the build script')] }), null);
});

// Thread tabs: tab row, keys, mouse, per-thread view, model polling, band contract.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'tabs-'));
process.env.CLAUDE_CONFIG_DIR = tmp();
process.env.CLAUDE_TUI_ENGINE = '/bin/true';

const { strip } = await import('../src/ansi.js');
const { parseKeys } = await import('../src/keys.js');
const { Tabs, ThreadModel, threadBlocks, threadLines, measure, SEL_BG } = await import('../src/tabs.js');
const { PaneSignal, PaneRequests, parseRequest, SEL_OPTION, REQ_OPTION } = await import('../src/plaude.js');
const { loadTabKeys } = await import('../src/tabkeys.js');
const { App } = await import('../src/app.js');

const jsonl = (dir, name, entries) => { const f = path.join(dir, name); fs.writeFileSync(f, entries.map(e => JSON.stringify(e)).join('\n') + '\n'); return f; };
const at = s => new Date(Date.UTC(2026, 11, 21, 12, 0, s)).toISOString();
const say = (t, text, extra = {}) => ({ type: 'assistant', timestamp: at(t), message: { content: [{ type: 'text', text }] }, ...extra });
const ask = (t, text, uuid) => ({ type: 'user', uuid, timestamp: at(t), message: { content: text } });

// A session: turns u1 (thread 1), u2 (none), u3 (thread 1); thread 1 has agent "scout".
function fixture() {
  const d = tmp();
  const main = jsonl(d, 'main.jsonl', [
    ask(0, 'first ask', 'u1'), say(1, 'main reply one'),
    ask(10, 'unrelated ask', 'u2'), say(11, 'unrelated reply'),
    ask(20, 'second ask', 'u3'), say(25, 'main reply two'),
  ]);
  const scout = jsonl(d, 'agent-a1.jsonl', [
    ask(2, 'go look'), say(3, 'scout found it'),
    { type: 'assistant', timestamp: at(21), message: { content: [{ type: 'tool_use', name: 'Bash', input: { command: 'ls' } }] } },
    { type: 'user', timestamp: at(22), message: { content: [{ type: 'tool_result', content: 'x' }] } },
  ]);
  const view = { session: 's1', transcript: main,
    turns: [{ uuid: 'u1', at: 0, thread: 1 }, { uuid: 'u2', at: 10, thread: null }, { uuid: 'u3', at: 20, thread: 1 }],
    threads: {
      1: { label: 'scouting', free: false, turns: ['u1', 'u3'], agents: [{ id: 'a1', name: 'scout', role: 'implementer', running: false, transcript: scout }] },
      3: { label: 'later', free: true, turns: [], agents: [] },
    } };
  return { d, main, scout, view };
}

test('SGR mouse reports parse; keys around them still parse', () => {
  assert.deepEqual(parseKeys('\x1b[<0;12;30Ma\x1b[<0;12;30m\x1b[<65;1;1M').map(k => k.mouse || k.name),
    [{ b: 0, x: 12, y: 30, up: false }, 'a', { b: 0, x: 12, y: 30, up: true }, { b: 65, x: 1, y: 1, up: false }]);
});

test('tab row: hidden without threads; main + threads, selected colour, click regions', () => {
  const t = new Tabs();
  assert.equal(t.row(80), null);
  const { view } = fixture();
  t.setView(view);
  const row = t.row(80);
  assert.equal(strip(row), '  0 main   1 scouting   3 later  ');
  assert.ok(row.includes(`\x1b[48;5;${SEL_BG}m`), 'selected tab has its own background');
  assert.equal(t.hit(2), 0); assert.equal(t.hit(9), 0); assert.equal(t.hit(10), null); assert.equal(t.hit(11), 1); assert.equal(t.hit(25), 3);
  assert.ok(t.select(1));
  assert.ok(t.row(80).indexOf(`\x1b[48;5;${SEL_BG}m`) > t.row(80).indexOf('main'));
});

test('unseen marker: new activity in another thread, cleared when selected', () => {
  const { view } = fixture();
  const t = new Tabs();
  t.setView(view, { 1: 10, 3: 0 });
  assert.ok(!strip(t.row(80)).includes('●'), 'startup content counts as seen');
  t.setView(view, { 1: 12, 3: 0 });
  assert.match(strip(t.row(80)), /1 scouting ●/);
  t.select(1);
  assert.ok(!strip(t.row(80)).includes('●'));
  t.setView(view, { 1: 15, 3: 0 }); // the selected thread grows: still seen
  assert.ok(!strip(t.row(80)).includes('●'));
});

test('tab requests: goto, last, unknown thread, thread that disappears', () => {
  const { view } = fixture();
  const t = new Tabs(); t.setView(view);
  assert.equal(t.request({ goto: 2 }), false);
  assert.ok(t.request({ goto: 1 })); assert.ok(t.request({ goto: 3 }));
  assert.ok(t.request({ last: true })); assert.equal(t.sel, 1);
  assert.ok(t.request({ last: true })); assert.equal(t.sel, 3);
  assert.ok(t.request({ goto: 0 })); assert.equal(t.sel, 0);
  t.select(3);
  const gone = { ...view, threads: { 1: view.threads[1] } };
  t.setView(gone); assert.equal(t.sel, 0);
  assert.ok(t.request({ last: true }) === false && t.sel === 0, 'last to a gone thread stays on main');
});

test('thread view: its turns and its agent, interleaved by time, agent labelled', () => {
  const { view } = fixture();
  const lines = threadLines(view, 1, 80).map(strip).filter(Boolean).map(l => l.trimEnd());
  assert.deepEqual(lines, [
    '❯ first ask', '● main reply one',
    '› to scout', '❯ go look', '● scout › scout found it',
    '❯ second ask', '● scout › Bash(ls)', '● main reply two',
  ]);
  assert.ok(!lines.some(l => l.includes('unrelated')));
  assert.equal(threadBlocks(view, 9).length, 0);
  assert.deepEqual(threadLines(view, 3, 80).map(strip).filter(Boolean), ['  Nothing in thread 3 yet']);
});

test('measure: turns plus agent transcript bytes', () => {
  const { view, scout } = fixture();
  assert.equal(measure(view)[1], 2 + fs.statSync(scout).size);
  assert.equal(measure(view)[3], 0);
});

test('ThreadModel: runs threadview once per change, never two at a time', () => {
  const { view, d } = fixture();
  const script = jsonl(d, 'threadview.py', []);
  const calls = [], cbs = [], got = [];
  const m = new ThreadModel({ script, run: (cmd, args, o, cb) => { calls.push(args); cbs.push(cb); }, onView: v => got.push(v) });
  m.poll('s1'); m.poll('s1');
  assert.equal(calls.length, 1);
  assert.deepEqual(calls[0].slice(1), ['--session', 's1']);
  cbs.shift()(null, JSON.stringify(view));
  assert.equal(got.length, 1);
  m.poll('s1'); assert.equal(calls.length, 1, 'nothing changed');
  fs.appendFileSync(view.threads[1].agents[0].transcript, JSON.stringify(say(30, 'more')) + '\n');
  fs.mkdirSync(path.join(d, 's1', 'subagents'), { recursive: true });
  m.poll('s1'); assert.equal(calls.length, 1, 'agent transcripts outside subagents/ are not watched');
  fs.appendFileSync(view.transcript, JSON.stringify(say(31, 'main more')) + '\n');
  m.poll('s1'); assert.equal(calls.length, 2, 'main transcript grew');
  cbs.shift()('boom', '');
  m.poll(null); assert.equal(calls.length, 2);
});

test('band contract: @plaude_sel published, @plaude_req read and cleared', () => {
  const calls = [], pending = [];
  const sel = new PaneSignal({ pane: '%3', option: SEL_OPTION, run: (c, a, o, cb) => { calls.push(a); pending.push(cb); }, runSync: (c, a) => calls.push(a) });
  sel.publish('2'); pending.shift()();
  assert.deepEqual(calls[0], ['set-option', '-p', '-t', '%3', '@plaude_sel', '2']);
  sel.clear(); assert.deepEqual(calls[1], ['set-option', '-p', '-u', '-t', '%3', '@plaude_sel']);

  assert.deepEqual([parseRequest('4'), parseRequest('last'), parseRequest('0'), parseRequest('x'), parseRequest('')],
    [{ goto: 4 }, { last: true }, { goto: 0 }, null, null]);
  const rc = [], got = [];
  let answer = '3\n';
  const req = new PaneRequests({ pane: '%3', onRequest: r => got.push(r), run: (c, a, o, cb) => { rc.push(a); cb(null, a[0] === 'display-message' ? answer : ''); } });
  req.poll();
  assert.deepEqual(rc, [['display-message', '-p', '-t', '%3', `#{${REQ_OPTION}}`], ['set-option', '-p', '-u', '-t', '%3', REQ_OPTION]]);
  assert.deepEqual(got, [{ goto: 3 }]);
  answer = ''; req.poll(); assert.equal(rc.length, 3); assert.equal(got.length, 1);
  new PaneRequests({ pane: null, run: () => assert.fail() }).poll();
});

function fakeOut() { const o = { columns: 80, rows: 24, data: '', write(s) { o.data += s; } }; return o; }
function screen(out) { // replay absolute-position draws into a row array
  const rows = Array(out.rows).fill('');
  for (const m of out.data.matchAll(/\x1b\[(\d+);1H\x1b\[2K(.*?)(?=\x1b\[\d+;1H|\x1b\[\?2026l)/gs)) rows[+m[1] - 1] = strip(m[2]);
  return rows;
}

test('App: tab row above the input, Alt+N / Alt+` / click switch, wheel scrolls, @plaude_sel', async () => {
  const { view } = fixture();
  const out = fakeOut(), published = [];
  const app = new App({ cwd: tmp(), fullscreen: true, stdout: out, tabKeys: loadTabKeys(path.join(tmp(), 'none.json')),
    threadModel: { poll() {} }, selSignal: { publish: v => published.push(v) } });
  app.draw();
  assert.ok(!out.data.includes('\x1b[?1000h'), 'no mouse reporting without threads');
  app.threadModel.onView(view);
  app.draw();
  assert.ok(out.data.includes('\x1b[?1000h\x1b[?1006h'), 'mouse reporting on once tabs show');
  let s = screen(out);
  const y = s.findIndex(l => l.startsWith('  0 main'));
  assert.equal(y + 1, app.tabRowY);
  assert.match(s[y + 1], /^─+$/, 'input box right under the tab row');
  assert.ok(s.some(l => l.includes('Claude Code')));

  for (const k of parseKeys('\x1b1')) app.onKey(k);
  assert.equal(app.tabs.sel, 1);
  app.draw(); s = screen(out);
  assert.ok(s.some(l => l.includes('scout › scout found it')), s.join('\n'));
  for (const k of parseKeys('\x1b`')) app.onKey(k);
  assert.equal(app.tabs.sel, 0);
  for (const k of parseKeys(`\x1b[<0;26;${app.tabRowY}M\x1b[<0;26;${app.tabRowY}m`)) app.onKey(k);
  assert.equal(app.tabs.sel, 3);
  for (const k of parseKeys(`\x1b[<0;10;${app.tabRowY - 1}M`)) app.onKey(k);
  assert.equal(app.tabs.sel, 3, 'a click off the tab row does nothing');
  for (const k of parseKeys('\x1b0')) app.onKey(k);
  assert.equal(app.tabs.sel, 0);
  for (const k of parseKeys('\x1b[<64;5;5M\x1b[<64;5;5M\x1b[<65;5;5M')) app.onKey(k);
  assert.equal(app.scroll, 3);
  assert.equal(app.editor.text, '', 'mouse and tab keys never reach the prompt');
  app.draw();
  assert.deepEqual([...new Set(published)], ['0', '1']);
  await new Promise(r => setImmediate(r));
});

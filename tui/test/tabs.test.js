// Thread tabs: tab row, keys, mouse, per-thread view, model polling, band contract.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'tabs-'));
process.env.CLAUDE_CONFIG_DIR = tmp();
process.env.CLAUDE_TUI_ENGINE = '/bin/true';

const { strip, width, overlay } = await import('../src/ansi.js');
const { parseKeys } = await import('../src/keys.js');
const { Tabs, ThreadModel, threadBlocks, threadLines, measure, SEL_BG } = await import('../src/tabs.js');
const { PaneSignal, PaneRequests, parseRequest, SEL_OPTION, REQ_OPTION, SESSION_OPTION, BAND_SEL_OPTION } = await import('../src/plaude.js');
const { loadTabKeys } = await import('../src/tabkeys.js');
const { App } = await import('../src/app.js');
const { JsonlTail, tail, chatEntry } = await import('../src/jsonl.js');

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

test('band contract: @plaude_sel mirrored into @plaude_band_sel while this pane is the band\'s', () => {
  const calls = [], pending = [];
  const sel = new PaneSignal({ pane: '%3', option: SEL_OPTION, mirror: BAND_SEL_OPTION, run: (c, a, o, cb) => { calls.push(a); pending.push(cb); }, runSync: (c, a) => calls.push(a) });
  sel.publish('2'); pending.shift()();
  assert.deepEqual(calls[0], ['set-option', '-p', '-t', '%3', '@plaude_sel', '2',
    ';', 'if-shell', '-F', '#{==:#{@plaude_band_pane},%3}', 'set-option -g @plaude_band_sel 2']);
  sel.clear();
  // mirror unset first: it must run even when the pane is already gone
  assert.deepEqual(calls[1], ['if-shell', '-F', '#{==:#{@plaude_band_pane},%3}', 'set-option -gu @plaude_band_sel',
    ';', 'set-option', '-p', '-u', '-t', '%3', '@plaude_sel']);
  // the session id, by which plaude-mute finds this pane
  const sc = [];
  const sess = new PaneSignal({ pane: '%3', option: SESSION_OPTION, run: (c, a, o, cb) => { sc.push(a); cb(); } });
  sess.publish('abc-1');
  assert.deepEqual(sc, [['set-option', '-p', '-t', '%3', '@plaude_session', 'abc-1']]);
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
    threadModel: { poll() {} }, selSignal: { publish: v => published.push(v) }, sessionSignal: { publish: v => sessions.push(v) } });
  const sessions = [];
  app.draw();
  assert.deepEqual(sessions, [], 'no session id yet: nothing published');
  app.sessionId = 'sid-1'; app.draw();
  assert.equal(sessions.at(-1), 'sid-1', 'the session id published on the pane');
  assert.ok(out.data.includes('\x1b[?1000h\x1b[?1006h'), 'mouse reporting on in fullscreen, threads or not');
  app.threadModel.onView(view);
  app.draw();
  assert.equal(out.data.split('\x1b[?1000h').length, 2, 'turned on once');
  let s = screen(out);
  const y = s.findIndex(l => l.startsWith('  0 main'));
  assert.equal(y + 1, app.tabRowY);
  assert.match(s[y + 1], /^─+$/, 'input box right under the tab row');
  assert.ok(s.some(l => l.includes('Claude Code')));

  for (const k of parseKeys('\x1b1')) app.onKey(k);
  assert.equal(app.tabs.sel, 1);
  app.draw(); await app._threadBuild; app.draw(); s = screen(out);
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
  assert.equal(app.scroll, 2, 'the first notch back is held (src/wheel.js)');
  assert.equal(app.editor.text, '', 'mouse and tab keys never reach the prompt');
  app.draw();
  assert.deepEqual([...new Set(published)], ['0', '1']);
  await new Promise(r => setImmediate(r));
});

const UP = '\x1b[<64;5;5M', DOWN = '\x1b[<65;5;5M';
const steady = { rows: () => 1 }; // one row a notch, whatever the test's speed (test/wheel.test.js has the real one)
const line = i => `line ${i}`;
function chat(opts = {}) { // 100 numbered lines, no threads
  const out = fakeOut();
  const app = new App({ cwd: tmp(), fullscreen: true, stdout: out, threadModel: { poll() {} }, ...opts });
  app.render = () => app.draw(); app.wheel = steady;
  const add = (a, b, more = {}) => app.push({ render: () => Array.from({ length: b - a }, (_, i) => line(a + i)), ...more });
  add(0, 100);
  const rows = () => screen(out);
  const n = () => { const s = rows(), i = s.findIndex(l => /^line \d+/.test(l)); return Number(/\d+/.exec(s[i])[0]) - i; }; // the line on (or under) the first row
  return { app, out, add, rows, n, keys: s => { for (const k of parseKeys(s)) app.onKey(k); }, pill: () => rows().map(l => /(\S.*) \(ctrl\+end\) ↓/.exec(l)?.[1]).find(Boolean)?.replace(/^line \d+ +/, '') };
}

test('App: the wheel scrolls without thread tabs and in the transcript; new output keeps the place', () => {
  const { app, out, add, keys, n, rows, pill } = chat();
  assert.equal(app.tabs.visible(), false);
  assert.ok(out.data.includes('\x1b[?1000h\x1b[?1006h'), 'reporting on');
  const bottom = n();
  assert.equal(pill(), undefined, 'nothing drawn over the chat at the bottom');
  keys(UP + UP); assert.equal(n(), bottom - 2, 'older lines shown');
  assert.equal(pill(), 'Jump to bottom');
  add(100, 110, { reply: true }); assert.equal(n(), bottom - 2, 'output below does not move the view');
  assert.equal(pill(), '1 new message');
  add(110, 111, { tool: true }); add(111, 112); add(112, 113, { reply: true }); assert.equal(pill(), '2 new messages');
  keys('\x1b[1;5F'); assert.equal(app.scroll, 0, 'ctrl+end'); assert.equal(pill(), undefined);
  assert.ok(!rows().some(l => l.includes('new message')), 'the divider went');
  add(113, 118); assert.equal(rows().filter(Boolean).filter(l => /^line/.test(l)).at(-1), 'line 117', 'at the bottom the view follows');
  keys('\x1b[1;5H'); assert.match(rows()[0], /Claude Code/, 'ctrl+home');
  keys(UP.repeat(5) + DOWN); assert.ok(!/Claude Code/.test(rows()[0]), 'notches past the top are not owed back');
  keys('\x1b[<66;5;5M\x1b[<67;5;5M'); assert.equal(app.scroll, app._drawn.scroll);

  keys('\x0f'); assert.equal(app.transcriptMode, true); assert.equal(app.scroll, 0);
  const t = n();
  keys(UP); assert.equal(n(), t - 1, 'wheel in the transcript'); assert.equal(pill(), undefined, 'no pill there');
  assert.ok(!out.data.includes('\x1b[?1000l'), 'reporting stays on');
  keys('\x0f'); assert.equal(app.scroll, 0);
  keys(UP); app.send = () => {}; app.editor.set('hi'); keys('\r');
  assert.equal(app.scroll, 0, 'sending a message returns to the bottom');
  assert.equal(app.editor.text, '');
});

test('App: PageUp/PageDown move half the view; the transcript has Claude Code\'s scroll keys', () => {
  const { app, out, keys, n } = chat();
  out.rows = 30; app.draw();
  const half = Math.floor((app.avail - 1) / 2), at = n();
  keys('\x1b[5~'); assert.equal(n(), at - half); keys('\x1b[5~'); assert.equal(n(), at - 2 * half);
  keys('\x1b[6~'); assert.equal(n(), at - half);
  keys('abc'); assert.equal(n(), at - half, 'typing does not move the view'); keys('\x15');
  keys('\x0f'); const t = n(), page = app.avail - 1, h = Math.floor(page / 2);
  for (const [k, d] of [['k', 1], ['j', 0], ['\x1b[A', 1], ['\x1b[B', 0], ['\x10', 1], ['\x0e', 0], ['\x15', h], ['\x04', 0], ['\x1b[5~', h], ['\x1b[6~', 0],
    ['b', page], [' ', 0], ['\x02', page], ['\x06', 0]]) { keys(k); assert.equal(n(), t - d, JSON.stringify(k)); }
  for (const [top, end] of [['g', 'G'], ['\x1b[H', '\x1b[F'], ['\x1b[1;5H', '\x1b[1;5F']]) {
    keys(top); assert.match(screen(out)[0], /Claude Code/); keys(end); assert.equal(n(), t);
  }
});

// Each key against Claude Code 2.1.354, from a scrolled view (two PageUps from the bottom).
test('App: a scroll key with a modifier it does not have scrolls nothing, in the chat, a prompt and the transcript', () => {
  const { app, keys, rows } = chat();
  const mods = [2, 3, 4, 5, 6, 7, 8], other = mods.filter(m => m !== 5);
  const still = [...mods.flatMap(m => [`\x1b[5;${m}~`, `\x1b[6;${m}~`]), ...other.flatMap(m => ['H', 'F'].map(c => `\x1b[1;${m}${c}`)), ...other.flatMap(m => [`\x1b[1;${m}~`, `\x1b[4;${m}~`])];
  const hold = (list, where) => {
    for (const k of list) {
      keys('\x1b[1;5F\x1b[5~\x1b[5~'); const at = app.scroll, top = rows()[1]; assert.ok(at > 0);
      keys(k); assert.equal(app.scroll, at, `${where} ${JSON.stringify(k)}`); assert.equal(rows()[1], top);
    }
    for (const [k, top] of [['\x1b[1;5H', true], ['\x1b[1;5~', true], ['\x1b[1;5F', false], ['\x1b[4;5~', false]]) {
      keys('\x1b[1;5F\x1b[5~\x1b[5~' + k); assert.equal(app._drawn.start === 0, top, `${where} ${JSON.stringify(k)}`); assert.equal(app.scroll === 0, !top);
    }
  };
  hold(still, 'chat');
  keys('\x1b[1;5F'); for (const k of still) { keys(k); assert.equal(app.scroll, 0, `at the bottom ${JSON.stringify(k)}`); }
  keys('\x0f');
  hold([...still, ...mods.flatMap(m => [`\x1b[1;${m}A`, `\x1b[1;${m}B`]), ...'kjgGbu f'.split('').map(c => '\x1b' + c)], 'transcript');
  keys('\x0f');
  app.prompt = { sel: 0, options: [{ label: 'Yes', r: () => 1 }, { label: 'No', r: () => 2 }], render: () => ['Proceed?'], done() {} }; app.draw();
  hold(still, 'prompt');
});

test('App: a conversation that replaces the one shown opens at its bottom', () => {
  for (const how of ['/clear', '/resume', 'compact']) {
    const { app, keys, add, pill } = chat();
    app.engine = { close() {} }; app.start = () => { add(0, 300); };
    keys(UP.repeat(4)); assert.equal(app.scroll, 4);
    if (how === '/clear') { app.editor.set(how); keys('\r'); }
    else if (how === '/resume') {
      const picker = { picker: true, sel: 0, options: [{ label: 'x', r: () => 'id-2' }], render: () => ['pick'] };
      picker.done = () => { app.prompt = null; app.lines = []; app.start(); };
      app.prompt = picker; app.draw();
      const at = app.scroll; assert.ok(at > 0);
      keys(UP + '\x1b[5~'); assert.equal(app.scroll, at, 'neither wheel nor PageUp moves the chat behind the picker');
      keys('\r');
    } else { app.lines = []; add(0, 300); }
    assert.equal(app.scroll, 0, how); assert.equal(pill(), undefined, how);
    assert.ok(screen(app.out).includes('line 299'), how);
  }
});

test('App: /resume opens a picker the wheel leaves alone', () => {
  const { app, keys } = chat();
  const dir = path.join(process.env.CLAUDE_CONFIG_DIR, 'projects', app.cwd.replace(/[^a-zA-Z0-9]/g, '-'));
  fs.mkdirSync(dir, { recursive: true });
  jsonl(dir, 'aaaa.jsonl', [{ ...ask(0, 'an earlier question', 'u1'), sessionId: 'aaaa', cwd: app.cwd }, say(1, 'reply')]);
  app.resumePicker();
  assert.ok(app.prompt?.options.length, 'a session is listed');
  const before = screen(app.out).join('\n');
  keys(UP.repeat(3)); assert.equal(app.scroll, 0); assert.equal(screen(app.out).join('\n'), before);
});

test('App: a new width keeps the text at the top, in the chat and in a thread tab', async () => {
  const { app, out, keys, add, rows } = chat();
  const para = i => ({ text: `p${i} ` + 'word '.repeat(30) });
  for (let i = 0; i < 20; i++) app.pushText(para(i).text);
  keys(UP.repeat(24)); // p.. on or near the first row
  const first = () => /p\d+ /.exec(rows().find(l => /p\d+ /.test(l)))[0];
  let p = first();
  for (const cols of [50, 120, 80]) { out.columns = cols; out.data = ''; app._prev = null; app.draw(); assert.equal(first(), p, `chat at ${cols}`); }

  const { view, scout } = fixture();
  for (let i = 0; i < 25; i++) fs.appendFileSync(scout, JSON.stringify(say(30 + i, para(i).text)) + '\n');
  app.threadModel.onView(view); keys('\x1b1');
  const settle = async () => { app._threadChecked = 0; app.draw(); await app._threadBuild; app.draw(); };
  await settle();
  keys(UP.repeat(24)); p = first();
  for (const cols of [50, 120, 80]) {
    out.columns = cols; out.data = ''; app._prev = null; app.draw();
    assert.equal(first(), p, 'the old layout until the rebuild is done');
    await settle(); assert.equal(first(), p, `thread at ${cols}`);
  }
});

test('App: scrolled up, a prompt that wraps onto more rows, and shrinks again, leaves the view alone', () => {
  const { view } = fixture();
  const { app, out, keys, add, n, rows, pill } = chat();
  out.rows = 40; app.threadModel.onView(view); app.draw();
  const footerAt = () => rows().findIndex(l => l.startsWith('  0 main'));
  const spaced = why => { const y = footerAt(); assert.equal(y + 1, app.tabRowY, why); assert.equal(rows()[y - 1], '', why); assert.match(rows()[y + 1], /^─/, why); };
  spaced('at the bottom');
  const y0 = footerAt();
  keys('word '.repeat(40)); assert.ok(footerAt() < y0, 'the box grew');
  assert.equal(rows()[footerAt() - 2], 'line 99', 'at the bottom the view follows the box up'); spaced('grown');
  keys('\x15'.repeat(9)); assert.equal(app.editor.text, ''); assert.equal(footerAt(), y0);

  keys(UP.repeat(5)); const at = n();
  keys('word '.repeat(40)); assert.ok(footerAt() < y0);
  assert.equal(n(), at, 'grown'); assert.equal(pill(), 'Jump to bottom'); spaced('scrolled and grown');
  for (let i = 0; i < 12; i++) keys('more words to pass the window '.repeat(4));
  assert.ok(rows().some(l => /↑ \d+ more/.test(l)), 'the input scrolls inside its own window');
  assert.equal(n(), at); spaced('window full');
  add(100, 103); assert.equal(n(), at, 'output meanwhile');
  const y = rows().findIndex(l => l.includes('(ctrl+end)')) + 1;
  assert.equal(y, app.avail, 'the pill is on the last chat row, above the blank one');
  app.editor.set(''); app.draw(); assert.equal(footerAt(), y0); assert.equal(n(), at, 'shrunk'); assert.equal(app.scroll, 10, '5, 3 new lines and the divider'); spaced('shrunk');
  keys('word '.repeat(40));
  const py = rows().findIndex(l => l.includes('(ctrl+end)')) + 1, px = rows()[py - 1].indexOf('message') + 1;
  keys(`\x1b[<0;${px};${py}M\x1b[<0;${px};${py}m`); assert.equal(app.scroll, 0, 'the pill is clicked where it now is');
  assert.equal(rows()[footerAt() - 2], 'line 102');
  keys(UP.repeat(3) + `\x1b[<0;26;${app.tabRowY}M\x1b[<0;26;${app.tabRowY}m`); assert.equal(app.tabs.sel, 3, 'and so is the tab row');
});

test('App: markdown replies laid out anew at another width keep their place; replies are counted', () => {
  const { app, out, keys, rows, pill } = chat();
  const reply = i => `## p${i} title\n\n${'some **bold** `code` words '.repeat(8)}\n\n| a | b |\n|---|---|\n| ${'left cell '.repeat(6)}| ${'right '.repeat(8)}|\n\n- one\n- two`;
  const say1 = t => app.onMessage({ type: 'assistant', message: { role: 'assistant', content: [{ type: 'text', text: t }] } });
  for (let i = 0; i < 12; i++) { app.pushUser(`q${i}`); say1(reply(i)); }
  const top = () => /^❯ (q\d+)/.exec(rows()[0])?.[1];
  assert.ok(!rows().some(l => l.includes('**')), 'drawn as markdown');
  keys(UP.repeat(50)); const q = top(); assert.ok(q);
  const height = app._drawn.marks.find(m => m.prompt === q).row;
  for (const cols of [44, 130, 80]) { out.columns = cols; out.data = ''; app._prev = null; app.draw(); assert.equal(top(), q, `at ${cols}`); }
  assert.equal(app._drawn.marks.find(m => m.prompt === q).row, height);
  say1('**done**'); assert.match(pill(), /(^| )1 new message$/); assert.equal(top(), q);
});

test('App: at a new width the row under the prompt header is the one held, as measured in Claude Code', () => {
  const { app, out, keys } = chat();
  // a reply 35 rows high (its blank row included) at 120 columns and 38 at 45
  app.pushUser('q'); app.push({ render: cols => ['', ...Array.from({ length: cols === 45 ? 37 : 34 }, (_, i) => `r${i}`)] });
  for (let i = 0; i < 40; i++) app.push({ render: () => ['tail'] });
  const width = c => { out.columns = c; out.data = ''; app._prev = null; app.draw(); };
  const at = () => app._drawn.start - app._drawn.marks.find(m => m.n >= 35 && m.n <= 38).row;
  for (const [wide, narrow] of [[29, 32], [28, 30], [18, 20], [16, 17], [6, 7], [5, 6], [4, 4], [0, 0]]) {
    width(120); keys('\x1b[1;5F' + UP); app.scroll += at() - wide; app.draw(); assert.equal(at(), wide);
    width(45); assert.equal(at(), narrow, `row ${wide} of 35`);
  }
});

test('overlay: wide characters, emoji sequences and hyperlinks under the text drawn over them', () => {
  const at = (s, x, t) => { const o = overlay(s, x, t); return [strip(o), width(o)]; };
  assert.deepEqual(at('abcdefgh', 2, 'XX'), ['abXXefgh', 8]);
  assert.deepEqual(at('ab', 4, 'XX'), ['ab  XX', 6]);
  assert.deepEqual(at('漢字漢字', 1, 'XX'), [' XX 漢字', 8], 'a character cut in half leaves a blank');
  assert.deepEqual(at('👩‍💻👍🏽⚠️ end', 2, 'XX'), ['👩‍💻XX⚠️ end', 10], 'a sequence counts as one character');
  const open = '\x1b]8;;http://x\x1b\\', close = '\x1b]8;;\x1b\\';
  assert.equal(overlay(`${open}abcdef${close}`, 2, 'XX'), `${open}ab${close}\x1b[0mXX${open}ef${close}\x1b[0m`);
  assert.equal(overlay(`${open}abcd${close}`, 2, 'XX'), `${open}ab${close}\x1b[0mXX\x1b[0m`, 'no link left open');
});

test('App: leaving an agent view returns to the bottom of main', () => {
  for (const leave of ['\x1b', '\r']) {
    const { app, keys } = chat();
    app.agents.set('a1', { id: 'a1', description: 'd', status: 'completed', startTime: 0, endTime: 1, seq: 1, tokens: 0 });
    app.agentView = () => Array.from({ length: 80 }, (_, i) => `agent ${i}`);
    app.view('a1'); app.draw();
    keys(UP.repeat(6)); assert.equal(app.scroll, 6);
    assert.ok(!screen(app.out).some(l => l.includes('ctrl+end')), 'no pill in an agent view');
    keys(leave);
    assert.equal(app.viewing, 'main'); assert.equal(app.scroll, 0, JSON.stringify(leave));
  }
});

test('App: back from the editor (v in the transcript) every row is drawn again', () => {
  const { app, out, keys } = chat();
  keys('\x0f'); const before = screen(out);
  const was = process.env.VISUAL; process.env.VISUAL = '/bin/true'; out.data = '';
  try { keys('v'); } finally { if (was === undefined) delete process.env.VISUAL; else process.env.VISUAL = was; }
  assert.deepEqual(screen(out), before);
});

test('App: scrolled up, the prompt above the view stays on the first row; it and the pill are clickable', () => {
  const { app, keys, add, rows, pill } = chat();
  app.pushUser('first  question\nand more'); add(100, 150); app.pushUser('/slash'); add(150, 160);
  keys(UP.repeat(3));
  assert.equal(rows()[0].trimEnd(), '❯ first question and more', 'a slash command is not a prompt');
  const y = rows().findIndex(l => l.includes('(ctrl+end)')) + 1, x = rows()[y - 1].indexOf('Jump') + 1;
  keys(`\x1b[<0;${x};${y}M`); assert.equal(app.scroll, 3, 'acts on release');
  keys(`\x1b[<0;${x};${y}m`); assert.equal(app.scroll, 0);
  keys(UP + '\x1b[<0;3;1M\x1b[<0;3;1m');
  assert.equal(rows()[0].trimEnd(), '❯ first  question', 'the prompt itself, at the top'); assert.match(rows()[1], /and more/);
  keys('\x1b[1;5H'); assert.match(rows()[0], /Claude Code/); assert.equal(pill(), 'Jump to bottom');
});

test('App: the wheel scrolls a thread tab, which keeps its place as the thread grows', async () => {
  const { view, scout } = fixture();
  const append = (a, b) => { for (let i = a; i < b; i++) fs.appendFileSync(scout, JSON.stringify(say(30 + i, `step ${i}`)) + '\n'); };
  append(0, 25);
  const { app, keys, rows } = chat();
  const text = () => rows().slice(1, 8).join('\n');
  app.threadModel.onView(view); keys('\x1b1');
  const settle = async () => { app._threadChecked = 0; app.draw(); await app._threadBuild; app.draw(); };
  await settle();
  const bottom = text();
  keys(UP.repeat(5)); const up = text(); assert.notEqual(up, bottom);
  append(25, 29); await settle();
  assert.equal(app.scroll > 5, true, 'the thread grew below'); assert.equal(text(), up);
  assert.match(rows()[0], /^❯ second ask/, 'the thread\'s prompt on the first row');
  keys(UP.repeat(90)); assert.match(rows()[0], /Claude Code/);
  keys(DOWN.repeat(90)); assert.ok(rows().some(l => l.includes('step 28')));
});

test('App: a question scrolls with the chat; an answer typed while it is out of place only shows it', () => {
  const { app, add, keys, rows, pill } = chat();
  const answers = [];
  const askNow = () => app.openPrompt(['Bash'], 'Proceed?', [{ label: 'Yes', r: () => 1 }, { label: 'No', r: () => 0 }], v => answers.push(v));
  keys(UP + UP); add(100, 101, { reply: true });
  const top = rows()[0]; askNow();
  assert.equal(rows()[0], top, 'a question arriving does not move the view');
  assert.equal(pill(), 'Waiting for your answer');
  for (const k of ['1', '\r']) {
    keys('\x1b[5~' + k); assert.deepEqual(answers, []); assert.equal(app.scroll, 0);
    assert.ok(rows().some(l => l.includes('❯ 1. Yes')));
  }
  assert.ok(rows().some(l => /^─+ 1 new message ─+$/.test(l)) || app._revealed);
  keys(UP); assert.ok(!rows().some(l => l.includes('esc to cancel')), 'the question scrolls');
  keys('\x1b[1;5F1'); assert.deepEqual(answers, [1]);
  askNow(); keys(UP.repeat(3) + '\x1b'); assert.deepEqual(answers, [1, null], 'esc cancels it from anywhere');
});

test('App: the wheel leaves ctrl+r, /model and /config alone; reporting off inline and with noMouse', () => {
  const { app, keys, n } = chat();
  keys(UP.repeat(3)); const at = n();
  app.openSearch();
  app.search.all = Array.from({ length: 20 }, (_, i) => ({ display: `p${i}`, project: app.cwd, timestamp: 0 }));
  assert.equal(n(), at, 'ctrl+r keeps the view');
  keys(UP + UP + DOWN); assert.deepEqual([app.search.sel, app.search.q, n()], [0, '', at]);
  keys('\x1b'); assert.equal(n(), at); keys(DOWN.repeat(9));
  app.configPanel(); const p = app.prompt, before = JSON.stringify(p);
  keys(UP + DOWN + UP); assert.equal(app.scroll, 0); assert.equal(JSON.stringify(p), before);
  assert.equal(app.editor.text, '');
  for (const o of [{ fullscreen: false }, { noMouse: true }]) assert.ok(!chat(o).out.data.includes('\x1b[?1000h'), JSON.stringify(o));
});

test('JsonlTail: reads only appended bytes, waits for a whole line, restarts on truncation', async () => {
  const d = tmp(); const f = path.join(d, 't.jsonl');
  fs.writeFileSync(f, JSON.stringify(say(0, 'one')) + '\n' + JSON.stringify({ type: 'progress', big: 'x' }) + '\n{"type":"assis');
  const t = new JsonlTail(f, { keep: chatEntry });
  assert.equal(await t.update(), true);
  assert.deepEqual(t.entries.map(e => e.message.content[0].text), ['one'], 'progress entries are not kept; a half line waits');
  const off = t.offset;
  fs.appendFileSync(f, 'tant","message":{"content":[{"type":"text","text":"twé"}]}}\n');
  const reads = []; const orig = fs.promises.open;
  fs.promises.open = async (...a) => { const h = await orig(...a); const r = h.read.bind(h); h.read = (b, o, len, pos) => { reads.push([pos, len]); return r(b, o, len, pos); }; return h; };
  try { assert.equal(await t.update(), true); } finally { fs.promises.open = orig; }
  assert.deepEqual(reads, [[off - 64, 64], [off, fs.statSync(f).size - off]], 'a 64-byte probe, then only the appended bytes');
  assert.deepEqual(t.entries.map(e => e.message.content[0].text), ['one', 'twé']);
  assert.equal(await t.update(), false, 'nothing new');
  fs.writeFileSync(f, JSON.stringify(say(1, 'fresh')) + '\n');
  assert.equal(await t.update(), true);
  assert.deepEqual(t.entries.map(e => e.message.content[0].text), ['fresh'], 'a shorter file starts over');
  const p1 = t.update(), p2 = t.update(); assert.equal(p1, p2, 'one read at a time'); await p1;
});

test('JsonlTail: an in-place rewrite that grows past the old offset starts over', async () => {
  const d = tmp(); const f = path.join(d, 'r.jsonl');
  const line = txt => JSON.stringify(say(0, txt)) + '\n';
  fs.writeFileSync(f, line('first') + line('second'));
  const t = new JsonlTail(f, { keep: chatEntry });
  await t.update();
  const ino = fs.statSync(f).ino;
  fs.writeFileSync(f, line('other') + line('another') + line('and more') + line('plenty'));
  assert.equal(fs.statSync(f).ino, ino, 'same inode');
  assert.ok(fs.statSync(f).size > t.offset);
  assert.equal(await t.update(), true);
  assert.deepEqual(t.entries.map(e => e.message.content[0].text), ['other', 'another', 'and more', 'plenty']);
  fs.appendFileSync(f, line('tail'));
  await t.update();
  assert.equal(t.entries.length, 5, 'plain appends still read incrementally');
});

test('App: thread tab renders without reading transcripts; appends show after a rebuild', async () => {
  const { view, scout } = fixture();
  const out = fakeOut();
  const app = new App({ cwd: tmp(), fullscreen: true, stdout: out, tabKeys: loadTabKeys(path.join(tmp(), 'none.json')),
    threadModel: { poll() {} }, selSignal: { publish() {} } });
  app.threadModel.onView(view);
  app.tabs.select(1);
  const syncReads = []; const orig = fs.readFileSync;
  fs.readFileSync = (f, ...a) => { if (String(f).endsWith('.jsonl')) syncReads.push(f); return orig(f, ...a); };
  try {
    assert.match(app.threadBody(80).lines.map(strip).join('\n'), /Loading thread 1/);
    await app._threadBuild;
    assert.ok(app.threadBody(80).lines.map(strip).some(l => l.includes('scout found it')));
    fs.appendFileSync(scout, JSON.stringify(say(40, 'scout again')) + '\n');
    app._threadChecked = 0;
    const before = app.threadBody(80).lines;
    assert.ok(!before.map(strip).some(l => l.includes('scout again')), 'the render draws the last built view');
    await app._threadBuild;
    assert.ok(app.threadBody(80).lines.map(strip).some(l => l.includes('scout again')));
  } finally { fs.readFileSync = orig; }
  assert.deepEqual(syncReads, [], 'no synchronous transcript read on the render path');
  assert.ok(tail(scout, chatEntry).offset === fs.statSync(scout).size);
});

test('App: agent view and token poll read the agent transcript incrementally', async () => {
  const cwd = tmp(); const sid = 'sess-agent';
  const app = new App({ cwd, fullscreen: true, stdout: fakeOut(), tabKeys: loadTabKeys(path.join(tmp(), 'none.json')),
    threadModel: { poll() {} }, selSignal: { publish() {} } });
  app.sessionId = sid;
  const { transcriptPath } = await import('../src/settings.js');
  const dir = path.join(path.dirname(transcriptPath(cwd, sid)), sid, 'subagents');
  fs.mkdirSync(dir, { recursive: true });
  const f = jsonl(dir, 'agent-ag1.jsonl', [ask(0, 'go'), say(1, 'working', { message: { content: [{ type: 'text', text: 'working' }], usage: { input_tokens: 10, output_tokens: 5 } } })]);
  app.agents.set('ag1', { id: 'ag1', description: 'job', status: 'running', startTime: Date.now(), tokens: 0, seq: 1 });
  await app.pollAgentTokens();
  assert.equal(app.agents.get('ag1').tokens, 15);
  app.viewing = 'ag1';
  app.agentView(80, Date.now());
  await tail(f, chatEntry).running;
  assert.ok(app.agentView(80, Date.now()).map(strip).some(l => l.includes('working')));
});

test('App: agent list keys never load prompt history; leaving it takes stock\'s presses', () => {
  const app = new App({ cwd: tmp(), fullscreen: true, stdout: fakeOut(), tabKeys: loadTabKeys(path.join(tmp(), 'none.json')),
    threadModel: { poll() {} }, selSignal: { publish() {} } });
  app.editor.history = ['spawn agents now'];
  app.engine = { q: { stopTask: async () => {}, interrupt: async () => {} } };
  for (const [id, seq] of [['s1', 1], ['s2', 2]]) app.agents.set(id, { id, description: id, status: 'running', startTime: Date.now(), tokens: 0, seq });
  const press = (...names) => { for (const n of names) app.onKey({ name: n }); };
  const sent = []; app.submit = () => sent.push(app.editor.text);
  // stock: Down lands on the row being viewed (main), Down again on the newest agent (s2), a third on the next older (s1)
  press('down'); assert.deepEqual([app.focus, app.agentSel], ['agents', -1]);
  press('down', 'down'); assert.equal(app.agentOrder()[app.agentSel], 's1');
  // every navigation key inside the list leaves the prompt alone
  press('left', 'right', 'home', 'end', 'up', 'up');
  assert.equal(app.editor.text, ''); assert.deepEqual([app.focus, app.agentSel], ['agents', -1]);
  // e2e's sequence: up out of the list, then Enter: nothing is sent
  press('up');
  assert.equal(app.focus, 'input'); assert.equal(app.editor.text, '');
  press('return'); assert.deepEqual(sent.filter(Boolean), []);
  // only a further Up, from the prompt, recalls history (as in stock)
  press('up'); assert.equal(app.editor.text, 'spawn agents now');
});

test('App: a running agent row counts tokens from its first finished block', () => {
  // The shape Claude Code forwards (forwardSubagentText) when a subagent's block
  // finishes mid-reply; no subagent stream events reach the SDK before that.
  const app = new App({ cwd: tmp(), fullscreen: true, stdout: fakeOut(), tabKeys: loadTabKeys(path.join(tmp(), 'none.json')),
    threadModel: { poll() {} }, selSignal: { publish() {} } });
  app.onMessage({ type: 'system', subtype: 'task_started', task_id: 'ag9', tool_use_id: 'tu9', description: 'Sleeper', task_type: 'local_agent', is_backgrounded: true });
  assert.equal(app.agents.get('ag9').tokens, 0);
  app.onMessage({ type: 'assistant', parent_tool_use_id: 'tu9', agent_id: 'ag9', message: { role: 'assistant', content: [{ type: 'text', text: 'Starting.' }],
    stop_reason: null, usage: { input_tokens: 100, output_tokens: 10, cache_creation_input_tokens: 0, cache_read_input_tokens: 0 } } });
  assert.equal(app.agents.get('ag9').tokens, 110);
  assert.equal(app.lines.length, 0, 'the subagent text stays out of the main chat');
});

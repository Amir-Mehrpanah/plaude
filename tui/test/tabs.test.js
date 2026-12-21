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
  assert.equal(app.scroll, 3);
  assert.equal(app.editor.text, '', 'mouse and tab keys never reach the prompt');
  app.draw();
  assert.deepEqual([...new Set(published)], ['0', '1']);
  await new Promise(r => setImmediate(r));
});

const UP = '\x1b[<64;5;5M', DOWN = '\x1b[<65;5;5M';
function chat(opts = {}) { // 100 numbered lines, no threads
  const out = fakeOut();
  const app = new App({ cwd: tmp(), fullscreen: true, stdout: out, threadModel: { poll() {} }, ...opts });
  app.render = () => app.draw();
  const add = (a, b) => app.lines.push({ render: () => Array.from({ length: b - a }, (_, i) => `line ${a + i}`) });
  add(0, 100); app.draw();
  return { app, out, add, keys: s => { for (const k of parseKeys(s)) app.onKey(k); }, top: () => screen(out)[0], text: () => screen(out).slice(0, 8).join('\n') };
}

test('App: the wheel scrolls without thread tabs and in the transcript; new output keeps the place', () => {
  const { app, out, add, keys, top } = chat();
  assert.equal(app.tabs.visible(), false);
  assert.ok(out.data.includes('\x1b[?1000h\x1b[?1006h'), 'reporting on');
  const n = () => Number(/^line (\d+)$/.exec(top())[1]);
  const bottom = n();
  keys(UP + UP); assert.equal(n(), bottom - 6, 'older lines shown');
  add(100, 110); app.draw(); assert.equal(n(), bottom - 6, 'output below does not move the view');
  keys(DOWN); assert.equal(n(), bottom - 3);
  keys('\x1b[5~'); assert.equal(n(), bottom - 13, 'PageUp');
  keys('\x1b[6~'); assert.equal(n(), bottom - 3, 'PageDown');
  keys(DOWN.repeat(5)); assert.equal(app.scroll, 0);
  add(110, 115); app.draw(); assert.equal(n(), bottom + 15, 'at the bottom the view follows');
  keys(UP.repeat(100)); assert.match(top(), /Claude Code/, 'stops at the top');
  keys('\x1b[<66;5;5M\x1b[<67;5;5M'); assert.match(top(), /Claude Code/, 'sideways wheel ignored');

  keys('\x0f'); assert.equal(app.transcriptMode, true);
  const t = n();
  keys(UP); assert.equal(n(), t - 3, 'wheel in the transcript');
  assert.ok(!out.data.includes('\x1b[?1000l'), 'reporting stays on');
  keys('\x0f'); assert.equal(app.scroll, 0);
  keys(UP); app.send = () => {}; app.editor.set('hi'); keys('\r');
  assert.equal(app.scroll, 0, 'sending a message returns to the bottom');
  assert.equal(app.editor.text, '');
});

test('App: the wheel scrolls a thread tab, which keeps its place as the thread grows', async () => {
  const { view, scout } = fixture();
  const append = (a, b) => { for (let i = a; i < b; i++) fs.appendFileSync(scout, JSON.stringify(say(30 + i, `step ${i}`)) + '\n'); };
  append(0, 25);
  const { app, keys, top, text } = chat();
  app.threadModel.onView(view); keys('\x1b1');
  const settle = async () => { app._threadChecked = 0; app.draw(); await app._threadBuild; app.draw(); };
  await settle();
  const bottom = text();
  keys(UP + UP); const up = text(); assert.notEqual(up, bottom);
  append(25, 29); await settle();
  assert.equal(app.scroll > 6, true, 'the thread grew below'); assert.equal(text(), up);
  keys(UP.repeat(60)); assert.match(top(), /Claude Code/);
  keys(DOWN.repeat(60)); assert.ok(screen(app.out).some(l => l.includes('step 28')));
});

test('App: wheel on ctrl+r, a question and a full-height screen; reporting off inline and with noMouse', () => {
  const { app, keys } = chat();
  app.openSearch();
  app.search.all = Array.from({ length: 20 }, (_, i) => ({ display: `p${i}`, project: app.cwd, timestamp: 0 }));
  keys(UP + UP + DOWN); assert.deepEqual([app.search.sel, app.search.q, app.scroll], [1, '', 0]);
  keys(UP.repeat(30)); assert.equal(app.search.sel, 7, 'stays on the listed prompts');
  keys(DOWN.repeat(30)); assert.equal(app.search.sel, 0);
  keys('\x1b');
  const answers = [];
  app.openPrompt(['Bash'], 'Proceed?', [{ label: 'Yes', r: () => 1 }, { label: 'No', r: () => 0 }], v => answers.push(v));
  keys(UP); assert.deepEqual([app.scroll, app.prompt.sel, answers.length], [3, 0, 0], 'scrolls the chat above the question');
  keys(DOWN + '\x1b');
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
    assert.match(app.threadBody(80).map(strip).join('\n'), /Loading thread 1/);
    await app._threadBuild;
    assert.ok(app.threadBody(80).map(strip).some(l => l.includes('scout found it')));
    fs.appendFileSync(scout, JSON.stringify(say(40, 'scout again')) + '\n');
    app._threadChecked = 0;
    const before = app.threadBody(80);
    assert.ok(!before.map(strip).some(l => l.includes('scout again')), 'the render draws the last built view');
    await app._threadBuild;
    assert.ok(app.threadBody(80).map(strip).some(l => l.includes('scout again')));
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

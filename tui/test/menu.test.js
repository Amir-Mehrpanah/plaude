// The menus over the input, unknown commands, what an @file adds to the chat and ctrl+r, as
// captured from Claude Code 2.1.354 on the fake API (test/parity/driver.py ... menus).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'menu-')), cwd = path.join(dir, 'proj');
fs.mkdirSync(path.join(cwd, 'sub', 'deep'), { recursive: true });
for (const f of ['a.py', 'sp ace.txt', '.hidden']) fs.writeFileSync(path.join(cwd, f), 'x\n');
test.after(() => fs.rmSync(dir, { recursive: true, force: true }));
process.env.CLAUDE_CONFIG_DIR = dir; process.env.CLAUDE_TUI_ENGINE = '/bin/true';
const { strip } = await import('../src/ansi.js');
const { parseKeys } = await import('../src/keys.js');
const { App } = await import('../src/app.js');
const { transcriptPath } = await import('../src/settings.js');
const { replaySteps } = await import('../src/replay.js');
const { threadLines } = await import('../src/tabs.js');

const std = (name, description, argumentHint = '', aliases) => ({ name, description, argumentHint, aliases, builtin: true });
const COMMANDS = [std('compact', 'Free up context by summarizing the conversation so far', '<optional custom summarization instructions>'),
  std('clear', 'Start a new session with empty context; loops carry over, and the old one stays in /resume', '[name]', ['reset', 'new']),
  std('autocompact', 'Set how full the context gets before auto-summarizing', '[auto|<tokens>]'), std('color', 'Set the prompt bar color for this session', '[red|blue]'),
  std('config', 'Set a setting by key', 'key=value', ['settings']), std('context', 'Show current context usage'), std('model', 'Set the AI model for Claude Code', '<model>'),
  std('effort', 'Set the model\'s effort level', '<low>'), std('auto-mode-setup', 'Teach auto mode about your environment, plus optional rule tweaks'),
  std('code-review', 'Review the current diff', '', ['review']), std('plugin-authoring', 'Make a mod'), std('heapdump', 'Dump the JS heap'),
  { name: 'ping', description: 'Say ping (user)', argumentHint: '' }];
const UP = '\x1b[A', DOWN = '\x1b[B', ESC = '\x1b';
const tick = () => new Promise(r => setTimeout(r, 5));
async function mk({ files = {}, cols = 120, commands = COMMANDS } = {}) {
  const app = new App({ cwd, fullscreen: true, stdout: { write() {}, columns: cols, rows: 35 }, stdin: {} });
  const sent = [], asked = [];
  const q = { supportedCommands: async () => commands, request: async r => { asked.push(r.query); return { response: { suggestions: (files[r.query] || []).map(p => ({ path: p })) } }; }, interrupt: async () => {} };
  app.engine = { q, send: c => sent.push(c), close() {} };
  app.agentTypes = [{ name: 'claude', description: 'Catch-all' }, { name: 'Plan', description: 'Architect '.repeat(20) }, { name: 'general-purpose', description: 'General' }];
  app.models = [{ value: 'default', description: 'Use the default' }, { value: 'opus', description: 'Opus 5.6' }, { value: 'sonnet', description: 'Sonnet 5.6' }];
  app.menu.load(q); await tick();
  const keys = s => { for (const k of parseKeys(s)) app.onKey(k); };
  const type = async s => { for (const c of s) keys(c); app.menu.list(); await tick(); };
  const rows = () => app.menu.rows(cols).map(strip);
  return { app, sent, asked, keys, type, rows, names: () => rows().map(r => /^ {2}[❯ ] (\/\S+|[+*] \S+|\S+)/.exec(r)?.[1]).filter(Boolean),
    chat: () => app.lines.flatMap(l => l.render(cols)).map(l => strip(l).trimEnd()).filter(Boolean) };
}

test('"/": Claude Code\'s own first, then the user\'s, then its prompts; five rows above the input', async () => {
  const t = await mk();
  await t.type('/');
  assert.deepEqual(t.rows(), ['  ❯ /auto-mode-setup    Teach auto mode about your environment', '    /autocompact        Set how full the context gets before auto-summarizing',
    '    /clear              Start a new session with empty context; loops carry over, and the old one stays in /resume',
    '    /color              Set the prompt bar color for this session', '    /compact            Free up context by summarizing the conversation so far']);
  assert.deepEqual(t.app.commands.slice(-3).map(c => c.name), ['/ping', '/code-review', '/plugin-authoring']);
  assert.ok(!t.app.commands.some(c => c.name === '/heapdump'), 'not in Claude Code\'s menu');
  const foot = t.app.frame(120, 35).foot.map(strip);
  assert.match(foot[0], /auto-mode-setup/); assert.match(foot[5], /^─+$/); assert.equal(foot[6].trim(), '❯ /');
  t.keys(UP); assert.match(t.rows().at(-1), /❯ \/plugin-authoring/);
  t.keys(DOWN); assert.match(t.rows()[0], /❯ \/auto-mode-setup/);
  t.keys(DOWN.repeat(3)); assert.match(t.rows()[2], /❯ \/color/, 'the selected one in the middle');
});

test('descriptions take two rows at most, and items go for them', async () => {
  const t = await mk({ cols: 60 });
  await t.type('/');
  assert.deepEqual([t.rows().length, t.names().length], [4, 2], 'a third would need two more');
  t.keys(DOWN + DOWN); // /clear
  const at = t.rows().findIndex(r => r.includes('❯ /clear'));
  assert.match(t.rows()[at + 1], /^ {24}\S.*…$/);
});

test('fuzzy: as ranked by Claude Code; the first is selected if the name starts so', async () => {
  const t = await mk();
  const see = async s => { t.app.editor.set(''); await t.type(s); return t.names(); };
  assert.deepEqual(await see('/co'), ['/color', '/config', '/compact', '/context', '/code-review']);
  assert.deepEqual(await see('/pact'), ['/compact', '/autocompact']); assert.ok(!t.rows().join().includes('❯'));
  assert.deepEqual((await see('/mode')).slice(0, 3), ['/model', '/auto-mode-setup', '/code-review']);
  assert.deepEqual((await see('/set')).slice(0, 3), ['/config', '/auto-mode-setup', '/clear']); assert.match(t.rows()[0], /❯ \/config \(settings\) +Open settings/);
  assert.equal((await see('/MODEL'))[0], '/model');
  assert.deepEqual(await see('/zzqq'), []); assert.deepEqual(t.rows(), ['  No commands match "/zzqq"']);
  assert.deepEqual(await see('fix /comp'), ['/compact']); assert.ok(!t.rows().join().includes('❯'));
  assert.deepEqual(await see('/usr/bin'), []); assert.deepEqual(t.rows(), []);
});

test('Tab fills in, Enter runs, Escape closes until the text changes', async () => {
  const t = await mk();
  await t.type('/colo'); t.keys('\t');
  assert.equal(t.app.editor.text, '/color '); assert.equal(t.app.menu.hint(), '[red|blue]');
  t.app.editor.set(''); await t.type('/com'); t.keys('\r'); assert.deepEqual(t.sent, ['/compact']);
  t.app.busy = false; await t.type('/co'); t.keys(ESC); assert.deepEqual(t.names(), []); assert.equal(t.app.editor.text, '/co');
  t.keys('l'); assert.equal(t.names()[0], '/color');
  t.keys('\x7f'); assert.equal(t.names()[0], '/color', 'also back on the text it was closed on');
  t.app.editor.set(''); await t.type('fix /comp'); t.keys('\t'); assert.equal(t.app.editor.text, 'fix /compact ');
});

test('a prompt from the history opens no menu', async () => {
  const t = await mk();
  t.app.editor.history = ['one', '/ping']; t.app.menu.list();
  t.keys(UP); assert.equal(t.app.editor.text, '/ping'); assert.deepEqual(t.names(), []);
  t.keys(UP); assert.equal(t.app.editor.text, 'one');
});

test('the pointer selects without moving the list, a click fills in', async () => {
  const t = await mk();
  await t.type('/co'); t.app.draw();
  const y = t.app.footAt.top + 3, mouse = (b, up) => t.app.onMouse({ b, x: 8, y, up });
  mouse(35); assert.match(t.rows()[3], /❯ \/context/); assert.match(t.rows()[0], /\/color/);
  mouse(0); mouse(0, true); assert.equal(t.app.editor.text, '/context '); assert.equal(t.app.menu.hint(), '[all]');
});

test('values of a command', async () => {
  const t = await mk();
  await t.type('/model '); assert.deepEqual(t.names(), ['default', 'opus', 'sonnet']); assert.ok(!t.rows().join().includes('❯'));
  await t.type('s'); assert.deepEqual(t.names(), ['sonnet']);
  t.keys('\t'); assert.equal(t.app.editor.text, '/model sonnet'); assert.deepEqual(t.names(), []);
  t.app.editor.set(''); await t.type('/effort '); assert.deepEqual(t.names(), ['low', 'medium', 'high', 'xhigh'], 'the next takes two rows');
  t.keys(DOWN + '\r'); assert.deepEqual(t.sent, ['/effort low']);
  t.app.editor.set(''); await t.type('/config ed'); t.keys(DOWN + '\r');
  assert.equal(t.app.editor.text, '/config editor='); assert.deepEqual(t.names(), ['editor=normal', 'editor=vim']);
  t.app.editor.set(''); await t.type('/code-review high --f'); t.keys('\t'); assert.equal(t.app.editor.text, '/code-review high --fix ');
});

test('"@": files as the engine ranks them, among them the agents; Enter with none selected sends', async () => {
  const t = await mk({ files: { a: ['a.py', 'sub/a/'], '': ['a.py', 'sub/'], sp: ['sp ace.txt'], 'a.p': ['a.py'] } });
  await t.type('see @a'); assert.deepEqual(t.names(), ['+ a.py', '* claude', '* Plan', '* general-purpose', '+ sub/a/']);
  assert.match(t.rows()[2], /^ {4}\* Plan \(agent\) {14}Architect .{49}…$/);
  t.keys(DOWN + DOWN + DOWN + '\r'); assert.equal(t.app.editor.text, 'see @"Plan (agent)" ');
  t.app.editor.set(''); await t.type('@sp'); t.keys('\t'); assert.equal(t.app.editor.text, '@"sp ace.txt" ');
  t.app.editor.set(''); await t.type('@a.p'); t.keys('\r'); assert.deepEqual(t.sent, ['@a.p']);
  t.app.editor.set(''); await t.type('me@a'); assert.deepEqual(t.names(), []);
});

test('"@" and a path: read from disk, folders first; a folder goes on, hidden names stay out', async () => {
  const t = await mk();
  await t.type('@./'); assert.deepEqual(t.rows().map(r => r.trim()), ['❯ ./sub/', './a.py', './sp ace.txt']);
  t.keys('\t'); assert.equal(t.app.editor.text, '@./sub/'); assert.deepEqual(t.rows(), ['  ❯ ./sub/deep/']);
  t.app.editor.set(''); await t.type('@./.'); assert.deepEqual(t.rows(), ['  ❯ ./.hidden']);
  assert.ok(!t.asked.some(q => q.includes('/')), 'the engine is not asked about paths');
});

test('an unknown or disabled command is answered here and never sent', async () => {
  const t = await mk();
  const say = async s => { t.app.editor.set(s); if (t.names().length) t.keys(ESC); t.keys('\r'); await tick(); };
  for (const s of ['/zzznope foo bar', '/modle', '/Model', '/123']) await say(s);
  assert.deepEqual(t.chat(), ['∷ Unknown command: /zzznope', '∷ Args from unknown skill: foo bar', '∷ Unknown command: /modle. Did you mean /model?',
    '∷ Unknown command: /Model. Did you mean /model?', '∷ Unknown command: /123']);
  fs.writeFileSync(path.join(dir, 'settings.json'), JSON.stringify({ skillOverrides: { 'off-skill': 'off' } }));
  await say('/off-skill'); fs.rmSync(path.join(dir, 'settings.json'));
  assert.match(t.chat().join(' '), /∷ Skill "off-skill" is disabled via skillOverrides\. Re-enable it in \/skills or/);
  assert.deepEqual(t.sent, []); assert.equal(t.app.editor.history.at(-1), '/off-skill');
  for (const s of ['/zz/qq hello', '/a.b', '/-']) { await say(s); t.app.busy = false; }
  await t.type('/plugin'); t.keys('\r'); // the engine's own answer, not /plugin-authoring
  assert.deepEqual(t.sent, ['/zz/qq hello', '/a.b', '/-', '/plugin']);
});

test('a command typed before the engine has named its commands waits for them', async () => {
  const t = await mk();
  let named; t.app.menu.load({ supportedCommands: () => new Promise(r => { named = r; }) });
  t.app.editor.set('/zzznope'); t.keys('\r'); await tick();
  assert.deepEqual([t.sent, t.chat(), t.app.editor.text], [[], [], '/zzznope']);
  named(COMMANDS); await tick(); await tick();
  assert.deepEqual([t.sent, t.chat(), t.app.editor.text], [[], ['∷ Unknown command: /zzznope'], '']);
  t.app.menu.load({ supportedCommands: () => Promise.reject(new Error('gone')) });
  t.app.editor.set('/zzznope'); t.keys('\r'); await tick(); await tick();
  assert.deepEqual(t.sent, ['/zzznope'], 'without a list the engine is asked');
});

const file = (name, content, extra) => ({ type: 'attachment', timestamp: '2026-01-01T00:00:01Z', attachment: { type: 'file', displayPath: name, content, ...extra } });
const text = s => ({ type: 'text', file: { content: s, numLines: s.split('\n').length } });
const BROUGHT = [file('a.py', text('x\ny\n')), file('b.txt', text('hello')), { type: 'attachment', timestamp: '2026-01-01T00:00:01Z', attachment: { type: 'directory', displayPath: 'sub', content: 'deep' } },
  file('p.png', { type: 'image', file: { originalSize: 70 } }), file('n.ipynb', { type: 'notebook', file: { cells: [{}] } })];
const SAID = ['  ⎿  Read a.py (2 lines)', '  ⎿  Read b.txt (1 line)', '  ⎿  Listed directory sub/', '  ⎿  Read p.png (70 bytes)', '  ⎿  Read n.ipynb (1 cell)'];
const plain = l => strip(l).replaceAll('\u00a0', ' ').trimEnd();

test('what @mentions brought stands under the prompt: live, resumed and in a thread', async () => {
  const user = { type: 'user', uuid: 'u1', timestamp: '2026-01-01T00:00:00Z', message: { content: 'look @a.py' } }, entries = () => structuredClone([user, ...BROUGHT]);
  const t = await mk(); t.app.sessionId = 's1';
  const f = transcriptPath(cwd, 's1'); fs.mkdirSync(path.dirname(f), { recursive: true });
  fs.writeFileSync(f, [user, file('old.txt', text('x'))].map(e => JSON.stringify(e) + '\n').join('')); // the same prompt, sent before
  t.app.editor.set('look @a.py'); t.keys('\r');
  fs.appendFileSync(f, entries().map(e => JSON.stringify(e) + '\n').join(''));
  t.app.onMessage({ type: 'stream_event', event: { type: 'message_start' } }); await new Promise(r => setTimeout(r, 50));
  assert.deepEqual(t.chat().map(plain), ['❯ look @a.py', ...SAID]);
  assert.deepEqual(replaySteps(entries()).map(s => s.kind), ['user', ...SAID.map(() => 'attached')]);
  const view = { transcript: 'x', turns: [{ uuid: 'u1', thread: 1 }], threads: { 1: { turns: ['u1'] } } };
  assert.deepEqual(threadLines(view, 1, 120, entries).map(plain).filter(Boolean), ['❯ look @a.py', ...SAID]);
});

const ENTRY = (display, project = cwd, sessionId = 's1', timestamp = Date.now() - 5000) => ({ display, project, sessionId, timestamp });
test('ctrl+r: the draft is the filter, no text twice, three scopes, Tab takes the entry', async () => {
  const t = await mk(); t.app.sessionId = 's1';
  const all = [ENTRY('alpha question'), ENTRY('other', '/other', 's2'), ENTRY('Same Thing', cwd, 's3'), ENTRY('beta question'), ENTRY('Same Thing', cwd, 's3')];
  fs.writeFileSync(path.join(dir, 'history.jsonl'), all.map(e => JSON.stringify(e) + '\n').join(''));
  const foot = () => t.app.searchFooter(120, 35).map(l => strip(l).trimEnd()), found = () => t.app.searchMatches().map(e => e.display);
  await t.type('keep'); t.keys('\x12');
  assert.deepEqual(foot(), ['─'.repeat(120), '  Search prompts · everywhere', '  No prompts match "keep"', '', '', '', '', '', '', '', '  ⌕ keep', '', '  ctrl+s to change scope · esc to cancel']);
  t.keys('\x15'); assert.deepEqual(found(), ['Same Thing', 'beta question', 'other', 'alpha question']);
  t.keys('\x13'); assert.equal(foot()[1], '  Search prompts · session'); assert.deepEqual(found(), ['beta question', 'alpha question']);
  t.keys('\x13'); assert.equal(foot()[1], '  Search prompts · project'); assert.equal(found().length, 3);
  t.keys('\x13smthng'); assert.deepEqual(found(), ['Same Thing'], 'letters in order');
  t.keys('\x15quest'); assert.match(foot()[2], /^ {29}╭─{87}╮$/); assert.match(foot()[9], /^ {2}❯ 5s ago {3}beta question {3}╰─{87}╯$/);
  t.keys(UP + '\t'); assert.equal(t.app.search, null); assert.equal(t.app.editor.text, 'alpha question');
  t.keys('\x12' + ESC); assert.equal(t.app.editor.text, 'alpha question');
});

test('ctrl+r: more than fit, long prompts, and the box under the list when narrow', async () => {
  const t = await mk();
  t.app.openSearch();
  t.app.search.all = Array.from({ length: 15 }, (_, i) => ENTRY(`prompt number ${i} ${'with a tail '.repeat(9)}`, cwd, 's', Date.now() - (15 - i) * 86400000 * 3));
  const foot = (cols, rows = 60) => t.app.searchFooter(cols, rows).map(l => strip(l).trimEnd());
  assert.match(foot(120)[2], /^ {4}↑ 8 more +╭─{53}╮$/); assert.match(foot(120)[9], /^ {2}❯ 3d ago {3}prompt number 14 .*… {2}╰/);
  assert.match(foot(120)[7], /^ {4}1w ago /);
  t.keys(UP.repeat(8)); assert.match(foot(120)[2], /^ {4}↑ 6 more {2}↓ 2 more/); assert.match(foot(120)[3], /❯/);
  t.keys(DOWN); assert.match(foot(120)[4], /❯/, 'the list stays while the selection moves in it');
  assert.ok(foot(200)[2].startsWith(' '.repeat(4) + '↑ 6 more') && foot(200)[2].indexOf('╭') === 103);
  assert.match(foot(80)[10], /^ {2}╭─{74}╮$/); assert.equal(foot(120, 14).length, 11);
});

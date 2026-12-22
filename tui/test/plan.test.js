// Leaving plan mode against captures of Claude Code 2.1.354 (test/parity/driver.py ... plan).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const HOME = fs.mkdtempSync(path.join(os.tmpdir(), 'plan-'));
process.env.HOME = HOME;
process.env.CLAUDE_CONFIG_DIR = path.join(HOME, 'cfg');
process.env.CLAUDE_TUI_ENGINE = '/bin/true';
process.env.VISUAL = 'code';
fs.mkdirSync(path.join(HOME, 'cfg', 'plans'), { recursive: true });

const { strip } = await import('../src/ansi.js');
const { parseKeys } = await import('../src/keys.js');
const { planLines, planBox, rememberPlan, isPlanFile, shortPath } = await import('../src/plan.js');
const { threadLines } = await import('../src/tabs.js');
const { replaySteps } = await import('../src/replay.js');
const { App } = await import('../src/app.js');

const FILE = path.join(HOME, 'cfg', 'plans', 'x-plan2-atomic-bee.md');
const PLAN = '# The plan\n\n1. Do **this**\n2. Do that\n';
const LONG = '# Long\n\n' + Array.from({ length: 50 }, (_, i) => `${i + 1}. Step ${i + 1}`).join('\n');
const [UP, DOWN, STAB, PGUP, PGDN] = ['\x1b[A', '\x1b[B', '\x1b[Z', '\x1b[5~', '\x1b[6~'];
const plain = ls => ls.map(l => strip(l).trimEnd());
let calls = 0;

function app({ rows = 35, cols = 120, settings = {}, opts = {}, mode = 'default' } = {}) {
  const out = { columns: cols, rows, write() {} }, sent = [];
  const a = new App({ cwd: HOME, fullscreen: true, stdout: out, stdin: {}, threadModel: { poll() {} }, ...opts });
  a.render = () => a.draw();
  a.settings = settings;
  a.engine = { send: t => sent.push(t), q: { interrupt: async () => {} } };
  a.permissionMode = mode; a.permissionMode = 'plan'; a.busy = true;
  a.pushUser('x:plan2');
  const ask = (plan = PLAN) => {
    const id = 'p' + ++calls, input = { plan, planFilePath: FILE };
    a.onMessage({ type: 'assistant', message: { content: [{ type: 'tool_use', id, name: 'ExitPlanMode', input }] } });
    const r = a.askPermission('ExitPlanMode', input, { toolUseID: id });
    if (a.prompt.seen) a.prompt.seen -= 1000;
    return Object.assign(r, { id });
  };
  const at = (b, x, y) => { for (const k of parseKeys(`\x1b[<${b};${x};${y}M` + (b ? '' : `\x1b[<0;${x};${y}m`))) a.onKey(k); };
  const mouse = (b, text) => { const y = a._prev.findIndex(l => strip(l).includes(text)); at(b, strip(a._prev[y]).indexOf(text) + 2, y + 1); };
  return { a, out, sent, ask, at, mouse, keys: s => { for (const k of parseKeys(s)) a.onKey(k); }, screen: () => plain(a._prev) };
}
const result = (id, content, tur, extra = []) => ({ type: 'user', message: { content: [{ type: 'tool_result', tool_use_id: id, content, is_error: !tur }, ...extra] }, tool_use_result: tur });

test('the prompt as captured: 35 rows, a low screen, a narrow one', () => {
  const { a, ask, screen, out } = app();
  ask();
  const w = n => '╌'.repeat(n);
  assert.deepEqual(screen(), ['', '❯ x:plan2', '▔'.repeat(120), '   Ready to code?', '   Here is Claude\'s plan:', '', '  ' + w(116), '   The plan', '', '   1. Do this', '   2. Do that', '  ' + w(116),
    ...Array(14).fill(''), '  ' + '─'.repeat(116), '   Would you like to proceed?', '', '   ❯ 1. Yes, and use auto mode', '     2. Yes, manually approve edits', '     3. Tell Claude what to change',
    '        shift+tab to approve with this feedback', '', '   ctrl+g to edit in VS Code · ~/cfg/plans/x-plan2-atomic-bee.md · esc to cancel']);
  out.rows = 16; a.draw();
  assert.deepEqual(screen().slice(2, 11).map(l => l.slice(0, 32).trimEnd()), ['▔'.repeat(32), '   Ready to code?', '  ' + w(30), '   The plan', '', '   1. Do this', '  ' + '─'.repeat(30), '   Would you like to proceed?', '   ❯ 1. Yes, and use auto mode']);
  assert.ok(screen()[7].endsWith('↓'), 'more of the plan below');
  out.rows = 17; a.draw();
  assert.equal(screen()[8], '   2. Do that', 'all of the plan is there');
  out.rows = 13; a.draw();
  assert.deepEqual(screen().slice(9), ['   ❯ 1. Yes, and use auto mode', '   ↓ 2. Yes, manually approve edits', '', screen()[12]]);
  out.rows = 30; out.columns = 50; a.draw();
  assert.deepEqual(screen().slice(-2), ['   ctrl+g to edit in VS Code · …omic-bee.md ·', '   esc to cancel']);
});

test('the file\'s path loses its middle, then the start of its name', () => {
  assert.equal(shortPath('/tmp/a/plans/name.md', 20), '/tmp/a/plans/name.md');
  assert.equal(shortPath('/tmp/a/plans/name.md', 15), '/tmp/a…/name.md');
  assert.equal(shortPath('/tmp/a/plans/name.md', 6), '…me.md');
});

test('the options follow what is allowed', () => {
  const first = o => { const { ask, screen } = app(o); ask(); return screen().find(l => l.includes('1. ')  && l.includes('Yes')).trim(); };
  const bypass = '❯ 1. Yes, and switch to BYPASS PERMISSIONS (no further prompts) for this session';
  assert.equal(first(), '❯ 1. Yes, and use auto mode');
  assert.equal(first({ settings: { permissions: { disableAutoMode: 'disable' } } }), '❯ 1. Yes, auto-accept edits');
  assert.equal(first({ opts: { permissionMode: 'bypassPermissions' } }), bypass);
  assert.equal(first({ opts: { pass: ['--allow-dangerously-skip-permissions'] } }), bypass);
  assert.equal(first({ opts: { permissionMode: 'bypassPermissions' }, settings: { permissions: { disableBypassPermissionsMode: 'disable' } } }), '❯ 1. Yes, and use auto mode');
  assert.equal(first({ settings: { showClearContextOnPlanAccept: true } }), '❯ 1. Yes, clear context (0% used) and use auto mode');
  const e = app(); e.a.status.effective = { permissions: { disableAutoMode: 'disable' } }; e.ask();
  assert.ok(e.screen().includes('   ❯ 1. Yes, auto-accept edits'), 'what the engine says counts first');
  const { a, ask, screen } = app(); a.models = [{ value: 'default', supportsAutoMode: false }]; ask();
  assert.ok(screen().includes('   ❯ 1. Yes, auto-accept edits'), 'a model without auto mode');
});

test('each Yes sets its mode with the answer', async () => {
  for (const [keys, mode] of [['1', 'auto'], ['\r', 'auto'], ['2', 'default'], [DOWN + '\r', 'default'], [DOWN + STAB, 'auto']]) {
    const { a, ask, keys: press, sent } = app(), r = ask();
    press(keys);
    assert.deepEqual(await r, { behavior: 'allow', updatedInput: { plan: PLAN, planFilePath: FILE }, updatedPermissions: [{ type: 'setMode', mode, destination: 'session' }] });
    assert.equal(a.permissionMode, mode); assert.equal(a.prompt, null); assert.deepEqual(sent, []);
  }
});

test('no key approves in the first moment, however it is meant', () => {
  const { a, ask, keys } = app();
  ask(); a.prompt.seen = Date.now();
  keys('1\r2' + STAB); assert.ok(a.prompt);
  a.prompt.seen -= 1000; keys('1'); assert.equal(a.prompt, null);
});

test('text for Claude: with No it is the reason, with a Yes it is sent beside the approval', async () => {
  let t = app(), r = t.ask();
  t.keys('shorter\\\rplease\r');
  assert.deepEqual(await r, { behavior: 'deny', interrupt: false, message: 'The user doesn\'t want to proceed with this tool use. The tool use was rejected (eg. if it was a file edit, the new_string was NOT written to the file). To tell you how to proceed, the user said:\nshorter\nplease' });
  t = app(); r = t.ask();
  t.keys('a'); t.keys('lso test' + UP + '\r'); // typed: read at once it is a draft (guard.test.js)
  assert.equal((await r).updatedPermissions[0].mode, 'default'); assert.deepEqual(t.sent, ['also test']);
  t.a.onMessage(result(r.id, 'User has approved your plan.', { plan: PLAN, filePath: FILE }));
  assert.deepEqual(plain(t.a.lines.flatMap(l => l.render(120))), ['', '❯ x:plan2', '', '● Approved Claude\'s plan', '  ⎿ \u00a0Plan saved to: ~/cfg/plans/x-plan2-atomic-bee.md · /plan to edit',
    '     The plan', '', '     1. Do this', '     2. Do that', '', '❯ also test']);
});

test('escape, an empty third option and ctrl+c twice reject; the plan stays in its box', async () => {
  for (const keys of ['\x1b', '3\r', '\x03\x03', 'text\x03\x03', '\x04\x04']) {
    const t = app(), r = t.ask();
    for (const k of keys === '\x1b' ? [{ name: 'escape' }] : parseKeys(keys)) t.a.onKey(k);
    const answer = await r;
    assert.equal(answer.interrupt, true, JSON.stringify(keys)); assert.match(answer.message, /STOP what you are doing/);
    t.a.onMessage(result(r.id, answer.message));
    assert.deepEqual(plain(t.a.lines.at(-1).render(120)), ['  ⎿ \u00a0Rejected Claude\'s plan:', '     ╭─────────────────────╮', '     │ The plan            │', '     │                     │',
      '     │ 1. Do this          │', '     │ 2. Do that          │', '     ╰─────────────────────╯']);
  }
});

test('keys: the ends hold, a digit goes to the field, ctrl+c clears it first, ctrl+o comes back to the first option', () => {
  const { a, ask, keys, screen } = app(); ask();
  keys(UP); assert.equal(a.prompt.sel, 0); keys(DOWN + DOWN + DOWN); assert.equal(a.prompt.sel, 2);
  keys(PGUP); assert.equal(a.prompt.sel, 0, 'nothing to scroll'); keys(PGDN); assert.equal(a.prompt.sel, 2);
  keys('1'); assert.equal(a.prompt.field.text, '1');
  keys('\x03'); assert.equal(a.prompt.field.text, ''); assert.ok(screen().at(-1).includes('ctrl+g'));
  a.prompt.armed = 0; keys('\x03'); assert.equal(screen().at(-1), '   ctrl+c again to cancel');
  a.prompt.armed = 0; keys('\x0f'); assert.ok(screen().at(-1).startsWith('  dialog waiting · Showing detailed transcript'));
  keys('\x0f'); assert.equal(a.prompt.sel, 0); assert.equal(screen()[3], '   Ready to code?');
});

test('a long plan scrolls in its own place: half a page, the wheel over it, the ends', () => {
  const { a, ask, keys, at, screen } = app(); ask(LONG);
  const ends = () => [screen()[3], screen()[25]];
  assert.ok(ends()[1].endsWith('↓') && !ends()[0].endsWith('↑'));
  keys(PGDN); assert.equal(a.prompt.top, 11); assert.ok(ends()[0].endsWith('↑'));
  at(65, 10, 10); assert.equal(a.prompt.top, 12);
  at(65, 10, 33); assert.equal(a.prompt.top, 12, 'not over the options');
  keys('\x1b[1;5F'); assert.ok(ends()[0].endsWith('↑')); assert.equal(ends()[1], ''); assert.ok(screen()[23].includes('50. Step 50'));
  keys('\x1b[1;5H'); assert.equal(a.prompt.top, 0);
});

test('the mouse: an option is lit and clicked; the third takes the keys', async () => {
  const { a, ask, mouse } = app(), r = ask();
  mouse(35, '2. Yes, manually'); assert.ok(a._prev.find(l => l.includes('manually')).includes('\x1b[48;5;236m'));
  mouse(0, '3. Tell'); assert.equal(a.prompt.sel, 2);
  mouse(0, 'shift+tab to approve'); assert.ok(a.prompt);
  mouse(0, '2. Yes, manually'); assert.equal((await r).updatedPermissions[0].mode, 'default');
});

test('ctrl+g edits the plan\'s file; Claude is told of the change', async () => {
  const { a, ask, keys, screen } = app(), r = ask();
  fs.writeFileSync(FILE, PLAN);
  a.handOver = (cmd, args) => { assert.deepEqual([cmd, ...args], ['code', '-w', FILE]); fs.appendFileSync(FILE, '3. More\n'); };
  keys('\x07');
  assert.ok(screen().includes('   3. More')); assert.ok(screen().at(-1).endsWith(' · ✔ plan saved · esc to cancel'));
  keys('1'); assert.equal((await r).updatedInput.plan, PLAN + '3. More\n');
});

test('a draft keeps the keys: the prompt waits until it is gone', () => {
  const { a, ask, keys, screen } = app();
  a.editor.set('dra'); ask(); keys('1');
  assert.equal(a.editor.text, 'dra1');
  assert.ok(screen().includes('Claude has a question for you. It shows once you send or clear what you\'re typing.')); assert.ok(!screen().join().includes('Ready to code'));
  a.editor.clear(); a.draw(); assert.ok(screen().includes('  Waiting for permission…'));
  a.prompt.free = Date.now() - 1; a.draw(); assert.equal(screen()[3], '   Ready to code?');
});

test('a paste as the first thing is a draft for the input, after another key it is for Claude', () => {
  const { a, ask, keys, screen } = app(), paste = '\x1b[200~two words\x1b[201~';
  ask(); keys(paste);
  assert.equal(a.editor.text, 'two words'); assert.ok(!screen().join().includes('Ready to code'));
  a.editor.clear(); a.draw(); a.prompt.free = 1; a.draw();
  keys(DOWN + paste); assert.equal(a.prompt.field.text, 'two words'); assert.equal(a.editor.text, '');
});

test('nothing planned: only leaving plan mode is asked, back to auto when it came from there', async () => {
  let t = app({ mode: 'acceptEdits' }), r = t.ask('');
  assert.deepEqual(t.screen().slice(-9), ['▔'.repeat(120), '   Exit plan mode?', '', '   Claude wants to exit plan mode', '', '   ❯ 1. Yes, and switch to default (ask each time) for this session', '     2. No', '', '   enter to confirm · esc to cancel']);
  t.mouse(0, '2. No'); assert.equal((await r).behavior, 'deny');
  t.a.onMessage(result(r.id, (await r).message));
  assert.deepEqual(plain(t.a.lines.at(-1).render(80)).slice(1), ['     ╭─────────────────────╮', '     │ No plan found       │', '     ╰─────────────────────╯']);
  t = app({ mode: 'auto' }); r = t.ask('');
  assert.ok(t.screen().includes('   ❯ 1. Yes, and use auto mode'));
  t.keys('1'); assert.equal((await r).updatedPermissions[0].mode, 'auto');
  t.a.onMessage(result(r.id, 'ok', { plan: null })); assert.deepEqual(plain(t.a.lines.at(-1).render(80)), ['', '● Exited plan mode']);
});

test('clear context: the plan goes to a new conversation, and the old engine is not heard any more', () => {
  const { a, ask, keys, sent } = app({ settings: { showClearContextOnPlanAccept: true } });
  a.sessionId = 'old'; a.engine.close = () => sent.push('closed');
  a.start = () => { a.busy = false; a.engine = { send: t => sent.push(t), q: {} }; };
  ask(); keys('a'); keys('nd tests' + UP + UP + UP + '\r');
  assert.equal(sent[0], 'closed'); assert.equal(a.permissionMode, 'auto');
  assert.ok(sent[1].startsWith(`Implement the following plan:\n\n${PLAN}\n\nUser feedback on this plan: and tests\n\nIf you need specific details`)); assert.ok(sent[1].endsWith('old.jsonl'));
  assert.deepEqual(plain(a.lines[0].render(80)).slice(2, 5), ['╭───────────────────╮', '│ Plan to implement │', '│                   │']);
});

test('the box is as wide as its text, a broken row with its space', () => {
  const ls = plain(planBox('word '.repeat(30).trim(), 40));
  assert.deepEqual([ls[0].length, ls[1]], [39, '│ ' + 'word '.repeat(7) + ' │']);
});

test('the chat, a thread tab and a resumed conversation show the same', () => {
  const use = (id, name, input) => ({ type: 'assistant', message: { content: [{ type: 'tool_use', id, name, input }] } });
  const back = m => ({ type: 'user', message: m.message, toolUseResult: m.tool_use_result });
  const mid = { type: 'attachment', attachment: { type: 'queued_command', commandMode: 'prompt', origin: { kind: 'human' }, prompt: 'ours' } };
  const entries = [{ uuid: 'u', type: 'user', message: { content: 'x' } }, use('w', 'Write', { file_path: FILE, content: PLAN }), back(result('w', 'File created', { type: 'create', content: PLAN, structuredPatch: [] })),
    use('e1', 'ExitPlanMode', { plan: PLAN }), back(result('e1', 'The user doesn\'t want to proceed with this tool use.')),
    use('e2', 'ExitPlanMode', { plan: PLAN }), back(result('e2', 'approved', { plan: PLAN, filePath: FILE }, [{ type: 'text', text: 'stock\'s' }])), mid];
  const shown = ['● Updated plan', '  ⎿ \u00a0/plan to preview', '  ⎿ \u00a0Rejected Claude\'s plan:', '     ╭─────────────────────╮', '     │ The plan            │', '     │                     │',
    '     │ 1. Do this          │', '     │ 2. Do that          │', '     ╰─────────────────────╯', '', '● Approved Claude\'s plan', '  ⎿ \u00a0Plan saved to: ~/cfg/plans/x-plan2-atomic-bee.md · /plan to edit',
    '     The plan', '', '     1. Do this', '     2. Do that', '', '❯ stock\'s', '', '❯ ours'];
  const view = { transcript: 't', turns: [{ uuid: 'u' }], threads: { 1: { turns: ['u'], agents: [] } } };
  assert.deepEqual(plain(threadLines(view, 1, 80, () => entries)).slice(3), shown);
  const { a } = app(); a.lines = [];
  for (const s of replaySteps(entries)) if (s.kind === 'user') a.pushUser(s.text); else a.onMessage(s.message);
  assert.deepEqual(plain(a.lines.flatMap(l => l.render(80))).slice(3), shown);
});

test('an error of the call itself is shown as one, without a title; other files are no plans', () => {
  const said = '<tool_use_error>The user was not shown your plan: there is no file.</tool_use_error>';
  rememberPlan({ id: 'bad', input: { plan: PLAN } });
  assert.equal(planLines({ tool_use_id: 'bad', is_error: true, content: said }), null);
  assert.equal(planLines({ tool_use_id: 'other', content: '' }), null);
  assert.ok(!isPlanFile({ name: 'Write', input: { file_path: path.join(HOME, 'plans', 'a.md') } })); assert.ok(!isPlanFile({ name: 'Read', input: { file_path: FILE } }));
});

// Selecting in the prompt and in the box, as stock answered the same mouse reports.
const HL = l => l.includes('\x1b[48;5;24m');
const selecting = (t, plan) => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout', 'setInterval'], now: 1e6 });
  const s = app(), copied = [];
  process.env.SSH_CONNECTION = ''; s.a.opts.clipboard = x => copied.push(x);
  s.ask(plan);
  return Object.assign(s, { copied, y: x => s.screen().findIndex(l => l.includes(x)) + 1,
    m: (b, x, y, up) => { for (const k of parseKeys(`\x1b[<${b};${x};${y}${up ? 'm' : 'M'}`)) s.a.onKey(k); } });
};
const WIDE = '# Long\n\n' + 'many words '.repeat(20) + 'end.\n\n' + LONG.slice(8);

test('a selection in the plan leaves the margins out and scrolls with it', t => {
  const s = selecting(t, WIDE), y = s.y('many words');
  s.m(0, 4, y); s.m(32, 9, y + 3); s.m(0, 9, y + 3, true);
  assert.equal(s.copied.at(-1), 'many words '.repeat(20) + 'end.\n\n 1. Ste');
  const lit = () => s.a._prev.map((l, i) => (HL(l) ? i + 1 : 0)).filter(Boolean);
  assert.deepEqual(lit(), [y, y + 1, y + 2, y + 3]);
  t.mock.timers.tick(1000); s.m(65, 20, 12); s.m(65, 20, 12);
  const by = y - s.y('many words'), up = s.a.prompt.top;
  assert.ok(by > 0 && by === up);
  assert.deepEqual(lit(), [0, 1, 2, 3].map(i => y - by + i));
  s.keys('\x1b[1;5F'); assert.deepEqual(lit(), []); // out of sight
  s.keys('\x1b[1;5H'); assert.deepEqual(lit(), [y, y + 1, y + 2, y + 3]);
});

test('a drag held under the plan scrolls it and copies what went by; so does one held above', t => {
  const s = selecting(t, LONG), y = s.y('1. Step 1');
  s.m(0, 4, y); s.m(32, 20, s.y('Would you')); t.mock.timers.tick(5000);
  assert.ok(s.y('50. Step 50'));
  s.m(0, 20, s.y('Would you'), true);
  const steps = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => ` ${a + i}. Step ${a + i}`);
  assert.deepEqual(s.copied.at(-1).split('\n').slice(0, 50), steps(1, 50).map((l, i) => (i ? l : l.trim())));
  t.mock.timers.tick(1000);
  s.m(0, 12, s.y('50. Step 50')); s.m(32, 10, 2); t.mock.timers.tick(5000); s.m(0, 10, 2, true);
  assert.equal(s.a.prompt.top, 0);
  assert.ok(HL(s.a._prev[2]), 'the line above the prompt is highlighted too');
  const got = s.copied.at(-1).split('\n');
  assert.deepEqual(got.slice(-50), [...steps(1, 49), ' 50. Step']);
});

test('text wrapped in the plan\'s box is copied without the border between', t => {
  const s = selecting(t, WIDE); s.keys('\x1b');
  const a = s.a; a.push({ render: cols => planBox('many words '.repeat(20) + 'end.\n\nLast', cols, 'T') }); a.draw();
  const y = s.y('many words');
  t.mock.timers.tick(1000); s.m(0, 3, y); s.m(32, 6, y + 3); s.m(0, 6, y + 3, true);
  assert.match(s.copied.at(-1), /^(many words ){20}end\. +│\n│ +│\n│ Last$/);
});

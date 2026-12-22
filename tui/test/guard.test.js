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
const { visible } = await import('../src/invisible.js');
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

test('a draft put away: ctrl+s is not named again, and its image is still sent', async () => {
  for (const ask of [false, true]) {
    const { app, keys, screen, sent, bash } = mk(), file = path.join(dir, 's.png'); fs.writeFileSync(file, 'x');
    keys(`\x1b[200~${file}\x1b[201~`);
    const stop = new AbortController(), o = { signal: stop.signal };
    if (ask) app.askPermission('AskUserQuestion', { questions: [{ question: 'Q?', header: 'H', options: [{ label: 'a' }] }] }, o); else bash('ls', o);
    assert.ok(screen().includes('  Send or clear your message to answer · ctrl+s to stash'));
    keys(CTRL.s); keys('two'); assert.ok(screen().includes('  Send or clear your message to answer'));
    keys(CTRL.u); stop.abort(); keys(CTRL.s); assert.equal(app.editor.text, '[Image #1] ');
    keys('\r'); assert.deepEqual(sent.at(-1).map(b => b.type), ['image', 'text']);
  }
  // Nor is it lost when the draft comes back after ctrl+c, or by undo or ctrl+y.
  for (const back of [CTRL.c + '\x1b[A', CTRL.u + '\x1f', CTRL.u + '\x19']) {
    const { app, keys, sent } = mk();
    keys(`\x1b[200~${path.join(dir, 's.png')}\x1b[201~`); keys(back); assert.equal(app.editor.text, '[Image #1] ');
    keys('\r'); assert.deepEqual(sent.at(-1).map(b => b.type), ['image', 'text']);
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

test('text that arrives in one read, and a key in the first 150 ms, answer nothing', async () => {
  const { app, keys, screen, bash } = mk(40, { settle: 150 });
  const r = bash(), next = bash('ls');
  keys('1'); assert.equal(await settled(r), 'open', 'not on the screen yet'); screen();
  keys('1'); keys('\r'); assert.equal(await settled(r), 'open', 'only just there');
  app.prompt.shown -= 200; keys('n1'); keys('21'); assert.equal(await settled(r), 'open');
  keys('1\r'); assert.equal(await settled(r), 'allow'); assert.equal(await settled(next), 'open', 'Enter was not for the second');
});

test('Tab on No, a reason and Enter refuse', async () => {
  const { app, keys, bash } = mk();
  const r = bash('rm x', { suggestions: [{}] });
  keys('\x1b[B'); keys('\x1b[B'); keys('\t'); assert.equal(app.prompt.sel, 2);
  for (const ch of 'use 1 or 2') keys(ch);
  assert.equal(await settled(r), 'open'); keys('\r'); assert.equal(await settled(r), 'deny');
  const back = bash('ls'); keys('\t'); keys('\t'); keys('1'); assert.equal(await settled(back), 'allow', 'Tab again: digits answer');
});

test('ctrl+c on a prompt asks for a second one', async () => {
  for (const flow of [false, true]) {
    const { app, keys, screen, bash } = mk();
    const r = flow ? app.askPermission('Workflow', WORKFLOW, {}) : bash();
    keys(CTRL.c); assert.equal(await settled(r), 'open'); assert.ok(screen().some(l => /^ +ctrl\+c again to cancel$/.test(l)));
    app.prompt.armed = Date.now() - 1; assert.ok(!screen().some(l => l.includes('ctrl+c again')), 'for 800 ms');
    keys(CTRL.c); assert.equal(await settled(r), 'open'); keys(CTRL.c); assert.equal(await settled(r), 'deny');
  }
});

test('an edit shown in part: ctrl+c and a half-typed message as on any other prompt', async () => {
  const file = path.join(dir, 'many.txt'); fs.writeFileSync(file, Array.from({ length: 60 }, (_, i) => (i % 20 ? `l${i}\n` : `foo ${i}\n`)).join(''));
  const edit = app => app.askPermission('Edit', { file_path: file, old_string: 'foo', new_string: 'bar', replace_all: true }, { suggestions: [{}] });
  const { app, keys, screen } = mk(), r = edit(app);
  assert.ok(screen().includes(' One-time Yes only: places not shown · esc to cancel'));
  keys(CTRL.c); assert.ok(screen().includes(' ctrl+c again to cancel')); keys('2'); assert.equal(await settled(r), 'open');
  keys(CTRL.c); assert.equal(await settled(r), 'deny');
  const late = mk(20); late.keys('version '); const q = edit(late.app); late.keys('1');
  const s = late.screen(); assert.ok(s.some(l => /^ ↑ \d+ more lines$/.test(l))); assert.ok(s.includes('  Send or clear your message to answer · ctrl+s to stash'));
  assert.equal(await settled(q), 'open'); assert.equal(late.app.editor.text, 'version 1');
});

test('a command of 61 lines: all of it can be read, and nothing of it stays', () => {
  const { app, keys, screen, bash } = mk(35);
  const before = screen();
  bash(Array.from({ length: 60 }, (_, i) => `echo line-${i + 1}`).join('\n') + '\ntouch q1');
  let s = screen();
  const seen = new Set(), look = () => screen().forEach(l => { const m = /│ (echo line-\d+|touch q1)$/.exec(l); if (m) seen.add(m[1]); });
  assert.ok(s.some(l => l === ' │ touch q1'), 'the end first');
  const more = s.findIndex(l => /^ ↑ \d+ more lines$/.test(l)), n = Number(/\d+/.exec(s[more])[0]);
  assert.match(s[more - 1], /No$/); assert.match(s[more + 1], /esc to cancel/);
  look(); assert.ok(seen.size < 61);
  app.scrollBy(n); s = screen(); assert.match(s[0], /^(❯|─)/); app.scroll = 0;
  for (let i = 0; i < 6; i++) { look(); keys('\x1b[5~'); }
  assert.equal(seen.size, 61);
  keys('\x1b[1;5F'); screen(); keys('\x1b'); assert.deepEqual(screen(), before);
  const one = mk(35); one.bash('ls'); assert.ok(!one.screen().some(l => l.includes('↑')));
});

test('ctrl+d on an empty input exits on the second press within 800 ms', () => {
  const { app, keys, screen } = mk(); let out = 0; app.exit = () => out++;
  keys(CTRL.d); assert.equal(out, 0); assert.equal(screen().at(-1), '  ctrl+d again to exit');
  app.drafts.exitKey.until = Date.now() - 1; assert.match(screen().at(-1), /manual mode on/);
  keys(CTRL.d); assert.equal(out, 0); keys(CTRL.d); assert.equal(out, 1);
  keys('ab\x1b[H' + CTRL.d); assert.equal(app.editor.text, 'b'); assert.equal(out, 1);
});

test('ctrl+x ctrl+k stops the agents on the second press, and no shell', () => {
  const { app, keys, screen, stopped } = mk(), both = CTRL.x + CTRL.k, says = t => screen().some(l => l.trim() === t);
  const ask = 'ctrl+x ctrl+k again to stop background agents';
  app.onSystem({ subtype: 'task_started', task_id: 'sh', task_type: 'local_bash', description: 'sleep', is_backgrounded: true });
  keys(both + both); assert.deepEqual(stopped, []); assert.ok(says('No background agents running'));
  app.onSystem({ subtype: 'task_started', task_id: 'ag', task_type: 'local_agent', description: 'A', subagent_type: 'x' });
  keys(both); assert.deepEqual(stopped, []); assert.ok(says(ask));
  keys(CTRL.k); assert.deepEqual(stopped, [], 'ctrl+k alone is the input\'s');
  app._killArmed = Date.now() - 1; keys(both); assert.deepEqual(stopped, [], 'too late: asked again');
  keys(both); assert.deepEqual(stopped, ['ag']); assert.ok(says('∷ Background agents stopped')); assert.ok(!says(ask));
});

test('an image whose chip was deleted is not sent', () => {
  const { app, keys, sent } = mk();
  const file = path.join(dir, 'p.png'); fs.writeFileSync(file, 'x');
  const paste = () => keys(`\x1b[200~${file}\x1b[201~`), images = c => (Array.isArray(c) ? c.filter(b => b.type === 'image').length : 0);
  const send = () => { keys('\r'); app.busy = false; return sent.at(-1); };
  paste(); assert.equal(app.editor.text, '[Image #1] '); keys(CTRL.u + 'no image'); assert.equal(send(), 'no image');
  keys('next'); assert.equal(send(), 'next');
  paste(); paste(); assert.equal(app.editor.text, '[Image #2] [Image #3] ');
  app.editor.set('[Image #3] only'); const c = send(); assert.equal(images(c), 1); assert.equal(c.at(-1).text, '[Image #3] only');
  assert.equal(images(c) && c[0].chip, undefined);
});

test('what cannot be seen is not sent; what an emoji or a word needs is', () => {
  const kept = ['\xa9\ufe0f', '\u263a\ufe0e', '\u0647\u200d', '\u0647\u200db', '\u0645\u200c\u062e', '\u0645\u064e\u200cb', '\u0915\u094d\u200c\u0937', '\u0915\u094d\u200d', '\u2800', 'a\xa0b',
    'x\ue001y', '#\ufe0f\u20e3', '👍🏽', '👩\u200d💻', '👍🏽\u200d👩', '🏳\ufe0f\u200d🌈', '❤\u200d🔥', '🏴\u{e0067}\u{e0062}\u{e0065}\u{e006e}\u{e0067}\u{e007f}', 'x\ufffcy', 'x\u0600y', 'ก\u200bข', 'ᠠ\u180eᠠ'];
  for (const t of kept) assert.deepEqual(visible(t), { text: t, removed: 0, reorders: false }, escape(t));
  for (const [t, to, n = 1] of [['he\u200bllo\u200d wor\ufeffld\u2060!', 'hello world!', 4], ['a\ufe0f', 'a'], ['a\u200cb', 'ab'], ['葛\u{e0100}', '葛'], ['가\u1160', '가'], ['#\ufe0f', '#'],
    ['👩\u200da', '👩a'], ['🏴\u{e0067}\u{e007f}', '🏴', 2], ['🇳\u200b🇱', '🇳🇱'], ['x\u200c\u200cم', 'x\u200cم'], ['א\u200cב', 'אב'], ['☺\ufe0f\ufe0f', '☺\ufe0f'], ['1\xad2\ufff93\x7f4\x9b', '1234', 4]])
    assert.deepEqual(visible(t), { text: to, removed: n, reorders: false }, escape(t));
  assert.deepEqual(visible('a\u2028b\x85c\r\nd'), { text: 'a\nb\nc\nd', removed: 2, reorders: false });
  assert.ok(visible('b\u202ec').reorders && visible('b\u200fc').reorders);
});

// R and L stand for the right-to-left and left-to-right mark. Each case was sent by Claude Code.
test('a direction mark stays in a line with a right-to-left letter, but not inside a word or number', () => {
  const real = t => t.replace(/R/g, '\u200f').replace(/L/g, '\u200e');
  for (const t of ['אבRc', 'cRא', 'א! Rc', 'ابR! c', 'اب (abc)L ج', 'אLc', 'a אבR! c', 'א1L c', 'abc\nRאב', 'RאbR', 'a אR', 'aR1 א', 'א 中R b', 'א éR 1', 'א 👍R c', 'ܐRc', 'ހRc', 'ߊRc', 'ࠀRc',
    'ࡀRc', '\u{1e900}Rc', '\u{10d00}Rc', '\u{10e80}Rc', '\u{1ee00}Rc', 'cR☺\ufe0f א', 'אR L c', 'xR b א', 'א bR1', 'אR1', 'א\u05b0Rb', 'א \u0640Rb', 'c\nאbR', `א${' '.repeat(300)}R c`])
    assert.deepEqual(visible(real(t)), { text: real(t), removed: 0, reorders: false }, escape(t));
  for (const [t, to = t.replace(/[RL]/g, '')] of [['bRc'], ['abcL def'], ['اب xRy'], ['cR1'], ['אב\nRcd'], ['cR\nא'], ['a \u0663R b'], ['a ؟R b'], ['a ־R b'], ['\u0640Rc'], ['a\u05b0Rb'], ['\u{10900}Rc'],
    ['אRR c', 'אR c'], ['אRcRd', 'אRcd'], ['cRL א', 'cL א'], ['א ☺\ufe0fR c'],
    ['אRב'], ['אLב'], ['ا\u0640Rب'], ['א\u05b0Rב'], ['אR\u05b0ב'], ['א 1R1'], ['א éRé'], ['א 中Rb'], ['א \u0915\u093eRb'], ['א\nbR']])
    assert.deepEqual(visible(real(t)), { text: real(to), removed: 1, reorders: true }, escape(t));
  assert.equal(visible(real('אR\u200b c')).text, 'א c'); assert.equal(visible(real('א\u200bRc')).text, real('אRc'));
  const { app, keys, screen, sent } = mk();
  keys(real('\x1b[200~a אבR! c\x1b[201~')); assert.ok(!screen().some(l => l.includes('\ufffd')), 'not marked in the input');
  keys('\r'); assert.deepEqual(sent, [real('a אבR! c')]);
});

// A stands for the Arabic letter mark, U+061C, which number formats for Arabic write.
test('the Arabic letter mark stays in a line with an Arabic letter, but not inside a word or number', () => {
  const real = t => t.replace(/A/g, '\u061c').replace(/R/g, '\u200f').replace(/L/g, '\u200e');
  for (const t of ['اA1', 'ابAc', 'السعر A-٥ دولار', '٥٠٪A خصم', 'ا A(a)', 'Aا', 'اA', 'ا\u064eA c', 'ܐA c', 'ހA c', '\u{10d00}A c', '\u{1ee00}A c', 'אA ا', 'אA c ا', 'xA ٥ ا', 'ﺍA c',
    'ا 1Ab', 'א\nاA1', 'אA1 L ا', `ا${' '.repeat(300)}A c`])
    assert.deepEqual(visible(real(t)), { text: real(t), removed: 0, reorders: false }, escape(t));
  for (const [t, to = t.replace(/A/, '')] of [['cAא'], ['אבAב'], ['bAc'], ['אA c'], ['A-5'], ['ابAج'], ['bAc ا'], ['ا\nbA-'], ['bA-\nا'], ['ا 1A2'], ['٥A٦ ا'], ['٥A-'], ['؟A b'], ['ـAb'], ['اA\u064e c'],
    ['ا\u064eAب'], ['ߊA c'], ['ࠀA c'], ['\u{1e900}A c'], ['אAا c'], ['ا 中A中'], ['xA ٥'], ['اAA c', 'اA c'], ['اAR c', 'اR c'], ['اRA c', 'اA c'], ['اLA c', 'اA c'], ['cAR ا', 'cR ا']])
    assert.deepEqual(visible(real(t)), { text: real(to), removed: 1, reorders: true }, escape(t));
  const { app, keys, screen, sent } = mk(), price = `السعر ${new Intl.NumberFormat('ar-EG').format(-5)} دولار`;
  assert.ok(price.includes('\u061c'));
  keys(`\x1b[200~${price}\x1b[201~`); assert.ok(screen().some(l => l.includes('\ufffd')), 'marked in the input, as in Claude Code');
  keys('\r'); assert.deepEqual(sent, [price]);
});

test('many direction marks in one long line do not hold the interface up', () => {
  for (const [t, removed] of [['abcdef\u200e'.repeat(20000), 20000], ['a\u0301'.repeat(20000) + ' \u200e.'.repeat(20000), 20000], ['ab \u061c'.repeat(20000) + 'ا', 0]]) {
    const at = Date.now();
    assert.equal(visible(t).removed, removed);
    assert.ok(Date.now() - at < 2000, `${Date.now() - at} ms`);
  }
});

test('a right-to-left override is marked, and shown without it before it is sent', () => {
  const { app, keys, screen, sent } = mk();
  const paste = t => keys(`\x1b[200~${t}\x1b[201~`), says = t => screen().some(l => l.trim() === t);
  paste('he\u200bllo'); keys('\r'); app.busy = false; assert.deepEqual(sent, ['hello']); assert.ok(says('Removed 1 invisible character from your prompt'));
  paste('a\u202eb'); assert.ok(says('❯ a\ufffdb')); keys('\r');
  assert.equal(sent.length, 1); assert.equal(app.editor.text, 'ab'); assert.ok(says('Removed 1 invisible character · review your prompt · enter to send'));
  keys('\r'); app.busy = false; assert.deepEqual(sent, ['hello', 'ab']);
  let ran = null; app.runBash = c => ran = c;
  paste('!echo p\u200bq'); keys('\r'); assert.equal(ran, null, 'a command is always reviewed'); keys('\r'); assert.equal(ran, 'echo pq');
});

const mkPlan = () => {
  const t = mk(), ask = () => t.app.askPermission('ExitPlanMode', { plan: '# P\n\n1. Do it', planFilePath: path.join(dir, 'p.md') }, { toolUseID: 'pl' });
  // What was drawn long enough ago is answered; `shown` moves it there.
  return { ...t, ask, shown: () => { t.screen(); t.app.prompt.seen -= 1000; }, says: x => t.screen().some(l => l.includes(x)) };
};

test('a half-typed message keeps its keys when a plan prompt comes, and Escape refuses the plan', async () => {
  const { app, keys, ask, says } = mkPlan();
  app.opts.settle = 150;
  keys('version '); const r = ask();
  keys('1'); keys('.'); keys('2');
  assert.equal(await settled(r), 'open'); assert.equal(app.editor.text, 'version 1.2'); assert.ok(says('Claude has a question for you.'));
  keys(CTRL.u); assert.ok(says('Waiting for permission…')); keys('1'); assert.equal(app.editor.text, '1'); assert.equal(await settled(r), 'open');
  keys(CTRL.s); assert.equal(app.editor.text, ''); assert.ok(says('draft stashed')); assert.ok(says('Waiting for permission…'));
  keys('\x1b'); assert.equal(await settled(r), 'deny'); assert.equal(app.editor.text, ''); keys(CTRL.s); assert.equal(app.editor.text, '1');
});

test('Enter, a digit and shift+tab approve no plan before it was on the screen, nor in the moment after', async () => {
  for (const k of ['\r', '1', '\x1b[Z']) {
    const { app, keys, ask, shown, screen } = mkPlan(), r = ask();
    app.prompt.seen = 0; keys(k); assert.equal(await settled(r), 'open', 'not drawn yet');
    screen(); keys(k); assert.equal(await settled(r), 'open', 'just drawn');
    shown(); keys(k); assert.equal(await settled(r), 'allow');
  }
});

test('text that arrives in one read approves no plan', async () => {
  for (const [first, text, draft, field, sel] of [['', '1.2 is', '1.2 is', '', 0], ['', '1 2', '1 2', '', 0], ['', '12', '', '', 0], ['', '1 ', '', '', 0], ['', '1a', '', '1a', 2], ['', 'ab', '', 'ab', 2],
    ['\x1b[B', '1.2 is', '', '1.2 is', 2], ['\x1b[B', '12', '', '', 1], ['x', '1.2 is', '', 'x1.2 is', 2]]) {
    const { app, keys, ask, shown } = mkPlan(), r = ask();
    shown(); keys(first); keys(text);
    assert.equal(await settled(r), 'open', text);
    assert.deepEqual([app.editor.text, app.prompt.field.text, app.prompt.sel, app.prompt.held], [draft, field, sel, !!draft], text);
  }
});

test('a plan prompt under a screen, in the queue and at /clear', async () => {
  const { app, keys, ask, shown, says, bash } = mkPlan();
  keys('dra'); const r = ask(), b = bash(), plan = app.prompt;
  keys(CTRL.u); app.workflows.open(); app.draw(); assert.notEqual(app.prompt, plan);
  app.prompt = null; app.draw(); assert.equal(app.prompt, plan, 'it comes back before the one that waits');
  app.prompt.held = false; shown(); assert.ok(says('Ready to code?'));
  keys('1'); assert.equal(await settled(r), 'allow'); assert.equal(await settled(b), 'open');
  assert.ok(says('touch late.txt')); app.prompt.shown = 1; keys('1'); assert.equal(await settled(b), 'allow');
  keys('more'); ask(); assert.ok(app.prompt.held); app.start(); assert.equal(app.prompt, null); assert.equal(app.editor.text, 'more');
});

// Pasted text and images, queued prompts and coloured words in the input, as captured from
// Claude Code 2.1.354 on the fake API in a private tmux (test/parity/driver.py):
// src/pastes.js, src/queue.js, src/keywords.js.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { Editor } from '../src/editor.js';
import { parseKeys } from '../src/keys.js';
import { clipboardImage, clipboardText, imagePaths, tagged, untagged } from '../src/pastes.js';
import { prepare } from '../src/queue.js';
import { mentions } from '../src/keywords.js';
import { strip } from '../src/ansi.js';
import { Attached } from '../src/attached.js';
import { JsonlTail } from '../src/jsonl.js';

const home = fs.mkdtempSync(path.join(os.tmpdir(), 'tui-inputbox-'));
process.env.CLAUDE_CONFIG_DIR = path.join(home, 'cfg');
process.env.CLAUDE_TUI_ENGINE = '/bin/true';
fs.mkdirSync(process.env.CLAUDE_CONFIG_DIR);
test.after(() => fs.rmSync(home, { recursive: true, force: true }));
const { App } = await import('../src/app.js');
const { appendHistory, loadHistory, transcriptPath } = await import('../src/settings.js');

const lines = (n, w = 'line') => Array.from({ length: n }, (_, i) => `${w} ${i}`).join('\n');
const PNG = Buffer.from('89504e470d0a1a0a0000', 'hex');
const [LEFT, RIGHT, UP, BS, UNDO, ESC] = ['\x1b[D', '\x1b[C', '\x1b[A', '\x7f', '\x1f', '\x1b'];
const press = (e, s) => { for (const k of parseKeys(s)) e.key(k); return e.text.slice(0, e.pos) + '|' + e.text.slice(e.pos); };
const flat = c => (typeof c === 'string' ? c : c.map(b => b.text ?? 'IMAGE').join('|'));
const settled = async app => { for (let i = 0; i < 5; i++) { await app.queue.work; await new Promise(r => setImmediate(r)); } };

// An app whose engine is a list: sent, what was given to it; waiting, what it has not read.
function makeApp() {
  const cwd = fs.mkdtempSync(path.join(home, 'p-'));
  const app = new App({ cwd, fullscreen: true, stdout: { columns: 120, rows: 35, write() {} }, stdin: {}, threadModel: { poll() {} } });
  app.render = () => {}; app.statusLine = ['STATUS'];
  app.sent = []; app.waiting = new Set(); app.flags = []; app.interrupts = 0; app.asked = [];
  const life = (uuid, state) => app.onMessage({ type: 'command_lifecycle', command_uuid: uuid, state });
  app.engine = {
    send: (c, extra = {}) => { app.sent.push({ text: flat(c), ...extra }); if (app.queue.items.some(x => x.uuid && x.uuid === extra.uuid)) { app.waiting.add(extra.uuid); life(extra.uuid, 'queued'); } },
    q: { interrupt: async () => { app.interrupts++; }, request: async r => { app.asked.push(r); }, cancelAsyncMessage: async u => app.waiting.delete(u), applyFlagSettings: async f => { app.flags.push(f); } },
  };
  app.reads = () => { for (const u of [...app.waiting]) { app.waiting.delete(u); life(u, 'started'); } };
  app.keys = s => { for (const k of parseKeys(s)) app.onKey(k); };
  app.say = t => { app.keys(t); app.keys('\r'); };
  app.rows = () => { const { body, foot } = app.frame(120, 35, Date.now()); return [...body, ...foot].map(l => strip(l).trimEnd()); };
  app.chat = () => app.lines.flatMap(l => l.render(120)).map(l => strip(l).trimEnd());
  return app;
}

test('a paste of more than 800 characters or two line ends is folded; the same again writes it out', () => {
  const got = s => { const e = new Editor(); e.paste(s); return e.text; };
  assert.equal(got(lines(30)), '[Pasted text #1 +29 lines]');
  assert.equal(got('a\nb\nc'), 'a\nb\nc'); assert.equal(got('a\nb\nc\n'), '[Pasted text #1 +3 lines]');
  assert.equal(got('x'.repeat(800)).length, 800); assert.equal(got('x'.repeat(801)), '[Pasted text #1]');
  assert.equal(got('a\r\nb\tc\x1b[31m!'), 'a\nb    c!');
  const e = new Editor(), [a, b] = [lines(5, 'a'), lines(5, 'b')];
  e.paste(a); e.insert(' and '); e.paste(a); assert.equal(e.text, a + ' and ');
  e.clear(); e.paste(a); e.paste(b); e.paste(a);
  assert.equal(e.text, '[Pasted text #2 +4 lines][Pasted text #3 +4 lines][Pasted text #4 +4 lines]', 'only the latest one is written out');
});

test('a chip is one character to the keys, and undo brings it back', () => {
  const e = new Editor(); e.insert('ab '); e.paste(lines(5)); e.insert(' c');
  const chip = '[Pasted text #1 +4 lines]';
  assert.equal(press(e, LEFT + LEFT), `ab ${chip}| c`); assert.equal(press(e, LEFT), `ab |${chip} c`); assert.equal(press(e, RIGHT), `ab ${chip}| c`);
  assert.equal(press(e, BS), 'ab | c'); assert.equal(press(e, UNDO), `ab ${chip}| c`);
  assert.equal(prepare(e).text, `ab ${tagged(lines(5), ' ')} c`, 'with its text');
  assert.equal(press(e, '\x17'), 'ab | c', 'ctrl+w');
  const one = new Editor(); one.paste(lines(5));
  assert.equal(press(one, BS), '|'); assert.equal(press(one, UNDO), `${chip}|`, 'deleted right after the paste');
  const typed = new Editor(); typed.insert('see [Image #9]'); assert.equal(press(typed, BS), 'see |');
});

test('what the model reads: tags around a folded paste, blanks in front kept, those behind cut', () => {
  const e = new Editor(), body = lines(5); e.insert('look:'); e.paste(body); e.insert('tail  ');
  const p = prepare(e), id = /id="(\w{4})"/.exec(p.text)[1];
  assert.equal(p.text, `look:\n\n<pasted_content id="${id}">\n${body}\n</pasted_content id="${id}">\n\ntail`);
  assert.equal(p.shown, `look:\n${body}\ntail`); assert.equal(untagged(p.text), p.shown);
  const plain = new Editor(); plain.insert('   padded  '); assert.equal(prepare(plain).text, '   padded');
  plain.set(''); plain.paste('a\nb'); assert.equal(prepare(plain).text, 'a\nb', 'a short one has no tags');
});

test('the history keeps pastes, long ones in paste-cache, and gives them back under new numbers', () => {
  const cwd = '/work', long = 'é'.repeat(1500), e = new Editor();
  e.save = (t, items) => appendHistory(cwd, t, 's', items);
  e.paste(lines(5)); e.paste(long); e.insert('[Image #7]'); e.commit();
  const row = JSON.parse(fs.readFileSync(path.join(process.env.CLAUDE_CONFIG_DIR, 'history.jsonl'), 'utf8').trim().split('\n').at(-1));
  assert.equal(row.display, '[Pasted text #1 +4 lines][Pasted text #2][Image #7]');
  assert.deepEqual(row.pastedContents[1], { id: 1, type: 'text', content: lines(5) });
  assert.match(row.pastedContents[2].contentHash, /^[0-9a-f]{16}$/); assert.equal(row.pastedContents[2].content, undefined);
  const later = new Editor(loadHistory(cwd)); later.paste(lines(9)); later.clear();
  press(later, UP);
  assert.equal(later.text, '[Pasted text #2 +4 lines][Pasted text #3][Image #7]');
  assert.equal(later.pastes.written(later.text), lines(5) + long + '[Image #7]');
});

test('images: paths alone in a paste, and the clipboard', () => {
  const a = path.join(home, 'a one.png'), b = path.join(home, 'b.jpg');
  fs.writeFileSync(a, PNG); fs.writeFileSync(b, PNG);
  assert.deepEqual(imagePaths(a.replaceAll(' ', '\\ ')), [a]); assert.deepEqual(imagePaths(`'${a}'`), [a]);
  assert.deepEqual(imagePaths(`${a.replaceAll(' ', '\\ ')} ${b}`), [a, b]); assert.deepEqual(imagePaths(`${b}\n${b}`), [b, b]);
  for (const s of ['./b.jpg', 'see ' + b, b + '.none', '/no/such.png']) assert.equal(imagePaths(s), null, s);
  const e = new Editor(); e.paste(`${b} ${b}`); assert.equal(e.text, '[Image #1] [Image #2]');
  assert.deepEqual(prepare(e).images.map(i => [i.id, i.mime]), [['1', 'image/jpeg'], ['2', 'image/jpeg']]);
  const calls = [], run = out => (cmd, args) => { calls.push([cmd, ...args].join(' ')); return cmd === 'wl-paste' ? out : null; };
  assert.equal(clipboardImage(run(PNG)).data, PNG.toString('base64')); assert.equal(clipboardImage(run(Buffer.from('plain text'))), null);
  calls.length = 0;
  assert.equal(clipboardText(false, run(Buffer.from('é'))), 'é'); assert.equal(clipboardText(true, run(Buffer.from('x'))), 'x'); assert.equal(clipboardText(false, run(PNG)), '');
  assert.deepEqual(calls.slice(0, 2), ['wl-paste --no-newline', 'wl-paste --primary --no-newline']);
});

test('a blank parts an image from what is typed or pasted behind it', () => {
  const b = path.join(home, 'c.png'); fs.writeFileSync(b, PNG);
  const after = f => { const e = new Editor(); e.paste(b); f(e); return e.text.replace('[Image #1]', 'I'); };
  for (const [s, want] of [['abc', 'I abc'], [' x', 'I x'], ['(', 'I ('], ['}', 'I }'], ['é', 'I é'], [',', 'I,'], ['?', 'I?'], [')', 'I)'], [']', 'I]'], [';', 'I;']]) {
    assert.equal(after(e => press(e, s)), want, 'typed ' + s); assert.equal(after(e => e.paste(s)), want, 'pasted ' + s);
  }
  assert.equal(after(() => {}), 'I', 'none while it is the last');
  assert.equal(after(e => press(e, LEFT + RIGHT + 'a')), 'I a'); assert.equal(after(e => press(e, LEFT + 'a')), 'aI'); assert.equal(after(e => press(e, 'a' + UNDO)), 'I');
  assert.equal(after(e => press(e, '\n')), 'I\n'); assert.equal(after(e => e.paste(b)), 'I [Image #2]'); assert.equal(after(e => e.paste(lines(5))), 'I [Pasted text #2 +4 lines]');
  const mid = new Editor(); press(mid, 'this'); mid.paste(b); assert.equal(mid.text, 'this[Image #1]');
  const long = new Editor(); long.paste(lines(5)); press(long, 'z'); assert.equal(long.text, '[Pasted text #1 +4 lines]z');
  const typed = new Editor(); press(typed, '[Image #9]a'); assert.equal(typed.text, '[Image #9]a', 'no image behind it');
});

test('a queued prompt goes to the engine once and into the chat when it is read', () => {
  const app = makeApp(); app.say('first'); app.say('second'); app.say('third');
  assert.deepEqual(app.sent.map(x => x.text), ['first', 'second', 'third']);
  const foot = app.rows(), at = foot.indexOf('❯ second');
  assert.deepEqual(foot.slice(at, at + 4), ['❯ second', '', '❯ third', '  ⎿  Queued · ctrl+x ctrl+s to send now']);
  assert.ok(foot.includes('❯ Press up to edit queued messages'));
  assert.ok(!app.chat().includes('❯ second')); assert.ok(!app.editor.history.includes('second'));
  app.reads();
  assert.ok(app.chat().includes('❯ second')); assert.equal(app.editor.history.at(-1), 'third');
  assert.equal(app.queue.items.length, 0); assert.equal(app.sent.length, 3);
});

test('Up takes the queue back; deleted there it is never sent', async () => {
  const app = makeApp(); app.say('first'); app.say('two'); app.keys(`\x1b[200~${lines(5)}\x1b[201~\r`); app.keys('draft');
  app.keys(UP); app.keys('!'); await settled(app);
  assert.equal(app.editor.text, 'two\n[Pasted text #1 +4 lines]\ndraft!', 'keys pressed meanwhile come after');
  assert.equal(app.waiting.size, 0); assert.equal(app.queue.items.length, 0);
  app.editor.clear(); app.reads();
  assert.ok(!app.chat().includes('❯ two'));
  // One the engine has begun to read stays out of the input.
  app.say('late'); app.waiting.clear(); app.keys(UP); await settled(app);
  assert.equal(app.editor.text, ''); assert.equal(app.queue.items.length, 1);
});

test('Up: a /command with arguments ends the walk, ! commands come alone', async () => {
  const app = makeApp(); app.say('first'); for (const t of ['one', '/ping arg', 'two', '!ls']) app.say(t);
  app.keys(UP); await settled(app); assert.equal(app.editor.text, 'two');
  app.editor.set(''); app.keys(UP); await settled(app); assert.equal(app.editor.text, 'one\n/ping arg');
  app.editor.set(''); app.keys(UP); await settled(app); assert.equal(app.editor.text, '!ls');
});

test('a ! command waits for the end of the turn, and what came after it waits for the command', async () => {
  const app = makeApp(), ran = []; let done;
  app.runBash = c => { ran.push(c); return new Promise(r => { done = r; }); };
  app.say('first'); app.say('!echo a'); app.say('after');
  assert.deepEqual(app.sent.map(x => x.text), ['first']);
  app.queue.next(); assert.deepEqual(ran, [], 'still busy');
  app.busy = false; app.queue.next(); assert.deepEqual(ran, ['echo a']); assert.equal(app.sent.length, 1);
  done(); await settled(app); assert.deepEqual(app.sent.map(x => x.text), ['first', 'after']);
});

test('ctrl+x ctrl+s sends the queue and the draft as one, at once', async () => {
  const app = makeApp(); app.say('first'); app.say('one'); app.keys('two'); app.keys('\x18\x13'); await settled(app);
  assert.equal(app.editor.text, '');
  assert.deepEqual([app.sent.at(-1).text, app.sent.at(-1).priority], ['one\n|two', 'now']); assert.equal(app.waiting.size, 1);
  app.reads(); assert.equal(app.queue.items.length, 0);
  assert.deepEqual(app.chat().filter(l => /^❯ (one|two)$/.test(l)), ['❯ one', '❯ two']);
});

test('Escape before any reply puts the prompt back, unless something else was typed', () => {
  const app = makeApp(); app.keys(`look \x1b[200~${lines(5)}\x1b[201~\r`); app.keys(ESC);
  assert.equal(app.interrupts, 1); assert.equal(app.editor.text, 'look [Pasted text #2 +4 lines]'); assert.ok(!app.chat().some(l => l.startsWith('❯ look')));
  assert.equal(app.editor.pastes.written(app.editor.text), 'look ' + lines(5));
  const other = makeApp(); other.say('first'); other.say('second'); other.keys(ESC);
  assert.equal(other.editor.text, ''); assert.ok(other.chat().includes('❯ first'));
});

test('the prompt Escape puts back leaves the conversation, and keeps its image number', () => {
  const b = path.join(home, 'd.png'); fs.writeFileSync(b, PNG);
  const app = makeApp(); app.pendingBash = app.engineContext = '<bash-input>ls</bash-input>';
  app.keys(`\x1b[200~${b}\x1b[201~`); app.keys('see\r'); app.keys(ESC);
  assert.equal(app.editor.text, '[Image #1] see'); assert.equal(prepare(app.editor).images.length, 1);
  assert.deepEqual(app.asked, [{ subtype: 'rewind_conversation', target_message_uuid: app.sent[0].uuid, if_unanswered: true }]);
  app.onMessage({ type: 'result', subtype: 'error_during_execution', terminal_reason: 'aborted_streaming' });
  app.keys('\r'); assert.match(app.sent.at(-1).text, /^<bash-input>ls<\/bash-input>\n\[Image #1\] see\|IMAGE$/, 'what the ! command left goes along again');
});

test('/compact that Escape takes back leaves no trace; the keys wait until it is gone', async () => {
  const app = makeApp(); app.sessionId = 's-compact'; app.say('/compact'); const { uuid } = app.sent[0];
  const file = transcriptPath(app.cwd, app.sessionId); fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, [{ type: 'user', uuid: 'note', message: { content: '<local-command-caveat>x</local-command-caveat>' } },
    { type: 'user', uuid, parentUuid: 'note', message: { content: '<command-name>/compact</command-name>' } }].map(e => JSON.stringify(e) + '\n').join(''));
  let refused = 0;
  app.engine.q.request = async r => { app.asked.push(r.target_message_uuid); return { response: { rewound: refused++ > 0 } }; }; // the turn is still ending
  app.keys(ESC); app.keys('all of it');
  assert.equal(app.editor.text, '/compact '); assert.deepEqual(app.asked, []);
  app.onMessage({ type: 'assistant', message: { content: [{ type: 'text', text: 'Compaction canceled.' }] } });
  app.onMessage({ type: 'result', subtype: 'success' });
  await app.queue.work;
  assert.deepEqual(app.asked, [uuid, uuid, 'note']); assert.equal(app.editor.text, '/compact all of it');
  assert.ok(!app.chat().some(l => /ompact/.test(l)));
});

// Another engine in place of this one, as start() makes it.
const restartable = app => {
  const { engine } = app; engine.close = () => { engine.ended = true; app.waiting.clear(); };
  app.start = () => { app.busy = false; app.engine = { ...engine, ended: false }; app.started = (app.started || 0) + 1; };
  app.ends = () => { app.onMessage({ type: 'result', subtype: 'success' }); };
  return app;
};

test('/clear and /resume wait until what was sent before them is read', async () => {
  for (const cmd of ['/clear', '/resume']) {
    const app = restartable(makeApp()), pickers = []; app.resumePicker = kept => pickers.push(kept);
    app.say('first'); app.say('stuck'); app.say(cmd); app.say('after');
    assert.deepEqual(app.sent.map(x => x.text), ['first', 'stuck'], cmd); assert.equal(app.started, undefined);
    assert.ok(app.rows().includes('❯ ' + cmd));
    app.reads(); app.ends();
    if (cmd === '/resume') { assert.equal(app.sent.length, 2, 'the picker is open'); assert.equal(pickers.length, 1); pickers[0](); } else assert.equal(app.started, 1);
    assert.equal(app.sent.at(-1).text, 'after'); app.reads(); assert.equal(app.queue.items.length, 0);
  }
});

test('a prompt the closed engine had not read goes to the next one', async () => {
  const app = restartable(makeApp()); app.say('first'); app.say('stuck'); app.send('own', {});
  const dir = path.join(process.env.CLAUDE_CONFIG_DIR, 'projects', app.cwd.replace(/[^a-zA-Z0-9]/g, '-')); fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, '11111111-1111-4111-8111-111111111111.jsonl'), JSON.stringify({ type: 'user', message: { role: 'user', content: 'old one' }, uuid: 'u', timestamp: new Date().toISOString() }) + '\n');
  app.resumePicker(); app.keys('\r');
  assert.equal(app.started, 1); assert.deepEqual(app.sent.map(x => x.text), ['first', 'stuck', 'own', 'stuck']);
  assert.equal(app.waiting.size, 1); app.reads(); assert.equal(app.queue.items.length, 0); assert.ok(app.chat().includes('❯ stuck'));
});

test('a plan accepted with clear context is read before what was queued, and the old engine reads no more', async () => {
  const app = restartable(makeApp()), log = [], { q } = app.engine, close = app.engine.close;
  Object.assign(app.engine, { close: () => { log.push('close'); close(); }, q: { ...q, cancelAsyncMessage: async u => { log.push(app.sent.find(x => x.uuid === u).text); return true; }, interrupt: async () => { log.push('interrupt'); } } });
  app.settings = { ...app.settings, showClearContextOnPlanAccept: true };
  app.say('x'); app.say('QPLAN');
  app.askPermission('ExitPlanMode', { plan: '# The plan' }, { toolUseID: 'e' });
  app.prompt.seen = 1; app.keys('1');
  assert.equal(app.started, 1); assert.deepEqual(log, ['QPLAN', 'interrupt', 'close'], 'taken back and stopped before it is closed');
  const [plan, queued, ...rest] = app.sent.slice(2).map(x => x.text);
  assert.match(plan, /^Implement the following plan:\n\n# The plan/); assert.equal(queued, 'QPLAN'); assert.deepEqual(rest, []);
  app.ends(); app.reads(); assert.equal(app.queue.items.length, 0); assert.equal(app.chat().filter(l => l === '❯ QPLAN').length, 1);
});

test('when the engine ends, Up still takes the queue back', async () => {
  const app = makeApp(); app.start(); app.say('first'); app.say('stuck'); // /bin/true: it ends at once
  for (let i = 0; i < 100 && !app.engine.ended; i++) await new Promise(r => setTimeout(r, 50));
  assert.ok(app.engine.ended); assert.equal(app.busy, false);
  app.keys(UP); await settled(app);
  assert.equal(app.editor.text, 'stuck'); assert.equal(app.queue.items.length, 0);
});

test('shift, ctrl or alt with Up do nothing on an empty input', () => {
  const app = makeApp(); app.editor.history.push('old');
  for (const k of ['\x1b[1;2A', '\x1b[1;5A', '\x1b[1;3A']) { app.keys(k); assert.equal(app.editor.text, '', JSON.stringify(k)); }
  app.say('first'); app.say('second'); app.keys('\x1b[1;5A'); assert.equal(app.queue.taking, null); assert.equal(app.editor.text, '');
});

test('which spellings of ultracode count', () => {
  for (const t of ['Ultracode it', 'ultracode.', '#ultracode', '@a.py ultracode', '! ultracode']) assert.equal(mentions(t, 'ultracode').length, 1, t);
  assert.equal(mentions('ultracode ultracode', 'ultracode').length, 2);
  for (const t of ['xultracode', 'ultracode-x', '`ultracode` x', '"ultracode"', 'a/ultracode', 'ultracode/x', 'what is ultracode?', '<ultracode>', '/ping ultracode']) assert.deepEqual(mentions(t, 'ultracode'), [], t);
});

test('what cannot be seen is taken out of a folded paste too; one that reorders is shown again', async () => {
  const app = makeApp(), five = s => Array(5).fill(s).join('\n'), paste = s => app.keys(`\x1b[200~${s}\x1b[201~`);
  paste(five('a\u200bb')); app.keys('\r'); await settled(app);
  assert.equal(app.sent.length, 1); assert.ok(app.sent[0].text.includes(five('ab')));
  app.busy = false; paste(five('a\u202eb')); app.keys('\r'); assert.equal(app.sent.length, 1); assert.equal(app.editor.text, '[Pasted text #2 +4 lines]');
  app.keys('\r'); assert.equal(app.sent.length, 2); assert.ok(app.sent[1].text.includes(five('ab')));
});

test('ctrl+r looks through folded pastes and shows them; one taken from it is whole again', () => {
  const app = makeApp(), items = s => ({ 1: { type: 'text', content: s } }), chip = '[Pasted text #1 +4 lines]';
  app.search = { all: [{ display: chip, items: items('needle\nhay'), timestamp: 0 }, { display: chip, items: items('other\ntext'), timestamp: 0 }], q: 'needle', sel: 0, scope: 'everywhere' };
  assert.equal(app.searchMatches().length, 1); assert.ok(app.searchFooter(120, 35).map(strip).some(l => l.includes('│ needle')));
  app.search.q = 'pasted'; assert.equal(app.searchMatches().length, 2, 'the same chip, two texts');
  app.search.q = 'needle'; app.onSearchKey({ name: 'return' });
  assert.equal(app.editor.pastes.written(app.editor.text), 'needle\nhay');
});

test('two prompts that waited and are read as one message: each has its own files under it, once', async () => {
  const file = path.join(home, 'waited.jsonl'), at = (name, type = 'file') => ({ type: 'attachment', attachment: { type, displayPath: name, content: { type: 'text', file: { numLines: 2 } } } });
  fs.writeFileSync(file, 'old\n');
  const a = new Attached(() => file, (f, keep) => new JsonlTail(f, { keep })), one = { render: () => ['one'] }, two = { render: () => ['two'] }, since = a.here();
  fs.appendFileSync(file, [{ type: 'user', message: { content: [{ type: 'text', text: 'one @b.txt\n' }, { type: 'text', text: 'two @a.py' }] } }, at('b.txt'), at('a.py')].map(e => JSON.stringify(e) + '\n').join(''));
  a.watch(one, 'one @b.txt', since); a.watch(two, 'two @a.py', since);
  await Promise.all([a.check(() => {}), a.check(() => {}), a.check(() => {})]);
  const rows = x => x.render(120).map(l => strip(l).replace(/\s+/g, ' ').trim());
  assert.deepEqual([rows(one), rows(two)], [['one', '⎿ Read b.txt (2 lines)'], ['two', '⎿ Read a.py (2 lines)']]); assert.equal(a.open.length, 0);
});

test('an unknown command typed while Claude works is answered after the turn, and holds nothing up', async () => {
  const app = makeApp(); app.menu.ready = Promise.resolve(); app.menu.loaded = true;
  app.say('go'); app.say('/zzznope foo'); app.say('one');
  assert.deepEqual(app.sent.map(x => x.text), ['go', 'one']); assert.ok(!app.chat().join('\n').includes('Unknown command'));
  app.reads(); app.keys('draft'); app.busy = false; app.queue.next();
  assert.ok(app.chat().includes('∷ Unknown command: /zzznope')); assert.equal(app.queue.items.length, 0); assert.equal(app.editor.text, 'draft');
});

test('the words are coloured and named above the input; alt+w switches ultracode off for one prompt', async () => {
  const app = makeApp(); app.commands = [{ name: '/ping', aliases: [], find: 'say ping' }];
  const above = () => strip(app.drafts.line(120) || '').trim(), box = () => app.frame(120, 35, Date.now()).foot.join('\n');
  app.keys('ultrathink'); assert.equal(above(), 'Deeper reasoning requested for this turn');
  assert.ok(box().includes('\x1b[38;5;210mu\x1b[39m\x1b[38;5;216ml'));
  app.keys(' ultracode do /ping'); assert.equal(above(), 'Dynamic workflow requested for this turn · alt+w to ignore');
  assert.ok(box().includes('\x1b[38;5;147multracode\x1b[39m do \x1b[38;5;153m/ping'));
  app.keys('\x1bw'); assert.equal(above(), 'Ultracode keyword ignored for this prompt · alt+w to undo'); assert.ok(!box().includes('\x1b[38;5;147m'));
  app.keys('\r'); await settled(app);
  assert.deepEqual(app.flags, [{ workflowKeywordTriggerEnabled: false }]); assert.equal(app.sent.length, 1);
  app.say('plain'); assert.deepEqual(app.flags.at(-1), { workflowKeywordTriggerEnabled: null });
});

test('a suggestion: Tab or Right takes it, Enter does not send it', () => {
  const app = makeApp(), suggest = () => app.onMessage({ type: 'prompt_suggestion', suggestion: 'run the tests' });
  suggest(); assert.ok(app.rows().includes('❯ run the tests'));
  app.keys('\r'); assert.equal(app.sent.length, 0);
  for (const k of ['\t', RIGHT]) { app.editor.clear(); app.keys(k); assert.equal(app.editor.text, 'run the tests'); }
  app.keys('\r'); assert.equal(app.suggested, '', 'gone with the next turn');
});

test('shell input scrolled out of its first row still shows the !', () => {
  const app = makeApp(); app.editor.insert('!' + lines(30, 'l'));
  const foot = app.rows(), top = foot.findIndex(l => /↑ \d+ more/.test(l));
  assert.match(foot[top + 1], /^! l \d+$/); assert.match(foot[top + 2], /^ {2}l \d+$/);
});

test('"paste again to expand" stands in the mode row for eight seconds', () => {
  const app = makeApp(); app.keys(`\x1b[200~${lines(5)}\x1b[201~`);
  assert.ok(app.rows().includes('  paste again to expand'));
  app.editor.pastes.hint -= 8000; assert.ok(!app.rows().includes('  paste again to expand'));
});

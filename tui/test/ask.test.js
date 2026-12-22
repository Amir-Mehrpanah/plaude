// AskUserQuestion against captures of Claude Code 2.1.354 (test/parity, x:ask and x:asklong).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

process.env.CLAUDE_CONFIG_DIR = fs.mkdtempSync(path.join(os.tmpdir(), 'ask-'));
process.env.CLAUDE_TUI_ENGINE = '/bin/true';
process.env.VISUAL = 'code';

const { strip } = await import('../src/ansi.js');
const { parseKeys } = await import('../src/keys.js');
const { askScreen, askKey, askResult, renderAsk, askLines, rememberAsk, refusal } = await import('../src/ask.js');
const { threadLines } = await import('../src/tabs.js');
const { replaySteps } = await import('../src/replay.js');
const { App } = await import('../src/app.js');
const { editText, editorCommand } = await import('../src/extedit.js');
const { TextField } = await import('../src/textfield.js');

const COLOUR = { question: 'Which colour do you like?', header: 'Colour', multiSelect: false, options: [{ label: 'Red', description: 'A warm colour' }, { label: 'Blue', description: 'A cool colour' }] };
const FRUITS = { question: 'Which fruits?', header: 'Fruits', multiSelect: true, options: [{ label: 'Apple', description: 'Crisp' }, { label: 'Pear', description: 'Soft' }, { label: 'Plum', description: 'Tart' }] };
const [LEFT, RIGHT, UP, DOWN] = ['\x1b[D', '\x1b[C', '\x1b[A', '\x1b[B'];
const plain = ls => ls.map(l => strip(l).trimEnd());

function open(...questions) {
  const p = askScreen({ questions });
  let last;
  return { p, keys: s => { for (const k of parseKeys(s)) last = askKey(p, k) || last; return last; },
    show: (cols = 120) => plain(renderAsk(p, cols)).slice(1), result: () => askResult(p) };
}

test('two questions: the captured pages, typed text, several answers, the review', () => {
  const { keys, show, result } = open(COLOUR, FRUITS);
  assert.deepEqual(show(), ['  Ask  Colour   Fruits   Submit', '', '  Which colour do you like?', '  ❯ 1. Red', '       A warm colour',
    '    2. Blue', '       A cool colour', '    3. Type something else', '', '  ↑/↓ to navigate · ←/→ to switch · enter to select · esc to cancel']);
  keys(DOWN + DOWN + 'my own colour');
  assert.deepEqual(show().slice(5), ['    2. Blue', '       A cool colour', '  ❯ 3. my own colour', '', '  ↑/↓ to navigate · enter to submit · ctrl+g to edit in VS Code · esc to cancel'].slice(0));
  keys('\r ' + DOWN + ' ');
  assert.deepEqual(show(), ['  Ask  Colour ✔   Fruits ✔   Submit', '', '  Which fruits?', '    1. [✔] Apple', '           Crisp', '  ❯ 2. [✔] Pear', '           Soft',
    '    3. [ ] Plum', '           Tart', '    4. [ ] Type something else', '       Next', '', '  ↑/↓ to navigate · ←/→ to switch · space to toggle · esc to cancel']);
  keys('\t');
  assert.deepEqual(show(), ['  Ask  Colour ✔   Fruits ✔   Submit', '', '  Colour:  my own colour', '  Fruits:  Apple, Pear', '', '  ❯ 1. Submit answers', '    2. Cancel', '',
    '  ↑/↓ to navigate · ←/→ to switch · enter to select · esc to cancel', '', '', '', ''], 'it keeps the height it had');
  assert.equal(keys('\r').type, 'submit');
  assert.deepEqual(result().answers, { 'Which colour do you like?': 'my own colour', 'Which fruits?': 'Apple, Pear' });
  assert.equal(result().annotations, undefined);
});

test('answers: one string per question, commas and quotes quoted, a note beside an option', () => {
  let a = open(COLOUR, FRUITS);
  for (const s of ['3', 'a note' + UP + '\r', '1', '4', 'kiwi, "lime"\r\r']) a.keys(s); // read as they are typed
  assert.deepEqual(a.show().slice(2, 5), ['  Colour:  Blue', '           Note: a note', '  Fruits:  Apple, "kiwi, \\"lime\\""']);
  assert.deepEqual(a.result().annotations, { 'Which colour do you like?': { notes: 'a note' } });
  a = open(COLOUR, FRUITS);
  a.keys('1' + RIGHT);
  assert.deepEqual(a.show().slice(2, 4), ['  Colour:  Red', '  Fruits:  Not answered']);
  assert.deepEqual(a.result().answers, { 'Which colour do you like?': 'Red' });
});

test('keys: text goes to the field from anywhere, arrows there move the cursor, the ends hold', () => {
  const a = open(COLOUR, FRUITS);
  a.keys('ab' + LEFT + 'c' + RIGHT + RIGHT + '\t'); assert.equal(a.p.tab, 0); assert.equal(a.p.qs[0].field.text, 'acb');
  a.keys(DOWN); assert.equal(a.p.qs[0].row, 2, 'no way down from the last row');
  a.keys(UP + UP + UP); assert.equal(a.p.qs[0].row, 2, 'up from the first');
  a.keys('\x03'); assert.equal(a.p.qs[0].field.text, '', 'ctrl+c clears the text first');
  a.keys(UP + LEFT); assert.equal(a.p.tab, 0);
  a.keys(RIGHT + '4' + DOWN); assert.deepEqual([a.p.qs[1].other, a.p.qs[1].row], [true, 1], 'a digit toggles without moving');
  a.keys(RIGHT + RIGHT); assert.equal(a.p.tab, 2); assert.equal(a.show()[3], '  Fruits:  Not answered', 'checked, but nothing typed');
});

test('one question: no tabs; an option submits at once, several need the button', () => {
  const a = open(COLOUR);
  assert.equal(a.show()[0], '  Ask · Colour'); assert.equal(a.keys('\r').type, 'submit');
  const b = open(FRUITS);
  assert.equal(b.keys(RIGHT + '\r'), undefined, 'nothing picked: the review page asks');
  assert.equal(b.show()[7], '  ↑/↓ to navigate · ← to go back · enter to select · esc to cancel');
  assert.equal(b.keys(LEFT + ' ' + RIGHT + '\r').type, 'submit');
});

test('ctrl+c twice, or escape, cancels', () => {
  const { p, show } = open(COLOUR), c = { name: 'c', ctrl: true };
  assert.equal(askKey(p, c), undefined); assert.equal(show().at(-1), '  ctrl+c again to cancel');
  assert.equal(askKey(p, c, Date.now() + 2000), undefined, 'too late');
  assert.equal(askKey(p, c, Date.now() + 2100).type, 'cancel');
  assert.equal(askKey(p, { name: 'escape' }).type, 'cancel');
});

test('narrow: long questions get a bar, tabs and answers wrap, the hint loses its start', () => {
  const long = { ...COLOUR, header: 'First', question: 'First: which of these long alternatives fits the project best, given all that was said before?' };
  const { show } = open(long, { ...FRUITS, header: 'Second one' }, { ...COLOUR, header: 'Third choice' }, { ...COLOUR, header: 'Fourth' });
  assert.deepEqual(show(45), ['  Ask  First   Second one   Third choice', '   Fourth   Submit', '', '  │ First: which of these long alternatives', '  │ fits the project best, given all that',
    '  │ was said before?', '  ❯ 1. Red', '       A warm colour', '    2. Blue', '       A cool colour', '    3. Type something else', '', '  enter to select · esc to cancel']);
});

test('narrow review: an answer that would get less than 20 columns goes under its name', () => {
  const a = open({ ...COLOUR, header: 'Third choice' }, FRUITS);
  a.keys('typed text of some length, typed text\r' + RIGHT);
  assert.deepEqual(a.show(39).slice(3, 6), ['  Third choice:  typed text of some', '                 length, typed text', '  Fruits:        Not answered']);
  assert.deepEqual(a.show(38).slice(3, 7), ['  Third choice:', '  typed text of some length, typed', '  text', '  Fruits:        Not answered']);
});

test('narrow: "Type something else" goes on under itself', () => {
  const rows = cols => { const l = open(COLOUR).show(cols); return l.slice(l.findIndex(x => x.includes('3. Type')), l.lastIndexOf('')); };
  assert.deepEqual(rows(30), ['    3. Type something else']);
  assert.deepEqual(rows(24), ['    3. Type something', '       else']);
  assert.deepEqual(rows(20), ['    3. Type', '       something', '       else']);
});

const DONE = { questions: [COLOUR, FRUITS], answers: { [COLOUR.question]: 'Red', [FRUITS.question]: 'Apple, Pear' }, annotations: { [COLOUR.question]: { notes: 'n' } } };
const ANSWERED = ['', '● Answered Claude\'s questions:', '  ⎿ \u00a0· Which colour do you like? → Red · note: n', '     · Which fruits? → Apple, Pear'];
const DECLINED = ['', '● Declined to answer Claude\'s questions:', '  ⎿ \u00a0· Which colour do you like? (Red / Blue)', '     · Which fruits? (Apple / Pear / Plum)'];

test('the chat, a thread tab and a resumed conversation list the answers', () => {
  const use = { type: 'tool_use', id: 'q1', name: 'AskUserQuestion', input: { questions: [COLOUR, FRUITS] } };
  const entries = [{ uuid: 'u', type: 'user', message: { content: 'x' } }, { type: 'assistant', message: { content: [use] } },
    { type: 'user', message: { content: [{ type: 'tool_result', tool_use_id: 'q1', content: 'ok' }] }, toolUseResult: DONE }];
  const view = { transcript: 't', turns: [{ uuid: 'u' }], threads: { 1: { turns: ['u'], agents: [] } } };
  assert.deepEqual(plain(threadLines(view, 1, 80, () => entries)).slice(2), ANSWERED);
  assert.equal(replaySteps(entries).at(-1).message.tool_use_result, DONE);
  rememberAsk({ ...use, id: 'q2' });
  assert.deepEqual(plain(askLines({ tool_use_id: 'q2', is_error: true, content: 'The user doesn\'t want' })(80)), DECLINED);
  assert.deepEqual(askLines({ tool_use_id: 'q2' }, { answers: {} })(80), [], 'nothing answered, nothing shown');
  assert.equal(askLines({ tool_use_id: 'other' }), null);
});

function app() {
  const out = { columns: 120, rows: 40, data: '', write(s) { this.data += s; } };
  const a = new App({ cwd: process.env.CLAUDE_CONFIG_DIR, fullscreen: true, stdout: out, stdin: {}, threadModel: { poll() {} } });
  a.render = () => a.draw();
  a.engine = { send() {}, q: {} };
  const ask = (...questions) => a.askPermission('AskUserQuestion', { questions }, {});
  const mouse = (b, text) => { const y = a._prev.findIndex(l => strip(l).includes(text)); const x = strip(a._prev[y]).indexOf(text) + 2;
    for (const k of parseKeys(`\x1b[<${b};${x};${y + 1}M` + (b ? '' : `\x1b[<0;${x};${y + 1}m`))) a.onKey(k); };
  return { a, out, ask, mouse, keys: s => { for (const k of parseKeys(s)) a.onKey(k); }, screen: () => plain(a._prev) };
}

test('App: hover lights an answer, clicks answer, switch and submit', async () => {
  const { a, ask, mouse } = app();
  const r = ask(COLOUR, FRUITS);
  mouse(35, '2. Blue');
  assert.ok(a._prev.find(l => l.includes('Blue')).includes('\x1b[48;5;236m'));
  mouse(0, 'A cool colour'); assert.equal(a.prompt.tab, 0, 'one answer: only the label is clickable');
  mouse(0, '2. Blue'); assert.equal(a.prompt.tab, 1);
  mouse(0, 'Tart'); mouse(0, '1. [ ] Apple'); mouse(0, 'Submit'); mouse(0, '1. Submit answers');
  assert.deepEqual((await r).updatedInput.answers, { [COLOUR.question]: 'Blue', [FRUITS.question]: 'Apple, Plum' });
});

test('App: the tab under the mouse is underlined, also when active and after a switch', () => {
  const { a, ask, mouse, keys } = app();
  ask(COLOUR, FRUITS);
  const tabs = () => a._prev.find(l => strip(l).startsWith('  Ask'));
  mouse(0, 'Fruits'); mouse(35, 'Fruits');
  assert.ok(tabs().includes('\x1b[1;4;7m Fruits '));
  keys(LEFT); assert.ok(tabs().includes('\x1b[4m Fruits ')); assert.ok(tabs().includes('\x1b[1;7m Colour '));
  mouse(35, 'Fruits'); keys(RIGHT); assert.ok(tabs().includes('\x1b[1;4;7m Fruits '), 'the click and the key keep it');
  mouse(35, 'Pear'); assert.ok(tabs().includes('\x1b[1;7m Fruits '));
  keys(LEFT); assert.equal(a.prompt.hover, null, 'an answer of the other page is not under the mouse');
});

test('App: no working spinner while a question is open, in ctrl+o and with a held draft neither', () => {
  const { a, ask, keys, screen } = app();
  const spins = () => { a.draw(); return screen().some(l => l.includes(`${a.verb}… (`)); };
  a.busy = true; a.turnStart = Date.now(); a.verb = 'Testing';
  assert.ok(spins());
  a.editor.set('draft'); ask(COLOUR); assert.ok(!spins(), 'held');
  keys('\x15'); a.prompt.free = 1; assert.ok(!spins());
  assert.deepEqual(plain(a.spinnerLines(Date.now())), [''], 'one blank row stays above the question');
  a.transcriptMode = true; assert.ok(!spins(), 'ctrl+o');
  assert.match(screen().at(-1), /^  dialog waiting · Showing detailed transcript .* \? for shortcuts$/, 'no room for "verbose": left out, not cut'); a.transcriptMode = false;
  keys('1'); assert.equal(a.prompt, null); assert.ok(spins(), 'back once it is answered');
});

test('ctrl+g: one newline at the end of the file is the editor\'s, more are the user\'s', () => {
  const edited = end => editText('text', (cmd, args) => fs.appendFileSync(args.at(-1), end));
  for (const [end, back] of [['', 'text'], [' e\n', 'text e'], [' e  \n', 'text e  '], [' e\r\n', 'text e'], ['\n\n \n', 'text\n\n '],
    [' a\r\nb\r\n', 'text a\r\nb'], [' e\n\n', 'text e\n\n'], [' e\n\n\n', 'text e\n\n\n'], [' e\r\n\r\n', 'text e\r\n\r\n']]) assert.equal(edited(end), back);
  assert.equal(editText('', (cmd, args) => fs.appendFileSync(args.at(-1), '\n')), '');
});

test('ctrl+g: a blank $VISUAL counts as none', () => {
  const { VISUAL, EDITOR } = process.env;
  try {
    process.env.VISUAL = ' '; process.env.EDITOR = ' nano ';
    assert.deepEqual(editorCommand(), { cmd: 'nano', args: [], name: 'nano' });
    process.env.EDITOR = ' '; assert.ok(editorCommand().cmd);
  } finally { process.env.VISUAL = VISUAL; if (EDITOR === undefined) delete process.env.EDITOR; else process.env.EDITOR = EDITOR; }
});

test('App: declining gives the typed text back to the input; previews are turned down', async () => {
  const { a, ask, keys } = app();
  const r = ask(COLOUR, FRUITS);
  keys('own\rkiwi'); a.prompt.act({ type: 'cancel' });
  assert.equal((await r).behavior, 'deny'); assert.match((await r).message, /^The user doesn't want to proceed/);
  assert.equal(a.editor.text, 'own\nkiwi');
  const shown = { ...COLOUR, options: [{ label: 'L', description: 'l', preview: '+--+' }, COLOUR.options[0]] };
  assert.equal((await ask(shown)).message, refusal({ questions: [shown] })); assert.equal(a.prompt, null);
});

test('App: a draft in the input keeps the keys until it is gone', () => {
  const { a, ask, keys, screen } = app();
  a.editor.set('draft');
  ask(COLOUR);
  keys('1');
  assert.equal(a.editor.text, 'draft1'); assert.ok(a.prompt);
  assert.ok(screen().includes('  Send or clear your message to answer · ctrl+s to stash')); assert.ok(screen().includes('❯ draft1'));
  keys('\x15'); assert.ok(screen().includes('  You can answer in a moment'));
  a.prompt.free = 1; a.draw();
  assert.ok(screen().includes('  ❯ 1. Red')); assert.ok(!screen().some(l => l.startsWith('❯ ')));
});

test('App: ctrl+s at a waiting question is the input\'s own stash, which stays when it closes', () => {
  const { a, ask, keys, screen } = app(), noted = t => screen().some(l => l.trim() === t);
  a.editor.set('draft'); ask(COLOUR);
  keys('\x13'); assert.equal(a.editor.text, ''); assert.ok(noted('draft stashed'));
  a.prompt.free = 1; a.draw(); keys('\x1b'); assert.equal(a.prompt, null);
  assert.equal(a.editor.text, ''); assert.ok(noted('draft stashed'));
  keys('\x13'); assert.equal(a.editor.text, 'draft');
});

test('ctrl+_ does not undo in a field of a prompt', () => {
  const f = new TextField(); for (const k of parseKeys('foo bar\x17\x1f')) f.key(k);
  assert.equal(f.text, 'foo '); f.key(parseKeys('\x19')[0]); assert.equal(f.text, 'foo bar');
});

test('App: a question waits for the prompt before it, and for a screen opened over it', async () => {
  const { a, ask, keys } = app();
  const bash = a.askPermission('Bash', { command: 'ls' }, {}), r = ask(COLOUR);
  assert.ok(!a.prompt.ask, 'the permission prompt stays');
  a.editor.set('draft');
  keys('1'); assert.equal((await bash).behavior, 'allow');
  assert.ok(a.prompt.ask); assert.ok(a.prompt.held, 'the draft counts when the question is shown');
  a.editor.clear(); a.workflows.open(); a.draw();
  assert.ok(!a.prompt.ask, 'the screen is on top');
  a.prompt.shut(); assert.ok(a.prompt.ask); assert.ok(!a.prompt.held);
  keys('2'); assert.deepEqual((await r).updatedInput.answers, { [COLOUR.question]: 'Blue' });
  assert.equal(a.prompt, null); assert.deepEqual(a.asks, []);
});

test('App: a question that is called off while it waits is not shown', () => {
  const { a } = app(), stop = new AbortController();
  a.askPermission('Bash', { command: 'ls' }, {});
  a.askPermission('AskUserQuestion', { questions: [COLOUR] }, { signal: stop.signal });
  assert.equal(a.asks.length, 1); stop.abort(); assert.deepEqual(a.asks, []);
  a.prompt.done(null); assert.equal(a.prompt, null);
});

test('App: a turn that ends in an error before any question still says so', () => {
  const { a } = app();
  a.onMessage({ type: 'result', subtype: 'error_during_execution', errors: ['Real trouble'] });
  assert.match(plain(a.lines.flatMap(l => l.render(80))).join('\n'), /● Real trouble/);
});

// Edits and Writes as stock 2.1.354 draws them: captures 53-edit, 54-write and the `diff`
// scenario of test/parity (2026-12-22). Colours are written <f174> (text), <b52> (behind),
// <2> (dim), <1> (bold), <0>/<39>/<49> (off).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'diff-'));
test.after(() => fs.rmSync(dir, { recursive: true, force: true }));
process.env.CLAUDE_CONFIG_DIR = path.join(dir, 'cfg');
process.env.CLAUDE_TUI_ENGINE = '/bin/true';
const { strip, width, marking, unmark } = await import('../src/ansi.js');
const { colours } = await import('../src/highlight.js');
const { patch, changedWords } = await import('../src/patch.js');
const { editPatch, editPrompt, patchRows, fileRows } = await import('../src/diff.js');
const { threadLines } = await import('../src/tabs.js');
const { transcriptPath } = await import('../src/settings.js');
const { App } = await import('../src/app.js');

const LINK = /\x1b\]8;[^\x1b]*\x1b\\/g;
const codes = l => l.replace(LINK, '').replace(/\x1b\[38;5;(\d+)m/g, '<f$1>').replace(/\x1b\[48;5;(\d+)m/g, '<b$1>').replace(/\x1b\[(\d*)m/g, '<$1>').replace(/ {4,}(?=<39><49>)/, '…');
const plain = ls => ls.map(l => strip(l).replaceAll('\u00a0', ' ').trimEnd());
const file = (name, text) => { const f = path.join(dir, name); fs.writeFileSync(f, text); return f; };
const mk = (cols = 80, rows = 24) => new App({ cwd: dir, stdout: { write() {}, columns: cols, rows }, stdin: {}, fullscreen: true });
const chat = (app, verbose, cols = 80) => plain(app.lines.flatMap(l => l.render(cols, verbose)));
let n = 0;
const call = (name, input) => ({ type: 'assistant', uuid: 'a' + ++n, cwd: dir, message: { content: [{ type: 'tool_use', id: 't' + n, name, input }] } });
const outcome = (result, content = 'ok', is_error = false) => ({ type: 'user', uuid: 'u' + n, cwd: dir, tool_use_result: result, message: { content: [{ type: 'tool_result', tool_use_id: 't' + n, content, is_error }] } });
const REJECT = "The user doesn't want to proceed with this tool use. The tool use was rejected (eg. if it was a file edit, the new_string was NOT written to the file).";
const PY = 'def f():\n    # note\n    return 2\n\n\ndef g():\n    return f()\n';
const EDIT = { old_string: '    return 2', new_string: '    x = 3\n    return x' };
const v = k => Array.from({ length: k }, (_, i) => `v${i} = ${i}\n`).join('');
const HUNK = [{ oldStart: 1, oldLines: 6, newStart: 1, newLines: 7, lines: [' def f():', '     # note', '-    return 2', '+    x = 3', '+    return x', ' ', ' ', ' def g():'] }];
const open = async (app, name, input) => { const p = app.askPermission(name, input, { suggestions: [{ type: 'setMode' }] }); return { p, rows: cols => app.prompt.render(cols) }; };

test('the prompt of an edit: 53-edit-perm, colours included', async () => {
  const f = file('a.py', PY), app = mk(), { rows } = await open(app, 'Edit', { file_path: f, ...EDIT }), all = rows(120).map(codes);
  assert.deepEqual(all.slice(1, 4), [' <1><f153>Edit file<0>', ' <f248>a.py<39>', '']);
  assert.equal(all[4], `<f239>${'╌'.repeat(120)}<39>`);
  assert.deepEqual(all.slice(5, 13), [
    '<2> 1 <0> <f81>def<39> <f148>f<39>():',
    '<2> 2 <0>     <f246># note<39>',
    '<f174><b52> 3 -<f231>    return 2…<39><49>',
    '<f114><b22> 3 +<f231>    x = <f189>3<f231>…<39><49>',
    '<f114><b22> 4 +<f231>    <f218>return<f231> x…<39><49>',
    '<2> 5 <0> ', '<2> 6 <0> ', '<2> 7 <0> <f81>def<39> <f148>g<39>():']);
  assert.deepEqual(plain(rows(120)).slice(13, 16), ['╌'.repeat(120), '', ' Do you want to make this edit to a.py?']);
  assert.ok(rows(120).slice(5, 13).every(l => width(l) <= 120));
});

test('the result of an edit: 53-edit; ctrl+o has the whole path', () => {
  const app = mk(), f = path.join(dir, 'a.py');
  app.onMessage(call('Edit', { file_path: f, ...EDIT }));
  assert.match(codes(app.lines[0].render(120)[1]), /^<f248>●<39> <1>Update<0>\(a\.py\)$/);
  app.onMessage(outcome({ filePath: f, structuredPatch: HUNK }));
  const [title, body] = app.lines.map(l => l.render(120));
  assert.match(codes(title[1]), /^<f114>●/);
  assert.ok(title[1].includes(`file://${f}`));
  assert.equal(codes(body[0]).replace('\u00a0', ' '), '<f248>  ⎿  <39>Added <1>2<0> lines, removed <1>1<0> line');
  assert.equal(codes(body[3]), '     <f174><b52> 3 -<f231>    return 2…<39><49>');
  assert.equal(width(body[3]), 113);
  assert.ok(chat(app, true)[1].includes(`Update(${f})`) || chat(app, true).join('').includes(f));
  app.onMessage(call('Edit', { file_path: path.join(dir, 'new.md'), old_string: '', new_string: 'x' }));
  assert.match(strip(app.lines.at(-1).render(80)[1]), /^● Create\(new\.md\)/);
});

test('a new file: the prompt, the first 10 lines after it, all in ctrl+o; refused: 54-write', async () => {
  const f = path.join(dir, 'new.py'), text = v(20), app = mk();
  const { rows, p } = await open(app, 'Write', { file_path: f, content: text }), all = rows(120);
  assert.deepEqual(plain(all).slice(1, 3), [' Create file', ' new.py']);
  assert.equal(codes(all[5]), ' <2>  1 <0>v0 = <f141>0<39>');
  assert.equal(codes(all[24]), ' <2> 20 <0>v19 = <f141>19<39>');
  assert.equal(plain(all)[27], ' Do you want to create new.py?');
  app.prompt.done(null); await p;
  app.onMessage(call('Write', { file_path: f, content: text })); app.onMessage(outcome({ type: 'create', filePath: f, content: text, structuredPatch: [] }));
  assert.deepEqual(chat(app).slice(2, 4), ['  ⎿  Wrote 20 lines to new.py', '       1 v0 = 0']);
  assert.deepEqual(chat(app).slice(-2), ['      10 v9 = 9', '     … +10 lines']);
  assert.equal(chat(app, true, 200).at(-1), '      20 v19 = 19');
  const no = mk();
  no.onMessage(call('Write', { file_path: f, content: text })); no.onMessage(outcome('User rejected tool use', REJECT, true));
  assert.match(codes(no.lines[0].render(120)[1]), /^<f211>●/);
  assert.equal(codes(no.lines[1].render(120)[0]).replace('\u00a0', ' '), '<f248>  ⎿  <39><1>Rejected<0><f248> write to <39><f248><1>new.py<0><39>');
  assert.equal(chat(no).at(-1), '     … +10 lines');
  assert.doesNotMatch(chat(no).join('\n'), /Interrupted|STOP/);
  assert.deepEqual(plain(fileRows('', f, 40)), [' 1 (No content)']);
});

test('writing over a file asks so, and shows each change with "..." between', async () => {
  const lines = Array.from({ length: 130 }, (_, i) => `line ${i + 1}\n`), f = file('m.txt', lines.join(''));
  const next = [...lines]; next[4] = 'five\n'; next[97] = 'ninety eight\n'; next.splice(60, 2);
  const { rows } = await open(mk(), 'Write', { file_path: f, content: next.join('') }), all = plain(rows(120));
  assert.equal(all[1], ' Overwrite file');
  assert.deepEqual(all.slice(5, 14), ['  2  line 2', '  3  line 3', '  4  line 4', '  5 -line 5', '  5 +five', '  6  line 6', '  7  line 7', '  8  line 8', ' ...']);
  assert.deepEqual(all.slice(23, 31), ['   93  line 95', '   94  line 96', '   95  line 97', '   98 -line 98', '   96 +ninety eight', '   97  line 99', '   98  line 100', '   99  line 101']);
  assert.ok(all.includes(' Do you want to overwrite m.txt?'));
});

test('replace_all shows the first place, says how many there are, and offers only a one-time Yes', async () => {
  const f = file('long.txt', Array.from({ length: 130 }, (_, i) => (i % 40 === 4 ? `line ${i + 1} has foo in it\n` : `line ${i + 1}\n`)).join(''));
  const app = mk(120, 50), input = { file_path: f, old_string: 'foo', new_string: 'bar baz', replace_all: true };
  const { p, rows } = await open(app, 'Edit', input), all = rows(120);
  assert.equal(codes(all[9]), '<f114><b22> 5 +<f231>line 5 has <b28>bar<b22> <b28>baz <b22>in it…<39><49>');
  assert.equal(plain(all)[15], " The diff doesn't show all of what this edit changes: 4 places in the file.");
  assert.match(plain(all).at(-1), /One-time Yes only: places not shown · esc to cancel/);
  app.onKey({ seq: '2' });
  assert.ok(app.prompt, 'the option that allows more than is shown does nothing');
  app.onKey({ seq: '1' });
  assert.deepEqual(await p, { behavior: 'allow', updatedInput: input });
  const two = file('two.txt', 'a foo\nb\nc foo\nd\n');
  assert.equal(editPatch({ ...input, file_path: two }, dir).places, 0, 'both are shown');
});

test('a file that changed, vanished or never was: the texts of the call', () => {
  const input = { file_path: file('van.py', 'other\n'), old_string: 'x = 1', new_string: 'x = 9' };
  const want = ['-x = 1', '\\ No newline at end of file', '+x = 9', '\\ No newline at end of file'];
  assert.deepEqual(editPatch(input, dir).hunks[0].lines, want);
  fs.unlinkSync(input.file_path);
  assert.deepEqual(editPatch(input, dir).hunks[0].lines, want);
  assert.equal(editPrompt('Edit', { file_path: dir, old_string: 'a', new_string: 'b' }, dir).partial, false);
  assert.ok(editPrompt('Write', { file_path: dir, content: 'a' }, dir).head.flatMap(h => h(40)).length);
  assert.ok(editPrompt('Edit', {}, dir).head.flatMap(h => h(40)).length);
});

test('what the engine does to the texts: quotes, line ends, a line taken out', () => {
  const q = file('q.txt', 'one\r\nsay “hi”\r\nend\r\n');
  assert.deepEqual(editPatch({ file_path: q, old_string: 'say "hi"', new_string: 'bye' }, dir).hunks[0].lines, [' one', '-say “hi”', '+bye', ' end']);
  assert.deepEqual(editPatch({ file_path: q, old_string: 'one', new_string: '' }, dir).hunks[0].lines, ['-one', ' say “hi”', ' end']);
  const last = file('last.txt', 'a\nb'); // no line end at the end
  assert.deepEqual(editPatch({ file_path: last, old_string: 'b', new_string: 'c' }, dir).hunks[0].lines, [' a', '-b', '\\ No newline at end of file', '+c', '\\ No newline at end of file']);
});

test('a 2000-line write is drawn quickly and the options stay on the screen', async () => {
  const f = path.join(dir, 'big.py');
  for (const fullscreen of [true, false]) {
    let screen = '';
    const app = new App({ cwd: dir, stdout: { write: s => { screen += s; }, columns: 100, rows: 50 }, stdin: {}, fullscreen });
    await open(app, 'Write', { file_path: f, content: v(2000) });
    const t0 = performance.now(); app.draw(); app.draw();
    assert.ok(performance.now() - t0 < 1500);
    const seen = strip(screen);
    for (const s of ['1. Yes', '3. No', '↑ 1963 more lines', '2000 v1999']) assert.ok(seen.includes(s), `${s} ${fullscreen}`);
    assert.ok(!seen.includes(' v0 = 0'));
  }
  const over = file('over.txt', Array.from({ length: 4000 }, (_, i) => `old ${i}\n`).join('')), t0 = performance.now();
  editPrompt('Write', { file_path: over, content: v(4000) }, dir).head.flatMap(h => h(100));
  assert.ok(performance.now() - t0 < 3000, 'nothing in common');
});

test('long lines, tabs, wide characters and control characters', () => {
  const hunk = (...lines) => [{ oldStart: 1, oldLines: 1, newStart: 1, newLines: 1, lines }];
  assert.deepEqual(plain(patchRows(hunk('-x = 1', "+x = 'value value value value value'"), 'n.py', 32, { indent: 5 })),
    ['      1 -x = 1', "      1 +x = 'value value value value", "        + value'"]);
  assert.deepEqual(plain(patchRows(hunk(' a\tb', '+  q\tr'), 'x', 32, { indent: 5 })), ['      1  a       b', '      2 +  q     r']);
  assert.deepEqual(plain(patchRows(hunk(' a\tb', '+\tq\tr'), 'x', 32, { tabs: 1 })), [' 1  a      b', ' 2 +  q    r']);
  for (const w of [1, 4, 5, 12]) for (const l of patchRows(hunk('+日本語 テキスト 👍 é'), 'x', w)) assert.ok(width(l) <= Math.max(w, 6), `${w}: ${strip(l)}`);
  const [esc] = patchRows(hunk('+a\x1b[2Jb\x07\r'), 'x', 40);
  assert.ok(strip(esc).includes('a\ufffd[2Jb\ufffd\ufffd'));
  // Copying leaves the numbers and signs out, and joins what was wrapped.
  const marked = marking(() => patchRows(hunk('+abcdefgh'), 'x', 8));
  assert.match(marked[1], /\x1b\]7771;1\x07.*\+\x1b\]7771;0\x07\x1b\]7770;0\x07/);
  assert.equal(strip(unmark(marked[0])), ' 1 +abcd');
});

test('errors in stock\'s words; an unchanged file has no line under "⎿"', () => {
  for (const [name, text, want] of [
    ['Edit', '<tool_use_error>String to replace not found in file.\nString: q</tool_use_error>', "Couldn't edit file"],
    ['Edit', '<tool_use_error>File does not exist. Note: x</tool_use_error>', 'File not found'],
    ['Write', '<tool_use_error>x is a directory</tool_use_error>', "Couldn't write file"],
    ['Edit', 'String not found in file. Failed to apply edit.', 'Error: String not found in file. Failed to apply edit.']]) {
    const app = mk();
    app.onMessage(call(name, { file_path: path.join(dir, 'e.txt'), old_string: 'q', new_string: 'r', content: 'c' })); app.onMessage(outcome('Error', text, true));
    assert.equal(chat(app).at(-1), '  ⎿  ' + want);
    assert.match(codes(app.lines[1].render(80)[0]), /<f211>/);
  }
  const app = mk();
  app.onMessage(call('Edit', { file_path: 'e', old_string: 'q', new_string: 'r' })); app.onMessage(outcome('Error', '<tool_use_error>One\nTwo</tool_use_error>', true));
  assert.deepEqual(chat(app, true).slice(-2), ['  ⎿  Error: One', '     Two']);
  const same = mk();
  same.onMessage(call('Write', { file_path: 'e', content: 'q' })); same.onMessage(outcome({ type: 'update', structuredPatch: [] }));
  assert.equal(chat(same).at(-1), '  ⎿');
  const old = mk(); // a transcript without the engine's record of the edit
  old.onMessage(call('Edit', { file_path: 'e', old_string: 'q', new_string: 'r' })); old.onMessage(outcome(undefined, 'The file e has been updated.'));
  assert.equal(chat(old).at(-1), '  ⎿  The file e has been updated.');
});

test('the same after resume, in a thread and in an agent\'s transcript', async () => {
  const f = path.join(dir, 'a.py'), ts = i => new Date(1e12 + i * 1000).toISOString();
  const user = { type: 'user', uuid: 'q1', cwd: dir, timestamp: ts(0), message: { content: 'go' } };
  const a = call('Edit', { file_path: f, ...EDIT }), { tool_use_result: toolUseResult, ...r } = outcome({ filePath: f, structuredPatch: HUNK });
  const entries = [user, { ...a, timestamp: ts(1) }, { ...r, toolUseResult, timestamp: ts(2) }];
  const live = mk(); live.onMessage(a); live.onMessage({ ...r, uuid: 'other', tool_use_result: toolUseResult });
  const want = chat(live);
  assert.ok(want.includes('      3 +    x = 3'));
  const t = transcriptPath(dir, 's1');
  fs.mkdirSync(path.dirname(t), { recursive: true }); fs.writeFileSync(t, entries.map(e => JSON.stringify(e)).join('\n') + '\n');
  const app = mk(); app.replay('s1');
  assert.deepEqual(chat(app).slice(-want.length), want);
  const view = { transcript: 'main', turns: [{ uuid: 'q1', thread: 1 }], threads: { 1: { turns: ['q1'], agents: [] } } };
  assert.deepEqual(plain(threadLines(view, 1, 80, () => entries)).slice(-want.length), want);
  const withAgent = { turns: [], threads: { 1: { turns: [], agents: [{ name: 'worker', transcript: 'a' }] } } };
  const agent = plain(threadLines(withAgent, 1, 80, () => entries.slice(1)));
  assert.deepEqual(agent, ['', '● worker › Update(a.py)', ...want.slice(2)]);
  app.agents.set('g', { id: 'g', status: 'completed', description: 'd', transcript: t, startTime: 0 }); app.viewing = 'g';
  app.agentView(80, 0);
  for (let i = 0; i < 100 && app.agentView(80, 0).length < want.length; i++) await new Promise(r => setTimeout(r, 10));
  const seen = app.agentView(80, 0);
  assert.deepEqual(plain(seen).slice(-want.length - 1), [...want, '']);
  assert.match(codes(seen[seen.length - want.length]), /^<f114>●/);
});

test('the shortest difference, with jsdiff\'s choices', () => {
  assert.deepEqual(patch('a\nb\n', 'a\nb\n'), []);
  assert.deepEqual(patch('', 'x\n'), [{ oldStart: 1, newStart: 1, lines: ['+x'], oldLines: 0, newLines: 1 }]);
  const five = Array.from({ length: 5000 }, (_, i) => `l${i}\n`), other = [...five]; other[2500] = 'new\n';
  assert.deepEqual(patch(five.join(''), other.join('')).map(h => [h.oldStart, h.oldLines, h.lines.length]), [[2498, 7, 8]]);
  assert.deepEqual(changedWords('foo(a, b.c);', 'foo(a, b.d, e);'), [['foo(a, b.', false], ['d, e', true], [');', false]]);
  assert.deepEqual(changedWords('zz1 yy xx ww', 'zz1 yy  xx vv ww'), [['zz1 yy', false], ['  ', true], ['xx ', false], ['vv ', true], ['ww', false]]);
  assert.equal(changedWords('x  y', 'x y'), null);
  assert.equal(changedWords('foo_bar baz', 'foo_qux baz'), null);
});

test('code colours per language', () => {
  const show = (l, f) => colours(l, f).map(([t, k]) => (k ? `${k}‹${t}›` : t)).join('');
  for (const [f, line, want] of [
    ['a.py', 'def f(a, b=1, *c: int) -> None:', 'S‹def› F‹f›(P‹a, b=›N‹1›P‹, *c: ›F‹int›) -> N‹None›:'],
    ['a.py', `raise ValueError(f"bad {a!r} it" + 'q')`, `K‹raise› ValueError(Q‹f"bad ›{a!r}Q‹ it"› + Q‹'q'›)`],
    ['a.js', 'const f = (x, y) => x + y; // c', 'S‹const› F‹f› = (P‹x, y›) => x + y; C‹// c›'],
    ['a.js', 'return `t ${c + 1} z`;', 'K‹return› Q‹`t ›${c + N‹1›}Q‹ z`›;'],
    ['a.ts', 'interface Q { b?: number[] }', 'S‹interface› Q { F‹b›?: F‹number›[] }'],
    ['a.json', '{ "n": -1.5, "t": true }', '{ F‹"n"›: N‹-1.5›, F‹"t"›: K‹true› }'],
    ['a.sh', 'if [ -f "$1" ]; then echo hi; fi', 'K‹if› [ -f Q‹"›$1Q‹"› ]; K‹then› F‹echo› hi; K‹fi›'],
    ['a.go', 'type T struct { A int }', 'S‹type› T S‹struct› { A F‹int› }'],
    ['a.css', 'a { margin: 0 auto; }', 'a { F‹margin›: N‹0› auto; }'],
    ['a.yaml', '- a: true', '- F‹a:› N‹true›'],
    ['a.txt', 'if true', 'if true']]) assert.equal(show(line, f), want);
  // Whatever the line, its text is unchanged and the colouring ends.
  for (const f of ['a.py', 'a.js', 'a.ts', 'a.json', 'a.sh', 'a.css', 'a.go', 'a.rs', 'a.c', 'a.java', 'a.yaml', 'a.toml', 'a.sql', 'a.html', 'Dockerfile', 'a.md'])
    for (const l of ['', '"', "'", '`${', "f'{", '((((', '/*', '<a b="', '@', '\\', '# x', 'def (', '${{}', 'é日本 = 👍', '"\\'.repeat(200), 'a('.repeat(500), 'x = '.repeat(400), '['.repeat(900)]) {
      const t0 = performance.now();
      assert.equal(colours(l, f).map(x => x[0]).join(''), l, `${f} ${l.slice(0, 20)}`);
      assert.ok(performance.now() - t0 < 300, `${f} ${l.slice(0, 20)} took ${performance.now() - t0}`);
    }
});

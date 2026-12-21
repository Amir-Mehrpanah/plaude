// Markdown in assistant text: against captures of Claude Code 2.1.354 drawing the
// same replies (docs/captures/md), and through each path that draws such text.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

process.env.CLAUDE_CONFIG_DIR = fs.mkdtempSync(path.join(os.tmpdir(), 'md-'));
process.env.CLAUDE_TUI_ENGINE = '/bin/true';
const { md } = await import('../src/md.js');
const { strip, width, truncate, pinned, wrap } = await import('../src/ansi.js');
const { App } = await import('../src/app.js');
const { threadLines } = await import('../src/tabs.js');

const USER = `It also changes three other things:
- **Reading older messages:** the view stays where you are when new output arrives. In a thread tab, a late entry can still shift it.
- **Sending a message:** this takes you back to the bottom.`;

// Lines -> per line [[char, style], ...]; the style carries over line ends, as tmux's captures do.
function cells(lines) {
  let st = {};
  return lines.map(l => {
    const out = [];
    for (const m of l.matchAll(/\x1b\[([\d;]*)m|\x1b\]8;[^;]*;([^\x1b]*)\x1b\\|([^\x1b])/gu)) {
      if (m[3] !== undefined) { out.push([m[3], (m[3] === ' ' ? '' : ['b', 'd', 'i', 'u', 'c', 'l'].map(k => st[k] || '').join('|'))]); continue; }
      if (m[2] !== undefined) { st = { ...st, l: m[2] }; continue; }
      const p = (m[1] || '0').split(';').map(Number);
      for (let i = 0; i < p.length; i++) {
        const v = p[i];
        if (v === 0) st = { l: st.l };
        else if (v === 38) { st = { ...st, c: p[i + 2] }; i += 2; } else if (v === 48) i += 2;
        else if (v === 1) st = { ...st, b: 'b' }; else if (v === 2) st = { ...st, d: 'd' }; else if (v === 3) st = { ...st, i: 'i' }; else if (v === 4) st = { ...st, u: 'u' };
        else if (v === 22) st = { ...st, b: '', d: '' }; else if (v === 23) st = { ...st, i: '' }; else if (v === 24) st = { ...st, u: '' };
        else if (v === 39) st = { ...st, c: '' }; else if (v >= 30 && v < 98 && v !== 49) st = { ...st, c: v };
      }
    }
    while (out.length && out.at(-1)[0] === ' ') out.pop();
    return out;
  });
}
const plain = (t, w) => md(t, w).map(strip);
const runs = (t, w = 200) => { // styled runs of the text, as "style:text"
  const out = [];
  for (const [ch, s] of cells(md(t, w)).flat()) if (s.replace(/\|/g, '')) { if (out.at(-1)?.[0] === s) out.at(-1)[1] += ch; else out.push([s, ch]); } else if (out.length) out.push(['', '']);
  return out.filter(x => x[0]).map(([s, x]) => `${s.replace(/\|/g, '')}:${x}`);
};

// Where we differ on purpose: syntax colours.
const OURS = [/^ {2}(const a = 1|function f\(x\)|ls -la|int a;)/];
for (const [n, w] of [[1, 80], [1, 44], [2, 80], [2, 44], [3, 80], [3, 44]]) test(`reply ${n} at ${w} columns is drawn as Claude Code draws it`, () => {
  const dir = new URL('../docs/captures/md/', import.meta.url);
  const real = cells(fs.readFileSync(new URL(`real-${n}-${w}.ansi`, dir), 'utf8').split('\n')).map(l => l.slice(2));
  while (!real.at(-1).length) real.pop();
  const ours = cells(md(fs.readFileSync(new URL(`reply-${n}.md`, dir), 'utf8').trim(), w - 2));
  const text = l => '  ' + l.map(c => c[0]).join('');
  assert.equal(ours.length, real.length);
  ours.forEach((l, i) => {
    if (OURS.some(re => re.test(text(l)))) assert.equal(text(l).replace(/\s+/g, ' '), text(real[i]).replace(/\s+/g, ' '));
    else assert.deepEqual(l, real[i], `line ${i + 1}: ${text(l)}`);
  });
});

test('the reported text: bold labels in a list right after a paragraph, at any width', () => {
  assert.deepEqual(plain(USER, 78), [
    'It also changes three other things:',
    '- Reading older messages: the view stays where you are when new output',
    '  arrives. In a thread tab, a late entry can still shift it.',
    '- Sending a message: this takes you back to the bottom.']);
  for (const w of [8, 14, 20, 33, 60, 78, 118, 200]) {
    const ls = md(USER, w);
    assert.ok(!strip(ls.join('')).includes('*'), `no asterisks at ${w}`);
    for (const l of ls) assert.ok(width(l) <= w, `fits ${w}: ${strip(l)}`);
    const bold = cells(ls).flat().filter(c => c[1].startsWith('b')).map(c => c[0]).join('');
    assert.equal(bold, 'Readingoldermessages:Sendingamessage:', `bold at ${w}`);
  }
});

test('inline markup, and what only looks like it', () => {
  assert.deepEqual(runs('**b** *i* ***bi*** `c **x**`'), ['b:b', 'i:i', 'bi:bi', '153:c', '153:**x**']);
  assert.deepEqual(runs('***bold** it*'), ['bi:bold', 'i:it']);
  for (const t of ['snake_case_name _x', '2 * 3 * 4', 'a ** b ** c', '**open', '~~s~~', '#12 #no', '__', 'C:\\dir\\*x*', '[ref][r]', '`open'])
    assert.deepEqual([plain(t, 80), runs(t)], [[t], []], t);
  assert.deepEqual(plain('\\*a\\* ![alt](u.png) [m](mailto:a@b.c)', 80), ['*a* alt (u.png) m (a@b.c)']);
  assert.deepEqual(runs('[p](https://e.com/a_(b)) (see https://e.com/x_y_z).'), ['94https://e.com/a_(b):p', '94https://e.com/x_y_z:https://e.com/x_y_z']);
});

test('every line closes what it opens, wraps wide characters, and drops control codes', () => {
  const t = '**bold [a long link text](https://e.com) that `wraps some code` over** 日本語日本語日本語日本語 😀';
  for (const w of [2, 7, 12, 30]) for (const l of md(t, w)) {
    assert.ok(width(l) <= w);
    assert.equal(cells([l + '\x1b[7mZ'])[0].at(-1)[1], '|||||', JSON.stringify(l));
  }
  assert.deepEqual(plain('a\x1b[2Jb\x07c\r\nd', 80), ['abc', 'd']);
  assert.ok(truncate(md('[abcdefgh](https://e.com)', 80)[0], 4, '').endsWith('\x1b]8;;\x1b\\'));
});

test('blocks: list kinds, fences in items, unclosed fence, table without a blank line, empty input', () => {
  assert.deepEqual(plain('1. a\n1. b\n   - c\n\n     d\n2) x\n3. y', 40), ['1. a', '2. b', '   - c', '', '     d', '2. x', '3. y']);
  assert.deepEqual(plain('- a\n  ```sh\n  - x\n\n    **y**\n  ```\n- b', 40), ['- a', '- x', '', '  **y**', '- b']);
  assert.deepEqual(plain('```\n**x**\n\ny', 40), ['**x**', '', 'y']);
  assert.deepEqual(plain('T\n| a | b |\n|---|--:|\n| `x\\|y` | 1 |', 40), ['T', '', '┌─────┬─────┐', '│  a  │  b  │', '├─────┼─────┤', '│ x|y │   1 │', '└─────┴─────┘']);
  assert.deepEqual(plain('- - - - - - - **deep** x', 12).join(' ').match(/\w+/g), ['deep', 'x']);
  assert.deepEqual([md('', 10), md('-', 10), md('>', 10).map(strip), plain('```', 10)], [[], ['-'], [], []]);
});

// What Claude Code 2.1.354 draws for each of these, read off its screen.
test('a | in a code span stays in its table cell; a row too long leaves the table as text', () => {
  const H = '| N | T | D |\n|---|---|---|\n';
  const row = (t, i = 3) => plain(t, 58)[i];
  assert.equal(row(H + '| Pipe | `string | null` | the type |'), '│ Pipe │ string | null │ the type │');
  assert.deepEqual(runs(H + '| Pipe | `string | null` | the type |').slice(-3), ['153:string', '153:|', '153:null']);
  assert.equal(row('| a | b |\n|---|---|\n| `a | b` | c |'), '│ a | b │ c   │');
  assert.equal(row('| `a | b` | c |\n|---|---|\n| 1 | 2 |', 1), '│ a | b │  c  │');
  assert.equal(row(H + '| ``a | `b`` | c | d |'), '│ a | `b │ c   │ d   │');
  assert.equal(row('| a | b |\n|---|---|\n| `x | c |'), '│ `x  │ c   │');
  assert.deepEqual(plain('| a | b |\n|---|---|\n| a | **b** | c |\n| d | e |', 58), ['| a | b |', '|---|---|', '| a | b | c |', '| d | e |']);
  assert.equal(row('| a | b |\n|---|---|\n| 1 | 2 |  |'), '│ 1   │ 2   │');
  assert.deepEqual(plain('| a | b |\n|---|---|', 58), ['┌─────┬─────┐', '│  a  │  b  │', '├─────┼─────┤', '└─────┴─────┘']);
});

// Widths are written out here: measuring with width() would hide a mistake in it.
test('emoji take the columns a terminal gives them', () => {
  for (const s of ['✅', '❌', '⭐', '🟢', '🟡', '⚠️', '❤️', '✔️', '1️⃣', '🇺🇸', '👍🏽', '👨‍👩‍👧', '🫠', '日', '각']) assert.equal(width(s), 2, s);
  for (const s of ['⚠', '❤', '✓', '★', '─', '…', 'é', 'e\u0301', 'ｱ', '©', '1', '#']) assert.equal(width(s), 1, s);
  assert.deepEqual(plain('| N | T |\n|---|---|\n| ✅ | ok ⚠️ |\n| 🟢🟡 | ab |', 58).slice(3), ['│ ✅   │ ok ⚠️ │', '├──────┼───────┤', '│ 🟢🟡 │ ab    │', '└──────┴───────┘']);
  assert.deepEqual(plain('- ✅ aaaa bbbb ✅ cccc dddd ✅ eeee ffff ✅ gggg hhhh ✅ iiii jjjj kkkk', 58), ['- ✅ aaaa bbbb ✅ cccc dddd ✅ eeee ffff ✅ gggg hhhh ✅', '  iiii jjjj kkkk']);
  assert.deepEqual(plain('✅'.repeat(50), 58), ['✅'.repeat(29), '✅'.repeat(21)]);
  assert.deepEqual(plain('👨‍👩‍👧'.repeat(40), 58), ['👨‍👩‍👧'.repeat(29), '👨‍👩‍👧'.repeat(11)]);
  assert.equal(strip(truncate('👨‍👩‍👧✅✅', 5, '')), '👨‍👩‍👧✅');
  assert.deepEqual(wrap('✅'.repeat(5), 4), ['✅✅', '✅✅', '✅']);
  // Drawn 1 or 2 wide depending on the terminal: the cursor is put right after it.
  assert.equal(pinned('a \x1b[1m⚠️\x1b[22m b'), 'a \x1b[1m⚠️\x1b[5G\x1b[22m b');
  assert.equal(pinned('plain ─ é 日'), 'plain ─ é 日');
});

test('bold next to Chinese, Japanese and Korean text needs no space', () => {
  const bold = t => [plain(t, 80)[0], cells(md(t, 80))[0].filter(c => c[1].startsWith('b')).map(c => c[0]).join('')];
  for (const [t, want] of [['**중요:**이것은', '중요:'], ['**「重要」**です', '「重要」'], ['これは**「重要」**です。', '「重要」'], ['**重要。**abc', '重要。'], ['abc**「重要」**def', '「重要」'], ['**`c`**は', 'c'], ['**は：**x', 'は：'], ['***a:***は', 'a:']])
    assert.deepEqual(bold(t), [t.replace(/[*`]/g, ''), want], t);
  for (const t of ['**Note:**text', 'text**(a)**です', '**중요:**text', '*「重要」*です', '__「重要」__です', '**a:**é', '****「a」****は']) assert.deepEqual(bold(t), [t, ''], t);
});

test('code block names, HTML, e-mail links, tabs, indents and Windows paths', () => {
  for (const l of 'c++ c# f# fsharp proto bat cmd dos ps nix gradle postgresql ocaml vbnet matlab wasm lisp scheme apache dns JSON'.split(' ')) assert.deepEqual(plain('```' + l + '\nx\n```', 40), ['x'], l);
  assert.deepEqual(plain('``` js title="x"\na\n```\n```mermaid\nb\n```', 40), ['js title="x"', 'a', 'mermaid', 'b']);
  assert.deepEqual(plain('<div>\n**a**\n</div>\n\npara <b>\n<b>\n**b**\n\n<!-- x\n\n**c** -->\n**d**', 40), ['<div>', '**a**', '</div>', '', 'para <b>', '<b>', 'b', '', '<!-- x', '', '**c** -->', 'd']);
  assert.deepEqual(plain('<me@x.com> a&nbsp;b `&nbsp;`', 40), ['me@x.com a b &nbsp;']);
  assert.deepEqual(plain('para\n    in\n  two\n\n- item\n      more\n   y\n lazy', 40), ['para', '    in', '  two', '', '- item', '  more', '   y', '   lazy']);
  assert.deepEqual(plain('-\ta\n-\tb\n\nx\ty\n\n```\n\ta\nb\tc\n```', 40), ['-    a', '-    b', '', 'x       y', '', '        a', 'b       c']);
  assert.deepEqual(plain('C:\\dir\\* x\n\nC:\\\\dir\\\\\\* y\n\nC:\\a\\_b **C:\\a\\b**', 40), ['C:\\dir* x', '', 'C:\\dir\\* y', '', 'C:\\a\\_b C:\\a\\b']);
});

test('nested numbered lists count a. then i., and stop moving right in a narrow window', () => {
  assert.deepEqual(plain('1. a\n   1. b\n      4. c\n         1. d\n   2. e\n- x\n  27. y', 60), ['1. a', '   a. b', '      iv. c', '          1. d', '   b. e', '- x', '  aa. y']);
  assert.deepEqual(plain('1. a one two\n   1. b one two three four\n      1. c one two three four five', 18), ['1. a one two', '   a. b one two', '      three four', '    i.c one two', '      three four', '      five']);
});

test('lines break where Claude Code breaks them', () => {
  const a = 'a'.repeat(28), b = 'b'.repeat(28);
  assert.deepEqual(plain(`${a} ${b} cc`, 28), [a, '', b, 'cc']);
  assert.deepEqual(plain('- a one two three four five six seven eight nine ten', 22), ['- a one two three four', '  five six seven', '  eight nine ten']);
  assert.deepEqual(plain('| What it does | Name |\n|---|---|\n| Writes the result to a file | alpha beta gamma |', 22), ['What it does: Writes', 'the', '  result to a file', 'Name: alpha beta', '  gamma']);
});

test('nesting without end is drawn, not thrown', () => {
  for (const t of ['> '.repeat(1500) + 'x', '- '.repeat(5000) + 'x', Array.from({ length: 300 }, (_, i) => ' '.repeat(2 * i) + '- x').join('\n')]) assert.ok(strip(md(t, 80).join('')).includes('x'));
});

test('pathological input stays fast', () => {
  const t0 = Date.now();
  for (const t of ['*a '.repeat(4000), '['.repeat(4000), '['.repeat(20000) + '`', '`'.repeat(200) + ' `` ` '.repeat(1500), '> '.repeat(300) + 'x', '- '.repeat(300) + 'x', 'a' + ' '.repeat(20000) + 'b', '# ' + '# '.repeat(5000) + 'x', '('.repeat(3000), '[a](' + '('.repeat(3000), 'a/'.repeat(5000), '- '.repeat(5000)]) md(t, 78);
  assert.ok(Date.now() - t0 < 4000, `${Date.now() - t0} ms`);
});

test('main chat, ctrl+o transcript, thread tab and agent view all draw it', () => {
  const app = new App({ cwd: '/tmp', stdout: { write() {}, columns: 80, rows: 24, on() {} }, stdin: { on() {} }, fullscreen: true });
  app.render = () => {};
  const want = md(USER, 78).map((l, i) => (i ? '  ' : '● ') + l);
  const has = (body, name) => { const i = body.indexOf(want[0]); assert.deepEqual(body.slice(i, i + want.length), want, name); };
  app.onMessage({ type: 'assistant', message: { content: [{ type: 'text', text: USER }] } });
  has(app.frame(80, 24).body, 'main');
  app.transcriptMode = true; has(app.frame(80, 24).body, 'transcript'); app.transcriptMode = false;

  const say = { type: 'assistant', message: { content: [{ type: 'text', text: USER }] } };
  const view = { transcript: 'm', turns: [{ uuid: 'u' }], threads: { 1: { turns: ['u'], agents: [{ name: 'scout', transcript: 'a' }] } } };
  const body = threadLines(view, 1, 80, f => (f === 'm' ? [{ type: 'user', uuid: 'u', message: { content: 'q' } }, say] : [structuredClone(say)]));
  has(body, 'thread');
  const i = body.findIndex(l => strip(l) === '● scout › It also changes three other things:');
  assert.deepEqual(body.slice(i + 1, i + 4), want.slice(1), 'agent in thread');
});

test('agent view draws it', async () => {
  const { tail, chatEntry } = await import('../src/jsonl.js');
  const f = path.join(process.env.CLAUDE_CONFIG_DIR, 'agent-x.jsonl');
  fs.writeFileSync(f, JSON.stringify({ type: 'assistant', message: { content: [{ type: 'text', text: USER }] } }) + '\n');
  const app = new App({ cwd: '/tmp', stdout: { write() {}, columns: 80, rows: 24, on() {} }, stdin: { on() {} }, fullscreen: true });
  app.render = () => {};
  app.agents.set('x', { id: 'x', transcript: f, description: 'd', status: 'completed', startTime: 0, tokens: 0 });
  app.viewing = 'x';
  await tail(f, chatEntry).update();
  const body = app.agentView(80, 0);
  assert.ok(body.includes('  ' + md(USER, 78)[3]));
});

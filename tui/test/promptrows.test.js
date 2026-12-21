// Prompts show all of their text: what is approved is seen to its last character. The rows
// are stock 2.1.354's for the same command at 80 columns (parity reply x:bashwide), but
// for the blank at a break: stock starts the next row with it, here it ends the row before.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'promptrows-'));
test.after(() => fs.rmSync(dir, { recursive: true, force: true }));
process.env.CLAUDE_CONFIG_DIR = dir;
process.env.CLAUDE_TUI_ENGINE = '/bin/true';
const { strip, width, fit } = await import('../src/ansi.js');
const { projectDir, listSessions } = await import('../src/settings.js');
const { App } = await import('../src/app.js');

const mk = (columns = 80, more = {}) => {
  const app = new App({ cwd: dir, stdout: { write(s) { app.wrote = (app.wrote || '') + s; }, columns, rows: 40 }, stdin: {}, ...more });
  return app;
};
const rows = (app, cols = 80) => app.prompt.render(cols).map(strip);

test('a long command is shown whole, broken where stock breaks it', () => {
  const app = mk();
  app.askPermission('Bash', { command: 'touch ' + 'a'.repeat(100) + ' ' + 'word '.repeat(20) + '; rm -rf IMPORTANT\n\techo second', description: 'A long description '.repeat(8) + 'END' }, {});
  const got = rows(app).map(l => l.trimEnd());
  assert.deepEqual(got.slice(3, 7), [' │ touch ' + 'a'.repeat(70), ' │ ' + 'a'.repeat(30) + ' word'.repeat(9),
    ' │ word' + ' word'.repeat(10) + ' ; rm -rf IMPORTANT', ' │         echo second']);
  assert.deepEqual(got.slice(7, 10), [' │ A long description A long description A long description A long description', ' │ A long description A long description A long description A long description', ' │ END']);
});

test('no row of a prompt is wider than the screen, and none loses text', () => {
  const command = 'echo ' + 'a'.repeat(100) + ' ; rm -rf IMPORTANT', long = 'choice '.repeat(30) + 'END', deep = 'd'.repeat(150) + '/x.txt';
  for (const cols of [20, 41, 80]) {
    const joined = app => { const r = rows(app, cols); assert.ok(r.every(l => width(l) <= cols)); return r.join('').replace(/[\s│❯]/g, ''); };
    const bash = mk(cols);
    bash.askPermission('Bash', { command }, { suggestions: [{}] });
    assert.ok(joined(bash).includes(command.replaceAll(' ', '')));
    assert.ok(joined(bash).includes(`commandsin${dir}`.replaceAll(' ', '')), 'an option is whole too');
    const write = mk(cols);
    write.askPermission('Write', { file_path: path.join(dir, deep) }, {});
    assert.equal(joined(write).split('d'.repeat(150)).length, 2); assert.ok(joined(write).includes('createx.txt?'));
    const ask = mk(cols);
    ask.askPermission('AskUserQuestion', { questions: [{ question: long + '?', header: 'H', options: [{ label: long }, { label: '漢'.repeat(90) }] }] }, {});
    assert.equal(joined(ask).split(long.replaceAll(' ', '')).length, 3); assert.ok(joined(ask).includes('漢'.repeat(90)));
  }
});

test('further rows of an option stand under its label', () => {
  const app = mk(30);
  app.openPrompt(['H'], 'Q?', [{ label: 'one two three four five six seven' }, { label: 'b' }], () => {});
  assert.deepEqual(rows(app, 30).slice(3, 6).map(l => l.trimEnd()), [' ❯ 1. one two three four five', '      six seven', '   2. b']);
});

test('what is drawn on the screen has the end of the command', async () => {
  for (const fullscreen of [true, false]) {
    const app = mk(80, { fullscreen });
    app.askPermission('Bash', { command: 'echo ' + 'a'.repeat(100) + ' ; rm -rf IMPORTANT' }, {});
    await new Promise(r => setTimeout(r, 20));
    assert.match(strip(app.wrote), /; rm -rf IMPORTANT/);
  }
});

test('a row that does not fit is marked, unless only blanks are lost', () => {
  assert.equal(strip(fit('abcdef', 4)), 'abc…');
  assert.equal(strip(fit('abcd  ', 4)), 'abcd');
  assert.equal(fit('abcd', 4), 'abcd');
});

test('/resume: a long first prompt is one row, cut with a marker', () => {
  fs.mkdirSync(projectDir(dir), { recursive: true });
  const say = (id, content) => fs.writeFileSync(path.join(projectDir(dir), id + '.jsonl'), JSON.stringify({ type: 'user', message: { content } }) + '\n');
  say('s1', 'long prompt word '.repeat(7) + 'END'); say('s2', 'z'.repeat(3000));
  const first = id => listSessions(dir).find(s => s.id === id).first;
  assert.match(first('s1'), /END$/); assert.match(strip(first('s2')), /^z+…$/);
  const app = mk();
  app.resumePicker();
  const list = rows(app).slice(3, 5);
  for (const l of list) { assert.match(l, /…$/); assert.ok(width(l) <= 80); }
  assert.match(rows(app, 200).join('\n'), /word END/);
});

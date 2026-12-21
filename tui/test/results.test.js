// What a tool, a `!` command, an interruption and a compaction leave in the chat, in the
// words and rows of stock 2.1.354 (captures 16-interrupt, 57-err, 58-bang, 63-rejected).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'results-'));
test.after(() => fs.rmSync(dir, { recursive: true, force: true }));
process.env.CLAUDE_CONFIG_DIR = dir;
process.env.CLAUDE_TUI_ENGINE = '/bin/true';
const { strip, width } = await import('../src/ansi.js');
const { readResult, oneLine, shellOutput } = await import('../src/results.js');
const { threadLines } = await import('../src/tabs.js');
const { transcriptPath, projectDir } = await import('../src/settings.js');
const { App } = await import('../src/app.js');

const mk = () => new App({ cwd: dir, stdout: { write() {}, columns: 80, rows: 24 }, stdin: {} });
const chat = (app, verbose) => app.lines.flatMap(l => l.render(80, verbose)).map(l => strip(l).replaceAll('\u00a0', ' ').trimEnd());
let n = 0;
const call = (name, input, id = 't' + ++n) => ({ type: 'assistant', uuid: 'a' + id, message: { content: [{ type: 'tool_use', id, name, input }] } });
const outcome = (content, is_error, id = 't' + n) => ({ type: 'user', uuid: 'u' + id, message: { content: [{ type: 'tool_result', tool_use_id: id, content, is_error }] } });
const REJECT = "The user doesn't want to proceed with this tool use. The tool use was rejected (eg. if it was a file edit, the new_string was NOT written to the file). STOP what you are doing and wait for the user to tell you how to proceed.";
const STOP = REJECT + ' Correction to the text above: this call was stopped while running, not refused before it ran.';
const cut = { type: 'user', message: { content: [{ type: 'text', text: '[Request interrupted by user]' }] } };
const aborted = { type: 'result', subtype: 'error_during_execution', terminal_reason: 'aborted_streaming', errors: ['[ede_diagnostic] result_type=user last_content_type=n/a stop_reason=null'] };
const seq = k => Array.from({ length: k }, (_, i) => String(i + 1));

test('! output is whole, in the chat and in ctrl+o', async () => {
  const app = mk();
  app.runBash('seq 1 30');
  for (let i = 0; i < 100 && app.lines.length < 2; i++) await new Promise(r => setTimeout(r, 20));
  for (const verbose of [false, true]) assert.deepEqual(chat(app, verbose).slice(2).map(l => l.replace('⎿', '').trim()), seq(30));
});

test('! without output, and with more than Claude Code shows', () => {
  assert.equal(shellOutput('', dir), '(Bash completed with no output)');
  const big = seq(20000).join('\n'), out = shellOutput(big, path.join(dir, 'kept'));
  assert.match(out, /^Output too large \(106\.3KB\)\. Full output saved to: .*\n\nPreview \(first 2KB\):\n1\n2\n/);
  assert.match(out, /\n527\n\.\.\.$/);
  assert.equal(fs.readFileSync(/saved to: (.*)/.exec(out)[1], 'utf8'), big);
  assert.equal(shellOutput(big, null), big, 'nowhere to keep it: all of it');
});

test('a tool result is cut with a marker; ctrl+o shows all of it', () => {
  const app = mk();
  app.onMessage(call('Bash', { command: 'x'.repeat(150) + '\nsecond' })); app.onMessage(outcome(seq(40).join('\n')));
  assert.deepEqual(chat(app).slice(-4), ['  ⎿  1', '     2', '     3', '     … +37 lines']);
  assert.match(chat(app).join('\n'), /x…\)/);
  assert.equal(chat(app, true).filter(l => /^ +(⎿ +)?\d+$/.test(l)).length, 40);
  assert.ok(chat(app, true).join('').includes('second)'));
  const long = mk(); // one line, wrapped onto many rows
  long.onMessage(call('Bash', {})); long.onMessage(outcome('word '.repeat(200)));
  assert.match(chat(long).at(-1), /… \+\d+ lines$/);
});

test('ctrl+r: a prompt longer than the preview box says so', () => {
  const app = mk();
  app.search = { all: [{ display: seq(12).join('\n'), timestamp: 1 }], q: '', sel: 0, scope: 'everywhere' };
  const box = app.searchFooter(120, 40).map(strip).join('\n');
  assert.match(box, /│ 5 +│\n.*│ … \+7 lines +│/); assert.doesNotMatch(box, /│ 6 /);
});

test('oneLine marks what it leaves out', () => {
  assert.deepEqual([oneLine('ls'), oneLine('a\nb'), oneLine('y'.repeat(100)).length, width(oneLine('你'.repeat(80)))], ['ls', 'a…', 100, 99]);
});

test('Escape in a reply: Interrupted, no diagnostic, no turn time', () => {
  const app = mk();
  app.beginTurn();
  app.onMessage(cut); app.onMessage(aborted);
  assert.deepEqual(chat(app), ['', '∷ Interrupted · What should Claude do instead?']);
  assert.equal(app.busy, false);
});

test('No on a prompt, and Escape while a tool runs', () => {
  const app = mk();
  app.onMessage(call('Bash', { command: 'touch zz.txt' })); app.onMessage(outcome(REJECT, true));
  app.onMessage({ type: 'user', message: { content: [{ type: 'text', text: '[Request interrupted by user for tool use]' }] } }); app.onMessage(aborted);
  assert.deepEqual(chat(app), ['', '  Did not run 1 call', '  ⎿  $ touch zz.txt', '  ⎿  Interrupted · What should Claude do instead?']);
  assert.deepEqual(chat(app, true), ['', '● Bash(touch zz.txt)', '  ⎿  Interrupted · What should Claude do instead?']);
  const run = mk();
  run.onMessage(call('Bash', { command: 'sleep 25' })); run.onMessage(outcome(STOP, true));
  assert.equal(chat(run)[1], '  No result recorded for 1 call');
  const fetch = mk();
  fetch.onMessage(call('WebFetch', { url: 'https://example.com/' })); fetch.onMessage(outcome(REJECT, true));
  assert.deepEqual(chat(fetch).slice(1), ['● WebFetch(https://example.com/)', '  ⎿  Interrupted · What should Claude do instead?']);
});

test('errors: no <tool_use_error> tags; a call that never was one has no title', () => {
  const app = mk();
  app.onMessage(call('AskUserQuestion', {})); app.onMessage(outcome('<tool_use_error>InputValidationError: Only a label.</tool_use_error>', true));
  app.onMessage(call('TaskCreate', {})); app.onMessage(outcome('<tool_use_error>Error: No such tool available: TaskCreate.</tool_use_error>', true));
  assert.deepEqual(chat(app), ['  ⎿  Invalid tool parameters', '  ⎿  Error: No such tool available: TaskCreate.']);
  assert.equal(chat(app, true)[0], '  ⎿  Error: InputValidationError: Only a label.');
  assert.deepEqual(readResult({ is_error: true, content: 'Exit code 3\nls: no' }).text, 'Error: Exit code 3\nls: no');
  assert.equal(readResult({ content: '<tool_use_error>quoted</tool_use_error>' }).text, '<tool_use_error>quoted</tool_use_error>', 'a file that has the tag in it');
});

test('other errors of a turn are still shown', () => {
  const app = mk();
  app.beginTurn(); app.onMessage({ type: 'result', subtype: 'error_during_execution', errors: ['Real trouble'] });
  assert.match(chat(app).join('\n'), /● Real trouble\n\n✻ Crunched for 0s/);
});

test('a turn the engine starts by itself has its own time', () => {
  const app = mk();
  app.onMessage({ type: 'stream_event', parent_tool_use_id: 'agent', event: { type: 'message_start' } });
  assert.equal(app.busy, false, 'an agent\'s message is no turn of the main chat');
  app.onMessage({ type: 'stream_event', event: { type: 'message_start' } });
  assert.ok(app.busy); app.turnStart -= 4000;
  app.onMessage({ type: 'result', subtype: 'success', duration_ms: 1 });
  assert.match(chat(app).at(-1), /for 4s · done/);
  app.onMessage({ type: 'result', subtype: 'success', duration_ms: 7000 }); // nothing seen of its start
  assert.match(chat(app).at(-1), /for 7s · done/);
  // A turn that ended with an agent running goes on when the agent is done, as in stock.
  app.agents.set('g', { id: 'g', status: 'running' }); app.beginTurn(); app.turnStart -= 9000;
  app.onMessage({ type: 'result', subtype: 'success' }); app.agents.clear();
  app.onMessage({ type: 'stream_event', event: { type: 'message_start' } }); app.onMessage({ type: 'result', subtype: 'success' });
  assert.match(chat(app).at(-1), /for 9s · done/);
});

test('messages the engine sends again after a compaction are not drawn again', () => {
  const app = mk(), old = { type: 'assistant', uuid: 'x1', message: { content: [{ type: 'text', text: 'old output' }] } };
  app.onMessage(old); app.onMessage({ type: 'system', subtype: 'compact_boundary' }); app.onMessage(old);
  assert.equal(chat(app).filter(l => l.includes('old output')).length, 1);
});

test('a resumed conversation: the same words, and its messages are not drawn twice', () => {
  fs.mkdirSync(projectDir(dir), { recursive: true });
  const old = { type: 'assistant', uuid: 'r1', message: { content: [{ type: 'text', text: 'old output' }] } };
  fs.writeFileSync(transcriptPath(dir, 's'), [old, cut, call('Bash', { command: 'ls' }), outcome(REJECT, true)].map(e => JSON.stringify(e)).join('\n') + '\n');
  const app = mk();
  app.replay('s'); app.onMessage(old);
  assert.deepEqual(chat(app).filter(Boolean), ['● old output', '∷ Interrupted · What should Claude do instead?', '  Did not run 1 call', '  ⎿  $ ls', '  ⎿  Interrupted · What should Claude do instead?']);
});

test('a thread tab: the same words, nothing cut without a marker', () => {
  const entries = [{ type: 'user', uuid: 'q', message: { content: seq(12).join('\n') } }, call('Bash', { command: 'seq' }), outcome(seq(9).join('\n')), call('Bash', { command: 'rm x' }), outcome(REJECT, true), cut];
  const text = threadLines({ transcript: 'f', turns: [{ uuid: 'q' }], threads: { 1: { turns: ['q'], agents: [] } } }, 1, 80, () => entries).map(l => strip(l).replaceAll('\u00a0', ' ').trimEnd()).join('\n');
  assert.match(text, /\n  12\n/); assert.match(text, /     … \+6 lines\n/);
  assert.match(text, /● Bash\(rm x\)\n  ⎿  Interrupted · What.*\n\n∷ Interrupted/);
});

test('a CJK word longer than the row is echoed with every character', () => {
  for (const word of ['你好世界'.repeat(60) + 'END', 'a' + '漢'.repeat(100), '👩‍👩‍👧'.repeat(50), 'see ' + '𠮷'.repeat(90) + ' ok']) {
    const app = mk();
    app.pushUser(word);
    const rows = app.lines[0].render(41).slice(1);
    assert.ok(rows.every(r => width(r) <= 41));
    assert.equal(rows.map(r => strip(r).slice(2).trimEnd()).join('').replaceAll(' ', ''), word.replaceAll(' ', ''));
  }
});

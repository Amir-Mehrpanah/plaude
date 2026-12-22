import test from 'node:test';
import assert from 'node:assert/strict';
import { footer, agentRows, hintLine } from '../src/footer.js';
import { strip, width } from '../src/ansi.js';

function state(over = {}) {
  const agents = new Map([
    ['a1', { id: 'a1', description: 'Sleeper 1', subagent_type: 'general-purpose', startTime: 0, seq: 1, tokens: 104, status: 'running' }],
    ['a2', { id: 'a2', description: 'Sleeper 2', subagent_type: 'general-purpose', startTime: 0, seq: 2, tokens: 104, status: 'running' }],
  ]);
  return { input: { text: '', pos: 0 }, focus: 'input', agentSel: 0, viewing: 'main', agents, permissionMode: 'default',
    busy: false, statusLine: ['STATUS-LINE-OK'], prompt: null, bashMode: false, suggestions: [], agentOrder: () => ['a2', 'a1'], ...over };
}

test('no blank row between status/hint rows and the agent list', () => {
  const lines = footer(state(), 120, 9000).map(strip);
  const hint = lines.findIndex(l => l.includes('manual mode on'));
  assert.match(lines[hint + 1], /^  ◯ general-purpose  Sleeper 2/);
  assert.ok(!lines.some(l => l.includes(' main')), 'no main row');
  assert.ok(!lines.includes(''), 'footer has no blank rows');
});

test('agent rows match Claude Code 2.1.353 layout (right edge at cols-2)', () => {
  const rows = agentRows(state(), 120, 9000).map(strip);
  // Reference rows captured from real Claude Code against the fake API.
  assert.equal(rows[0], '  ◯ general-purpose  Sleeper 2' + ' '.repeat(71) + '9s · ↑ 104 tokens');
  assert.equal(rows.length, 2);
  for (const r of rows) assert.equal(width(r), 118);
});

test('stopped agent shows status prefix and selection marker', () => {
  const st = state({ focus: 'agents', agentSel: 1 });
  st.agents.get('a1').status = 'stopped'; st.agents.get('a1').endTime = 30000;
  const rows = agentRows(st, 120, 32000).map(strip);
  assert.match(rows[1], /^❯ ◯ general-purpose  Sleeper 1 +stopped · 30s · ↑ 104 tokens$/);
  assert.equal(strip(hintLine(st)), 'enter to view · x to clear');
});

test('hint row text per state', () => {
  assert.equal(strip(hintLine(state())), '⏸ manual mode on · ↓ to manage');
  assert.equal(strip(hintLine(state({ busy: true }))), '⏸ manual mode on · esc to interrupt · ↓ to manage');
  assert.equal(strip(hintLine(state({ agents: new Map(), agentOrder: () => [] }))), '⏸ manual mode on (shift+tab to cycle)');
  assert.equal(strip(hintLine(state({ focus: 'agents', agentSel: 1 }))), 'enter to view · x to stop · ctrl+x ctrl+k to stop all agents');
});

test('agent token count matches Claude Code total_tokens', async () => {
  const { usageTotal } = await import('../src/footer.js');
  assert.equal(usageTotal({ input_tokens: 100, output_tokens: 10, cache_creation_input_tokens: 0, cache_read_input_tokens: 0 }), 110);
  assert.equal(usageTotal({ input_tokens: 3, cache_creation_input_tokens: 50, cache_read_input_tokens: 40, output_tokens: 7 }), 100);
  assert.equal(usageTotal(undefined), 0);
});

test('viewing an agent shows filled dot and enter-for-main hint', () => {
  const st = state({ focus: 'agents', agentSel: 0, viewing: 'a2' });
  assert.match(agentRows(st, 120, 9000).map(strip)[0], /^❯ ● general-purpose/);
  assert.match(strip(hintLine(st)), /^enter for main/);
});

test('App: agentOrder has no main; enter on the viewed agent returns to main', async () => {
  const { App } = await import('../src/app.js');
  const app = Object.create(App.prototype);
  app.agents = new Map([['a1', { id: 'a1', seq: 1 }], ['a2', { id: 'a2', seq: 2 }]]);
  app.render = () => {};
  assert.deepEqual(app.agentOrder(), ['a2', 'a1']);
  Object.assign(app, { focus: 'agents', agentSel: 1, viewing: 'main' });
  app.onAgentKey({ name: 'return' });
  assert.equal(app.viewing, 'a1');
  Object.assign(app, { focus: 'agents', agentSel: 1 });
  app.onAgentKey({ name: 'return' });
  assert.equal(app.viewing, 'main');
  Object.assign(app, { focus: 'agents', agentSel: 0 });
  app.onAgentKey({ name: 'up' });
  assert.deepEqual([app.focus, app.agentSel], ['agents', -1], 'up from the first agent: the main position');
  app.onAgentKey({ name: 'up' });
  assert.equal(app.focus, 'input');
  Object.assign(app, { focus: 'agents', agentSel: -1, viewing: 'a2' });
  app.onAgentKey({ name: 'return' });
  assert.deepEqual([app.focus, app.viewing], ['input', 'main'], 'enter on the main position views main');
});

test('main position: no row selected, hint as stock', () => {
  const st = state({ focus: 'agents', agentSel: -1 });
  assert.ok(agentRows(st, 120, 9000).every(r => !strip(r).startsWith('❯')));
  assert.equal(strip(hintLine(st)), 'main · ↓ agents · ↑ prompt · esc to prompt');
  assert.equal(strip(hintLine({ ...st, viewing: 'a2' })), 'main · enter to return · ↓ agents · ↑ prompt');
});

test('hint row names the thread shown, on every focus, and adds no row', () => {
  const thread = { n: 2, label: 'a rather long label for a thread' };
  const last = (over, cols = 100) => footer(state({ agents: new Map(), agentOrder: () => [], ...over }), cols, 0).map(strip);
  const plain = last({}), named = last({ thread, mainKey: 'Alt+0' });
  assert.equal(named.length, plain.length);
  assert.equal(named.at(-1), '  thread 2 · a rather long label for… · Alt+0 main · ⏸ manual mode on (shift+tab to cycle)');
  assert.match(last({ thread, mainKey: 'Alt+0', focus: 'agents', agentSel: -1 }).at(-1), /^  thread 2 · .* · Alt\+0 main · main · ↓ agents/);
  assert.match(last({ thread: { n: 3, label: '' }, mainKey: '' }).at(-1), /^  thread 3 · ⏸/);
});

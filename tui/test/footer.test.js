import test from 'node:test';
import assert from 'node:assert/strict';
import { footer, agentRows, hintLine } from '../src/footer.js';
import { strip, width } from '../src/ansi.js';

function state(over = {}) {
  const agents = new Map([
    ['a1', { id: 'a1', description: 'Sleeper 1', subagent_type: 'general-purpose', startTime: 0, seq: 1, tokens: 104, status: 'running' }],
    ['a2', { id: 'a2', description: 'Sleeper 2', subagent_type: 'general-purpose', startTime: 0, seq: 2, tokens: 104, status: 'running' }],
  ]);
  return { input: { text: '', cursorRow: 0, cursorCol: 0 }, focus: 'input', agentSel: 0, viewing: 'main', agents, permissionMode: 'default',
    busy: false, statusLine: ['STATUS-LINE-OK'], prompt: null, bashMode: false, suggestions: [], agentOrder: () => ['main', 'a2', 'a1'], ...over };
}

test('no blank row between status/hint rows and the agent list', () => {
  const lines = footer(state(), 120, 9000).map(strip);
  const hint = lines.findIndex(l => l.includes('manual mode on'));
  assert.equal(lines[hint + 1], '  ● main');
  assert.ok(!lines.includes(''), 'footer has no blank rows');
});

test('agent rows match Claude Code 2.1.353 layout (right edge at cols-2)', () => {
  const rows = agentRows(state(), 120, 9000).map(strip);
  // Reference rows captured from real Claude Code against the fake API.
  assert.equal(rows[1], '  ◯ general-purpose  Sleeper 2' + ' '.repeat(71) + '9s · ↑ 104 tokens');
  for (const r of rows.slice(1)) assert.equal(width(r), 118);
});

test('stopped agent shows status prefix and selection marker', () => {
  const st = state({ focus: 'agents', agentSel: 2 });
  st.agents.get('a1').status = 'stopped'; st.agents.get('a1').endTime = 30000;
  const rows = agentRows(st, 120, 32000).map(strip);
  assert.match(rows[2], /^❯ ◯ general-purpose  Sleeper 1 +stopped · 30s · ↑ 104 tokens$/);
  assert.equal(strip(hintLine(st)), 'enter to view · x to clear');
});

test('hint row text per state', () => {
  assert.equal(strip(hintLine(state())), '⏸ manual mode on · ↓ to manage');
  assert.equal(strip(hintLine(state({ busy: true }))), '⏸ manual mode on · esc to stop · ↓ to manage');
  assert.equal(strip(hintLine(state({ agents: new Map(), agentOrder: () => [] }))), '⏸ manual mode on (shift+tab to cycle)');
  assert.equal(strip(hintLine(state({ focus: 'agents', agentSel: 1 }))), 'enter to view · x to stop · ctrl+x ctrl+k to stop all agents');
});

test('agent token count matches Claude Code total_tokens', async () => {
  const { usageTotal } = await import('../src/footer.js');
  assert.equal(usageTotal({ input_tokens: 100, output_tokens: 10, cache_creation_input_tokens: 0, cache_read_input_tokens: 0 }), 110);
  assert.equal(usageTotal({ input_tokens: 3, cache_creation_input_tokens: 50, cache_read_input_tokens: 40, output_tokens: 7 }), 100);
  assert.equal(usageTotal(undefined), 0);
});

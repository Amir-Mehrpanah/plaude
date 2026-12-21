// The statusLine command's JSON, against what stock 2.1.354 sent for the same replies.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'statusjson-'));
test.after(() => fs.rmSync(dir, { recursive: true, force: true }));
process.env.CLAUDE_CONFIG_DIR = dir;
process.env.CLAUDE_TUI_ENGINE = '/bin/true';
const { promptHooks } = await import('../src/engine.js');
const { StatusInfo, lastUsage, EMPTY } = await import('../src/statusjson.js');
const { App } = await import('../src/app.js');

const usage = { input_tokens: 100, output_tokens: 10, cache_creation_input_tokens: 61234, cache_read_input_tokens: 150000 };
const engine = (over = {}) => ({
  calls: 0,
  async usage_EXPERIMENTAL_MAY_CHANGE_DO_NOT_RELY_ON_THIS_API_YET() {
    this.calls++;
    return { session: { total_cost_usd: 0.5, total_api_duration_ms: 24, total_duration_ms: 1000, total_lines_added: 2, total_lines_removed: 1 },
      rate_limits: { five_hour: { utilization: 42.5, resets_at: '2026-12-23T00:00:00.000Z' }, seven_day: { utilization: 23.7, resets_at: '2026-12-26T00:00:00.000Z' } } };
  },
  async getSettings() { return { applied: { model: 'claude-opus-5-6', effort: 'medium' } }; },
  async getContextUsage() { return { percentage: 46, rawMaxTokens: 1000000 }; },
  ...over,
});
const json = s => s.json({ sessionId: 's1', cwd: '/w', model: '', version: '2.1.354', modelName: () => 'Opus 5.6' });
const event = info => ({ type: 'rate_limit_event', rate_limit_info: info });
const five = (utilization, resetsAt = 1797984000) => ({ five_hour: { utilization, resetsAt }, seven_day: { utilization: 0.237, resetsAt: 1798243200 } });

test('the 5h and 7d limits are there right after the start', async () => {
  const s = new StatusInfo();
  assert.ok(!('rate_limits' in json(s)), 'absent until known, as in stock');
  await s.start(engine());
  assert.deepEqual(json(s).rate_limits, { five_hour: { used_percentage: 42.5, resets_at: 1797984000 }, seven_day: { used_percentage: 23.7, resets_at: 1798243200 } });
});

test('each reply updates the limits; an event naming one window leaves the other', () => {
  let changes = 0;
  const s = new StatusInfo(() => changes++);
  s.message(event({ unifiedWindows: five(0.435) }));
  assert.equal(json(s).rate_limits.five_hour.used_percentage, 43.5);
  s.message(event({ rateLimitType: 'seven_day', utilization: 0.29, resetsAt: 1798243200 }));
  assert.deepEqual([json(s).rate_limits.five_hour.used_percentage, json(s).rate_limits.seven_day.used_percentage], [43.5, 29]);
  s.message(event({ status: 'allowed', rateLimitType: 'five_hour' }));
  assert.equal(json(s).rate_limits.five_hour.used_percentage, 43.5);
  assert.equal(changes, 3);
  s.reset(); // /clear: the limits belong to the account
  assert.equal(json(s).rate_limits.seven_day.used_percentage, 29);
});

test('the rest of the JSON has stock\'s fields and values', async () => {
  const s = new StatusInfo();
  await s.start(engine());
  assert.equal(json(s).context_window.used_percentage, null, 'no context figure before the first reply');
  s.message({ type: 'assistant', message: { model: 'claude-opus-5-6', usage, content: [] } });
  s.message({ type: 'assistant', parent_tool_use_id: 't', message: { usage: { input_tokens: 9 }, content: [] } });
  s.message({ type: 'result', total_cost_usd: 0.6, duration_api_ms: 30, modelUsage: { 'claude-opus-5-6': { contextWindow: 1000000 } } });
  assert.equal(json(s).context_window.current_usage, null, 'usage and percentage change together');
  await new Promise(r => setTimeout(r, 5));
  const j = json(s);
  assert.ok(j.cost.total_duration_ms >= 1000); delete j.cost.total_duration_ms; delete j.rate_limits; delete j.transcript_path;
  assert.deepEqual(j, { session_id: 's1', cwd: '/w', effort: { level: 'medium' }, model: { id: 'claude-opus-5-6', display_name: 'Opus 5.6' },
    workspace: { current_dir: '/w', project_dir: '/w', added_dirs: [] }, version: '2.1.354', output_style: { name: 'default' },
    cost: { total_cost_usd: 0.6, total_api_duration_ms: 30, total_lines_added: 2, total_lines_removed: 1 },
    context_window: { total_input_tokens: 211334, total_output_tokens: 10, context_window_size: 1000000, current_usage: usage, used_percentage: 46, remaining_percentage: 54 },
    exceeds_200k_tokens: true, fast_mode: false, thinking: { enabled: true } });
});

test('the plan usage is asked for once at the start, and after a turn only when it edited files', async () => {
  const q = engine(), s = new StatusInfo();
  await s.start(q);
  s.message({ type: 'result' }); assert.equal(q.calls, 1);
  s.message({ type: 'assistant', message: { usage, content: [{ type: 'tool_use', name: 'Edit' }] } });
  s.message({ type: 'result' }); assert.equal(q.calls, 2);
});

test('--add-dir and the settings\' directories are listed; an engine without the calls is no error', async () => {
  const s = new StatusInfo();
  await s.start({});
  const j = s.json({ cwd: '/w', model: 'm', modelName: x => x, settings: { permissions: { additionalDirectories: ['/a'] } }, pass: ['--add-dir', '/b', 'c', '--name', 'x', '--add-dir=/d'] });
  assert.deepEqual(j.workspace.added_dirs, ['/a', '/b', '/w/c', '/d']);
});

test('lastUsage: the last main-conversation reply since the last compaction', () => {
  const a = (u, more) => ({ type: 'assistant', message: { usage: u }, ...more });
  assert.equal(lastUsage([a(1), a(2), a(3, { isSidechain: true })]), 2);
  assert.equal(lastUsage([a(1), { type: 'system', subtype: 'compact_boundary' }]), EMPTY);
  assert.equal(lastUsage([]), null);
});

test('after a compaction the context is empty, not unknown, until the next reply; also on --continue', async () => {
  const none = { total_input_tokens: 0, total_output_tokens: 0, context_window_size: 1000000, current_usage: { ...EMPTY }, used_percentage: 0, remaining_percentage: 100 };
  const settle = () => new Promise(r => setTimeout(r, 5));
  const app = new App({ cwd: dir, stdout: { write() {}, columns: 80, rows: 24 }, stdin: {} }), s = app.status;
  await s.start(engine());
  const reply = { type: 'assistant', uuid: 'k1', message: { model: 'claude-opus-5-6', usage, content: [] } };
  app.onMessage(reply); await settle();
  assert.equal(json(s).context_window.used_percentage, 46);
  app.onMessage({ type: 'system', subtype: 'compact_boundary' });
  app.onMessage(reply); // kept, and sent again: not a new reply
  app.onMessage({ type: 'result', subtype: 'success' }); await settle();
  assert.deepEqual(json(s).context_window, none);
  app.onMessage({ ...reply, uuid: 'k2' }); await settle();
  assert.equal(json(s).context_window.used_percentage, 46);
  const resumed = new StatusInfo();
  await resumed.start(engine(), lastUsage([reply, { type: 'system', subtype: 'compact_boundary' }]));
  assert.deepEqual(json(resumed).context_window, none);
});

test('prompt_id: the prompt being answered, from the engine\'s hooks; none before the first', async () => {
  const s = new StatusInfo(), hooks = promptHooks(id => s.prompted(id));
  const fire = (name, input) => hooks[name][0].hooks[0](input);
  assert.ok(!('prompt_id' in json(s)));
  assert.deepEqual(await fire('UserPromptSubmit', { prompt_id: 'p1' }), {}, 'the hook changes nothing');
  assert.equal(json(s).prompt_id, 'p1');
  await fire('UserPromptSubmit', { prompt_id: 'p2' }); await fire('UserPromptSubmit', { prompt_id: 'p3', agent_id: 'a' });
  assert.equal(json(s).prompt_id, 'p2');
  assert.deepEqual(Object.keys(hooks), ['UserPromptSubmit'], 'one on PreCompact is written into the conversation');
});

test('a change while the command runs is shown by one more run', async () => {
  fs.writeFileSync(path.join(dir, 'settings.json'), JSON.stringify({ statusLine: { type: 'command', command: 'cat; sleep .1' } }));
  const app = new App({ cwd: dir, stdout: { write() {}, columns: 80, rows: 24 }, stdin: {} });
  const shown = () => JSON.parse(app.statusLine[0] || '{}').rate_limits?.five_hour.used_percentage;
  app.onMessage(event({ unifiedWindows: five(0.1) }));
  app.onMessage(event({ unifiedWindows: five(0.2) }));
  for (let i = 0; i < 100 && shown() !== 20; i++) await new Promise(r => setTimeout(r, 30));
  assert.equal(shown(), 20);
});

// The statusLine command's JSON, against what stock 2.1.354 sent for the same replies.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'statusjson-'));
test.after(() => fs.rmSync(dir, { recursive: true, force: true }));
process.env.CLAUDE_CONFIG_DIR = dir;
process.env.CLAUDE_TUI_ENGINE = '/bin/true';
const { statusHooks } = await import('../src/engine.js');
const { StatusInfo, lastUsage, lastTitle, EMPTY } = await import('../src/statusjson.js');
const { StatusLine, DELAY } = await import('../src/statusline.js');
const { repo, branch, worktreeName } = await import('../src/gitinfo.js');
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
  async getContextUsage() { return { percentage: 3, rawMaxTokens: 400000 }; },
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
  s.message({ type: 'stream_event', event: { type: 'message_delta', usage: { output_tokens: 25 } } }); // the whole reply's count
  s.message({ type: 'stream_event', parent_tool_use_id: 't', event: { type: 'message_delta', usage: { output_tokens: 7 } } });
  s.message({ type: 'result', total_cost_usd: 0.6, duration_api_ms: 30, modelUsage: { 'claude-opus-5-6': { contextWindow: 1000000 } } });
  await new Promise(r => setTimeout(r, 5));
  const j = json(s);
  assert.ok(j.cost.total_duration_ms >= 1000); delete j.cost.total_duration_ms; delete j.rate_limits; delete j.transcript_path;
  assert.deepEqual(j, { session_id: 's1', cwd: '/w', effort: { level: 'medium' }, model: { id: 'claude-opus-5-6', display_name: 'Opus 5.6' },
    workspace: { current_dir: '/w', project_dir: '/w', added_dirs: [] }, version: '2.1.354', output_style: { name: 'default' },
    cost: { total_cost_usd: 0.6, total_api_duration_ms: 30, total_lines_added: 2, total_lines_removed: 1 },
    context_window: { total_input_tokens: 211334, total_output_tokens: 25, context_window_size: 1000000, current_usage: { ...usage, output_tokens: 25 }, used_percentage: 53, remaining_percentage: 47 },
    exceeds_200k_tokens: true, fast_mode: false, thinking: { enabled: true } });
});

test('the percentages are of what the engine fills before compacting, read again after each reply', async () => {
  let rawMaxTokens = 1000000; // at a start; the replies' values are stock's own run
  const s = new StatusInfo(), c = () => { const w = json(s).context_window; return [w.context_window_size, w.used_percentage, w.remaining_percentage]; };
  await s.start(engine({ async getContextUsage() { return { rawMaxTokens }; } }), { input_tokens: 141093 });
  assert.deepEqual(c(), [1000000, 14, 86], '--continue, before a reply');
  for (const [input_tokens, budget, used] of [[141093, 400000, 35], [300000, 400000, 75], [450000, 932978, 48], [100, 400000, 0], [49410, 100000, 49]]) {
    rawMaxTokens = budget;
    s.message({ type: 'assistant', message: { model: 'claude-opus-5-6', usage: { input_tokens }, content: [] } });
    await new Promise(r => setTimeout(r, 5));
    assert.deepEqual(c(), [1000000, used, 100 - used], `${input_tokens} of ${budget}`);
  }
});

test('after /model the window is the new model\'s before its first reply, whatever the budget', async () => {
  let model = 'claude-opus-5-6', rawMaxTokens = 1000000;
  const s = new StatusInfo(), size = () => json(s).context_window.context_window_size;
  await s.start(engine({ async getSettings() { return { applied: { model } }; }, async getContextUsage() { return { rawMaxTokens }; } }));
  for (const [id, budget, want] of [['claude-haiku-5-5', 400000, 1000000], ['claude-sonnet-5-6', 631964, 1000000], ['claude-opus-5', 100000, 1000000], ['claude-opus-4-8', 150000, 1000000],
    ['claude-sonnet-4-5[1m]', 150000, 1000000], ['claude-haiku-4-5', 200000, 200000], ['claude-opus-4-6', 150000, 200000], ['other', 400000, 1000000]]) {
    model = id; rawMaxTokens = budget;
    s.message({ type: 'result' }); await new Promise(r => setTimeout(r, 5));
    assert.deepEqual([json(s).model.id, size()], [id, want]);
  }
  s.message({ type: 'result', modelUsage: { other: { contextWindow: 500000 } } });
  assert.equal(size(), 500000, 'what a reply tells counts');
});

test('the plan usage is asked for once at the start, and after a turn only when it edited files', async () => {
  const q = engine(), s = new StatusInfo();
  await s.start(q);
  s.message({ type: 'result' }); assert.equal(q.calls, 1);
  s.message({ type: 'assistant', message: { usage, content: [{ type: 'tool_use', name: 'Edit' }] } });
  s.message({ type: 'result' }); assert.equal(q.calls, 2);
});

test('a local command\'s result, with no API time, leaves the total; a compaction\'s is read', async () => {
  let ms = 11;
  const q = engine(), get = q.usage_EXPERIMENTAL_MAY_CHANGE_DO_NOT_RELY_ON_THIS_API_YET, s = new StatusInfo();
  q.usage_EXPERIMENTAL_MAY_CHANGE_DO_NOT_RELY_ON_THIS_API_YET = async function () { const u = await get.call(this); u.session.total_api_duration_ms = ms; return u; };
  await s.start(q);
  const api = () => json(s).cost.total_api_duration_ms;
  s.message({ type: 'result', duration_api_ms: 35 }); assert.equal(api(), 35);
  s.message({ type: 'result', duration_api_ms: 0 }); assert.equal(api(), 35, '/rename, /model');
  assert.equal(q.calls, 1);
  ms = 61;
  s.message({ type: 'system', subtype: 'compact_boundary' });
  s.message({ type: 'result', duration_api_ms: 0 }); assert.equal(api(), 35);
  await new Promise(r => setTimeout(r, 5));
  assert.deepEqual([api(), q.calls], [61, 2]);
  s.message({ type: 'result', duration_api_ms: 80 }); assert.equal(api(), 80);
  s.reset(); assert.equal(api(), 0, '/clear starts again');
});

test('at /clear a reply\'s limits stay; get_usage fills only a window no reply has told of', async () => {
  const s = new StatusInfo(), used = () => Object.values(json(s).rate_limits).map(w => w.used_percentage);
  await s.start(engine());
  assert.deepEqual(used(), [42.5, 23.7]);
  s.message(event({ rateLimitType: 'five_hour', utilization: 0.5, resetsAt: 1797984000 }));
  await s.start(engine({ async usage_EXPERIMENTAL_MAY_CHANGE_DO_NOT_RELY_ON_THIS_API_YET() {
    return { rate_limits: { five_hour: { utilization: 42, resets_at: '2026-12-23T00:00:00.000Z' }, seven_day: { utilization: 24, resets_at: '2026-12-26T00:00:00.000Z' } } }; } }));
  assert.deepEqual(used(), [50, 24]);
});

test('scratchpad_dir only when the engine has one', async () => {
  const s = new StatusInfo();
  s.message({ type: 'system', subtype: 'init', cwd: '/w' });
  assert.ok(!('scratchpad_dir' in json(s)));
  s.message({ type: 'system', subtype: 'init', cwd: '/w', scratchpad_dir: '/tmp/x/scratchpad' });
  assert.equal(json(s).scratchpad_dir, '/tmp/x/scratchpad');
  s.reset(); // /clear: another session, another folder
  assert.ok(!('scratchpad_dir' in json(s)));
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
  assert.equal(json(s).context_window.used_percentage, 53);
  app.onMessage({ type: 'system', subtype: 'compact_boundary' });
  app.onMessage(reply); // kept, and sent again: not a new reply
  app.onMessage({ type: 'result', subtype: 'success' }); await settle();
  assert.deepEqual(json(s).context_window, none);
  app.onMessage({ ...reply, uuid: 'k2' }); await settle();
  assert.equal(json(s).context_window.used_percentage, 53);
  const resumed = new StatusInfo();
  await resumed.start(engine(), lastUsage([reply, { type: 'system', subtype: 'compact_boundary' }]));
  assert.deepEqual(json(resumed).context_window, none);
});

test('prompt_id, folder and transcript come from the engine\'s hooks; no prompt_id before the first', async () => {
  let changes = 0;
  const s = new StatusInfo(() => changes++), hooks = statusHooks(i => s.hook(i));
  const fire = (name, input) => hooks[name][0].hooks[0]({ hook_event_name: name, ...input });
  assert.ok(!('prompt_id' in json(s)));
  assert.deepEqual(await fire('UserPromptSubmit', { prompt_id: 'p1', cwd: '/w' }), {}, 'the hook changes nothing');
  assert.equal(json(s).prompt_id, 'p1');
  await fire('PostToolBatch', { prompt_id: 'p1', cwd: '/w' });
  assert.equal(changes, 1, 'no run for a tool that changed nothing');
  await fire('PostToolBatch', { prompt_id: 'p1', cwd: '/w/sub', transcript_path: '/t.jsonl' });
  await fire('PostToolBatch', { prompt_id: 'p3', cwd: '/agent', agent_id: 'a' });
  const j = json(s);
  assert.deepEqual([j.prompt_id, j.cwd, j.workspace.current_dir, j.workspace.project_dir, j.transcript_path], ['p1', '/w/sub', '/w/sub', '/w', '/t.jsonl']);
  assert.deepEqual(Object.keys(hooks), ['UserPromptSubmit', 'PostToolBatch', 'ConfigChange'], 'one on PreCompact or Stop is written into the conversation');
  s.message({ type: 'system', subtype: 'init', cwd: '/w/other' });
  assert.equal(json(s).cwd, '/w/other');
  await s.start(engine()); // /clear
  assert.equal(json(s).cwd, '/w');
});

test('a settings file that changed, and /model, are read again', async () => {
  let applied = { model: 'claude-opus-5-6' }, effective = { outputStyle: 'Explanatory' };
  const s = new StatusInfo();
  await s.start(engine({ async getSettings() { return { applied, effective }; }, async getContextUsage() { return { rawMaxTokens: applied.model.includes('4-5') ? 200000 : 1000000 }; } }));
  assert.equal(json(s).output_style.name, 'Explanatory');
  effective = { alwaysThinkingEnabled: false, permissions: { additionalDirectories: ['/a'] } };
  await s.hook({ hook_event_name: 'ConfigChange' });
  assert.deepEqual([json(s).output_style.name, json(s).workspace.added_dirs, json(s).thinking.enabled], ['default', ['/a'], true]);
  applied = { model: 'claude-sonnet-4-5' };
  s.message({ type: 'result' }); await new Promise(r => setTimeout(r, 5));
  assert.deepEqual([json(s).model.id, json(s).context_window.context_window_size, json(s).thinking.enabled], ['claude-sonnet-4-5', 200000, false]);
});

test('session name, agent and vim mode are there only when set', async () => {
  const s = new StatusInfo(), of = (pass = [], vim) => s.json({ cwd: '/w', model: 'm', modelName: x => x, pass, vim });
  for (const k of ['session_name', 'agent', 'agent_type', 'vim', 'worktree']) assert.ok(!(k in of()), k);
  const j = of(['-n', 'demo', '--agent=reader'], 'NORMAL');
  assert.deepEqual([j.session_name, j.agent, j.agent_type, j.vim], ['demo', { name: 'reader' }, 'reader', { mode: 'NORMAL' }]);
  s.message({ type: 'system', subtype: 'session_title_changed', title: 'mine' });
  await s.start({}); // /clear keeps the name
  assert.equal(of(['-n', 'demo']).session_name, 'mine');
  await s.start({}, null, lastTitle([{ type: 'custom-title', customTitle: 'a' }, { type: 'custom-title', customTitle: 'b' }]));
  assert.equal(of().session_name, 'b');
  await s.start({}, null, lastTitle([])); // another conversation, without one
  assert.ok(!('session_name' in of()));
});

test('git: branch, linked worktree and origin, read from the files; --worktree', () => {
  const top = path.join(dir, 'repo'), wt = path.join(top, '.claude/worktrees/wt1'), git = (...a) => execFileSync('git', ['-C', top, ...a]);
  fs.mkdirSync(path.join(top, 'sub'), { recursive: true });
  git('init', '-q', '-b', 'main'); git('-c', 'user.name=t', '-c', 'user.email=t@example.com', 'commit', '-q', '--allow-empty', '-m', 'x');
  git('worktree', 'add', '-q', '-b', 'worktree-wt1', wt);
  assert.deepEqual([branch(path.join(top, 'sub')), worktreeName(top), branch(wt), worktreeName(wt), repo(wt), repo(dir)], ['main', null, 'worktree-wt1', 'wt1', null, null]);
  git('remote', 'add', 'origin', 'x');
  for (const [url, want] of [['git@github.com:own/some.repo.git', ['github.com', 'own', 'some.repo']], ['https://github.com/own/r', ['github.com', 'own', 'r']],
    ['ssh://git@git.example.com:2222/own/r', ['git.example.com', 'own', 'r']], ['https://gitlab.example.com/grp/sub/r', null], ['/srv/x/y.git', null]]) {
    git('remote', 'set-url', 'origin', url);
    assert.deepEqual(repo(wt), want && { host: want[0], owner: want[1], name: want[2] }, url);
  }
  const j = new StatusInfo().json({ cwd: top, sessionId: 's', model: 'm', modelName: x => x, pass: ['--worktree', 'wt1'] });
  assert.deepEqual([j.cwd, j.workspace.project_dir, j.workspace.git_worktree], [wt, wt, 'wt1']);
  assert.deepEqual(j.worktree, { name: 'wt1', path: wt, branch: 'worktree-wt1', original_cwd: top, original_branch: 'main' });
});

const wait = async f => { for (let i = 0; i < 150 && !f(); i++) await new Promise(r => setTimeout(r, 20)); assert.ok(f()); };

test('a change while the command runs is shown by one more run', async () => {
  fs.writeFileSync(path.join(dir, 'settings.json'), JSON.stringify({ statusLine: { type: 'command', command: 'cat; sleep .1' } }));
  const app = new App({ cwd: dir, stdout: { write() {}, columns: 80, rows: 24 }, stdin: {} });
  assert.deepEqual(app.statusLine, [''], 'its row is kept from the start');
  const shown = () => JSON.parse(app.statusLine[0] || '{}').rate_limits?.five_hour.used_percentage;
  app.onMessage(event({ unifiedWindows: five(0.1) }));
  app.onMessage(event({ unifiedWindows: five(0.2) }));
  await wait(() => shown() === 20);
});

test('the command: size and folder, only its own rows, blank when it fails, none when unset', async () => {
  let command = 'pwd; echo; echo "  $COLUMNS $LINES  "', rows = 0;
  const l = new StatusLine({ setting: () => command && { command }, input: () => '{}', env: () => ({ cwd: os.tmpdir(), columns: 91, rows: 17 }), onRows: () => rows++ });
  const next = async () => { const n = rows; l.refresh(); await wait(() => rows > n); return l.rows; };
  assert.deepEqual(await next(), [fs.realpathSync(os.tmpdir()), '91 17']);
  command = 'echo out; exit 3'; assert.deepEqual(await next(), ['']);
  command = 'true'; assert.deepEqual(await next(), ['']);
  command = ''; assert.deepEqual(await next(), []);
  l.close();
});

test('a burst of changes is one run; a command that hangs is stopped by the next', async () => {
  const log = path.join(dir, 'runs');
  let command = `echo $$ >> ${log}; sleep 60; echo never`, rows = 0;
  const l = new StatusLine({ setting: () => ({ command }), input: () => '{}', env: () => ({ cwd: dir, columns: 80, rows: 24 }), onRows: () => rows++ });
  const pids = () => { try { return fs.readFileSync(log, 'utf8').trim().split('\n'); } catch { return []; } };
  const alive = p => { try { process.kill(-p, 0); return true; } catch { return false; } };
  l.refresh(); await wait(() => pids().length === 1);
  for (let i = 0; i < 5; i++) l.refresh();
  await wait(() => pids().length === 2); await wait(() => !alive(pids()[0]));
  await new Promise(r => setTimeout(r, DELAY + 100));
  assert.equal(pids().length, 2);
  assert.equal(rows, 0, 'the stopped run draws nothing');
  command = 'echo back'; l.refresh(); await wait(() => l.rows[0] === 'back');
  assert.ok(!alive(pids()[1]));
  command = 'sleep 60'; l.run(); const pid = l.child.pid; l.close(); await wait(() => !alive(pid));
});

test('it runs again by itself only with refreshInterval', async () => {
  let rows = 0;
  const l = new StatusLine({ setting: () => ({ command: 'true', refreshInterval: 1 }), input: () => '', env: () => ({ cwd: dir, columns: 80, rows: 24 }), onRows: () => rows++ });
  l.refresh(); await wait(() => rows >= 2); l.close();
});

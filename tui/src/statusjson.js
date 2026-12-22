// What Claude Code hands the statusLine command on stdin, put together from what the
// engine reports: the plan's 5h/7d windows from `rate_limit_event`, cost from `result`,
// the rest asked for at the start and after a turn. Field for field as Claude Code
// 2.1.354 sends it (compared on the fake API), except `prompt_cache`,
// which the engine does not report, and `pr`. `scratchpad_dir` is there when the engine says
// it has one; stock's own sessions can have one where an engine under the SDK has none.
import path from 'node:path';
import { transcriptPath } from './settings.js';
import { branch, repo, worktreeName } from './gitinfo.js';

const seconds = at => typeof at === 'number' ? at : Math.floor(Date.parse(at) / 1000);
const percent = x => Math.round(x * 1e6) / 1e4;
const EDITS = new Set(['Edit', 'MultiEdit', 'Write', 'NotebookEdit', 'Agent', 'Task', 'Workflow']);

// The directories of --add-dir among the engine's arguments.
function addDirs(pass, cwd) {
  const dirs = [];
  for (let i = 0; i < pass.length; i++) {
    if (pass[i].startsWith('--add-dir=')) dirs.push(pass[i].slice(10));
    else if (pass[i] === '--add-dir') while (pass[i + 1] !== undefined && !pass[i + 1].startsWith('-')) dirs.push(pass[++i]);
  }
  return dirs.map(d => path.resolve(cwd, d));
}

// The value of a flag among them, `--flag=value` too; '' when it has none.
function flag(pass, ...names) {
  const i = pass.findIndex(a => names.includes(a.split('=')[0]));
  if (i < 0) return null;
  if (pass[i].includes('=')) return pass[i].slice(pass[i].indexOf('=') + 1);
  return pass[i + 1] === undefined || pass[i + 1].startsWith('-') ? '' : pass[i + 1];
}
// Models that always think, whatever `alwaysThinkingEnabled` says (seen in stock: Opus,
// Sonnet and Haiku 5.5 and later, Fable 5; not Opus 5, Sonnet 5 and 4.x).
const THINKS = /^claude-(fable-|[a-z]+-5-[5-9](?!\d))/;
// A model's context window until a reply's `modelUsage` tells it; the engine reports only what
// it fills before compacting (`budget`), 400k for most, more in a conversation already past it.
const MILLION = /\[1m\]$|^claude-(fable-|[a-z]+-5(?!\d)|opus-4-[78](?!\d))/;
const windowOf = (id, budget = 0) => budget > 200000 || MILLION.test(id) ? 1000000 : 200000;

// The context right after a compaction, until the next reply.
export const EMPTY = { input_tokens: 0, output_tokens: 0, cache_creation_input_tokens: 0, cache_read_input_tokens: 0 };

export class StatusInfo {
  constructor(onChange = () => {}) { this.onChange = onChange; this.limits = {}; this.told = new Set(); this.reset(); }
  // Another conversation; the plan's windows are the account's and stay.
  reset() {
    this.cost = { usd: 0, api: 0, added: 0, removed: 0 }; this.started = Date.now();
    this.usage = this.budget = null; this.sizes = {}; this.applied = {}; this.cwd = this.transcript = this.agent = this.scratchpad = null; this.fast = false; this.edited = false; this.promptId = null;
  }
  // At a start: the figures so far (a resumed session has cost and context already).
  // One get_usage is one read of the plan's usage, as Claude Code itself does at a start.
  // `title`: the resumed session's name; undefined after /clear, which keeps the name.
  start(q, usage, title) {
    this.reset(); this.q = q; this.usage = usage || null; if (title !== undefined) this.title = title;
    return this.readContext().then(() => this.readUsage());
  }
  // The tui's own hooks (engine.js). The prompt being answered: there is none until the
  // first one of this run.
  hook(i) {
    if (i.hook_event_name === 'ConfigChange') return this.readContext();
    const was = [this.promptId, this.cwd].join();
    if (i.prompt_id) this.promptId = i.prompt_id;
    if (i.cwd) this.cwd = i.cwd;
    if (i.transcript_path) this.transcript = i.transcript_path;
    if (i.agent_type) this.agent = i.agent_type;
    if (was !== [this.promptId, this.cwd].join()) this.onChange();
  }
  async readUsage() {
    const q = this.q;
    const u = await q?.usage_EXPERIMENTAL_MAY_CHANGE_DO_NOT_RELY_ON_THIS_API_YET?.({ skipBehaviors: true }).catch(() => null);
    if (!u || q !== this.q) return;
    const s = u.session;
    if (s) {
      this.cost = { usd: s.total_cost_usd, api: s.total_api_duration_ms, added: s.total_lines_added, removed: s.total_lines_removed };
      this.started = Date.now() - s.total_duration_ms;
    }
    // A window a reply has told of stays: get_usage can be older, and stock keeps the reply's.
    for (const k of ['five_hour', 'seven_day']) {
      const w = u.rate_limits?.[k];
      if (!this.told.has(k) && typeof w?.utilization === 'number' && w.resets_at) this.limits[k] = { used_percentage: w.utilization_precise ?? w.utilization, resets_at: seconds(w.resets_at) };
    }
    this.onChange();
  }
  // The settings, the model in use and how much context it may fill now, which moves with the
  // conversation: the percentages are of that, not of the window, as in stock.
  async readContext() {
    const q = this.q;
    if (this.reading) { this.again = true; return; }
    this.reading = true;
    const s = await q?.getSettings?.().catch(() => null);
    const c = await q?.getContextUsage?.({ detail: 'summary' }).catch(() => null);
    this.reading = false;
    if (this.again || q !== this.q) { this.again = false; return this.readContext(); }
    if (s?.applied) this.applied = s.applied;
    if (s?.effective) this.effective = s.effective; // all settings files and --settings, merged
    if (c) { this.budget = c.rawMaxTokens; this.sizes[this.applied.model] ??= windowOf(this.applied.model, this.budget); }
    this.onChange();
  }
  // Every engine message of the main conversation passes here.
  message(m) {
    if (m.type === 'rate_limit_event') {
      const i = m.rate_limit_info || {};
      const all = i.unifiedWindows || (i.rateLimitType ? { [i.rateLimitType]: i } : {});
      for (const k of ['five_hour', 'seven_day']) {
        const w = all[k];
        if (typeof w?.utilization === 'number' && w.resetsAt) { this.limits[k] = { used_percentage: percent(w.utilization), resets_at: w.resetsAt }; this.told.add(k); }
      }
      this.onChange();
    } else if (m.type === 'assistant' && !m.parent_tool_use_id && m.message?.usage && m.message.model !== '<synthetic>') {
      this.usage = m.message.usage; this.onChange(); this.readContext();
      if (m.message.content?.some?.(b => EDITS.has(b.name))) this.edited = true;
    } else if (m.type === 'stream_event' && !m.parent_tool_use_id && m.event.type === 'message_delta' && m.event.usage && this.usage && this.usage !== EMPTY) {
      // The message came with the count of its beginning; this is the whole reply's.
      this.usage = { ...this.usage, output_tokens: m.event.usage.output_tokens }; this.onChange();
    } else if (m.type === 'system' && m.subtype === 'compact_boundary') {
      this.usage = EMPTY; this.edited = true; this.onChange(); // its request's time is only in get_usage
    } else if (m.type === 'system' && m.subtype === 'session_title_changed') {
      this.title = m.title || null; this.onChange();
    } else if (m.type === 'system' && m.subtype === 'init') {
      if (m.cwd) this.cwd = m.cwd;
      if (m.scratchpad_dir) this.scratchpad = m.scratchpad_dir;
    } else if (m.type === 'result') {
      if (typeof m.total_cost_usd === 'number') this.cost.usd = m.total_cost_usd;
      // The session's total, but 0 when a local command (/model, /rename, /compact) ends.
      if (m.duration_api_ms > this.cost.api) this.cost.api = m.duration_api_ms;
      if (m.fast_mode_state) this.fast = m.fast_mode_state === 'on';
      for (const [id, u] of Object.entries(m.modelUsage || {})) if (u.contextWindow) this.sizes[id] = u.contextWindow;
      this.readContext(); // a /model may have come with this result
      // Lines added and removed, and a compaction's time, are only in get_usage.
      if (this.edited) { this.edited = false; this.readUsage(); }
    }
  }
  // Of a session started with --worktree; the engine names its folder with the first prompt.
  worktree(cwd, pass) {
    const name = flag(pass, '--worktree', '-w');
    if (name === null) return null;
    if (this.cwd) this.tree ||= this.cwd;
    const dir = this.tree || (name && path.join(cwd, '.claude', 'worktrees', name)), on = dir && branch(dir);
    return on && worktreeName(dir) ? { name: path.basename(dir), path: dir, branch: on, original_cwd: cwd, original_branch: branch(cwd) } : null;
  }
  json({ sessionId, cwd: launched, model, modelName, version, settings: files = {}, pass = [], vim }) {
    const settings = this.effective || files, tree = this.worktree(launched, pass), project = tree?.path || launched, cwd = this.cwd || project;
    const id = this.applied.model || model, u = this.usage, size = this.sizes[id] ?? windowOf(id);
    const input = u ? (u.input_tokens || 0) + (u.cache_creation_input_tokens || 0) + (u.cache_read_input_tokens || 0) : 0;
    const output = u?.output_tokens || 0, used = u ? Math.min(100, Math.round(input / (this.budget || size) * 100)) : null;
    const title = this.title || flag(pass, '--name', '-n'), agent = flag(pass, '--agent') || this.agent || settings.agent;
    const linked = worktreeName(cwd), origin = repo(cwd);
    return {
      session_id: sessionId, transcript_path: this.transcript || (sessionId ? transcriptPath(project, sessionId) : null), cwd,
      ...(this.scratchpad ? { scratchpad_dir: this.scratchpad } : {}),
      ...(this.promptId ? { prompt_id: this.promptId } : {}),
      ...(agent ? { agent_type: agent } : {}),
      ...(this.applied.effort ? { effort: { level: this.applied.effort } } : {}),
      ...(title ? { session_name: title } : {}),
      model: { id, display_name: modelName(id) },
      workspace: { current_dir: cwd, project_dir: project, added_dirs: [...settings.permissions?.additionalDirectories || [], ...addDirs(pass, launched)],
        ...(linked ? { git_worktree: linked } : {}), ...(origin ? { repo: origin } : {}) },
      version, output_style: { name: settings.outputStyle || 'default' },
      cost: { total_cost_usd: this.cost.usd, total_duration_ms: Date.now() - this.started, total_api_duration_ms: this.cost.api,
        total_lines_added: this.cost.added, total_lines_removed: this.cost.removed },
      context_window: { total_input_tokens: input, total_output_tokens: output, context_window_size: size,
        current_usage: u ? { input_tokens: u.input_tokens || 0, output_tokens: output,
          cache_creation_input_tokens: u.cache_creation_input_tokens || 0, cache_read_input_tokens: u.cache_read_input_tokens || 0 } : null,
        used_percentage: used, remaining_percentage: used === null ? null : 100 - used },
      exceeds_200k_tokens: input + output > 200000,
      fast_mode: this.fast, thinking: { enabled: settings.alwaysThinkingEnabled !== false || THINKS.test(id) },
      ...(Object.keys(this.limits).length ? { rate_limits: this.limits } : {}),
      ...(vim ? { vim: { mode: vim } } : {}),
      ...(agent ? { agent: { name: agent } } : {}),
      ...(tree ? { worktree: tree } : {}),
    };
  }
}

// The name given to a session with /rename or --name; null when it has none.
export const lastTitle = entries => entries.findLast(e => e?.type === 'custom-title')?.customTitle || null;

// The usage of a transcript's last reply, for a resumed session.
export function lastUsage(entries) {
  for (const e of entries.toReversed()) {
    if (e?.subtype === 'compact_boundary') return EMPTY;
    if (e?.type === 'assistant' && !e.isSidechain && e.message?.usage && e.message.model !== '<synthetic>') return e.message.usage;
  }
  return null;
}

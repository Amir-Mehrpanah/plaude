// What Claude Code hands the statusLine command on stdin, put together from what the
// engine reports: the plan's 5h/7d windows from `rate_limit_event`, cost from `result`,
// the rest asked for at the start and after a turn. Field for field as Claude Code
// 2.1.354 sends it (compared on the fake API), except `prompt_cache`,
// which the engine does not report.
import path from 'node:path';
import { transcriptPath } from './settings.js';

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

// The context right after a compaction, until the next reply.
export const EMPTY = { input_tokens: 0, output_tokens: 0, cache_creation_input_tokens: 0, cache_read_input_tokens: 0 };

export class StatusInfo {
  constructor(onChange = () => {}) { this.onChange = onChange; this.limits = {}; this.reset(); }
  // Another conversation; the plan's windows are the account's and stay.
  reset() {
    this.cost = { usd: 0, api: 0, added: 0, removed: 0 }; this.started = Date.now();
    this.usage = this.next = null; this.percentage = null; this.sizes = {}; this.applied = {}; this.fast = false; this.edited = false; this.promptId = null;
  }
  // At a start: the figures so far (a resumed session has cost and context already).
  // One get_usage is one read of the plan's usage, as Claude Code itself does at a start.
  start(q, usage) {
    this.reset(); this.q = q; this.usage = usage || null;
    return this.readContext().then(() => this.readUsage());
  }
  // The prompt being answered; there is none until the first one of this run.
  prompted(id) { this.promptId = id; this.onChange(); }
  async readUsage() {
    const q = this.q;
    const u = await q?.usage_EXPERIMENTAL_MAY_CHANGE_DO_NOT_RELY_ON_THIS_API_YET?.({ skipBehaviors: true }).catch(() => null);
    if (!u || q !== this.q) return;
    const s = u.session;
    if (s) {
      this.cost = { usd: s.total_cost_usd, api: s.total_api_duration_ms, added: s.total_lines_added, removed: s.total_lines_removed };
      this.started = Date.now() - s.total_duration_ms;
    }
    for (const k of ['five_hour', 'seven_day']) {
      const w = u.rate_limits?.[k];
      if (typeof w?.utilization === 'number' && w.resets_at) this.limits[k] = { used_percentage: w.utilization_precise ?? w.utilization, resets_at: seconds(w.resets_at) };
    }
    this.onChange();
  }
  // `usage`: that of a new reply, shown only together with the percentage it leads to.
  async readContext(usage) {
    const q = this.q;
    if (usage) this.next = usage;
    if (this.reading) { this.again = true; return; }
    this.reading = true;
    const [s, c] = await Promise.all([q?.getSettings?.().catch(() => null), q?.getContextUsage?.({ detail: 'summary' }).catch(() => null)]);
    this.reading = false;
    if (this.again || q !== this.q) { this.again = false; return this.readContext(); }
    if (this.next) { this.usage = this.next; this.next = null; }
    if (s?.applied) this.applied = s.applied;
    if (s?.effective) this.effective = s.effective; // all settings files and --settings, merged
    if (c) { this.percentage = c.percentage; this.sizes[this.applied.model] ??= c.rawMaxTokens; }
    this.onChange();
  }
  // Every engine message of the main conversation passes here.
  message(m) {
    if (m.type === 'rate_limit_event') {
      const i = m.rate_limit_info || {};
      const all = i.unifiedWindows || (i.rateLimitType ? { [i.rateLimitType]: i } : {});
      for (const k of ['five_hour', 'seven_day']) {
        const w = all[k];
        if (typeof w?.utilization === 'number' && w.resetsAt) this.limits[k] = { used_percentage: percent(w.utilization), resets_at: w.resetsAt };
      }
      this.onChange();
    } else if (m.type === 'assistant' && !m.parent_tool_use_id && m.message?.usage && m.message.model !== '<synthetic>') {
      this.readContext(m.message.usage);
      if (m.message.content?.some?.(b => EDITS.has(b.name))) this.edited = true;
    } else if (m.type === 'system' && m.subtype === 'compact_boundary') {
      this.usage = EMPTY; this.next = null; this.onChange();
    } else if (m.type === 'result') {
      if (typeof m.total_cost_usd === 'number') this.cost.usd = m.total_cost_usd;
      if (typeof m.duration_api_ms === 'number') this.cost.api = m.duration_api_ms;
      if (m.fast_mode_state) this.fast = m.fast_mode_state === 'on';
      for (const [id, u] of Object.entries(m.modelUsage || {})) if (u.contextWindow) this.sizes[id] = u.contextWindow;
      this.readContext(); // the window's size may have come with this result
      // Lines added and removed are only in get_usage.
      if (this.edited) { this.edited = false; this.readUsage(); }
    }
  }
  json({ sessionId, cwd, model, modelName, version, settings = {}, pass = [] }) {
    const id = this.applied.model || model, u = this.usage;
    const input = u ? (u.input_tokens || 0) + (u.cache_creation_input_tokens || 0) + (u.cache_read_input_tokens || 0) : 0;
    const output = u?.output_tokens || 0, used = u === EMPTY ? 0 : u ? this.percentage : null;
    return {
      session_id: sessionId, transcript_path: sessionId ? transcriptPath(cwd, sessionId) : null, cwd,
      ...(this.promptId ? { prompt_id: this.promptId } : {}),
      ...(this.applied.effort ? { effort: { level: this.applied.effort } } : {}),
      model: { id, display_name: modelName(id) },
      workspace: { current_dir: cwd, project_dir: cwd, added_dirs: [...settings.permissions?.additionalDirectories || [], ...addDirs(pass, cwd)] },
      version, output_style: { name: settings.outputStyle || 'default' },
      cost: { total_cost_usd: this.cost.usd, total_duration_ms: Date.now() - this.started, total_api_duration_ms: this.cost.api,
        total_lines_added: this.cost.added, total_lines_removed: this.cost.removed },
      context_window: { total_input_tokens: input, total_output_tokens: output, context_window_size: this.sizes[id] ?? 200000,
        current_usage: u ? { input_tokens: u.input_tokens || 0, output_tokens: output,
          cache_creation_input_tokens: u.cache_creation_input_tokens || 0, cache_read_input_tokens: u.cache_read_input_tokens || 0 } : null,
        used_percentage: used, remaining_percentage: used === null ? null : 100 - used },
      exceeds_200k_tokens: input + output > 200000,
      fast_mode: this.fast, thinking: { enabled: settings.alwaysThinkingEnabled !== false },
      ...(Object.keys(this.limits).length ? { rate_limits: this.limits } : {}),
    };
  }
}

// The usage of a transcript's last reply, for a resumed session.
export function lastUsage(entries) {
  for (const e of entries.toReversed()) {
    if (e?.subtype === 'compact_boundary') return EMPTY;
    if (e?.type === 'assistant' && !e.isSidechain && e.message?.usage && e.message.model !== '<synthetic>') return e.message.usage;
  }
  return null;
}

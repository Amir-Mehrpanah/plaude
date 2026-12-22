// Footer rendering: input box, status line, mode hint and the agent list.
// Pure functions of state -> array of styled lines, so they are unit-testable.
// The one deliberate difference from Claude Code: no blank row between the
// mode/hint row and the agent list.
import { C, fg, bold, faint, width, truncate, padEnd, graphemes } from './ansi.js';
import { painted } from './keywords.js';
import { wrapRows, rowAt, rowHome, inputWidth, viewportRows, viewport, shown } from './inputwrap.js';

export const MODE_LABEL = {
  default: ['⏸ manual mode on', C.dim],
  acceptEdits: ['⏵⏵ accept edits on', 147],
  plan: ['⏸ plan mode on', 73],
  auto: ['⏵⏵ auto mode on', C.yellow],
  bypassPermissions: ['⏵⏵ bypass permissions on', C.red],
  dontAsk: ['⏵⏵ don\'t ask mode on', C.red],
};

export function fmtDuration(ms) {
  const s = Math.max(0, Math.floor(ms / 1000));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${s % 60}s`;
  return `${Math.floor(m / 60)}h ${m % 60}m`;
}
export const fmtTokens = n => n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);

// A border with '↑ 3 more' set into it, for input rows scrolled out of view.
function border(cols, label) {
  if (!label) return '─'.repeat(cols);
  const t = ` ${label} `, n = width(t);
  const lead = n >= cols - 2 ? 0 : Math.min(3, cols - n - 1);
  return truncate('─'.repeat(lead) + t + '─'.repeat(Math.max(0, cols - lead - n)), cols, '');
}

// `max`: how many rows of text to show at once; more scroll with the cursor.
// `at.input`: which rows are shown, and the line the first is on (agentrows.js).
export function inputBox(st, cols, max = Infinity, at = {}) {
  const viewing = st.viewing && st.viewing !== 'main' ? st.agents.get(st.viewing) : null;
  const colour = viewing ? C.agentBorder : C.border;
  const prefix = st.bashMode ? fg(204, '! ') : '❯ ';
  const { text, pos = 0, base = 0, spans = [] } = st.input;
  const part = (a, b) => painted(text, spans, a, b, shown);
  const rows = st.input.rows || wrapRows(text, inputWidth(cols), base);
  const cur = rowAt(rows, pos), { from, to } = viewport(rows.length, cur, max);
  at.input = { line: 1, from, to };
  let top = border(cols, from ? `↑ ${from} more` : st.input.history);
  if (viewing) {
    const title = ` ${viewing.description} ─`;
    top = truncate(top, Math.max(0, cols - width(title)), '') + title;
  }
  const label = !viewing && !from && st.input.history;
  const lines = [label && top.includes(label) ? fg(colour, top.slice(0, top.indexOf(label))) + fg(C.dim, label) + fg(colour, top.slice(top.indexOf(label) + label.length)) : fg(colour, top)];
  if (text === '' && viewing) lines.push('❯ ' + faint(`Message @${viewing.subagent_type || 'agent'}…`));
  else if (text === '' && st.input.ghost) lines.push('❯ ' + (st.focus === 'input' ? `\x1b[7m${st.input.ghost[0]}\x1b[0m` + faint(st.input.ghost.slice(1)) : faint(st.input.ghost)));
  else for (let i = from; i < to; i++) {
    const r = rows[i], home = rowHome(r);
    let line = part(home, r.end);
    if (i === cur && st.focus === 'input') {
      const c = Math.max(home, pos), ch = c < r.end ? graphemes(text.slice(c, r.end))[0] : '';
      line = part(home, c) + '\x1b[7m' + (shown(ch) || ' ') + '\x1b[0m' + part(c + ch.length, r.end);
    }
    lines.push((i === 0 || (i === from && st.bashMode) ? prefix : '  ') + line); // Claude Code keeps the '!' in view
  }
  lines.push(fg(C.border, border(cols, to < rows.length ? `↓ ${rows.length - to} more` : '')));
  return lines;
}

export function hintLine(st) {
  if (st.exitHint) return fg(C.dim, st.exitHint);
  const rows = st.agentOrder(), agentCount = rows.filter(id => st.agents.has(id)).length; // workflows are not agents here
  if (st.focus === 'agents') {
    const sel = st.agentOrder()[st.agentSel];
    if (!sel) {
      const inAgent = st.viewing && st.viewing !== 'main';
      return fg(C.dim, inAgent ? 'main · enter to return · ↓ agents · ↑ prompt' : 'main · ↓ agents · ↑ prompt · esc to prompt');
    }
    if (st.workflows?.has(sel)) return st.workflows.hint(sel);
    const a = st.agents.get(sel);
    if (st.viewing === sel) return fg(C.dim, 'enter for main · ctrl+x ctrl+k to stop all agents');
    if (a.status === 'running') return fg(C.dim, 'enter to view · x to stop · ctrl+x ctrl+k to stop all agents');
    return fg(C.dim, 'enter to view · x to clear');
  }
  if (st.input?.again) return fg(C.dim, 'paste again to expand');
  const [label, col] = MODE_LABEL[st.permissionMode] || MODE_LABEL.default;
  const parts = [];
  const viewed = st.agents.get(st.viewing); // Escape there is for the agent
  if (viewed ? viewed.status === 'running' : st.busy && !st.input?.text) parts.push(viewed ? 'esc to stop' : 'esc to interrupt'); // not over a draft
  if (agentCount > 0) parts.push('↓ to manage');
  else parts.push(null);
  let s = (st.vimMode === 'INSERT' ? fg(C.dim, '-- INSERT -- ') : '') + fg(col, label);
  if (!rows.length) s += fg(C.dim, ' (shift+tab to cycle)');
  const extra = parts.filter(Boolean);
  if (extra.length) s += fg(C.dim, ' · ' + extra.join(' · '));
  return s;
}

// Which thread's chat is shown (src/tabs.js), ahead of the mode on the hint row, so it
// takes no row of its own: without tmux there is no band to mark it.
export function threadHint(st, cols) {
  if (!st.thread) return '';
  const label = truncate(st.thread.label, Math.max(8, Math.min(24, cols - 60)));
  return fg(C.userFg, [`thread ${st.thread.n}`, label].filter(Boolean).join(' · '))
    + fg(C.dim, (st.mainKey ? ` · ${st.mainKey} main` : '') + ' · ');
}

export function agentRows(st, cols, now = Date.now()) {
  const order = st.agentOrder();
  if (!order.length) return [];
  const rows = [];
  const nameW = st.workflows?.nameWidth(order.map(id => st.agents.get(id)).filter(Boolean).map(a => a.subagent_type || a.task_type || 'agent'));
  order.forEach((id, idx) => {
    const selected = st.focus === 'agents' && st.agentSel === idx;
    const viewing = (st.viewing || 'main') === id;
    if (st.workflows?.has(id)) return void rows.push(truncate(st.workflows.row(id, selected, nameW, now), cols));
    const lead = selected ? fg(C.select, '❯') + ' ' : '  ';
    const a = st.agents.get(id);
    const dot = viewing ? '●' : '◯';
    const kind = a.subagent_type || a.task_type || 'agent', left = `${dot} ${kind}`;
    const mark = a.status === 'failed' ? fg(211, dot) : dot;
    const end = a.endTime || now;
    let right = fmtDuration(end - a.startTime);
    if (a.tokens || a.status !== 'failed') right += ` · ↑ ${fmtTokens(a.tokens || 0)} tokens`;
    if (a.status !== 'running' && a.status !== 'completed') right = `${a.status} · ${right}`;
    const leftW = 2 + width(left) + 2;
    const desc = truncate(a.description, Math.max(4, cols - 2 - leftW - width(right) - 2));
    const pad = Math.max(1, cols - 2 - leftW - width(desc) - width(right));
    let line;
    if (selected || (viewing && st.focus === 'agents')) {
      const sty = s => viewing ? bold(fg(C.select, s)) : fg(C.select, s);
      line = lead + sty(left) + '  ' + sty(desc) + ' '.repeat(pad) + (viewing ? bold(right) : right);
    } else if (viewing) {
      line = lead + bold(`${mark} ${kind}`) + '  ' + bold(desc) + ' '.repeat(pad) + bold(right);
    } else {
      line = lead + (a.status === 'failed' ? mark + ' ' + fg(C.dim, kind) : fg(C.dim, left)) + '  ' + fg(C.dim, desc) + ' '.repeat(pad) + fg(C.dim, right);
    }
    rows.push(line);
  });
  return rows;
}

// `at` is filled with the lines the input's and the agents' rows are on (agentrows.js).
export function footer(st, cols, now, at = {}) {
  if (st.prompt?.whole) return st.prompt.render(cols, now); // nothing under it
  const lines = [];
  if (st.help && !st.prompt) return [...inputBox(st, cols, st.screenRows ? viewportRows(st.screenRows) : Infinity, at), ...st.help(cols)];
  if (!st.prompt?.bare || st.prompt.held) for (const l of st.statusLine || []) lines.push('  ' + fg(C.dim, truncate(l, cols - 2)));
  const typing = !st.prompt || st.prompt.held; // held: a draft is being finished first
  if (typing) lines.push('  ' + threadHint(st, cols) + hintLine(st));
  // No blank row here (the difference from Claude Code, issues #83402/#60850).
  const rows = agentRows(st, cols, now);
  if (rows.length) at.rows = { line: lines.length, order: st.agentOrder() };
  lines.push(...rows);
  const prompt = st.prompt ? st.prompt.render(cols) : [];
  if (!typing) return [...prompt, ...lines];
  // Inline, the input takes what the screen has left (less the borders and
  // the row draw() keeps free): rows beyond it could not be redrawn.
  const max = !st.screenRows ? Infinity : st.fullscreen ? viewportRows(st.screenRows) : Math.max(1, st.screenRows - 3 - lines.length);
  const box = inputBox(st, cols, max, at);
  // Over the input: the menu of commands or files (src/menu.js); behind it a command's arguments.
  const menu = st.menu && !st.prompt ? st.menu.rows(cols) : [], hint = st.menu && !st.prompt && box.length === 3 && st.menu.hint();
  if (hint) box[1] = truncate(box[1] + fg(C.dim, hint), cols - 1);
  if (menu.length) at.menu = 0;
  if (at.input) at.input.line += menu.length;
  if (at.rows) at.rows.line += box.length + menu.length;
  return [...prompt, ...menu, ...box, ...lines];
}
export { padEnd };
// Claude Code's agent-row token count (task_progress usage.total_tokens): the
// latest API usage of the agent, input + cache creation + cache read + output.
export const usageTotal = u => (u?.input_tokens || 0) + (u?.cache_creation_input_tokens || 0) + (u?.cache_read_input_tokens || 0) + (u?.output_tokens || 0);

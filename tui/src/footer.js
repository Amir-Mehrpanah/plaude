// Footer rendering: input box, status line, mode hint and the agent list.
// Pure functions of state -> array of styled lines, so they are unit-testable.
// The one deliberate difference from Claude Code: no blank row between the
// mode/hint row and the agent list.
import { C, fg, bold, faint, width, truncate, padEnd, graphemes } from './ansi.js';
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
export function inputBox(st, cols, max = Infinity) {
  const viewing = st.viewing && st.viewing !== 'main' ? st.agents.get(st.viewing) : null;
  const colour = viewing ? C.agentBorder : C.border;
  const prefix = st.bashMode ? fg(204, '! ') : '❯ ';
  const { text, pos = 0, base = 0 } = st.input;
  const rows = st.input.rows || wrapRows(text, inputWidth(cols), base);
  const cur = rowAt(rows, pos), { from, to } = viewport(rows.length, cur, max);
  let top = border(cols, from ? `↑ ${from} more` : '');
  if (viewing) {
    const title = ` ${viewing.description} ─`;
    top = truncate(top, Math.max(0, cols - width(title)), '') + title;
  }
  const lines = [fg(colour, top)];
  if (text === '' && viewing) lines.push('❯ ' + faint(`Message @${viewing.subagent_type || 'agent'}…`));
  else for (let i = from; i < to; i++) {
    const r = rows[i], home = rowHome(r);
    let line = shown(text.slice(home, r.end));
    if (i === cur && st.focus === 'input') {
      const c = Math.max(home, pos), ch = c < r.end ? graphemes(text.slice(c, r.end))[0] : '';
      line = shown(text.slice(home, c)) + '\x1b[7m' + (shown(ch) || ' ') + '\x1b[0m' + shown(text.slice(c + ch.length, r.end));
    }
    lines.push((i === 0 ? prefix : '  ') + line);
  }
  lines.push(fg(C.border, border(cols, to < rows.length ? `↓ ${rows.length - to} more` : '')));
  return lines;
}

export function hintLine(st) {
  const agentCount = [...st.agents.values()].length;
  if (st.focus === 'agents') {
    const sel = st.agentOrder()[st.agentSel];
    if (!sel) {
      const inAgent = st.viewing && st.viewing !== 'main';
      return fg(C.dim, inAgent ? 'main · enter to return · ↓ agents · ↑ prompt' : 'main · ↓ agents · ↑ prompt · esc to prompt');
    }
    const a = st.agents.get(sel);
    if (st.viewing === sel) return fg(C.dim, 'enter for main · ctrl+x ctrl+k to stop all agents');
    if (a.status === 'running') return fg(C.dim, 'enter to view · x to stop · ctrl+x ctrl+k to stop all agents');
    return fg(C.dim, 'enter to view · x to clear');
  }
  const [label, col] = MODE_LABEL[st.permissionMode] || MODE_LABEL.default;
  const parts = [];
  if (st.busy) parts.push('esc to stop');
  if (agentCount > 0) parts.push('↓ to manage');
  else parts.push(null);
  let s = (st.vimMode === 'INSERT' ? fg(C.dim, '-- INSERT -- ') : '') + fg(col, label);
  if (agentCount === 0) s += fg(C.dim, ' (shift+tab to cycle)');
  const extra = parts.filter(Boolean);
  if (extra.length) s += fg(C.dim, ' · ' + extra.join(' · '));
  return s;
}

export function agentRows(st, cols, now = Date.now()) {
  const order = st.agentOrder();
  if (!order.length) return [];
  const rows = [];
  order.forEach((id, idx) => {
    const selected = st.focus === 'agents' && st.agentSel === idx;
    const viewing = (st.viewing || 'main') === id;
    const lead = selected ? fg(C.select, '❯') + ' ' : '  ';
    const a = st.agents.get(id);
    const dot = viewing ? '●' : '◯';
    const left = `${dot} ${a.subagent_type || a.task_type || 'agent'}`;
    const end = a.endTime || now;
    let right = `${fmtDuration(end - a.startTime)} · ↑ ${fmtTokens(a.tokens || 0)} tokens`;
    if (a.status !== 'running') right = `${a.status} · ${right}`;
    const leftW = 2 + width(left) + 2;
    const desc = truncate(a.description, Math.max(4, cols - 2 - leftW - width(right) - 2));
    const pad = Math.max(1, cols - 2 - leftW - width(desc) - width(right));
    let line;
    if (selected || (viewing && st.focus === 'agents')) {
      const sty = s => viewing ? bold(fg(C.select, s)) : fg(C.select, s);
      line = lead + sty(left) + '  ' + sty(desc) + ' '.repeat(pad) + (viewing ? bold(right) : right);
    } else if (viewing) {
      line = lead + left + '  ' + desc + ' '.repeat(pad) + right;
    } else {
      line = lead + fg(C.dim, left) + '  ' + fg(C.dim, desc) + ' '.repeat(pad) + fg(C.dim, right);
    }
    rows.push(line);
  });
  return rows;
}

export function footer(st, cols, now) {
  const lines = [];
  if (!st.prompt?.bare) for (const l of st.statusLine || []) lines.push('  ' + fg(C.dim, truncate(l, cols - 2)));
  if (!st.prompt) lines.push('  ' + hintLine(st));
  // No blank row here (the difference from Claude Code, issues #83402/#60850).
  lines.push(...agentRows(st, cols, now));
  if (st.suggestions?.length) {
    st.suggestions.forEach((s, i) => {
      const t = padEnd(s.name, 26) + (s.description || '');
      lines.push('  ' + (i === st.suggestionSel ? fg(C.select, truncate(t, cols - 2)) : fg(C.dim, truncate(t, cols - 2))));
    });
  }
  if (st.prompt) return [...st.prompt.render(cols), ...lines];
  // Inline, the input takes what the screen has left (less the borders, the tab row and
  // the row draw() keeps free): rows beyond it could not be redrawn.
  const max = !st.screenRows ? Infinity : st.fullscreen ? viewportRows(st.screenRows) : Math.max(1, st.screenRows - 4 - lines.length);
  return [...inputBox(st, cols, max), ...lines];
}
export { padEnd };
// Claude Code's agent-row token count (task_progress usage.total_tokens): the
// latest API usage of the agent, input + cache creation + cache read + output.
export const usageTotal = u => (u?.input_tokens || 0) + (u?.cache_creation_input_tokens || 0) + (u?.cache_read_input_tokens || 0) + (u?.output_tokens || 0);

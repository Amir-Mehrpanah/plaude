// Footer rendering: input box, status line, mode hint and the agent list.
// Pure functions of state -> array of styled lines, so they are unit-testable.
// The one deliberate difference from Claude Code: no blank row between the
// mode/hint row and the agent list.
import { C, fg, bold, faint, width, truncate, padEnd } from './ansi.js';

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

export function inputBox(st, cols) {
  const viewing = st.viewing && st.viewing !== 'main' ? st.agents.get(st.viewing) : null;
  const colour = viewing ? C.agentBorder : C.border;
  let top = fg(colour, '─'.repeat(cols));
  if (viewing) {
    const title = ` ${viewing.description} ─`;
    top = fg(colour, '─'.repeat(Math.max(0, cols - width(title))) + title);
  }
  const lines = [top];
  const prefix = st.bashMode ? fg(204, '! ') : '❯ ';
  const text = st.input.text;
  if (text === '' && viewing) lines.push('❯ ' + faint(`Message @${viewing.subagent_type || 'agent'}…`));
  else {
    const rows = text.split('\n');
    rows.forEach((r, i) => {
      let shown = r;
      if (st.input.cursorRow === i && st.focus === 'input') {
        const c = st.input.cursorCol;
        const ch = shown[c] ?? ' ';
        shown = shown.slice(0, c) + '\x1b[7m' + ch + '\x1b[0m' + shown.slice(c + 1);
      }
      lines.push((i === 0 ? prefix : '  ') + shown);
    });
  }
  lines.push(fg(C.border, '─'.repeat(cols)));
  return lines;
}

export function hintLine(st) {
  const agentCount = [...st.agents.values()].length;
  if (st.focus === 'agents') {
    const sel = st.agentOrder()[st.agentSel];
    if (!sel || sel === 'main') return fg(C.dim, '↑/↓ to select');
    const a = st.agents.get(sel);
    if (st.viewing === sel) return fg(C.dim, '↑/↓ to select · ctrl+x ctrl+k to stop all agents');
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
  if (order.length <= 1) return [];
  const rows = [];
  order.forEach((id, idx) => {
    const selected = st.focus === 'agents' && st.agentSel === idx;
    const viewing = (st.viewing || 'main') === id;
    const lead = selected ? fg(C.select, '❯') + ' ' : '  ';
    if (id === 'main') {
      const dot = viewing ? '●' : '◯';
      const body = `${dot} main`;
      rows.push(lead + (viewing ? bold(body) : fg(C.dim, body)));
      return;
    }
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
  if (st.prompt) lines.push(...st.prompt.render(cols));
  else lines.push(...inputBox(st, cols));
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
  return lines;
}
export { padEnd };
// Claude Code's agent-row token count (task_progress usage.total_tokens): the
// latest API usage of the agent, input + cache creation + cache read + output.
export const usageTotal = u => (u?.input_tokens || 0) + (u?.cache_creation_input_tokens || 0) + (u?.cache_read_input_tokens || 0) + (u?.output_tokens || 0);

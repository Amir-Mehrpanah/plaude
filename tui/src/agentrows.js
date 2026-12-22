// The agent rows under the input: when a finished agent's row goes, what the transcript
// says about its end, and the mouse on the rows and in the input. All as Claude Code
// 2.1.354 was seen to do it in a private tmux (test/agentrows.test.js).
import { clear } from './pastes.js';
import { C, fg, bg, padEnd } from './ansi.js';
import { fmtDuration } from './footer.js';
import { clickOffset } from './inputwrap.js';

// A completed agent's row goes at once, a failed or stopped one's this long after it
// ended or its transcript was left, whichever is later. The transcript on screen keeps
// its row. Only the row goes: the agent's record stays in app.agents.
export const KEEP_MS = 30000;
const ENDED = ['completed', 'failed', 'stopped'];
// The time an agent's row goes; Infinity while there is no such time yet.
export function goesAt(a, viewing) {
  if (a.cleared) return 0;
  if (a.id === viewing || !ENDED.includes(a.status)) return Infinity;
  return a.status === 'completed' ? 0 : Math.max(a.endTime || 0, a.leftAt || 0) + KEEP_MS;
}

// Keep the list's selection on its agent while rows come and go. A selected row that
// went leaves the main position selected; with no rows left the input has the focus.
export function settle(app, order = app.agentOrder()) {
  if (app.focus === 'agents' && app.rowOrder && app.agentSel >= 0) {
    const id = app.rowOrder[app.agentSel];
    if (id !== undefined) app.agentSel = Math.max(order.indexOf(id), app.topRow?.(order) ?? -1);
  }
  if (app.focus === 'agents' && !order.length) app.focus = 'input';
  app.rowOrder = order;
  // A redraw when the next row is due to go: nothing else may happen until then.
  clearTimeout(app.rowTimer);
  const next = Math.min(...order.map(id => (app.agents.has(id) ? goesAt(app.agents.get(id), app.viewing) : app.workflows.goesAt(app.workflows.runs.get(id)))));
  if (next < Infinity) { app.rowTimer = setTimeout(() => app.render(), Math.max(0, next - Date.now()) + 5); app.rowTimer.unref?.(); }
}

// The transcript's line about an agent's end: { text, colour of its dot }.
export function endLine({ status, name, summary, ms }) {
  if (status === 'completed') return { text: `Agent "${name}" finished` + fg(C.dim, ` · ${fmtDuration(ms || 0)}`), dotColour: C.green };
  if (status === 'stopped') return { text: `Agent "${name}" was stopped by user`, dotColour: C.yellow };
  // The engine's summary is the bare reason, the transcript's the whole sentence.
  return { text: summary?.startsWith('Agent "') ? summary : `Agent "${name}" failed` + (summary ? `: ${summary}` : ''), dotColour: 211 };
}
// The same from the <task-notification> a session's transcript keeps; null if it is not
// about an agent.
export function parseEnd(text) {
  const tag = t => new RegExp(`<${t}>([\\s\\S]*?)</${t}>`).exec(text)?.[1]?.trim();
  const summary = tag('summary'), name = /^Agent "([\s\S]*)" (?:finished|failed|was stopped)/.exec(summary || '')?.[1];
  return name === undefined ? null : { status: tag('status') === 'killed' ? 'stopped' : tag('status'), name, summary, ms: Number(tag('duration_ms')) || 0 };
}
export const INTERRUPTED = `\x1b[3m${fg(C.dim, '∷ Interrupted · What should Claude do instead?')}\x1b[0m`;

// ---- the mouse. `at` is what footer() says of its lines: { input: { line, from, to },
// rows: { line, order } }; `top` is the screen row (1-based) of its first line.
export function target(app, x, y) {
  const { at, top, cols } = app.footAt || {};
  if (!at || app.prompt) return null;
  const row = at.rows ? y - top - at.rows.line : -1;
  if (row >= 0 && row < at.rows.order.length) return x <= cols - 2 ? { agent: at.rows.order[row] } : null;
  const line = at.input ? y - top - at.input.line : -1;
  return line >= 0 && line < at.input.to - at.input.from ? { input: at.input.from + line } : null;
}
// The row under the pointer has a grey background; `foot` is changed in place.
export function hover(app, foot, first) {
  const id = app.pointer && target(app, app.pointer.x, app.pointer.y)?.agent;
  app.hovered = id || null;
  if (!id) return;
  const i = first + app.footAt.at.rows.line + app.footAt.at.rows.order.indexOf(id);
  foot[i] = bg(C.userBg, padEnd(foot[i], app.footAt.cols - 2).replaceAll('\x1b[0m', `\x1b[0m\x1b[48;5;${C.userBg}m`));
}
// A click acts on release, on the row or the cell it was pressed on; the middle and the
// right button do nothing. True if the report was for the rows or the input.
export function mouse(app, m) {
  if (m.b & 32) { // the pointer moved
    app.pointer = { x: m.x, y: m.y };
    if (app.press && (m.x !== app.press.x || m.y !== app.press.y)) app.press = null;
    if ((target(app, m.x, m.y)?.agent || null) !== (app.hovered || null)) app.render();
    return true;
  }
  if (m.b & 3) return false;
  const t = target(app, m.x, m.y);
  if (!m.up) { app.press = t && { x: m.x, y: m.y, ...t }; return !!t; }
  const p = app.press; app.press = null;
  if (!p || !t) return !!t;
  if (t.agent && t.agent === p.agent && app.workflows?.has(t.agent)) app.workflows.open(app.workflows.runs.get(t.agent));
  else if (t.agent && t.agent === p.agent) { if (app.viewing !== t.agent) app.view(t.agent); selectRow(app, t.agent); app.render(); }
  else if (t.input !== undefined && p.x === m.x && p.y === m.y && m.x > 2) {
    const e = app.editor;
    e.pos = clear(e.text, clickOffset(e.text, e.rows()[t.input], m.x - 3), -1); e.goal = null;
    app.focus = 'input'; app.render();
  }
  return true;
}
// With the keys in the list, a click selects the row as well; otherwise they stay in the input.
function selectRow(app, id) { if (app.focus === 'agents') app.agentSel = app.agentOrder().indexOf(id); }

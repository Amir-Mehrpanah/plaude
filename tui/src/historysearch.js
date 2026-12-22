// ctrl+r: "Search prompts", as Claude Code 2.1.354 was seen to show it in a private tmux at
// 60 to 200 columns (test/menu.test.js).
import { Pastes } from './pastes.js';
import { C, fg, bold, width, truncate, wrap, padEnd, graphemes } from './ansi.js';

// A prompt with its folded pastes written out, which the filter looks through and the box shows.
function whole(e) {
  if (e.whole !== undefined) return e.whole;
  const p = new Pastes();
  if (e.items) p.items = new Map(Object.entries(e.items).map(([id, x]) => [Number(id), x]));
  return e.whole = p.written(e.display);
}

const SCOPES = ['everywhere', 'session', 'project'];

// `all`: every prompt of history.jsonl, oldest first. The draft is the first filter.
export const openSearch = (app, all) => ({ all, q: app.editor.text, sel: 0, scope: SCOPES[0] });

// Newest first and each text once; what only has the letters in that order comes last.
export function searchMatches(app) {
  const { all, q, scope } = app.search, t = q.trim().toLowerCase(), seen = new Set(), exact = [], loose = [];
  for (let i = all.length - 1; i >= 0; i--) {
    const e = all[i], text = whole(e);
    if (seen.has(text) || (scope === 'session' && e.sessionId !== app.sessionId) || (scope === 'project' && e.project !== app.cwd)) continue;
    const d = text.toLowerCase(), hit = d.includes(t) || e.display.toLowerCase().includes(t) ? exact : inOrder(t, d) ? loose : null;
    if (hit) { hit.push(e); seen.add(text); }
  }
  return [...exact, ...loose];
}
function inOrder(q, text) {
  let at = -1;
  for (const c of q) if ((at = text.indexOf(c, at + 1)) < 0) return false;
  return true;
}

export function searchFooter(app, cols, rows) {
  const sr = app.search, m = searchMatches(app), list = Math.max(1, Math.min(7, rows - 9)), first = t => t.split('\n')[0].trimEnd();
  const out = ['─'.repeat(cols), '  ' + bold('Search prompts ' + fg(C.select, '· ' + sr.scope))];
  const filter = `  ${fg(C.select, '⌕')} ` + (sr.q ? sr.q.replace(/\n/g, ' ') + '\x1b[7m \x1b[0m' : `\x1b[7mF\x1b[0m${fg(C.dim, 'ilter history…')}`);
  const keys = t => ['', ...wrap(t, cols - 4).map(l => '  ' + fg(C.dim, l))];
  if (!m.length) return [...out, '  ' + fg(C.dim, truncate(sr.q ? `No prompts match "${sr.q}"` : 'No prompts yet', cols - 4)), ...Array(list).fill(''), filter, ...keys('ctrl+s to change scope · esc to cancel')];
  // The rows shown move only as far as the selection needs.
  sr.sel = Math.min(sr.sel, m.length - 1);
  sr.from = Math.max(0, Math.min(Math.max(sr.from || 0, sr.sel - list + 1), sr.sel, m.length - list));
  const shown = m.slice(sr.from, sr.from + list), side = cols >= 100; // else the box stands under the list
  const room = Math.max(4, side ? Math.floor(cols / 2) - 12 : cols - 17);
  const texts = shown.map(e => truncate(first(e.display), room)), listW = 13 + Math.max(...texts.map(width)) + 2;
  const left = shown.map((e, i) => {
    const on = sr.from + i === sr.sel, age = padEnd(ago(e.timestamp), 7) + ' ';
    return `  ${on ? fg(C.select, '❯') : ' '} ${fg(C.dim, age)}${on ? fg(C.select, ' ' + texts[i]) : ' ' + texts[i]}`;
  }).reverse();
  while (left.length < list) left.unshift('');
  const older = m.length - sr.from - shown.length;
  left.unshift([older && `↑ ${older} more`, sr.from && `↓ ${sr.from} more`].filter(Boolean).map((t, i) => (i ? '  ' : '    ') + fg(C.dim, t)).join(''));
  const boxW = Math.max(20, side ? cols - 2 - listW : cols - 4), dim = s => `\x1b[2m${s}\x1b[0m`;
  let text = wrap(whole(m[sr.sel]), boxW - 4);
  if (text.length > list - 1) text = [...text.slice(0, list - 2), `… +${text.length - list + 2} lines`];
  const box = [dim(`╭${'─'.repeat(boxW - 2)}╮`), ...Array.from({ length: list - 1 }, (_, i) => `${dim('│')} ${fg(C.dim, padEnd(text[i] || '', boxW - 3))}${dim('│')}`), dim(`╰${'─'.repeat(boxW - 2)}╯`)];
  return [...out, ...(side ? left.map((l, i) => padEnd(l, listW) + box[i]) : [...left, ...box.map(l => '  ' + l)]), filter,
    ...keys('↑/↓ to navigate · ctrl+s to change scope · enter to use · esc to cancel')];
}

export function searchKey(app, k) {
  const sr = app.search, m = searchMatches(app), type = q => { sr.q = q; sr.sel = sr.from = 0; };
  if (k.name === 'escape' || (k.ctrl && k.name === 'c')) app.search = null;
  else if (k.name === 'return' || (k.name === 'tab' && !k.shift)) { if (m[sr.sel]) { const e = m[sr.sel], text = app.editor.pastes.adopt(e.display, e.items || {}, true); app.search = null; app.editor.put({ text, pos: text.length }); } }
  else if (k.ctrl && k.name === 's') { sr.scope = SCOPES[(SCOPES.indexOf(sr.scope) + 1) % SCOPES.length]; sr.sel = sr.from = 0; }
  else if (k.name === 'up' || (k.ctrl && ['r', 'p'].includes(k.name))) sr.sel = Math.min(Math.max(0, m.length - 1), sr.sel + 1);
  else if (k.name === 'down' || (k.ctrl && k.name === 'n')) sr.sel = Math.max(0, sr.sel - 1);
  else if (k.ctrl && k.name === 'u') type('');
  else if (k.name === 'backspace') type(graphemes(sr.q).slice(0, -1).join(''));
  else if (k.paste !== undefined) type(sr.q + k.paste);
  else if (k.seq && !k.ctrl && !k.meta && k.seq >= ' ' && !/^(left|right|home|end|delete|pageup|pagedown|tab)$/.test(k.name || '') && k.seq[0] !== '\x1b') type(sr.q + k.seq);
}

export function ago(ts) {
  const s = Math.max(0, Math.floor((Date.now() - ts) / 1000)), m = Math.floor(s / 60), h = Math.floor(m / 60), d = Math.floor(h / 24);
  return (s < 60 ? `${s}s` : m < 60 ? `${m}m` : h < 24 ? `${h}h` : d < 7 ? `${d}d` : d < 30 ? `${Math.floor(d / 7)}w` : d < 365 ? `${Math.floor(d / 30)}mo` : `${Math.floor(d / 365)}y`) + ' ago';
}

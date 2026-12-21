// Full-height screens that replace the input box: /model and /config.
// Layout, text and colours follow pane captures of Claude Code 2.1.353 on the
// fake API (see test/screens.test.js). Pure state + render; app.js applies results.
import { C, fg, bold, inverse, width, padEnd } from './ansi.js';

const ORANGE = 174;
const tabSel = s => `\x1b[1m\x1b[38;5;16m\x1b[48;5;153m${s}\x1b[0m`;

// Word-wrap keeping the breaking space at the end of the line (as Ink does).
export function wrapKeep(text, w) {
  const out = []; let line = '';
  for (const tok of String(text).split(/(?<= )/)) {
    if (line && width(line + tok.trimEnd()) > w) { out.push(line); line = tok; } else line += tok;
  }
  if (line) out.push(line);
  return out;
}

// ---------------------------------------------------------------- /model
export const EFFORT = {
  low: ['○', 'Low'], medium: ['◐', 'Medium'], high: ['●', 'High'], xhigh: ['◉', 'xHigh'], max: ['◉', 'Max'],
};
export const DEFAULT_EFFORT = 'medium';
// Short name shown in the header and result lines: "Opus 5.5", from the row description.
export function shortName(m) {
  if (!m) return '';
  const cur = /currently ([^)]+)\)/.exec(m.description || '');
  if (cur) return cur[1];
  return (m.description || '').split(' · ')[0] || m.displayName;
}
export const modelLabel = m => m.value === 'default' ? 'Default (recommended)' : m.displayName;

export function modelScreen({ models, current, effort }) {
  const sel = Math.max(0, models.findIndex(m => m.value === current));
  return { kind: 'model', bare: true, models, current, sel, effort: effort || DEFAULT_EFFORT, effortSet: !!effort, options: models };
}
export function levelsFor(m) {
  const l = (m?.supportedEffortLevels || ['low', 'medium', 'high', 'xhigh']).filter(x => x !== 'max');
  return m && m.supportsEffort === false ? [] : l;
}
// Returns null (stay open) or an action {type:'cancel'|'save'|'session', model, effort}.
export function modelKey(p, k) {
  const n = p.models.length;
  if (k.name === 'up') p.sel = (p.sel + n - 1) % n;
  else if (k.name === 'down' || k.name === 'tab') p.sel = (p.sel + 1) % n;
  else if (k.name === 'left' || k.name === 'right') {
    const lv = levelsFor(p.models[p.sel]); const i = lv.indexOf(p.effort);
    if (lv.length) { p.effort = lv[Math.max(0, Math.min(lv.length - 1, (i < 0 ? lv.indexOf(DEFAULT_EFFORT) : i) + (k.name === 'right' ? 1 : -1)))]; p.effortSet = true; }
  } else if (k.name === 'return') return { type: 'save', model: p.models[p.sel], effort: p.effort, effortSet: p.effortSet };
  else if (k.seq === 's') return { type: 'session', model: p.models[p.sel], effort: p.effort, effortSet: p.effortSet };
  else if (k.name === 'escape' || (k.ctrl && k.name === 'c')) return { type: 'cancel' };
  else if (/^[1-9]$/.test(k.seq || '') && p.models[Number(k.seq) - 1]) p.sel = Number(k.seq) - 1;
  return null;
}
export function renderModel(p, cols) {
  const { models, current } = p;
  const nameW = Math.max(...models.map(m => modelLabel(m).length + 4));
  const descCol = 4 + 3 + nameW;
  const l = ['▔'.repeat(cols), '  ' + bold('Select model'), '  ' + fg(C.dim, 'Your pick is the default for new sessions. For other models, use --model.'), ''];
  models.forEach((m, i) => {
    const on = i === p.sel, isCur = m.value === current, name = modelLabel(m);
    const nm = isCur ? fg(C.green, name) + ' ' + fg(C.green, '✔') : on ? fg(C.select, name) : name;
    const pad = ' '.repeat(Math.max(1, nameW - name.length - (isCur ? 2 : 0)));
    const head = '  ' + (on ? fg(C.select, '❯') : ' ') + ' ' + fg(C.dim, `${i + 1}. `) + nm + pad;
    const rows = wrapKeep(m.description || '', Math.max(10, cols - descCol));
    rows.forEach((r, j) => {
      let d = fg(C.dim, r);
      // Fable's model name is drawn in the Claude orange, as in Claude Code.
      if (j === 0 && /fable/i.test(m.value) && r.includes(' · ')) { const k = r.indexOf(' · '); d = fg(ORANGE, r.slice(0, k)) + fg(C.dim, r.slice(k)); }
      l.push((j === 0 ? head : ' '.repeat(descCol)) + d);
    });
  });
  l.push('');
  const lv = levelsFor(models[p.sel]);
  if (lv.length) {
    const e = lv.includes(p.effort) ? p.effort : DEFAULT_EFFORT;
    const [sym, name] = EFFORT[e];
    l.push('  ' + fg(ORANGE, sym) + fg(C.dim, ` ${name} effort${e === DEFAULT_EFFORT && !p.effortSet ? ' (default)' : ''} ←/→ to adjust`));
  } else l.push('  ' + fg(C.dim, 'Effort not supported for this model'));
  l.push('', '  ' + fg(C.dim, '↑/↓ to navigate · s to use this session only · enter to save · esc to cancel'));
  return l;
}

// ---------------------------------------------------------------- /config
// Rows in Claude Code 2.1.353's order. key: settings.json key the row writes
// (null = shown but not yet writable from claude-tui). type: bool | enum | open.
const on = v => v ? 'on' : 'off';
const MODE_NAMES = { default: 'Manual', acceptEdits: 'Accept edits', plan: 'Plan', auto: 'Auto', bypassPermissions: 'Bypass permissions', dontAsk: "Don't ask" };
export const CONFIG_ROWS = [
  { label: 'Auto-compact', key: 'autoCompactEnabled', def: true, type: 'bool' },
  { label: 'Auto-compact window', type: 'open', value: s => s.autoCompactEnabled === false ? 'auto' : 'auto (400k tokens)' },
  { label: 'Idle compaction', key: null, def: true, type: 'bool' },
  { label: 'Continue automatically at usage limit', key: null, def: true, type: 'bool' },
  { label: 'Switch models when a message is flagged', type: 'open', value: () => 'Switch automatically' },
  { label: 'Show tips', key: 'spinnerTipsEnabled', def: true, type: 'bool' },
  { label: 'Reduce motion', key: 'prefersReducedMotion', def: false, type: 'bool' },
  { label: 'Thinking mode', key: 'alwaysThinkingEnabled', def: true, type: 'bool', disabled: true },
  { label: 'Session recap', key: null, def: true, type: 'bool' },
  { label: 'Rewind code (checkpoints)', key: null, def: true, type: 'bool' },
  { label: 'Dynamic workflows', key: null, def: true, type: 'bool' },
  { label: 'Ultracode keyword trigger', key: null, def: true, type: 'bool' },
  { label: 'Dynamic workflow size', type: 'enum', value: () => 'medium (default)' },
  { label: 'Verbose output', key: 'verbose', def: false, type: 'bool' },
  { label: 'Terminal progress bar', key: null, def: true, type: 'bool' },
  { label: 'Show turn duration', key: null, def: true, type: 'bool' },
  { label: 'Time format', type: 'open', value: () => 'auto' },
  { label: 'Default permission mode', type: 'enum', value: s => MODE_NAMES[s.permissions?.defaultMode || 'default'] || 'Manual' },
  { label: 'Worktree base ref', type: 'enum', value: s => s.worktreeBaseRef || 'fresh' },
  { label: 'Use auto mode during plan', key: null, def: true, type: 'bool' },
  { label: 'Respect .gitignore in file picker', key: 'respectGitignore', def: true, type: 'bool' },
  { label: 'Skip the /copy picker', key: null, def: false, type: 'bool' },
  { label: 'Copy on select', key: 'copyOnSelect', def: true, type: 'bool', global: true },
  { label: 'Auto-scroll', key: null, def: true, type: 'bool' },
  { label: 'Open agents view by default', key: null, def: false, type: 'bool' },
  { label: '← opens agents', key: null, def: true, type: 'bool' },
  { label: 'Auto-update channel', type: 'open', value: s => process.env.DISABLE_AUTOUPDATER ? 'disabled (set by env: DISABLE_AUTOUPDATER)' : (s.autoUpdatesChannel || 'latest') },
  { label: 'Theme', type: 'open', value: (s, g) => ({ dark: 'Dark mode', light: 'Light mode' })[g.theme || 'dark'] || g.theme },
  { label: 'Local notifications', type: 'enum', value: () => 'Auto' },
  { label: 'Output style', type: 'open', value: s => s.outputStyle || 'default' },
];
export const TABS = ['Status', 'Config', 'Usage', 'Stats'];
const LABEL_W = 44;

export function configScreen({ settings, global = {}, info = {} }) {
  return { kind: 'config', bare: true, settings: { ...settings }, global, info, tab: 1, focus: 'search', query: '', sel: 0, top: 0, changes: [], rows: 35 };
}
export function rowValue(r, s, g) {
  if (r.global) s = g;
  if (r.type === 'bool') return on(r.key && s[r.key] !== undefined ? s[r.key] : r.def);
  return r.value(s, g);
}
export const filtered = p => p.query ? CONFIG_ROWS.filter(r => r.label.toLowerCase().includes(p.query.toLowerCase())) : CONFIG_ROWS;

// Returns null (stay open), {type:'close'} or {type:'set', key, value, label, shown}.
export function configKey(p, k) {
  const rows = filtered(p), n = rows.length;
  if (p.focus === 'tabs' || p.tab !== 1) {
    if (k.name === 'left') p.tab = (p.tab + TABS.length - 1) % TABS.length;
    else if (k.name === 'right' || k.name === 'tab') p.tab = (p.tab + 1) % TABS.length;
    else if (k.name === 'down' && p.tab === 1) p.focus = 'search';
    else if (k.name === 'escape' || (k.ctrl && k.name === 'c')) return { type: 'close' };
    if (p.tab !== 1) p.focus = 'tabs';
    return null;
  }
  if (p.focus === 'search') {
    if (k.name === 'escape') { if (p.query) p.query = ''; else { p.focus = 'list'; p.sel = 0; } }
    else if (k.ctrl && k.name === 'c') return { type: 'close' };
    else if (k.name === 'up') p.focus = 'tabs';
    else if (k.name === 'down' || k.name === 'return') { if (n) { p.focus = 'list'; p.sel = 0; p.top = 0; } }
    else if (k.name === 'backspace') { p.query = p.query.slice(0, -1); p.sel = 0; p.top = 0; }
    else if (k.seq && !k.ctrl && !k.meta && k.seq.length === 1 && k.seq >= ' ') { p.query += k.seq; p.sel = 0; p.top = 0; }
    return null;
  }
  // list focus
  if (k.name === 'escape' || (k.ctrl && k.name === 'c')) return { type: 'close' };
  if (k.name === 'up') { if (p.sel === 0) p.focus = 'search'; else p.sel--; }
  else if (k.name === 'down') p.sel = (p.sel + 1) % n;
  else if (k.seq === '/') p.focus = 'search';
  else if ((k.name === 'space' || k.seq === ' ' || k.name === 'return') && rows[p.sel]?.type === 'bool') {
    const r = rows[p.sel];
    if (!r.key || r.disabled) return null;
    const kept = r.global ? p.global : p.settings;
    const cur = kept[r.key] !== undefined ? kept[r.key] : r.def;
    kept[r.key] = !cur;
    const ch = { type: 'set', key: r.key, ...(r.global && { global: true }), value: !cur, label: r.label, shown: on(!cur) };
    p.changes = p.changes.filter(c => c.key !== r.key).concat(ch);
    return ch;
  }
  return null;
}

function tabBar(p) {
  const focusTabs = p.focus === 'tabs' || p.tab !== 1;
  return '  ' + bold('Settings') + ' ' + TABS.map((t, i) => i === p.tab ? (focusTabs ? tabSel(` ${t} `) : `\x1b[1;7m ${t} \x1b[0m`) : ` ${t} `).join(' ');
}
// Keep the selected row visible in `budget` rows, reserving rows for ↑/↓ more.
export function windowRows(n, sel, top, budget) {
  if (n <= budget) return { top: 0, count: n };
  top = Math.min(top, sel);
  const count = t => budget - (t > 0 ? 1 : 0) - (t + budget - (t > 0 ? 1 : 0) < n ? 1 : 0);
  while (sel >= top + count(top)) top++;
  return { top, count: count(top) };
}
export function renderConfig(p, cols) {
  const l = ['▔'.repeat(cols), tabBar(p), ''];
  if (p.tab === 0) return [...l, ...statusTab(p), '', '  ' + fg(C.dim, '←/→ to switch · esc to close')];
  if (p.tab === 2) return [...l, ...usageTab(p), '', '  ' + fg(C.dim, '←/→ to switch · esc to close')];
  if (p.tab === 3) return [...l, '  ' + inverse(' Overview ') + '  Models', '', '  ' + fg(C.dim, '↓ to navigate') + ' ' + fg(C.dim, '·') + ' ' + fg(C.dim, '←/→ to switch') + ' ' + fg(C.dim, '·') + ' ' + fg(C.dim, 'esc to close')];
  const rows = filtered(p);
  if (p.focus === 'search') l.push(p.query ? '  ' + fg(C.select, '⌕') + ' ' + p.query + inverse(' ') : '  ' + fg(C.select, '⌕') + ' ' + inverse('S') + fg(C.dim, 'earch settings…'));
  else l.push('  ' + fg(C.dim, '⌕ ' + (p.query || 'Search settings…')));
  l.push('');
  if (!rows.length) l.push('  ' + fg(C.dim, `No settings match "${p.query}"`));
  else {
    const budget = Math.max(5, (p.rows || 35) - 9);
    const w = windowRows(rows.length, p.sel, p.top, budget); p.top = w.top;
    if (w.top > 0) l.push('    ' + fg(C.dim, `↑ ${w.top} more`));
    for (let i = w.top; i < w.top + w.count; i++) {
      const r = rows[i], here = i === p.sel, active = here && p.focus === 'list';
      const label = active ? fg(C.select, r.label) : r.disabled ? fg(C.dim, r.label) : r.label;
      const val = rowValue(r, p.settings, p.global) + (r.type === 'open' ? ' ›' : '');
      l.push('  ' + (here ? fg(active ? C.select : C.dim, '❯') : ' ') + ' ' + label + ' '.repeat(Math.max(1, LABEL_W - width(r.label))) + fg(C.dim, val));
    }
    const rest = rows.length - w.top - w.count;
    if (rest > 0) l.push('    ' + fg(C.dim, `↓ ${rest} more`));
  }
  l.push('');
  let help;
  if (p.focus === 'tabs') help = '↓ to navigate · ←/→ to switch · esc to close';
  else if (p.focus === 'search') help = `↓ to navigate · ↑ to switch tabs · esc to ${p.query ? 'clear' : 'go back'}`;
  else help = rows[p.sel]?.type === 'bool' ? '↑/↓ to navigate · space to toggle · / to search · esc to close' : '↑/↓ to navigate · / to search · enter to open · esc to close';
  l.push('  ' + fg(C.dim, help));
  return l;
}
function kv(rows, w) { return rows.map(([k, v]) => '  ' + fg(C.dim, k) + ' '.repeat(Math.max(1, w - width(k))) + v); }
function statusTab(p) {
  const i = p.info;
  return kv([
    ['Version:', i.version || ''],
    ['Session name:', fg(C.dim, '/rename to add a name')],
    ['Session ID:', i.sessionId || ''],
    ['Session kind:', 'interactive'],
    ['cwd:', i.cwd || ''],
    ['Auth token:', process.env.ANTHROPIC_AUTH_TOKEN ? 'ANTHROPIC_AUTH_TOKEN' : 'none'],
    ['API key:', process.env.ANTHROPIC_API_KEY ? 'ANTHROPIC_API_KEY' : 'none'],
    ...(process.env.ANTHROPIC_BASE_URL ? [['Anthropic base URL:', process.env.ANTHROPIC_BASE_URL]] : []),
  ], 28).concat('  ' + fg(C.dim, ' '), ...kv([
    ['Model:', i.model || ''],
    ['Setting sources:', 'User settings'],
  ], 28));
}
function usageTab(p) {
  const u = p.info.usage || {};
  return ['  ' + bold('Session'), ...[
    ['Estimated cost:', `$${(u.cost || 0).toFixed(4)}`],
    ['Total duration (API):', fmtS(u.apiMs || 0)],
    ['Total duration (wall):', fmtS(Date.now() - (u.start || Date.now()))],
    ['Total code changes:', `${u.added || 0} lines added, ${u.removed || 0} lines removed`],
    ['Usage:', `${u.input || 0} input, ${u.output || 0} output, ${u.cacheRead || 0} cache read, ${u.cacheWrite || 0} cache write`],
  ].map(([k, v]) => '  ' + bold(k) + ' '.repeat(Math.max(1, 24 - k.length)) + v)];
}
const fmtS = ms => { const s = Math.floor(ms / 1000); return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`; };
export { padEnd };

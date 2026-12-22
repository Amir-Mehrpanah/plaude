// Thread tabs (plan 06-ent-plaude-bandclick): tab 0 is the full main chat, tab N
// is plaude thread N -- its main-chat turns and its agents' transcripts,
// interleaved by time, each agent message labelled with the agent's name.
//
// The model comes from hooks/threadview.py (one JSON object per session:
// turns[{uuid,at,kind,thread}], threads{N:{label,state,free,opened,turns,agents}}).
// ThreadModel runs it, off the render path, only when the thread record, the main
// transcript or a subagent transcript changed. Tabs holds the selection and the
// previous tab (Alt+`). The tabs are not drawn here: the threads to click are on the
// tmux band, and the footer names the thread shown (src/footer.js).
import fs from 'node:fs';
import path from 'node:path';
import { execFile } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { C, fg, bg, bold, width, truncate, wrap, marking } from './ansi.js';
import { md } from './md.js';
import { configDir, readJsonl } from './settings.js';
import { stripTabHint } from './route.js';
import { untagged } from './pastes.js';
import { readResult, resultRows, interruptedRow, oneLine, imageRows } from './results.js';
import { editBlocks } from './diff.js';
import { askLines, rememberAsk, isAsk } from './ask.js';
import { planLines, planTitle, planPreview, isPlanExit, isPlanFile, rememberPlan, saidWith } from './plan.js';
import { sentMidTurn, imageChips } from './replay.js';
import { attached, attachedRow } from './attached.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
// tui/ and hooks/ sit side by side in the repo and in ~/.claude/tools.
export const threadviewScript = () => process.env.PLAUDE_THREADVIEW || path.resolve(HERE, '../../hooks/threadview.py');

const statSig = f => { try { const s = fs.statSync(f); return `${s.size}:${s.mtimeMs}`; } catch { return '-'; } };

export class ThreadModel {
  // `run` is execFile; tests pass a fake. onView(view) gets each fresh model.
  constructor({ run = execFile, script = threadviewScript(), onView = () => {} } = {}) {
    this.run = run; this.script = script; this.onView = onView;
    this.busy = false; this.sig = null; this.session = null; this.view = null;
  }
  signature(session) {
    const rec = path.join(configDir(), 'plaude-threads', `${session}.json`);
    const parts = [statSig(rec)];
    const main = this.view?.session === session ? this.view.transcript : null;
    if (main) {
      parts.push(statSig(main));
      const sub = path.join(path.dirname(main), session, 'subagents');
      try { for (const f of fs.readdirSync(sub).sort()) if (f.endsWith('.jsonl')) parts.push(f + statSig(path.join(sub, f))); } catch {}
    } else parts.push(String(Date.now() >> 12)); // no transcript known yet: retry every ~4s
    return parts.join('|');
  }
  // Called on a timer; at most one threadview run in flight.
  poll(session) {
    if (!session || this.busy || !fs.existsSync(this.script)) return;
    if (session !== this.session) { this.session = session; this.sig = null; this.view = null; }
    const sig = this.signature(session);
    if (sig === this.sig) return;
    this.busy = true;
    this.run('python3', [this.script, '--session', session], { timeout: 15000, maxBuffer: 16 << 20 }, (err, stdout) => {
      this.busy = false;
      if (err || session !== this.session) return;
      let v; try { v = JSON.parse(stdout); } catch { return; }
      const first = this.view?.session !== session;
      this.view = v;
      // The first answer names the transcript; watch it from here on.
      this.sig = first ? this.signature(session) : sig;
      this.onView(v);
    });
  }
}

export class Tabs {
  constructor() { this.view = null; this.sel = 0; this.prev = 0; }
  threads() { return Object.keys(this.view?.threads || {}).map(Number).filter(n => n >= 1 && n <= 9).sort((a, b) => a - b); }
  // The thread shown, { n, label }, or null on main.
  current() {
    if (!this.sel) return null;
    return { n: this.sel, label: (this.view?.threads?.[String(this.sel)]?.label || '').replace(/\s+/g, ' ').trim() };
  }
  setView(view) {
    this.view = view;
    if (this.sel && !this.threads().includes(this.sel)) { this.prev = this.sel; this.sel = 0; }
  }
  select(n) {
    if (n === this.sel || (n !== 0 && !this.threads().includes(n))) return false;
    this.prev = this.sel; this.sel = n;
    return true;
  }
  // { last: true } | { goto: n } (tabkeys.js) | { click: n } (the band's @plaude_req)
  request(r) {
    if (r?.last) return this.select(this.threads().includes(this.prev) ? this.prev : 0);
    if (Number.isInteger(r?.click)) return this.click(r.click);
    return Number.isInteger(r?.goto) ? this.select(r.goto) : false;
  }
  // A click on thread n's band entry shows it, or goes back to main when it is shown.
  // The repeats of a double click never get here: `plaude-mute click` drops them.
  click(n) { return this.select(n === this.sel ? 0 : n); }
}

// ---- thread view: blocks { at, agent?, lines(cols) }, sorted by time
const HARNESS = ['<system-reminder>', '<local-command-', '<command-message>', '<bash-', 'Caveat: ', '[Request interrupted'];
const ts = e => { const t = Date.parse(e?.timestamp || ''); return Number.isFinite(t) ? t : null; };
const textOf = c => untagged(stripTabHint(typeof c === 'string' ? c : Array.isArray(c) ? c.filter(b => b?.type === 'text').map(b => b.text).join('\n') : ''));
export function toolTitle(b) {
  const i = b.input || {};
  const arg = i.file_path || i.command || i.pattern || i.description || i.url || i.query || i.skill || '';
  return `${bold(b.name)}(${oneLine(arg)})`;
}
const dot = (text, col) => cols => ['', ...wrap(text, cols - 2).map((l, i) => (i ? '  ' : (col ? fg(col, '●') : '●') + ' ') + l)];
const reply = (text, col, lead) => cols => ['', ...md(text, cols - 2, { lead }).map((l, i) => (i ? '  ' : (col ? fg(col, '●') : '●') + ' ') + l)];
const userRow = (text, images) => cols => ['', ...wrap(text, cols - 2).map((l, i) => {
  const s = (i === 0 ? fg(C.dim, '❯') + ' ' : '  ') + fg(C.userFg, l);
  return bg(C.userBg, s + ' '.repeat(Math.max(0, cols - width(s))));
}), ...imageRows(images)];
const result = (text, colour) => cols => resultRows(text, cols, colour, true);

const planned = new Set(); // calls that wrote the plan's file
function mainBlocks(e) {
  const brought = attached(e);
  if (brought) return [{ at: ts(e), lines: attachedRow(brought) }];
  if (sentMidTurn(e)) return [{ at: ts(e), prompt: sentMidTurn(e), lines: userRow(sentMidTurn(e)) }];
  if (!e || e.isSidechain || !e.message) return [];
  const at = ts(e), c = e.message.content, out = [], edits = editBlocks(e);
  if (e.type === 'assistant') {
    for (const b of Array.isArray(c) ? c : []) {
      if (b.type === 'text' && b.text.trim()) out.push({ at, lines: reply(b.text.trim()) });
      else if (isAsk(b)) rememberAsk(b);
      else if (isPlanExit(b)) rememberPlan(b);
      else if (isPlanFile(b)) { planned.add(b.id); out.push({ at, lines: planTitle }); }
      else if (b.type === 'tool_use') out.push({ at, lines: dot(toolTitle(b), C.green), ...edits.find(x => x.title === b) });
    }
    return out;
  }
  if (e.type !== 'user') return [];
  if (Array.isArray(c) && c.some(b => b.type === 'tool_result')) {
    for (const b of c) if (b.type === 'tool_result') {
      const ask = askLines(b, e.toolUseResult);
      if (ask) { out.push({ at, lines: ask }); continue; }
      const plan = planLines(b, e.toolUseResult);
      if (plan) {
        out.push({ at, lines: plan });
        const said = saidWith(b.tool_use_id, c);
        if (said) out.push({ at, prompt: said, lines: userRow(said) });
        continue;
      }
      const r = readResult(b);
      if (planned.has(b.tool_use_id) && !r.error) { out.push({ at, lines: planPreview }); continue; }
      const edit = edits.find(x => x.result === b);
      if (edit) { out.push({ at, lines: edit.lines }); continue; }
      out.push({ at, lines: result(r.text.trim() || '(No content)', r.error ? C.red : C.dim) });
    }
    return out;
  }
  const own = textOf(c).trimEnd(), text = own.trimStart();
  if (!text) return [];
  if (text.startsWith('<task-notification>')) {
    const sum = /<summary>([\s\S]*?)<\/summary>/.exec(text)?.[1]?.trim() || 'task notification';
    return [{ at, lines: cols => ['', fg(C.dim, truncate('↩ ' + sum, cols))] }];
  }
  if (e.origin?.kind === 'peer' || text.startsWith('Another Claude session sent a message')) {
    const from = /<agent-message from="?([^"\s>]+)/.exec(text)?.[1] || e.origin?.from || 'an agent';
    return [{ at, lines: cols => ['', fg(C.dim, truncate(`↩ hand-back from ${from}`, cols))] }];
  }
  if (text === '[Request interrupted by user]') return [{ at, lines: () => ['', interruptedRow()] }];
  if (e.isMeta || HARNESS.some(h => text.startsWith(h))) return [];
  const cmd = /<command-name>([^<]*)<\/command-name>/.exec(text);
  if (cmd) return [{ at, lines: () => ['', bg(C.userBg, fg(C.dim, '❯') + ' ' + fg(C.userFg, cmd[1].trim()) + ' ')] }];
  return [{ at, prompt: own, lines: userRow(own, imageChips(c)) }];
}

function agentBlocks(e, name) {
  if (!e?.message) return [];
  const at = ts(e), c = e.message.content, label = fg(C.agentBorder, name) + ' ' + fg(C.dim, '›') + ' ', out = [];
  const lead = [{ t: name, c: `38;5;${C.agentBorder}` }, { t: ' ' }, { t: '›', c: `38;5;${C.dim}` }, { t: ' ' }];
  const edits = editBlocks(e, null, label);
  for (const x of edits) if (!x.title) out.push({ at, agent: name, lines: x.lines });
  if (e.type === 'assistant') {
    for (const b of Array.isArray(c) ? c : []) {
      if (b.type === 'text' && b.text.trim()) out.push({ at, agent: name, lines: reply(b.text.trim(), C.agentBorder, lead) });
      else if (b.type === 'tool_use') out.push({ at, agent: name, lines: dot(label + toolTitle(b), C.green), ...edits.find(x => x.title === b) });
    }
  } else if (e.type === 'user' && !(Array.isArray(c) && c.some(b => b.type === 'tool_result'))) {
    const t = textOf(c).trim();
    if (t && !t.startsWith('<system-reminder>')) out.push({ at, agent: name, lines: cols => ['', fg(C.dim, '› to ') + fg(C.agentBorder, name),
      bg(C.userBg, fg(C.dim, '❯') + ' ' + fg(C.userFg, truncate(t.replace(/\s+/g, ' '), cols - 2)))] });
  }
  return out;
}

export const agentName = a => a.name || a.role || String(a.id || 'agent').slice(0, 8);

// An entry's blocks are built once per entry object (the transcripts' entries are
// kept by src/jsonl.js, so a rebuild after an append only builds the new ones), and
// each block's lines once per width.
const built = new WeakMap(); // entry -> Map(agent name or '' -> blocks)
function memo(e, name, make) {
  if (!e || typeof e !== 'object') return make();
  let m = built.get(e); if (!m) built.set(e, m = new Map());
  let bs = m.get(name);
  if (!bs) {
    bs = make().map(b => { const f = b.lines; let w = null, st, ls = null; return { ...b, lines: cols => (cols === w && st === b.state?.() ? ls : (w = cols, st = b.state?.(), ls = f(cols))) }; });
    m.set(name, bs);
  }
  return bs;
}
// The first index in sorted `a` greater than i, else `none`.
function after(a, i, none) {
  let lo = 0, hi = a.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (a[mid] > i) hi = mid; else lo = mid + 1; }
  return lo < a.length ? a[lo] : none;
}

// Thread N's blocks, oldest first. `read` is readJsonl (tests pass a fake).
export function threadBlocks(view, n, read = readJsonl) {
  const t = view?.threads?.[String(n)];
  if (!t) return [];
  const sources = [];
  if (view.transcript && t.turns?.length) {
    const entries = read(view.transcript);
    const idx = new Map(); entries.forEach((e, i) => { if (e?.uuid) idx.set(e.uuid, i); });
    const starts = (view.turns || []).map(x => idx.get(x.uuid)).filter(i => i !== undefined).sort((a, b) => a - b);
    const main = [];
    for (const u of t.turns) {
      const i = idx.get(u); if (i === undefined) continue;
      const end = after(starts, i, entries.length);
      for (let j = i; j < end; j++) main.push(...memo(entries[j], '', () => mainBlocks(entries[j])));
    }
    sources.push(main);
  }
  for (const a of t.agents || []) if (a.transcript) {
    const name = agentName(a);
    sources.push(read(a.transcript).flatMap(e => memo(e, name, () => agentBlocks(e, name))));
  }
  // An entry without a timestamp keeps its place after the one before it.
  const all = [];
  sources.forEach((src, s) => { let last = 0; src.forEach((b, i) => { const at = b.at ?? last; last = at; all.push({ b, at, s, i }); }); });
  all.sort((x, y) => x.at - y.at || x.s - y.s || x.i - y.i);
  return all.map(x => x.b);
}

function tailLines(t, n, out) {
  for (const a of t?.agents || []) if (a.running) out.push('', fg(C.dim, `  ${agentName(a)} is working…`));
  if (!out.length) out.push('', fg(C.dim, `  Nothing in thread ${n} yet`));
  return out;
}
export function threadLines(view, n, cols, read = readJsonl) {
  return tailLines(view?.threads?.[String(n)], n, threadBlocks(view, n, read).flatMap(b => b.lines(cols)));
}
// The same, yielding to the event loop every `slice` ms so keystrokes are handled
// while a big thread is laid out for the first time (the tui's rebuild uses this).
// `marks` receives { row, n, key, prompt } per block: where it starts, its height.
export async function threadLinesAsync(view, n, cols, read = readJsonl, slice = 8, marks = []) {
  const blocks = threadBlocks(view, n, read), out = [];
  let t0 = performance.now();
  for (const b of blocks) {
    const ls = marking(() => b.lines(cols));
    marks.push({ row: out.length, n: ls.length, key: b, prompt: b.prompt });
    for (const l of ls) out.push(l);
    if (performance.now() - t0 > slice) { await new Promise(r => setImmediate(r)); t0 = performance.now(); }
  }
  return tailLines(view?.threads?.[String(n)], n, out);
}

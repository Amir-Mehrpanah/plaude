// Reads Claude Code settings/history files the same way the CLI lays them out,
// so the TUI's status line, history and transcript lookups match the engine's.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { truncate } from './ansi.js';

export const configDir = () => process.env.CLAUDE_CONFIG_DIR || path.join(os.homedir(), '.claude');
const readJson = f => { try { return JSON.parse(fs.readFileSync(f, 'utf8')); } catch { return {}; } };

export function loadSettings(cwd) {
  const files = [path.join(configDir(), 'settings.json'), path.join(cwd, '.claude', 'settings.json'), path.join(cwd, '.claude', 'settings.local.json')];
  const merged = {};
  for (const f of files) Object.assign(merged, readJson(f));
  return merged;
}
// Same sanitisation the CLI uses for ~/.claude/projects/<dir>.
export const projectDirName = cwd => cwd.replace(/[^a-zA-Z0-9]/g, '-');
export const projectDir = cwd => path.join(configDir(), 'projects', projectDirName(cwd));
export const transcriptPath = (cwd, sessionId) => path.join(projectDir(cwd), `${sessionId}.jsonl`);

const historyFile = () => path.join(configDir(), 'history.jsonl');
export function loadHistory(cwd) {
  try {
    return fs.readFileSync(historyFile(), 'utf8').split('\n').filter(Boolean).map(l => { try { return JSON.parse(l); } catch { return null; } })
      .filter(e => e && e.project === cwd && typeof e.display === 'string').map(e => { const items = pastedItems(e); return items ? { display: e.display, items } : e.display; });
  } catch { return []; }
}
// All prompts (every project), oldest first, for ctrl+r search.
export function loadHistoryEntries() {
  try {
    return fs.readFileSync(historyFile(), 'utf8').split('\n').filter(Boolean).map(l => { try { return JSON.parse(l); } catch { return null; } })
      .filter(e => e && typeof e.display === 'string').map(e => ({ display: e.display, timestamp: e.timestamp || 0, project: e.project, sessionId: e.sessionId, items: pastedItems(e) }));
  } catch { return []; }
}
// The texts behind the chips of a prompt (src/pastes.js): a short one stands in the line
// itself, a long one in a file named by its hash. null when there are none.
const INLINE_MAX = 1024;
const pasteFile = hash => path.join(configDir(), 'paste-cache', `${hash}.txt`);
function pastedItems(e) {
  const out = {};
  for (const [id, x] of Object.entries(e.pastedContents || {})) {
    if (x?.type !== 'text') continue;
    if (typeof x.content === 'string') out[id] = { type: 'text', content: x.content };
    else if (/^[0-9a-f]+$/.test(x.contentHash || '')) Object.defineProperty(out, id, { enumerable: true, get: () => { try { return { type: 'text', content: fs.readFileSync(pasteFile(x.contentHash), 'utf8') }; } catch { return undefined; } } });
  }
  return Object.keys(out).length ? out : null;
}
function pastedContents(items) {
  const out = {};
  for (const [id, x] of Object.entries(items)) {
    out[id] = { id: Number(id), type: 'text', content: x.content };
    if (x.content.length <= INLINE_MAX) continue;
    const contentHash = createHash('sha256').update(x.content, 'utf8').digest('hex').slice(0, 16);
    try {
      fs.mkdirSync(path.dirname(pasteFile(contentHash)), { recursive: true });
      fs.writeFileSync(pasteFile(contentHash), x.content, { mode: 0o600 });
      out[id] = { id: Number(id), type: 'text', contentHash };
    } catch {}
  }
  return out;
}
export function appendHistory(cwd, display, sessionId, items = {}) {
  try { fs.appendFileSync(historyFile(), JSON.stringify({ display, pastedContents: pastedContents(items), timestamp: Date.now(), project: cwd, sessionId }) + '\n'); } catch {}
}
export function listSessions(cwd, limit = 20) {
  const dir = projectDir(cwd);
  let files = [];
  try { files = fs.readdirSync(dir).filter(f => f.endsWith('.jsonl')).map(f => ({ f, m: fs.statSync(path.join(dir, f)).mtimeMs })); } catch { return []; }
  files.sort((a, b) => b.m - a.m);
  return files.slice(0, limit).map(({ f, m }) => {
    let first = '';
    try {
      for (const l of fs.readFileSync(path.join(dir, f), 'utf8').split('\n')) {
        if (!l) continue; const e = JSON.parse(l);
        if (e.type === 'user' && typeof e.message?.content === 'string') { first = e.message.content; break; }
        if (e.type === 'user' && Array.isArray(e.message?.content)) { const t = e.message.content.find(b => b.type === 'text'); if (t) { first = t.text; break; } }
      }
    } catch {}
    return { id: f.replace(/\.jsonl$/, ''), mtime: m, first: truncate(first.replace(/\s+/g, ' ').trim(), 500) };
  });
}
// Subagent transcript (written by the CLI) for the agent-view screen.
export function findAgentTranscript(cwd, sessionId, taskId) {
  const dir = path.join(projectDir(cwd), sessionId, 'subagents');
  try {
    const files = fs.readdirSync(dir).filter(f => f.endsWith('.jsonl'));
    const hit = files.find(f => f.includes(taskId));
    return hit ? path.join(dir, hit) : null;
  } catch { return null; }
}
export function readJsonl(file) {
  try { return fs.readFileSync(file, 'utf8').split('\n').filter(Boolean).map(l => { try { return JSON.parse(l); } catch { return null; } }).filter(Boolean); } catch { return []; }
}

// User settings file (where /model and /config save). null deletes a key.
export const userSettingsFile = () => path.join(configDir(), 'settings.json');
export function readUserSettings() { return readJson(userSettingsFile()); }
export function writeUserSettings(patch) {
  const f = userSettingsFile(), cur = readJson(f);
  for (const [k, v] of Object.entries(patch)) { if (v === null) delete cur[k]; else cur[k] = v; }
  fs.mkdirSync(path.dirname(f), { recursive: true });
  fs.writeFileSync(f, JSON.stringify(cur, null, 2) + '\n');
  return cur;
}
// Global config (~/.claude.json, or $CLAUDE_CONFIG_DIR/.claude.json): theme etc.
const globalConfigFile = () => path.join(process.env.CLAUDE_CONFIG_DIR || os.homedir(), '.claude.json');
export function readGlobalConfig() { return readJson(globalConfigFile()); }
// Claude Code keeps much more in it: written in one step, and never over a file that
// cannot be read. Its own lock (the directory .claude.json.lock) is held meanwhile, so that
// neither loses what the other writes.
export function writeGlobalConfig(patch) {
  const unlock = lock(globalConfigFile() + '.lock');
  try { patchGlobalConfig(patch); } finally { unlock(); }
}
// A lock not touched for 10 s was left behind; one held longer than half a second is not
// waited for.
function lock(dir) {
  for (const t0 = Date.now(), nap = new Int32Array(new SharedArrayBuffer(4)); ;) {
    try { fs.mkdirSync(dir); return () => { try { fs.rmdirSync(dir); } catch {} }; } catch (e) { if (e.code !== 'EEXIST') return () => {}; }
    try { if (Date.now() - fs.statSync(dir).mtimeMs > 10000) { fs.rmdirSync(dir); continue; } } catch {}
    if (Date.now() - t0 > 500) return () => {};
    Atomics.wait(nap, 0, 0, 10);
  }
}
function patchGlobalConfig(patch) {
  let f = globalConfigFile(), cur = {}, mode = 0o600;
  try { f = fs.realpathSync(f); mode = fs.statSync(f).mode & 0o777; cur = JSON.parse(fs.readFileSync(f, 'utf8')); } catch (e) { if (e.code !== 'ENOENT') throw e; }
  const tmp = `${f}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify({ ...cur, ...patch }, null, 2), { mode });
  fs.renameSync(tmp, f);
}

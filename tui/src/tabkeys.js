// Tab-switch keys, user-configurable in ~/.claude/tui-keys.json (CLAUDE_CONFIG_DIR):
//   { "tab.last": ["alt+l", "ctrl+tab"], "tab.goto": ["alt+{n}", "ctrl+{n}"] }
// A value is one key or a list. A key is modifiers (ctrl, alt or meta, shift)
// and a key name joined by "+": "alt+l", "ctrl+tab". In "tab.goto", {n} stands
// for the digits 1-9. A missing file, bad JSON or a missing entry keeps the default.
// Defaults: Alt+digit and Alt+l reach the tui through the VS Code terminal and
// tmux (probe 2026-12-21); Ctrl+Tab / Ctrl+digit only reach it from terminals
// that send CSI-u or modifyOtherKeys, and are harmless where they do not arrive.
import fs from 'node:fs';
import path from 'node:path';
import { configDir } from './settings.js';

export const DEFAULT_TAB_KEYS = { 'tab.last': ['alt+l', 'ctrl+tab'], 'tab.goto': ['alt+{n}', 'ctrl+{n}'] };
export const tabKeysFile = () => path.join(configDir(), 'tui-keys.json');

export function loadTabKeys(file = tabKeysFile()) {
  let user = {};
  try { user = JSON.parse(fs.readFileSync(file, 'utf8')); } catch {}
  const out = {};
  for (const [act, def] of Object.entries(DEFAULT_TAB_KEYS)) {
    const v = user && typeof user === 'object' ? user[act] : undefined;
    const list = typeof v === 'string' ? [v] : Array.isArray(v) ? v.filter(s => typeof s === 'string') : null;
    out[act] = (list && list.length ? list : def).map(parseSpec).filter(Boolean);
  }
  return out;
}

export function parseSpec(spec) {
  const parts = spec.toLowerCase().split('+').map(s => s.trim());
  const name = parts.pop();
  if (!name) return null;
  const m = { ctrl: false, meta: false, shift: false };
  for (const p of parts) {
    if (p === 'ctrl') m.ctrl = true; else if (p === 'alt' || p === 'meta') m.meta = true;
    else if (p === 'shift') m.shift = true; else return null;
  }
  return { ...m, name };
}

const same = (k, s) => !!k.ctrl === s.ctrl && !!k.meta === s.meta && !!k.shift === s.shift;

// Key event -> { last: true } | { goto: n } | null.
export function matchTabKey(k, keys) {
  if (!k || k.paste !== undefined) return null;
  for (const s of keys['tab.last'] || []) if (k.name === s.name && same(k, s)) return { last: true };
  for (const s of keys['tab.goto'] || []) {
    if (s.name === '{n}' && /^[1-9]$/.test(k.name || '') && same(k, s)) return { goto: Number(k.name) };
  }
  return null;
}

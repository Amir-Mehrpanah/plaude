#!/usr/bin/env node
// Drop-in replacement for `claude` (interactive mode). Non-interactive uses
// (-p, subcommands, --version, --help) are handed straight to the real CLI.
import { spawnSync } from 'node:child_process';
import { App } from '../src/app.js';
import { parseKeys } from '../src/keys.js';
import { resolveClaude } from '../src/engine.js';

const argv = process.argv.slice(2);
const passthrough = ['-p', '--print', '-v', '--version', '-h', '--help', 'mcp', 'config', 'doctor', 'update', 'install', 'plugin', 'plugins', 'setup-token', 'migrate-installer', 'agents', 'auth'];
if (!process.stdin.isTTY || argv.some((a, i) => passthrough.includes(a) && (a.startsWith('-') || i === 0))) {
  const r = spawnSync(resolveClaude() || 'claude', argv, { stdio: 'inherit' });
  process.exit(r.status ?? 1);
}
const opts = { cwd: process.cwd(), fullscreen: process.env.CLAUDE_CODE_NO_FLICKER !== '0', extraArgs: {} };
const prompt = [];
for (let i = 0; i < argv.length; i++) {
  const a = argv[i];
  if (a === '-r' || a === '--resume') { const n = argv[i + 1]; if (n && !n.startsWith('-')) { opts.resume = n; i++; } else opts.resumePicker = true; }
  else if (a === '-c' || a === '--continue') opts.continueSession = true;
  else if (a === '--model') opts.model = argv[++i];
  else if (a === '--permission-mode') opts.permissionMode = argv[++i];
  else if (a === '--dangerously-skip-permissions') opts.permissionMode = 'bypassPermissions';
  // Handed to the CLI as-is: the session's display name (plaude's `-n`, shown by
  // `claude --resume`) and Claude in Chrome (plaude's `s c` chord).
  else if (a === '-n' || a === '--name') opts.extraArgs.name = argv[++i];
  else if (a === '--chrome' || a === '--no-chrome') opts.extraArgs[a.slice(2)] = null;
  else if (a === '--no-fullscreen' || a === '--inline') opts.fullscreen = false;
  else if (a === '--fullscreen') opts.fullscreen = true;
  else if (!a.startsWith('-')) prompt.push(a);
}
const out = process.stdout;
const restore = () => {
  if (opts.fullscreen) out.write('\x1b[?1049l');
  out.write('\x1b[?25h\x1b[?2004l\x1b[>4m\n');
  try { process.stdin.setRawMode(false); } catch {}
};
opts.onExit = () => { restore(); if (app.sessionId) out.write(`Resume this session with:\nclaude --resume ${app.sessionId}\n`); process.exit(0); };
if (opts.fullscreen) out.write('\x1b[?1049h\x1b[2J');
out.write('\x1b[?25l\x1b[?2004h\x1b[>4;2m');
process.stdin.setRawMode(true);
process.stdin.setEncoding('utf8');
const app = new App(opts);
app.start();
const ks = { paste: null };
process.stdin.on('data', d => { for (const k of parseKeys(d, ks)) app.onKey(k); });
out.on('resize', () => { app._prev = null; if (opts.fullscreen) out.write('\x1b[2J'); app.render(); });
setInterval(() => { if (app.busy || [...app.agents.values()].some(a => a.status === 'running')) app.render(); }, 250).unref?.();
setInterval(() => app.pollAgentTokens(), 1000).unref?.();
setInterval(() => app.refreshStatusLine(), Number(app.settings.statusLine?.refreshInterval || 5) * 1000);
process.on('SIGTERM', () => app.exit());
process.on('uncaughtException', e => { restore(); console.error(e); process.exit(1); });
if (opts.resumePicker) app.resumePicker();
if (prompt.length) { app.editor.set(prompt.join(' ')); app.submit(); }
app.render();

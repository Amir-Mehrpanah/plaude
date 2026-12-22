#!/usr/bin/env node
// Drop-in replacement for `claude` (interactive mode). Non-interactive uses
// (-p, subcommands, --version, --help) are handed straight to the real CLI.
import { spawnSync, execFileSync } from 'node:child_process';
import { parseArgs } from '../src/args.js';
import { App } from '../src/app.js';
import { parseKeys, flushKeys, ESC_WAIT } from '../src/keys.js';
import { resolveClaude } from '../src/engine.js';
import { PaneSignal, PaneRequests, ShownThread, SEL_OPTION, SESSION_OPTION, BAND_SEL_OPTION } from '../src/plaude.js';
import { copyText } from '../src/clipboard.js';
import { makeRestore, trapSignals } from '../src/term.js';

const argv = process.argv.slice(2);
const passthrough = ['-p', '--print', '-v', '--version', '-h', '--help', 'mcp', 'config', 'doctor', 'update', 'install', 'plugin', 'plugins', 'setup-token', 'migrate-installer', 'agents', 'auth'];
if (!process.stdin.isTTY || argv.some((a, i) => passthrough.includes(a) && (a.startsWith('-') || i === 0))) {
  const r = spawnSync(resolveClaude() || 'claude', argv, { stdio: 'inherit' });
  process.exit(r.status ?? 1);
}
// Everything not consumed here is passed through to the engine (src/args.js).
const parsed = parseArgs(argv, () => { try { return execFileSync(resolveClaude() || 'claude', ['--help'], { encoding: 'utf8', timeout: 10000 }); } catch { return ''; } });
const opts = { cwd: process.cwd(), fullscreen: process.env.CLAUDE_CODE_NO_FLICKER !== '0', ...parsed.opts, pass: parsed.pass, settle: 150,
  clipboard: copyText,
  signal: new PaneSignal(), // plaude's <Left>: src/plaude.js
  selSignal: new PaneSignal({ option: SEL_OPTION, mirror: BAND_SEL_OPTION }), // the selected thread tab, for the band
  sessionSignal: new PaneSignal({ option: SESSION_OPTION }) }; // the session id: the band finds this pane by it
opts.shown = new ShownThread({ signals: [opts.selSignal, opts.sessionSignal] }); // the band keeps the thread shown
const prompt = parsed.prompt;
const out = process.stdout;
const restore = makeRestore({ out, stdin: process.stdin, fullscreen: opts.fullscreen,
  onRestore: () => { opts.signal.clear(); opts.selSignal.clear(); opts.sessionSignal.clear(); opts.shown.close(); } });
out.on('error', () => {}); // a closed terminal (SIGHUP): nothing left to draw on
opts.onExit = () => {
  restore();
  try { if (app.sessionId) out.write(`Resume this session with:\nclaude --resume ${app.sessionId}\n`); } catch {}
  process.exit(0);
};
if (opts.fullscreen) out.write('\x1b[?1049h\x1b[2J');
out.write('\x1b[?25l\x1b[?2004h\x1b[>4;2m');
process.stdin.setRawMode(true);
process.stdin.setEncoding('utf8');
const app = new App(opts);
app.start();
const ks = { paste: null };
// A sequence split across reads is held (src/keys.js); ESC_WAIT ms without more
// input lets a held lone Escape through.
let escTimer = null;
process.stdin.on('data', d => {
  clearTimeout(escTimer);
  for (const k of parseKeys(d, ks)) app.onKey(k);
  if (ks.pend) escTimer = setTimeout(() => { for (const k of flushKeys(ks)) app.onKey(k); }, ESC_WAIT);
});
out.on('resize', () => { app._prev = null; if (opts.fullscreen) out.write('\x1b[2J'); app.render(); });
setInterval(() => { if (app.busy || app.workflows.live().length || [...app.agents.values()].some(a => a.status === 'running')) app.render(); }, 250).unref?.();
setInterval(() => app.pollAgentTokens(), 1000).unref?.();
// Thread tabs: the thread model (hooks/threadview.py, only when its files changed)
// and the band's switch requests (@plaude_req on this pane).
setInterval(() => app.pollThreads(), 1500).unref?.();
const requests = new PaneRequests({ onRequest: r => app.onTabKey(r) });
setInterval(() => requests.poll(), 400).unref?.();
setInterval(() => app.refreshStatusLine(), Number(app.settings.statusLine?.refreshInterval || 5) * 1000);
trapSignals(process, () => app.exit()); // SIGTERM, SIGINT, SIGHUP: src/term.js
process.on('uncaughtException', e => { restore(); console.error(e); process.exit(1); });
if (opts.resumePicker) app.resumePicker();
if (prompt.length) { app.editor.set(prompt.join(' ')); app.submit(); }
app.render();

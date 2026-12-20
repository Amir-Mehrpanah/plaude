import { spawn } from 'node:child_process';
import fs from 'node:fs';

// Command-line parsing for claude-tui. Flags the TUI itself acts on are consumed;
// every other argument is kept, in order, in `pass` and appended to the engine's
// command line, so a flag `claude` accepts (or gains later) works here too.
//
// How many values an unknown flag takes is read off `claude --help` (the `help`
// argument, a string or a function returning one, asked for only when needed):
// `<v>` one, `<v...>` all that follow up to the next flag, `[v]` the next one if it
// is not a flag. A flag the help does not list is passed alone; `--flag=value` is
// always one argument.

// Flags whose arity is known here, so the common ones need no `claude --help`.
const KNOWN = { '-n': 1, '--name': 1, '--chrome': 0, '--no-chrome': 0, '--effort': 1, '--agent': 1,
  '--append-system-prompt': 1, '--settings': 1, '--add-dir': '...', '--allowedTools': '...',
  '--allowed-tools': '...', '--disallowedTools': '...', '--disallowed-tools': '...' };

export function helpArity(text) {
  const arity = {};
  for (const line of String(text || '').split('\n')) {
    const m = /^\s{2}(-[^\s,<[]+(?:,\s*-[^\s,<[]+)*)(?:\s+([<[])[^>\]]*?(\.\.\.)?[>\]])?/.exec(line);
    if (!m) continue;
    const n = !m[2] ? 0 : m[2] === '<' ? (m[3] ? '...' : 1) : '?';
    for (const f of m[1].split(/,\s*/)) arity[f] = n;
  }
  return arity;
}

export function parseArgs(argv, help) {
  const opts = {};
  const prompt = [], pass = [];
  let table = null;
  const arityOf = f => {
    if (f in KNOWN) return KNOWN[f];
    if (!table) table = helpArity(typeof help === 'function' ? help() : help);
    return table[f] ?? 0;
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--') { prompt.push(...argv.slice(i + 1)); break; }
    if (a === '-r' || a === '--resume') { const n = argv[i + 1]; if (n && !n.startsWith('-')) { opts.resume = n; i++; } else opts.resumePicker = true; }
    else if (a === '-c' || a === '--continue') opts.continueSession = true;
    else if (a === '--model') opts.model = argv[++i];
    else if (a === '--permission-mode') opts.permissionMode = argv[++i];
    else if (a === '--dangerously-skip-permissions') opts.permissionMode = 'bypassPermissions';
    else if (a === '--no-fullscreen' || a === '--inline') opts.fullscreen = false;
    else if (a === '--fullscreen') opts.fullscreen = true;
    else if (!a.startsWith('-') || a === '-') prompt.push(a);
    else if (a.includes('=')) pass.push(a);
    else {
      pass.push(a);
      const n = arityOf(a);
      if (n === 1) { if (i + 1 < argv.length) pass.push(argv[++i]); }
      else if (n === '?') { if (argv[i + 1] !== undefined && !argv[i + 1].startsWith('-')) pass.push(argv[++i]); }
      else if (n === '...') while (argv[i + 1] !== undefined && !argv[i + 1].startsWith('-')) pass.push(argv[++i]);
    }
  }
  return { opts, prompt, pass };
}

// The SDK's `spawnClaudeCodeProcess` (public API): its own command line for the
// engine, then the arguments `parseArgs` passed through. stderr is always read (a
// full pipe would stall the engine) and copied to `debugFile` when one is set.
export function engineSpawner(pass, debugFile) {
  return ({ command, args, cwd, env, signal }) => {
    const child = spawn(command, [...args, ...pass], { cwd, env, signal, stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true });
    child.stderr.on('data', d => { if (debugFile) try { fs.appendFileSync(debugFile, d); } catch {} });
    return child;
  };
}

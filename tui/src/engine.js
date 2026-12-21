// Engine: the installed Claude Code CLI, driven through the public Agent SDK
// (stream-json control protocol). Hooks, plugins, skills, agents, compaction
// and transcripts all run inside the CLI exactly as in the interactive TUI.
import { query } from '@anthropic-ai/claude-agent-sdk';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import { engineSpawner } from './args.js';

export function resolveClaude() {
  if (process.env.CLAUDE_TUI_ENGINE) return process.env.CLAUDE_TUI_ENGINE;
  try {
    const p = execFileSync('sh', ['-c', 'command -v claude'], { encoding: 'utf8' }).trim();
    return fs.realpathSync(p); // follows ~/.local/bin/claude -> versions/<current>
  } catch { return undefined; } // fall back to the SDK's bundled CLI
}
export function engineVersion(bin) {
  try { return execFileSync(bin || 'claude', ['--version'], { encoding: 'utf8', timeout: 10000 }).trim().split(' ')[0]; } catch { return '?'; }
}

class Queue {
  constructor() { this.items = []; this.waiters = []; this.closed = false; }
  push(v) { const w = this.waiters.shift(); if (w) w({ value: v, done: false }); else this.items.push(v); }
  close() { this.closed = true; for (const w of this.waiters) w({ value: undefined, done: true }); }
  [Symbol.asyncIterator]() {
    return { next: () => this.items.length ? Promise.resolve({ value: this.items.shift(), done: false })
      : this.closed ? Promise.resolve({ value: undefined, done: true }) : new Promise(r => this.waiters.push(r)) };
  }
}

// A hook of the tui's own, beside the user's: it only tells which prompt is being answered
// (the status line's prompt_id), which no message of the engine does. Not on PreCompact as
// well: the engine writes "PreCompact [callback] completed" into the conversation. So the id
// of a /compact itself is not known.
export const promptHooks = onPrompt => ({
  UserPromptSubmit: [{ hooks: [async i => { if (i.prompt_id && !i.agent_id) onPrompt(i.prompt_id); return {}; }] }],
});

export function startEngine({ cwd, resume, continueSession, permissionMode, model, canUseTool, onMessage, onPrompt, onExit, extraArgs = {}, pass = [] }) {
  const input = new Queue();
  const exe = resolveClaude();
  const env = { ...process.env };
  delete env.CLAUDECODE;
  // The CLI runs in stream-json mode and so tells hooks CLAUDE_CODE_ENTRYPOINT=sdk-cli
  // whatever is set here, which hooks read as headless. CLAUDE_TUI=<this pid> lets a
  // hook tell that a person is at this session: it is attended when the nearest
  // `claude` above the hook is a direct child of this pid. Only the engine's env gets
  // it; the CLI hands its env on to tool shells (the SDK has no per-tool env), so a
  // nested `claude -p` inherits the value but fails the parent check.
  env.CLAUDE_TUI = String(process.pid);
  const q = query({
    prompt: input,
    options: {
      cwd,
      pathToClaudeCodeExecutable: exe,
      settingSources: ['user', 'project', 'local'],
      systemPrompt: { type: 'preset', preset: 'claude_code' },
      tools: { type: 'preset', preset: 'claude_code' },
      includePartialMessages: true,
      forwardSubagentText: true, // subagent assistant messages carry agent_id + usage (agent row tokens)
      canUseTool,
      perTaskStopAffordance: true, // x stops one task; Esc only ends the turn, as in Claude Code
      resume, continue: continueSession,
      permissionMode, model,
      env,
      ...(onPrompt ? { hooks: promptHooks(onPrompt) } : {}),
      extraArgs,
      // Every argument claude-tui does not consume goes on the engine's command line.
      spawnClaudeCodeProcess: engineSpawner(pass, process.env.CLAUDE_TUI_DEBUG),
    },
  });
  (async () => {
    try { for await (const m of q) onMessage(m); onExit(null); } catch (e) { onExit(e); }
  })();
  return {
    q,
    send(content, extra = {}) {
      input.push({ type: 'user', message: { role: 'user', content }, parent_tool_use_id: null, session_id: '', origin: { kind: 'human' }, ...extra });
    },
    close() { input.close(); try { q.close(); } catch {} },
  };
}

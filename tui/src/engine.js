// Engine: the installed Claude Code CLI, driven through the public Agent SDK
// (stream-json control protocol). Hooks, plugins, skills, agents, compaction
// and transcripts all run inside the CLI exactly as in the interactive TUI.
import { query } from '@anthropic-ai/claude-agent-sdk';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';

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

export function startEngine({ cwd, resume, continueSession, permissionMode, model, canUseTool, onMessage, onExit, extraArgs = {} }) {
  const input = new Queue();
  const exe = resolveClaude();
  const env = { ...process.env };
  delete env.CLAUDECODE;
  // The CLI runs in stream-json mode and so tells hooks CLAUDE_CODE_ENTRYPOINT=sdk-cli
  // whatever is set here, which hooks read as headless. CLAUDE_TUI=1 tells them
  // (and anything they run) that a person is at this session.
  env.CLAUDE_TUI = '1';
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
      resume, continue: continueSession,
      permissionMode, model,
      env,
      extraArgs,
      stderr: d => { if (process.env.CLAUDE_TUI_DEBUG) fs.appendFileSync(process.env.CLAUDE_TUI_DEBUG, d); },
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

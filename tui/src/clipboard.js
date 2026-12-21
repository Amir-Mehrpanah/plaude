// Where selected text goes, as Claude Code 2.1.354 was seen to send it: OSC 52 to the
// terminal; in tmux the same once more wrapped for the terminal outside, and a tmux
// buffer; without ssh the clipboard and the primary selection through xclip.
import { spawn } from 'node:child_process';

function feed(cmd, args, text) {
  try {
    const ch = spawn(cmd, args, { stdio: ['pipe', 'ignore', 'ignore'], detached: true });
    ch.on('error', () => {}); ch.stdin.on('error', () => {});
    ch.stdin.end(text); ch.unref();
  } catch {}
}
export function copyText(text, out, env = process.env, run = feed) {
  const osc = `\x1b]52;c;${Buffer.from(text).toString('base64')}\x07`;
  out.write(osc);
  if (env.TMUX) {
    out.write(`\x1bPtmux;\x1b${osc}\x1b\\`);
    run('tmux', ['load-buffer', '-w', '-'], text);
  }
  if (env.SSH_CONNECTION) return;
  if (process.platform === 'darwin') run('pbcopy', [], text);
  else for (const s of ['clipboard', 'primary']) run('xclip', ['-selection', s], text);
}
// Over ssh the clipboard is out of reach; what is said instead.
export const remote = (env = process.env) => (!env.SSH_CONNECTION ? null : env.TMUX ? 'tmux' : 'osc');
export const SCREEN_HINT = {
  tmux: chars => `copied ${chars} to tmux buffer · paste with prefix + ]`,
  osc: chars => `sent ${chars} via OSC 52 · if paste fails, hold Shift (Option in iTerm2, Fn in Terminal.app) while selecting for native copy`,
};

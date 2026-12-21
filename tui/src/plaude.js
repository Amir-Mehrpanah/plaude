// What <Left> means in this interface, told to plaude exactly.
//
// In a plaude plan session, <Left> steps back out to the plaude tree when the
// session would do nothing with it, and goes to the session otherwise. With the
// stock Claude Code interface plaude cannot see that, so it guesses: the tmux
// binding only asks when the cursor is in the first ten columns, and plantui then
// reads the pane for a `❯ ` row with text before the cursor. This interface knows,
// so it keeps the answer in a tmux pane option, `@plaude_left`, on its own pane:
//
//   home    <Left> would do nothing here: an empty prompt, or the cursor at its
//           very start. plaude steps out to the tree.
//   text    there is prompt text before the cursor: <Left> moves the cursor.
//   dialog  a permission/question prompt, a /model or /config screen, ctrl+r
//           search or ctrl+o transcript mode owns the keyboard.
//
// The option is set only when the state changes, and unset when the interface
// exits, so a pane that has it is running this interface (the tmux binding and
// plantui use it in place of the guess). It lives and dies with the pane, so a
// reused pane id can never inherit it. Outside tmux (no TMUX_PANE) nothing is set.
import { execFile, execFileSync } from 'node:child_process';

export const LEFT_OPTION = '@plaude_left';

export function leftState(app) {
  if (app.prompt || app.search || app.transcriptMode) return 'dialog';
  if (app.focus === 'input' && app.editor.pos > 0) return 'text';
  return 'home';
}

export class PaneSignal {
  // `run`/`runSync` are execFile/execFileSync; tests pass recorders.
  constructor({ pane = process.env.TMUX_PANE, run = execFile, runSync = execFileSync } = {}) {
    this.pane = pane || null; this.run = run; this.runSync = runSync;
    this.want = null; this.sent = null; this.busy = false;
  }
  publish(state) {
    if (!this.pane || state === this.want) return;
    this.want = state;
    this.flush();
  }
  // One tmux call in flight at a time, always ending on the latest state, so two
  // quick changes can never land in the wrong order.
  flush() {
    if (this.busy || this.want === this.sent || this.want === null) return;
    const state = this.want;
    this.busy = true;
    this.run('tmux', ['set-option', '-p', '-t', this.pane, LEFT_OPTION, state], { timeout: 2000 }, () => {
      this.busy = false; this.sent = state; this.flush();
    });
  }
  clear() {
    if (!this.pane) return;
    this.want = null;
    try { this.runSync('tmux', ['set-option', '-p', '-u', '-t', this.pane, LEFT_OPTION], { stdio: 'ignore', timeout: 2000 }); } catch {}
  }
}

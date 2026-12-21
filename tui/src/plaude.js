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
import { execFile, execFileSync, spawn } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const LEFT_OPTION = '@plaude_left';
// Thread tabs (src/tabs.js), the contract with the band (plan 06-ent-plaude-bandclick-band):
//   @plaude_sel  set by this interface on its pane: the selected tab, "0" (main) or
//                "1".."9" (thread N); unset when the interface exits.
//   @plaude_req  set on this pane by a click on the band (`plaude-mute click`): "1".."9",
//                the thread clicked. The interface polls it (every 0.4s), acts on it and
//                unsets it: it shows that thread, or main when it already shows it (the
//                repeats of a double click do nothing: Tabs.click). "0" (main) and
//                "last" (the previous tab) are accepted too.
//   @plaude_session  set by this interface on its pane: its Claude session id.
//                `plaude-mute sync` finds the tui pane of the session the band draws by
//                it and records it as the server option @plaude_band_pane (a click
//                on the band goes there) with its tab as @plaude_band_sel.
//   @plaude_band_sel  the server option this interface keeps equal to its
//                @plaude_sel while it is @plaude_band_pane (the band highlights it),
//                and unsets when it exits.
export const SEL_OPTION = '@plaude_sel';
export const REQ_OPTION = '@plaude_req';
export const SESSION_OPTION = '@plaude_session';
export const BAND_PANE_OPTION = '@plaude_band_pane';
export const BAND_SEL_OPTION = '@plaude_band_sel';
//   @plaude_tab_<h>  set by this interface on its pane when a message is submitted on
//                thread tab N: N, for the message whose text hashes to <h>
//                (src/route.js promptHash). hooks/tabhint.py reads and unsets it when
//                Claude Code starts that message's turn, so the hint is the tab typed
//                on even when the send waited in the queue. Unset on exit; ones never
//                read go after MARK_TTL or past MARK_CAP.
export const TAB_OPTION = '@plaude_tab_';
const MARK_TTL = 10 * 60e3, MARK_CAP = 20;

export function leftState(app) {
  if (app.prompt || app.search || app.transcriptMode) return 'dialog';
  if (app.focus === 'input' && app.editor.pos > 0) return 'text';
  return 'home';
}

export class PaneSignal {
  // `run`/`runSync` are execFile/execFileSync; tests pass recorders.
  // `mirror`: a server option also set to the state, in the same tmux call, while the
  // server option BAND_PANE_OPTION names this pane (SEL_OPTION -> BAND_SEL_OPTION).
  constructor({ pane = process.env.TMUX_PANE, run = execFile, runSync = execFileSync, option = LEFT_OPTION, mirror = null } = {}) {
    this.pane = pane || null; this.run = run; this.runSync = runSync; this.option = option;
    this.mirror = mirror; this.want = null; this.sent = null; this.busy = false;
    this.marks = []; // [{ h, at }] the @plaude_tab_<h> options set, oldest first
  }
  // Record tab `tab` for the message hashing to `h` (TAB_OPTION), synchronously, so it
  // is on the pane before the message reaches Claude Code. Stale marks go in the same call.
  mark(h, tab, now = Date.now()) {
    if (!this.pane || !/^[0-9a-f]{12}$/.test(h) || !tab) return;
    const keep = this.marks.filter(m => m.h !== h && now - m.at <= MARK_TTL).slice(-(MARK_CAP - 1));
    const drop = this.marks.filter(m => !keep.includes(m) && m.h !== h);
    this.marks = [...keep, { h, at: now }];
    const args = [];
    for (const m of drop) args.push('set-option', '-p', '-u', '-t', this.pane, TAB_OPTION + m.h, ';');
    args.push('set-option', '-p', '-t', this.pane, TAB_OPTION + h, String(tab));
    try { this.runSync('tmux', args, { stdio: 'ignore', timeout: 2000 }); } catch {}
  }
  // tmux args after the pane's own command: `; if-shell -F <this pane is the band's> <cmd>`
  mirrored(cmd) {
    if (!this.mirror || !/^%\d+$/.test(this.pane)) return [];
    return [';', 'if-shell', '-F', `#{==:#{${BAND_PANE_OPTION}},${this.pane}}`, cmd];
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
    const mirror = /^[0-9]+$/.test(String(state)) ? this.mirrored(`set-option -g ${this.mirror} ${state}`) : [];
    this.run('tmux', ['set-option', '-p', '-t', this.pane, this.option, String(state), ...mirror], { timeout: 2000 }, () => {
      this.busy = false; this.sent = state; this.flush();
      if (this.settled()) this.onSettled?.();
    });
  }
  settled() { return !this.busy && this.want === this.sent; }
  clear() {
    if (!this.pane) return;
    this.want = null;
    // The mirror unset goes first: with the pane already gone the pane unset fails and
    // tmux aborts the rest of the chain, leaving the band on a dead tui.
    const mirror = this.mirrored(`set-option -gu ${this.mirror}`).slice(1);
    const own = ['set-option', '-p', '-u', '-t', this.pane, this.option];
    for (const m of this.marks) own.push(';', 'set-option', '-p', '-u', '-t', this.pane, TAB_OPTION + m.h);
    this.marks = [];
    try { this.runSync('tmux', mirror.length ? [...mirror, ';', ...own] : own, { stdio: 'ignore', timeout: 2000 }); } catch {}
  }
}

// Tells the band which thread's chat is shown: it keeps that thread's entry, finished or
// not, until the chat is left. Opening or leaving a chat counts as seeing the thread, by
// a key as by a click: `plaude-mute seen SESSION N...` stops its blink and redraws the
// band. It runs once `signals` (@plaude_sel, @plaude_session) are on the pane, where the
// redraw reads them, one call at a time.
const MUTE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../bin/plaude-mute');
export class ShownThread {
  constructor({ pane = process.env.TMUX_PANE, run = execFile, detach = spawn, signals = [] } = {}) {
    this.pane = pane || null; this.run = run; this.detach = detach; this.signals = signals;
    this.at = { session: null, n: 0 }; this.todo = []; this.busy = false;
    for (const s of signals) s.onSettled = () => this.flush();
  }
  set(session, n) {
    const { at } = this;
    if (!this.pane || (at.session === session && at.n === n)) return;
    this.at = { session, n };
    for (const t of [at, this.at]) if (t.session && t.n) this.todo.push(t);
    this.flush();
  }
  // The arguments for one session's threads waiting, taken off the list.
  next() {
    const { session } = this.todo[0], mine = this.todo.filter(t => t.session === session);
    this.todo = this.todo.filter(t => t.session !== session);
    return [MUTE, 'seen', session, ...new Set(mine.map(t => String(t.n)))];
  }
  flush() {
    if (this.busy || !this.todo.length || !this.signals.every(s => s.settled())) return;
    this.busy = true;
    this.run('sh', this.next(), { timeout: 20000 }, () => { this.busy = false; this.flush(); });
  }
  // The interface exits, its pane options already unset: that leaves the chat too.
  close() {
    if (!this.at.n || !this.at.session) return;
    this.todo = [this.at];
    try { this.detach('sh', this.next(), { detached: true, stdio: 'ignore' }).on('error', () => {}).unref(); } catch {}
  }
}

// A tab-switch request on the pane (@plaude_req): poll() reads it, unsets it and
// hands { click: n }, { goto: 0 } or { last: true } to onRequest. One tmux call in flight.
export function parseRequest(v) {
  v = String(v ?? '').trim();
  if (v === 'last') return { last: true };
  if (v === '0') return { goto: 0 };
  return /^[1-9]$/.test(v) ? { click: Number(v) } : null;
}
export class PaneRequests {
  constructor({ pane = process.env.TMUX_PANE, run = execFile, onRequest = () => {} } = {}) {
    this.pane = pane || null; this.run = run; this.onRequest = onRequest; this.busy = false;
  }
  poll() {
    if (!this.pane || this.busy) return;
    this.busy = true;
    this.run('tmux', ['display-message', '-p', '-t', this.pane, `#{${REQ_OPTION}}`], { timeout: 2000 }, (err, out) => {
      const v = err ? '' : String(out || '').trim();
      if (!v) { this.busy = false; return; }
      this.run('tmux', ['set-option', '-p', '-u', '-t', this.pane, REQ_OPTION], { timeout: 2000 }, () => { this.busy = false; });
      const r = parseRequest(v);
      if (r) this.onRequest(r);
    });
  }
}

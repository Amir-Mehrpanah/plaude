// A permission prompt that comes while a message is half typed: the keys stay with the
// message until it is sent, cleared or stashed, and 700 ms longer, as in Claude Code
// 2.1.354. AskUserQuestion does the same with its own keys and drawing (ask.js).
import { C, fg } from './ansi.js';
import { askHeld } from './ask.js';

// Hold `p` if the input has text now, and again when it is shown after waiting its turn.
export function hold(app, p) {
  p.opened = () => { p.held = !!app.editor.text; p.free = 0; };
  p.opened();
}
// Before each draw and key: whether the message still has the keys. Draws again when
// the prompt's turn comes.
export function holding(app, p) {
  if (!p?.held) return false;
  const wait = askHeld(p, app.editor.text);
  if (wait > 0 && wait < Infinity) setTimeout(() => app.render(), wait).unref?.();
  return p.held;
}
// A key while `p` is held. True: dealt with; false: the input's. Escape and ctrl+c, also
// with a message half typed, refuse at once; the message stays.
export function heldKey(app, p, k) {
  if (k.name === 'escape' || (k.ctrl && k.name === 'c')) p.refuse();
  else return false;
  app.render();
  return true;
}
// An answer in the first moment a prompt is on the screen was meant for the input.
export const early = (app, p, k) => !!p?.opened && !p.held && (k.name === 'return' || /^[1-9]$/.test(k.seq || ''))
  && !!app.opts.settle && (!p.shown || Date.now() - p.shown < app.opts.settle);
// ctrl+c: true when it is the second within 800 ms, which refuses.
export function twice(app, p) {
  if (Date.now() < (p.armed || 0)) return true;
  p.armed = Date.now() + 800;
  setTimeout(() => app.render(), 810).unref?.();
  return false;
}
export const AGAIN = 'ctrl+c again to cancel';
export const armed = p => Date.now() < (p.armed || 0);
// The rows in place of the prompt's own last ones; the last is the one above the draft.
export const heldRows = (app, p, cols) => ['', '  ' + fg(C.dim, p.free ? 'You can answer in a moment' : 'Send or clear your message to answer · ctrl+s to stash'), app.drafts.line(cols) || ''];

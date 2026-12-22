// Undo, the kill ring and word steps of the prompt editor (src/editor.js), as Claude Code
// 2.1.354 was seen to do them in a private tmux (test/drafts.test.js).
const STEP_MS = 1000, MAX_UNDO = 50, MAX_KILLS = 10;

// Edits are undone in groups. A new one starts when the kind of edit changes, at the first
// letter of a word (not inside text that came in one read), and a second after the group started. Backspace and Delete, and a cut
// of one character, belong to the group they are in.
export class Undo {
  constructor() { this.stack = []; this.kind = null; this.at = 0; this.burst = false; }
  // `was`: { text, pos, ... } before the edit that left `text`.
  // kind: 'type', 'paste', 'kill', 'delete', or 'set' for one that stands alone.
  record(was, text, kind, now = Date.now()) {
    if (was.text === text) return;
    if (kind === 'kill' && was.text.length - text.length === 1) kind = 'delete';
    const word = kind === 'type' && !this.burst && /\s$/.test(was.text.slice(0, was.pos)) && !/^\s/.test(text.slice(was.pos));
    if (kind === 'set' || word || (kind !== 'delete' && kind !== this.kind) || now - this.at >= STEP_MS) {
      this.stack.push(was); this.at = now;
      if (this.stack.length > MAX_UNDO) this.stack.shift();
    }
    if (kind !== 'delete') this.kind = kind;
    if (kind === 'type' && !this.burst) { this.burst = true; setImmediate(() => { this.burst = false; }); }
  }
  // The state to go back to, or null; those that look like the present one are passed over.
  back(text) {
    this.at = 0;
    for (;;) { const s = this.stack.pop(); if (!s || s.text !== text) return s || null; }
  }
}

// What ctrl+w/u/k, alt+d and alt+backspace deleted. Deletions in a row are one entry.
export class Kills {
  constructor() { this.ring = []; this.run = false; this.yanked = null; }
  add(text, forward) {
    if (!text) return;
    if (this.run && this.ring.length) this.ring[0] = forward ? this.ring[0] + text : text + this.ring[0];
    else { this.ring.unshift(text); this.ring.length = Math.min(this.ring.length, MAX_KILLS); }
    this.run = true;
  }
}

// Words: runs of letters and digits, and Chinese or Japanese ones by the dictionary.
const words = new Intl.Segmenter(undefined, { granularity: 'word' });
function* runs(text) {
  for (const s of words.segment(text)) if (s.isWordLike) for (const m of s.segment.matchAll(/[\p{L}\p{M}\p{N}]+/gu)) yield [s.index + m.index, s.index + m.index + m[0].length];
}
export function wordBefore(text, pos) { let at = 0; for (const [a] of runs(text)) { if (a >= pos) break; at = a; } return at; }
export function wordAfter(text, pos) { for (const [, b] of runs(text)) if (b > pos) return b; return text.length; }

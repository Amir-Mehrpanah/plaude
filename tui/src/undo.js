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
// Where the text can be parted without changing its words; signs without a width join them.
const LETTER = /[\p{L}\p{M}\p{N}\p{Cf}]/u, OTHER = /[^\p{L}\p{M}\p{N}\p{Cf}]/gu;
// The character before `i`, and the one at it, whole.
const before = (text, i) => { const c = text.codePointAt(i - 2); return c > 0xffff ? String.fromCodePoint(c) : text[i - 1]; };
const after = (text, i) => String.fromCodePoint(text.codePointAt(i));
// The words in the run of letters and digits at or before `pos` (d = -1), or at or after it
// (1): [start, end] of each. No more of the text is looked at, as a draft can be very long.
function near(text, pos, d) {
  let a = pos;
  if (d < 0) while (a > 0 && !LETTER.test(before(text, a))) a -= before(text, a).length;
  else while (a < text.length && !LETTER.test(after(text, a))) a += after(text, a).length;
  while (a > 0 && LETTER.test(before(text, a))) a -= before(text, a).length;
  OTHER.lastIndex = a;
  const b = OTHER.exec(text)?.index ?? text.length;
  // With the character in front, which an accent or emoji sign at the start belongs to.
  const from = a > 0 ? a - before(text, a).length : 0, out = [];
  for (const s of words.segment(text.slice(from, b))) if (s.isWordLike) for (const m of s.segment.matchAll(/[\p{L}\p{M}\p{N}]+/gu)) out.push([from + s.index + m.index, from + s.index + m.index + m[0].length]);
  return { a, b, out };
}
export function wordBefore(text, pos) {
  while (pos > 0) {
    const { a, out } = near(text, pos, -1), w = out.findLast(([s]) => s < pos);
    if (w) return w[0];
    pos = a;
  }
  return 0;
}
export function wordAfter(text, pos) {
  while (pos < text.length) {
    const { b, out } = near(text, pos, 1), w = out.find(([, e]) => e > pos);
    if (w) return w[1];
    pos = b;
  }
  return text.length;
}

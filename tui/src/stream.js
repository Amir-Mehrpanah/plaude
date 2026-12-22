// The reply being written: its text so far -> lines, as Claude Code 2.1.354 draws it.
// The whole text is laid out as markdown, but the row still being written is held back:
// a paragraph, heading, list item or code line appears once the row under it begins or
// its line ends. The marker of a list item comes first, a quote shows every letter, a
// table shows its finished rows and nothing before the first.
import { marking } from './ansi.js';
import { clean, parse, draw as lay } from './md.js';

// Laid out from a timer as well as while a frame is drawn: always with the marks that
// src/select.js reads.
const draw = (...a) => marking(() => lay(...a));

// A line that may be the start of a table, alone or with part of the row under it.
const MAYBE_TABLE = /^\|[^\n]*(?:\n[\s|:-]*)?$/;
const EVERY = 50, SHARE = 8; // ms: laid out at most this often, and at most 1/SHARE of the time

export class LiveText {
  constructor() {
    this.text = '';
    this.raw = '';     // the end of the text, from the first block that can still change
    this.done = [];    // the blocks before it
    this.fixed = [];   // their lines at width w
    this.w = null; this.rows = []; this.cost = 0; this.at = 0; this.stale = false;
    this.quiet = false; // nothing but the reply shows that work goes on: no spinner
  }
  add(s) {
    this.text += s;
    this.raw = this.done.length ? this.raw + s : (this.raw + s).trimStart();
    this.stale = true;
  }
  // ms until the added text may be laid out: a big block must not hold up the keys.
  due(now = performance.now()) { return Math.max(0, this.at + Math.max(EVERY, this.cost * SHARE) - now); }
  // The lines at width w. Text added since the last layout waits for refresh().
  lines(w) {
    w = Math.max(1, w);
    if (w !== this.w) { this.w = w; this.fixed = draw(this.done, w); this.stale = true; this.refresh(); }
    return this.rows;
  }
  refresh() {
    if (!this.stale || this.w === null) return;
    const t0 = performance.now();
    this.layout();
    this.stale = false; this.at = performance.now(); this.cost = this.at - t0;
  }
  layout() {
    // A \r or an escape sequence at the end may be half of one: left for the next time.
    const half = /(?:\r|\x1b[^\n]*)$/.exec(this.raw)?.[0] ?? '';
    const src = clean(this.raw.slice(0, this.raw.length - half.length)), ls = src.split('\n'), starts = [];
    let blocks = parse(ls, 0, false, starts);
    // Finished lines never change, so a block is final once another has begun in them,
    // with one more finished line below (a table is known by its second line).
    const k = Math.max(0, starts.findLastIndex(i => i < ls.length - 2));
    if (k) {
      this.done.push(...blocks.slice(0, k));
      draw(blocks.slice(0, k), this.w, {}, 0, null, 0, false, this.fixed);
      this.raw = ls.slice(starts[k]).join('\n') + half;
      blocks = blocks.slice(k);
    }
    const ended = /\n[ \t]*$/.test(src), last = blocks.at(-1);
    const cut = last?.k === 'table' ? last.rows.length <= (ended ? 0 : 1)
      : last?.k === 'para' && MAYBE_TABLE.test(last.text) && !/\n[ \t]*\n$/.test(src);
    if (cut) blocks.pop();
    this.quiet = this.done.length > 0 || (cut ? blocks.length > 0 : src.includes('\n'));
    this.rows = draw(blocks, this.w, {}, 0, null, 0, !cut && !ended, this.fixed.slice());
    while (this.rows.at(-1) === '') this.rows.pop();
  }
}

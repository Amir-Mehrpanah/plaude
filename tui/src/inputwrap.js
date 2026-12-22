// Soft wrapping of the prompt input: which part of the text each screen row shows,
// and the offset <-> (row, column) mapping the cursor keys use. Rows are ranges of
// the text, never edited copies, so wrapping cannot put a newline into what is sent.
// Behaviour follows pane captures of Claude Code 2.1.354 (test/inputwrap.test.js).
import { graphemes, width, SOFT } from './ansi.js';
import { marked } from './invisible.js';

const TAB = '    ';
export const shown = s => marked(s.replace(/\t/g, TAB)); // a tab is drawn as Claude Code pastes it
const w = s => width(shown(s));
// '❯ ' in front, the cursor's cell behind a full row, and one column kept free.
export const inputWidth = cols => Math.max(1, cols - 4);
// Fullscreen: the most input rows shown at once; the rest scrolls with the cursor.
export const viewportRows = rows => Math.max(3, Math.floor(rows / 2) - 5);

// Break offsets of one line, as wrap-ansi { hard: true, trim: false } places them:
// between words at spaces; a word longer than a row is cut at the edge, and starts on
// the current row unless a fresh row saves one.
function breakLine(line, cols) {
  const at = [0]; let p = 0, used = 0;
  const brk = () => { if (p > at[at.length - 1]) at.push(p); used = 0; };
  line.split(' ').forEach((word, i) => {
    if (i) { if (used >= cols) brk(); p++; used++; }
    const n = w(word);
    if (n > cols) {
      if (Math.floor((n - 1) / cols) < 1 + Math.floor((n - (cols - used) - 1) / cols)) brk();
      for (const g of graphemes(word)) {
        const c = w(g);
        if (used + c > cols) brk();
        p += g.length; used += c;
      }
      return;
    }
    if (n && used && used + n > cols) brk();
    p += word.length; used += n;
  });
  return at;
}

// Rows of text.slice(base): { start, end, lead, last }. `lead` counts the spaces at the
// start of a continuation row, which are not drawn; `last` marks the row ending a line.
export function wrapRows(text, cols, base = 0) {
  const rows = [];
  for (let ls = base; ;) {
    let le = text.indexOf('\n', ls); if (le < 0) le = text.length;
    const at = breakLine(text.slice(ls, le), cols);
    at.forEach((b, i) => {
      const start = ls + b, last = i === at.length - 1, end = last ? le : ls + at[i + 1];
      rows.push({ start, end, lead: i ? /^\s*/.exec(text.slice(start, end))[0].length : 0, last });
    });
    if (le >= text.length) return rows;
    ls = le + 1;
  }
}

export function rowAt(rows, pos) {
  let lo = 0, hi = rows.length - 1;
  while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (rows[mid].start <= pos) lo = mid; else hi = mid - 1; }
  return lo;
}
export const rowHome = r => r.start + r.lead;
// For src/select.js (ansi.js: SOFT): the mark in front of row `i`, drawn from offset
// `from`, when it goes on from the row above.
export const softMark = (text, rows, i, from) => (!i || rows[i - 1].last ? ''
  : SOFT(from - rows[i - 1].start - text.slice(rows[i - 1].start, rows[i - 1].end).trimEnd().length));
export const colAt = (text, r, pos) => pos <= rowHome(r) ? 0 : w(text.slice(rowHome(r), pos));
// The offset in row `r` at display column `col`; stays on the row.
export function offsetAt(text, r, col) {
  let p = rowHome(r), c = 0;
  for (const g of graphemes(text.slice(p, r.end))) {
    c += w(g);
    if (c > col || (!r.last && p + g.length >= r.end)) break;
    p += g.length;
  }
  return p;
}
// The offset a click at display column `col` of row `r` goes to: past the end, the row's
// end, and for a row cut inside a word that is where the next row starts.
export const clickOffset = (text, r, col) =>
  !r.last && r.end > rowHome(r) && text[r.end - 1] !== ' ' && col >= colAt(text, r, r.end) ? r.end : offsetAt(text, r, col);
// Where End lands: on the space a row was broken at, else past the row's text.
export const rowEnd = (text, r) => !r.last && r.end > rowHome(r) && text[r.end - 1] === ' ' ? r.end - 1 : r.end;

// The rows to draw with the cursor row centred: { from, to } within `max` rows.
export function viewport(n, cur, max) {
  if (n <= max) return { from: 0, to: n };
  const from = Math.max(0, Math.min(n - max, cur - Math.floor(max / 2)));
  return { from, to: from + max };
}

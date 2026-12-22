// The rows of a prompt (permission, question): all of its text, however long, broken as
// Claude Code 2.1.354 breaks it. What is approved must be seen to its last character.
import { C, fg, bold, truncate } from './ansi.js';
import { wrapRows, rowHome, softMark } from './inputwrap.js';

const broken = (text, w, from = r => r.start) => {
  const t = String(text).replace(/\t/g, ' '.repeat(8));
  return wrapRows(t, Math.max(1, w)).map((r, i, all) => softMark(t, all, i, from(r)) + t.slice(from(r), r.end));
};
// A command or its description: with a bar in front when it takes more than one row.
export function blockRows(text, cols, style = s => s) {
  const rows = broken(text, cols - 4);
  return rows.map(l => (rows.length > 1 ? ' ' + fg(C.dim, '│') + ' ' : '  ') + style(l));
}
export const textRows = (text, cols, style = s => s) => broken(text, cols - 2, rowHome).map(l => ' ' + style(l));
// `n`. label, further rows under the label's start; `one`: on one row, cut with a "…".
export function optionRows(n, label, selected, cols, one) {
  const no = `${n}. `, w = cols - 4 - no.length;
  const rows = one ? [truncate(label, w)] : broken(label, w, rowHome);
  return rows.map((l, i) => {
    const t = (i ? ' '.repeat(no.length) : no) + l;
    return selected ? ' ' + fg(C.select, (i ? '  ' : '❯ ') + t) : '   ' + t;
  });
}
// `head`: the heading, then plain texts or functions of the width giving rows.
export const headRows = (head, cols) => head.flatMap((h, i) => typeof h === 'function' ? h(cols) : textRows(h, cols, i ? undefined : bold));

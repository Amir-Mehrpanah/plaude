// Minimal ANSI helpers. Colours copied from Claude Code 2.1.353 pane captures.
export const ESC = '\x1b[';
export const C = {
  border: 244, dim: 248, select: 153, spinner: 174, agentBorder: 37, userBg: 236, userFg: 231,
  green: 114, red: 210, yellow: 220, blue: 117, purple: 141,
};
export const fg = (n, s) => `\x1b[38;5;${n}m${s}\x1b[39m`;
export const bg = (n, s) => `\x1b[48;5;${n}m${s}\x1b[49m`;
export const bold = s => `\x1b[1m${s}\x1b[0m`;
export const faint = s => `\x1b[2m${s}\x1b[0m`;
export const inverse = s => `\x1b[7m${s}\x1b[0m`;
const ANSI_RE = /\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)/g;
export const strip = s => String(s).replace(ANSI_RE, '');

// Columns a character takes, as Claude Code counts them.
const ZERO = /[\p{Mn}\p{Me}\p{Cf}\u1160-\u11ff\ud7b0-\ud7ff]/u;
const WIDE = /[\p{Emoji_Presentation}\u1100-\u115f\u2329\u232a\u2630-\u2637\u268a-\u268f\u2e80-\u303e\u3041-\ua4c6\ua960-\ua97c\uac00-\ud7a3\uf900-\ufaff\ufe10-\ufe19\ufe30-\ufe6b\uff01-\uff60\uffe0-\uffe6\u{16fe0}-\u{1b2ff}\u{1f200}-\u{1f265}\u{20000}-\u{3fffd}]/u;
function cpWidth(ch) {
  const cp = ch.codePointAt(0);
  if (cp < 0x300) return cp < 32 || (cp >= 0x7f && cp < 0xa0) || cp === 0xad ? 0 : 1;
  return ZERO.test(ch) ? 0 : WIDE.test(ch) && !/\p{RI}/u.test(ch) ? 2 : 1;
}
// The characters as they are seen: an emoji with its modifiers, a flag or a letter
// with its marks is one.
const JOINS = /[\p{M}\p{Cf}\p{Emoji_Modifier}\p{RI}\u1100-\u11ff\ud7b0-\ud7ff]/u;
const seg = new Intl.Segmenter('en', { granularity: 'grapheme' });
export const graphemes = s => (JOINS.test(s) ? Array.from(seg.segment(s), x => x.segment) : [...s]);
const EMOJI = /^(?:\p{Emoji_Presentation}|\p{RI}\p{RI}|[\d#*]\ufe0f?\u20e3|(?![\d#*])\p{Emoji}(?:\ufe0f|\p{Emoji_Modifier}))/u;
export function graphemeWidth(g) {
  if (g.length === 1) return cpWidth(g);
  if (EMOJI.test(g) && !/^\p{RI}$/u.test(g)) return 2;
  let w = 0;
  for (const ch of g) w += cpWidth(ch);
  return w;
}
// Marks for src/select.js inside drawn rows, taken off before a row is written: SOFT(n)
// where a row goes on after a soft wrap (n: the spaces dropped there), NOSEL around what
// a selection leaves out. Only rows laid out inside marking() carry them.
let marks = false;
export function marking(f) { const was = marks; marks = true; try { return f(); } finally { marks = was; } }
export const SOFT = n => (marks ? `\x1b]7770;${n}\x07` : '');
export const NOSEL = s => (marks ? `\x1b]7771;1\x07${s}\x1b]7771;0\x07` : s);
// Where a row's own text ends and the frame around it goes on: left out if the text goes on below.
export const FRAME = () => (marks ? '\x1b]7771;2\x07' : '');
export const FRAME_RE = /^\x1b\]7771;2\x07$/;
export const SOFT_RE = /^\x1b\]7770;(\d+)\x07$/, NOSEL_RE = /^\x1b\]7771;([01])\x07$/;
export const unmark = s => (s.includes('\x1b]777') ? s.replace(/\x1b\]777[01];\d+\x07/g, '') : s);
export function width(s) {
  s = strip(s);
  if (/^[\x20-\x7e]*$/.test(s)) return s.length;
  let w = 0;
  for (const g of graphemes(s)) w += graphemeWidth(g);
  return w;
}
// Escape codes and characters of a styled string, in order: [text, columns or null].
export function* pieces(s) {
  s = String(s);
  let at = 0;
  for (const m of s.matchAll(ANSI_RE)) {
    for (const g of graphemes(s.slice(at, m.index))) yield [g, graphemeWidth(g)];
    yield [m[0], null];
    at = m.index + m[0].length;
  }
  for (const g of graphemes(s.slice(at))) yield [g, graphemeWidth(g)];
}
// Truncate a possibly-styled string to `max` columns (keeps escape codes).
export function truncate(s, max, ell = '…') {
  if (width(s) <= max) return s;
  let out = '', w = 0;
  const room = max - width(ell);
  for (const [t, cw] of pieces(s)) {
    if (w + cw > room) break;
    out += t; w += cw;
  }
  // Cut inside a hyperlink: close it, or it runs on over what is drawn next.
  return out + ell + '\x1b[0m' + (out.includes('\x1b]8;') ? '\x1b]8;;\x1b\\' : '');
}
// A screen line that must fit: marked when text is lost, not when only blanks are.
export const fit = (s, cols) => width(s) <= cols ? s : truncate(s, cols, width(strip(s).trimEnd()) > cols ? '…' : '');
// A whole screen line, with the cursor set to the right column after each character
// that terminals disagree on (⚠️ is 1 or 2 wide), so that what follows stays in line.
const UNSURE = /[\p{Extended_Pictographic}\p{RI}\p{M}\p{Cf}\u2630-\u2637\u268a-\u268f\u4dc0-\u4dff]/u;
export function pinned(s) {
  if (!UNSURE.test(s)) return s;
  let out = '', w = 0;
  for (const [t, cw] of pieces(s)) {
    out += t; w += cw;
    if (cw !== null && UNSURE.test(t)) out += `\x1b[${w + 1}G`;
  }
  return out;
}
// `s` with `text` drawn over it from column `x` (0-based); what `s` has on either side
// stays, with its styling. A wide character cut by an edge leaves a blank there.
export function overlay(s, x, text) {
  const end = x + width(text);
  let before = '', after = '', codes = '', w = 0;
  for (const [t, cw] of pieces(s)) {
    if (cw === null) { if (w < x) before += t; if (after) after += t; else codes += t; continue; }
    if (w + cw <= x) before += t;
    else if (w >= end) after += t;
    else if (w + cw > end) after = ' '.repeat(w + cw - end);
    w += cw;
  }
  // `text` is no part of a hyperlink it lands on; `codes` opens that again after it.
  const close = before.includes('\x1b]8;') ? '\x1b]8;;\x1b\\' : '';
  return padEnd(before, x) + close + '\x1b[0m' + text + (after ? codes + after : '') + '\x1b[0m';
}
export const padEnd = (s, n) => s + ' '.repeat(Math.max(0, n - width(s)));

// Word-wrap plain text to `w` columns; returns array of lines.
export function wrap(text, w) {
  const out = [];
  for (const para of String(text).split('\n')) {
    if (para === '') { out.push(''); continue; }
    let line = '', soft = ''; // soft: the mark of a row that goes on from the one above
    const push = l => out.push(soft + l);
    for (const word of para.split(/(\s+)/)) {
      if (word === '') continue;
      if (width(line + word) <= w) { line += word; continue; }
      if (line.trim() !== '') { const l = line.trimEnd(); push(l); soft = SOFT(line.length - l.length + (/^\s/.test(word) ? word.length : 0)); }
      line = /^\s+$/.test(word) ? '' : word;
      if (width(line) > w) {
        let part = '', pw = 0;
        for (const g of graphemes(line)) {
          const gw = graphemeWidth(g);
          if (part && pw + gw > w) { push(part); soft = SOFT(0); part = ''; pw = 0; }
          part += g; pw += gw;
        }
        line = part;
      }
    }
    push(line.replace(/\s+$/, ''));
  }
  return out;
}

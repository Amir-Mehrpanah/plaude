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

export function cpWidth(cp) {
  if (cp === 0 || cp < 32 || (cp >= 0x7f && cp < 0xa0)) return 0;
  if (cp >= 0x300 && cp <= 0x36f) return 0;
  if (cp === 0x200d || (cp >= 0xfe00 && cp <= 0xfe0f)) return 0;
  if ((cp >= 0x1100 && cp <= 0x115f) || (cp >= 0x2e80 && cp <= 0xa4cf) || (cp >= 0xac00 && cp <= 0xd7a3) ||
      (cp >= 0xf900 && cp <= 0xfaff) || (cp >= 0xfe30 && cp <= 0xfe4f) || (cp >= 0xff00 && cp <= 0xff60) ||
      (cp >= 0xffe0 && cp <= 0xffe6) || (cp >= 0x1f300 && cp <= 0x1f64f) || (cp >= 0x1f900 && cp <= 0x1f9ff) ||
      (cp >= 0x20000 && cp <= 0x3fffd)) return 2;
  return 1;
}
export function width(s) {
  let w = 0;
  for (const ch of strip(s)) w += cpWidth(ch.codePointAt(0));
  return w;
}
// Truncate a possibly-styled string to `max` columns (keeps escape codes).
export function truncate(s, max, ell = '…') {
  if (width(s) <= max) return s;
  let out = '', w = 0, i = 0;
  const str = String(s);
  while (i < str.length) {
    ANSI_RE.lastIndex = i;
    const m = ANSI_RE.exec(str);
    if (m && m.index === i) { out += m[0]; i += m[0].length; continue; }
    const ch = String.fromCodePoint(str.codePointAt(i));
    const cw = cpWidth(ch.codePointAt(0));
    if (w + cw > max - width(ell)) break;
    out += ch; w += cw; i += ch.length;
  }
  // Cut inside a hyperlink: close it, or it runs on over what is drawn next.
  return out + ell + '\x1b[0m' + (out.includes('\x1b]8;') ? '\x1b]8;;\x1b\\' : '');
}
export const padEnd = (s, n) => s + ' '.repeat(Math.max(0, n - width(s)));

// Word-wrap plain text to `w` columns; returns array of lines.
export function wrap(text, w) {
  const out = [];
  for (const para of String(text).split('\n')) {
    if (para === '') { out.push(''); continue; }
    let line = '';
    for (const word of para.split(/(\s+)/)) {
      if (word === '') continue;
      if (width(line + word) <= w) { line += word; continue; }
      if (line.trim() !== '') out.push(line.replace(/\s+$/, ''));
      line = /^\s+$/.test(word) ? '' : word;
      while (width(line) > w) { out.push(line.slice(0, w)); line = line.slice(w); }
    }
    out.push(line.replace(/\s+$/, ''));
  }
  return out;
}

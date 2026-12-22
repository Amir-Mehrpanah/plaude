// What cannot be seen in a prompt is not sent, as in Claude Code 2.1.354: zero-width and
// other invisible characters go when Enter is pressed, but for those an emoji or a word
// needs. Observed character by character (test/guard.test.js has the list).
const UNSEEN = /[\p{Default_Ignorable_Code_Point}\ufff9-\ufffb\u{13430}-\u{1343f}\x7f-\x84\x86-\x9f]/u;
const REORDERS = /\p{Bidi_Control}/u; // a right-to-left override and its like: they change how the text reads
const JOINED = '\\p{scx=Arab}\\p{scx=Syrc}\\p{scx=Deva}\\p{scx=Beng}\\p{scx=Guru}\\p{scx=Gujr}\\p{scx=Orya}\\p{scx=Taml}\\p{scx=Telu}\\p{scx=Knda}\\p{scx=Mlym}\\p{scx=Sinh}\\p{scx=Tibt}\\p{scx=Mymr}\\p{scx=Khmr}';
const ZWJ = new RegExp(`[${JOINED}]`, 'u'), ZWNJ = new RegExp(`[${JOINED}\\p{scx=Nkoo}\\p{scx=Mong}]`, 'u');
const NO_SPACES = /[\p{scx=Thai}\p{scx=Laoo}\p{scx=Mymr}\p{scx=Khmr}]/u; // a zero-width space parts their words
const PICTURE = /\p{Extended_Pictographic}/u;
// The three flags spelled with tag characters: England, Scotland, Wales.
const FLAG = /^\u{1f3f4}\u{e0067}\u{e0062}(?:\u{e0065}\u{e006e}\u{e0067}|\u{e0073}\u{e0063}\u{e0074}|\u{e0077}\u{e006c}\u{e0073})\u{e007f}/u;

// A left-to-right or right-to-left mark stays in a line with a right-to-left letter, but
// not inside a number or between two letters of the same direction. The Arabic letter mark
// does the same, but needs an Arabic, Syriac, Thaana or Rohingya letter in its line.
const RTL = /(?=\p{L})[\p{sc=Hebr}\p{sc=Arab}\p{sc=Syrc}\p{sc=Thaa}\p{sc=Nkoo}\p{sc=Samr}\p{sc=Mand}\p{sc=Adlm}\p{sc=Rohg}\p{sc=Yezi}]/u;
const ARABIC = /(?=\p{L})[\p{sc=Arab}\p{sc=Syrc}\p{sc=Thaa}\p{sc=Rohg}]/u;
const kind = c => c === '\u0640' || RTL.test(c) ? 'rtl' : /\p{L}/u.test(c) ? 'ltr' : /\p{Nd}/u.test(c) ? 'digit' : '';
function markStays(before, cs, i, line) {
  const next = cs[i + 1] ?? '';
  if (!(cs[i] === '\u061c' ? line.arabic : line.rtl) || UNSEEN.test(next) || UNSEEN.test(before.at(-1) ?? '') || /\p{M}/u.test(next)) return false;
  const prev = kind(before.findLast(c => !/\p{M}/u.test(c)) ?? '');
  return !prev || prev !== kind(next);
}

// Whether cs[i] stays. `before`: what is kept of the characters in front of it; `line`: which
// letters its line has.
function needed(cs, i, before, line) {
  const c = cs[i], next = cs[i + 1] ?? '', prev = before.at(-1) ?? '';
  if (c === '\u200d' && PICTURE.test(next)) {
    const base = before.findLast(x => !/[\ufe0f\p{Emoji_Modifier}]/u.test(x)) ?? '';
    if (PICTURE.test(base)) return true;
  }
  if (c === '\u200c' || c === '\u200d') {
    if (UNSEEN.test(prev)) return false;
    const of = c === '\u200d' ? ZWJ : ZWNJ;
    return of.test(prev) || of.test(next);
  }
  if (/[\u200e\u200f\u061c]/.test(c)) return markStays(before, cs, i, line);
  if (c === '\u200b') return NO_SPACES.test(prev) && NO_SPACES.test(next);
  if (/[\u180b-\u180f]/.test(c)) return /\p{sc=Mong}/u.test(prev);
  if (c === '\ufe0f' && /[\d#*]/.test(prev)) return next === '\u20e3';
  return (c === '\ufe0e' || c === '\ufe0f') && /(?![\d#*])\p{Emoji}/u.test(prev);
}
// { text, removed, reorders }: the text to send, how many characters went, and whether
// one of them changed the order the text is read in.
export function visible(text) {
  let removed = 0, reorders = false;
  text = text.replace(/\r\n?/g, '\n').replace(/[\x85\u2028\u2029]/g, () => { removed++; return '\n'; }); // counted too
  if (!UNSEEN.test(text)) return { text, removed, reorders };
  const out = [], cs = [...text], lines = text.split('\n').map(l => ({ rtl: RTL.test(l), arabic: ARABIC.test(l) }));
  let row = 0;
  for (let i = 0; i < cs.length; i++) {
    const c = cs[i];
    if (c === '\u{1f3f4}' && FLAG.test(cs.slice(i, i + 7).join(''))) { out.push(...cs.slice(i, i + 7)); i += 6; }
    else if (UNSEEN.test(c) && !needed(cs, i, out, lines[row])) { removed++; reorders ||= REORDERS.test(c); }
    else { out.push(c); if (c === '\n') row++; }
  }
  return { text: out.join(''), removed, reorders };
}
// One that reorders is drawn as a mark while it is in the input, but for
// U+200E and U+200F. Claude Code draws the Arabic letter mark so too, though it sends it.
export const marked = s => s.replace(/(?![\u200e\u200f])\p{Bidi_Control}/gu, '\ufffd');
export const removedNote = (n, again) => `Removed ${n} invisible character${n === 1 ? '' : 's'}` + (again ? ' · review your prompt · enter to send' : ' from your prompt');

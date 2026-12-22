// Text and images pasted into the prompt, as Claude Code 2.1.354 was seen to treat them in a
// private tmux on the fake API (test/inputbox.test.js). A long paste stands in the input as
// "[Pasted text #1 +29 lines]" and an image as "[Image #2]"; what is behind the chip is kept
// here, by its number, and put in its place when the prompt is sent.
import { execFileSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import fs from 'node:fs';
import { visible } from './invisible.js';

const FOLD_CHARS = 800, FOLD_BREAKS = 2; // more of either is folded
export const AGAIN_MS = 8000; // how long "paste again to expand" stands
export const CHIP = /\[(?:Pasted text #(\d+)(?: \+\d+ lines?)?|Image #(\d+))\]/g;
const breaks = s => s.split('\n').length - 1;
const label = (id, x) => (x.type === 'image' ? `[Image #${id}]` : `[Pasted text #${id}${breaks(x.content) ? ` +${breaks(x.content)} lines` : ''}]`);

// What a paste leaves in the input: line ends as \n, a tab as four spaces, no escape
// sequences and no control characters.
export const cleaned = s => s.replace(/\r\n?/g, '\n').replace(/\x1b\[[0-?]*[ -/]*[@-~]/g, '').replace(/\t/g, '    ').replace(/[\x00-\x09\x0b-\x1f\x7f]/g, '');
export const folds = s => s.length > FOLD_CHARS || breaks(s) > FOLD_BREAKS;

// The chips in `text`: [start, end, number] of each.
export const chips = text => (text.includes('[') ? [...text.matchAll(CHIP)].map(m => [m.index, m.index + m[0].length, Number(m[1] ?? m[2])]) : []);
// `pos` moved out of a chip it is inside of, to the start (d < 0) or the end of it.
export function clear(text, pos, d) {
  const c = chips(text).find(([a, b]) => a < pos && pos < b);
  return !c ? pos : d < 0 ? c[0] : c[1];
}

// Whether a blank goes in before `s`, typed or pasted at `pos`: right behind an image, unless
// it begins with a blank or one of , . ; : ! ? ) ] itself.
export const afterImage = (text, pos, s, items) => !/^[\s,.;:!?)\]]/.test(s) && chips(text).some(([, b, id]) => b === pos && items.get(id)?.type === 'image');

export class Pastes {
  constructor() { this.items = new Map(); this.last = 0; this.latest = null; this.hint = 0; }
  // Keeps `x`, { type: 'text', content } or { type: 'image', mime, data }; returns its chip.
  add(x) { this.items.set(++this.last, x); return label(this.last, x); }
  // What stands behind the chips of `text`: { number: item }.
  of(text) { const out = {}; for (const [, , id] of chips(text)) if (this.items.has(id)) out[id] = this.items.get(id); return out; }
  // Takes out of the folded pastes in `text` what cannot be seen; { removed, reorders } as `visible` counts it.
  clean(text) {
    let removed = 0, reorders = false;
    for (const [id, x] of Object.entries(this.of(text))) {
      const v = x.type === 'text' ? visible(x.content) : null;
      if (!v?.removed) continue;
      this.items.set(Number(id), { ...x, content: v.text }); removed += v.removed; reorders ||= v.reorders;
    }
    return { removed, reorders };
  }
  images(text) { return Object.values(this.of(text)).filter(x => x.type === 'image'); }
  // A prompt that comes back, from the queue or, under new numbers (`fresh`), from the history.
  adopt(text, items = {}, fresh = false) {
    let out = '', at = 0;
    for (const [a, b, id] of chips(text)) {
      const x = items[id];
      if (x?.type === 'image' && !this.items.has(id)) { this.items.set(id, x); continue; } // dropped when it was sent
      if (!x || (!fresh && this.items.get(id) === x)) continue;
      out += text.slice(at, a) + this.add(x); at = b;
    }
    return out + text.slice(at);
  }
  // The text with each folded paste written out by `f`.
  written(text, f = s => s) {
    let out = '', at = 0;
    for (const [a, b, id] of chips(text)) {
      const x = this.items.get(id);
      if (x?.type !== 'text') continue;
      out += text.slice(at, a) + f(x.content, text[b]); at = b;
    }
    return out + text.slice(at);
  }
  // The other way round, for a text that comes back from $EDITOR: chips for the pastes left as they were.
  folded(text, before) {
    let at = 0;
    for (const [id, x] of Object.entries(this.of(before))) {
      const i = x.type === 'text' ? text.indexOf(x.content, at) : -1;
      if (i < 0) continue;
      const chip = label(id, x);
      text = text.slice(0, i) + chip + text.slice(i + x.content.length); at = i + chip.length;
    }
    return text;
  }
  // The chip of `s` when it was the paste before this one and its chip still stands: [start, end].
  again(text, s) { return this.latest?.content === s && chips(text).find(([, , id]) => id === this.latest.id) || null; }
  // Whether the hint row says "paste again to expand".
  hinted(text, now = Date.now()) { return now < this.hint && !!this.latest && chips(text).some(([, , id]) => id === this.latest.id); }
  // An image goes with the prompt it was sent in; recalled from the history the chip is only text.
  dropImages(text) { for (const [id, x] of Object.entries(this.of(text))) if (x.type === 'image') this.items.delete(Number(id)); }
}

// What the model reads: every folded paste in tags, whose id is one for the session.
const id = randomBytes(2).toString('hex');
// `next`: the character behind the chip, if any.
export const tagged = (s, next) => `\n\n<pasted_content id="${id}">\n${s}\n</pasted_content id="${id}">\n${next && next !== '\n' && next !== '[' ? '\n' : ''}`;
// Such a text as the chat shows it: each paste on lines of its own.
export function untagged(s) {
  if (!s.includes('<pasted_content id=')) return s;
  const out = [], put = t => { if (t.trim()) out.push(t); };
  let at = 0;
  for (const m of s.matchAll(/<pasted_content id="(\w+)">\n([\s\S]*?)\n<\/pasted_content id="\1">/g)) {
    const before = s.slice(at, m.index).trimEnd();
    put(at ? before.trimStart() : before); out.push(m[2]); at = m.index + m[0].length;
  }
  put(at ? s.slice(at).trim() : s);
  return out.join('\n');
}

const IMAGE = /\.(png|jpe?g|gif|webp)$/i;
// The images whose paths are pasted, one or more, bare, quoted or with "\ " for a blank; null
// when anything else is in the text. Only absolute paths count.
export function imagePaths(s) {
  const paths = s.trim().split(/\n|(?<!\\) (?=['"]?\/)/).map(p => p.trim()).filter(Boolean)
    .map(p => (/^(['"]).*\1$/.test(p) ? p.slice(1, -1) : p.replace(/\\(.)/g, '$1')));
  return paths.length && paths.every(p => p[0] === '/' && IMAGE.test(p) && fs.statSync(p, { throwIfNoEntry: false })?.isFile()) ? paths : null;
}
export function readImage(p) {
  const ext = p.split('.').pop().toLowerCase();
  return { type: 'image', mime: `image/${ext === 'jpg' ? 'jpeg' : ext}`, data: fs.readFileSync(p).toString('base64') };
}

const read = (cmd, args) => { try { return execFileSync(cmd, args, { timeout: 2000, maxBuffer: 1 << 26, stdio: ['ignore', 'pipe', 'ignore'] }); } catch { return null; } };
export function clipboardImage(run = read) {
  for (const [cmd, args] of [['wl-paste', ['--type', 'image/png']], ['xclip', ['-selection', 'clipboard', '-t', 'image/png', '-o']]]) {
    const buf = run(cmd, args);
    if (buf?.length > 8 && buf[0] === 0x89) return { type: 'image', mime: 'image/png', data: buf.toString('base64') };
  }
  return null;
}
// The text on the clipboard, or of the primary selection (the middle button).
export function clipboardText(primary = false, run = read) {
  for (const [cmd, args] of [['wl-paste', [...(primary ? ['--primary'] : []), '--no-newline']], ['xclip', ['-selection', primary ? 'primary' : 'clipboard', '-o']]]) {
    const buf = run(cmd, args);
    if (buf?.length && !buf.includes(0)) return buf.toString('utf8');
  }
  return '';
}

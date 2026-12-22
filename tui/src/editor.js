// Prompt editor: multiline text, cursor, history, word ops; pasted text and images as chips.
import { graphemes } from './ansi.js';
import { wrapRows, rowAt, rowHome, rowEnd, colAt, offsetAt } from './inputwrap.js';
import { Undo, Kills, wordBefore, wordAfter } from './undo.js';
import { Pastes, AGAIN_MS, chips, afterImage, clear, cleaned, folds, imagePaths, readImage, clipboardImage, clipboardText } from './pastes.js';

// A prompt in the history is its text, or { display, items } when pastes stand behind it.
const display = e => (typeof e === 'string' ? e : e.display);

export class Editor {
  constructor(history = []) { this.history = history; this.hIdx = -1; this.text = ''; this.pos = 0; this.pastes = new Pastes(); this.draft = '';
    this.undo = new Undo(); this.kills = new Kills(); // src/undo.js
    this.cleared = new Set(); // drafts in the history that ctrl+c put there, in memory only
    this.saved = null; // the last one this session wrote to the file
    this.aside = null; // a draft cleared with ctrl+c: Up on an empty input brings it back
    this.save = () => {}; // writes a prompt, and what is behind its chips, to the history file
    this.width = Infinity; // columns per row of text (inputWidth), set at each draw
    this.goal = null; }
  // A leading '!' is drawn as the shell-mode prompt sign: the cursor stays after it.
  get base() { return this.text[0] === '!' ? 1 : 0; }
  view() { return { pos: Math.max(this.base, this.pos), text: this.text, base: this.base, rows: this.rows(), history: this.historyLabel() }; }
  // The soft-wrapped rows of the text (inputwrap.js), kept until text or width changes.
  rows() {
    const c = this._rows;
    if (c && c.text === this.text && c.width === this.width) return c.rows;
    this._rows = { text: this.text, width: this.width, rows: wrapRows(this.text, this.width, this.base) };
    return this._rows.rows;
  }
  // Offsets of the next and previous whole character (emoji sequences are one).
  // So is the chip of a paste.
  next(p = this.pos) { return p >= this.text.length ? p : clear(this.text, p + graphemes(this.text.slice(p, p + 64))[0].length, 1); }
  prev(p = this.pos) { return p <= 0 ? 0 : clear(this.text, p - graphemes(this.text.slice(Math.max(0, p - 256), p)).at(-1).length, -1); }
  set(t) { this.text = t; this.pos = t.length; }
  clear() { this.set(''); this.hIdx = -1; }
  state() { return { text: this.text, pos: this.pos }; }
  // `f` changes the text, in a way that undo takes back. kind: src/undo.js.
  change(kind, f) { const was = this.state(); f(); this.undo.record(was, this.text, kind); }
  // Another text in place of this one.
  put({ text, pos }, kind = 'set') {
    this.change(kind, () => { this.text = text; this.pos = pos; this.hIdx = -1; });
  }
  undoLast() { const s = this.undo.back(this.text); if (s) Object.assign(this, s); }
  // A prompt sent, or cleared with Escape: into the history and its file, unless this
  // session wrote it there last. A copy that ctrl+c left in the history goes.
  remember(text, items = this.pastes.of(text)) {
    this.keepAside();
    if (!text.trim() || text === this.saved) return;
    if (this.cleared.delete(text)) this.history.splice(this.history.findLastIndex(e => display(e) === text), 1);
    const pasted = Object.fromEntries(Object.entries(items).filter(([, x]) => x.type === 'text')); // images are not kept
    this.history.push(Object.keys(pasted).length ? { display: text, items: pasted } : text); this.saved = text; this.save(text, pasted);
  }
  // Never saved: what ctrl+c clears is not to turn up in a later session.
  keepAside() { const a = this.aside; this.aside = null; if (a && a.text !== display(this.history.at(-1) ?? '')) { this.history.push(a.text); this.cleared.add(a.text); } }
  // ctrl+c: the draft is kept for Up; with the next one, or a message sent, it goes into the
  // history of this session. A prompt from the history that was not changed is there already.
  setAside() {
    const own = this.text.trim() && !this.historyLabel();
    if (own) { this.keepAside(); this.aside = this.state(); }
    this.put({ text: '', pos: 0 });
  }
  discard() { this.remember(this.text); this.put({ text: '', pos: 0 }); }
  // `later`: it goes into the queue, and into the history when Claude reads it.
  commit(later = false) {
    this.pastes.latest = null;
    if (!later) { this.remember(this.text.trimEnd()); this.pastes.dropImages(this.text); }
    this.undo = new Undo();
    this.text = ''; this.pos = 0; this.hIdx = -1;
  }
  insert(s, kind = 'type') { this.change(kind, () => { this.text = this.text.slice(0, this.pos) + s + this.text.slice(this.pos); this.pos += s.length; }); }
  // Typed or pasted: parted by a blank from an image right in front of it.
  add(s, kind) { this.insert((afterImage(this.text, this.pos, s, this.pastes.items) ? ' ' : '') + s, kind); }
  backspace() { if (this.pos > 0) this.cut(this.prev(), this.pos, 'delete'); }
  onFirstRow() { return rowAt(this.rows(), this.pos) === 0; }
  atLastRow() { const rows = this.rows(); return rowAt(rows, this.pos) === rows.length - 1; }
  browsingHistory() { return this.hIdx !== -1; }
  // ctrl+v: the image on the clipboard, else its text. False when there is neither.
  pasteClipboard() {
    const image = clipboardImage();
    if (image) { this.add(this.pastes.add(image), 'paste'); return true; }
    const text = clipboardText();
    if (text) this.paste(text);
    return !!text;
  }
  // A long text becomes a chip, paths of images become the images. The same text pasted
  // right after its chip is written out in place of it.
  paste(s) {
    const p = this.pastes, paths = imagePaths(s);
    if (paths) return this.add(paths.map(f => p.add(readImage(f))).join(' '), 'paste');
    const text = cleaned(s), chip = p.again(this.text, text);
    if (chip) {
      p.latest = null;
      return this.change('paste', () => { this.text = this.text.slice(0, chip[0]) + text + this.text.slice(chip[1]); this.pos = chip[0] + text.length; });
    }
    p.latest = null;
    if (!folds(text)) return this.add(text, 'paste');
    this.add(p.add({ type: 'text', content: text }), 'paste');
    p.latest = { id: p.last, content: text }; p.hint = Date.now() + AGAIN_MS;
  }
  lineBounds() {
    const s = this.pos > 0 ? Math.max(this.base, this.text.lastIndexOf('\n', this.pos - 1) + 1) : this.base;
    let e = this.text.indexOf('\n', this.pos); if (e < 0) e = this.text.length;
    return [s, e];
  }
  // One row up (d = -1) or down (1), `logical` counting only real newlines (vim's j/k).
  // False at the first/last row. The column aimed for survives shorter rows on the way.
  moveRow(d, logical = false) {
    const rows = logical ? wrapRows(this.text, Infinity, this.base) : this.rows();
    const i = rowAt(rows, this.pos), to = rows[i + d];
    if (!to) return false;
    const col = this.column(rows[i], logical);
    this.pos = offsetAt(this.text, to, col);
    this.goal = { col, logical, pos: this.pos, text: this.text };
    return true;
  }
  // The cursor's column in row `r`: after moveRow, the one it aims for.
  column(r, logical = false) {
    const g = this.goal;
    return g && g.pos === this.pos && g.text === this.text && g.logical === logical ? g.col : colAt(this.text, r, this.pos);
  }
  // The history. What is typed into one stays
  // while the history is walked, and so does the draft under it.
  historyUp() {
    if (this.hIdx === -1) {
      if (!this.text && this.aside) { const a = this.aside; this.aside = null; this.put(a); this.pos = this.text.length; return; }
      const past = [...this.history];
      if (!past.length) return;
      this.draft = this.text; this.past = past; this.edits = new Map(); this.hIdx = past.length;
    }
    if (this.hIdx > 0) { this.leave(); this.hIdx--; this.enter(); this.pos = this.text.length; }
  }
  historyDown() {
    if (this.hIdx === -1) return;
    this.leave(); this.hIdx++;
    if (this.hIdx >= this.past.length) { this.hIdx = -1; this.text = this.draft; } else this.enter();
    this.pos = this.base; // the start, so that Down goes on through a wrapped entry
  }
  leave() { if (this.past[this.hIdx] !== undefined && this.text !== this.shown) this.edits.set(this.hIdx, this.text); }
  enter() {
    const e = this.past[this.hIdx];
    if (e?.items && !this.edits.has(this.hIdx)) this.edits.set(this.hIdx, this.pastes.adopt(e.display, e.items, true));
    this.text = this.shown = this.edits.get(this.hIdx) ?? e;
  }
  // 'History 3/4' while a prompt from it is shown as it was found.
  historyLabel() { return this.hIdx !== -1 && this.text === this.shown ? `History ${this.hIdx + 1}/${this.past.length}` : ''; }
  // Start of the row; from there, start of the row above.
  homePos() {
    const rows = this.rows(), i = rowAt(rows, this.pos);
    return rowHome(colAt(this.text, rows[i], this.pos) === 0 && i > 0 ? rows[i - 1] : rows[i]);
  }
  // End of the row; from there, end of the row below.
  endPos() {
    const rows = this.rows(), i = rowAt(rows, this.pos), e = rowEnd(this.text, rows[i]);
    return e === this.pos && rows[i + 1] && this.column(rows[i]) === colAt(this.text, rows[i], e) ? rowEnd(this.text, rows[i + 1]) : e;
  }
  // A chip that is cut into goes whole, and undo brings it back by itself.
  cut(a, b, kind = 'kill') { a = clear(this.text, a, -1); b = clear(this.text, b, 1); if (kind === 'delete' && chips(this.text.slice(a, b)).length) kind = 'set'; this.change(kind, () => { this.text = this.text.slice(0, a) + this.text.slice(b); this.pos = a; }); }
  // A cut that ctrl+y pastes; `forward`: of what is behind the cursor.
  kill(a, b, forward = false) { if (b <= a) return; a = clear(this.text, a, -1); b = clear(this.text, b, 1); this.kills.add(this.text.slice(a, b), forward); this.killed = true; this.cut(a, b); }
  yank() {
    const t = this.kills.ring[0];
    if (!t) return;
    this.insert(t); this.kills.yanked = { at: 0, len: t.length };
  }
  // alt+y after it: the entry before in its place.
  yankPop(y) {
    const n = this.kills.ring.length;
    if (!y || n < 2) { this.kills.yanked = y; return; }
    const at = (y.at + 1) % n, t = this.kills.ring[at], from = this.pos - y.len;
    this.change('type', () => { this.text = this.text.slice(0, from) + t + this.text.slice(this.pos); this.pos = from + t.length; });
    this.kills.yanked = { at, len: t.length };
  }
  key(k) {
    const yanked = this.kills.yanked, was = this.pos;
    this.killed = false; this.kills.yanked = null;
    if (k.meta && !k.ctrl && k.name === 'y') this.yankPop(yanked); else this.edit(k);
    this.kills.run = this.killed;
    this.pos = Math.max(this.base, this.pos);
    if (!k.name?.match(/^(up|down)$/)) return void (this.pos = clear(this.text, this.pos, this.pos < was ? -1 : 1));
    this.pos = clear(this.text, this.pos, -1);
  }
  edit(k) {
    const [ls, le] = this.lineBounds();
    if (k.paste !== undefined) return this.paste(k.paste);
    if ((k.name === 'return' && (k.shift || k.meta)) || (k.ctrl && k.name === 'j')) return this.insert('\n');
    if (k.ctrl && k.name === '_') return this.undoLast();
    if (k.ctrl && k.name === 'y') return this.yank();
    if (k.name === 'backspace') { if (k.meta) return this.kill(this.wordLeft(), this.pos); return this.backspace(); }
    if (k.meta && !k.ctrl && k.name === 'd') return this.kill(this.pos, wordAfter(this.text, this.pos), true);
    if ((k.meta || k.ctrl) && k.name === 'left' || (k.meta && !k.ctrl && k.name === 'b')) { this.pos = this.wordLeft(); return; }
    if ((k.meta || k.ctrl) && k.name === 'right' || (k.meta && !k.ctrl && k.name === 'f')) { this.pos = wordAfter(this.text, this.pos); return; }
    if (k.ctrl && k.name === 'w') return this.delWord();
    if (k.name === 'delete' || (k.ctrl && k.name === 'd')) return this.cut(this.pos, this.next(), 'delete');
    if (k.name === 'left' || (k.ctrl && k.name === 'b')) { this.pos = this.prev(); return; }
    if (k.name === 'right' || (k.ctrl && k.name === 'f')) { this.pos = this.next(); return; }
    // Home/End go by screen row, ctrl+a/e by whole line; ctrl+u/k delete within the row,
    // or the newline when already at that end of the line. ctrl+Home/End are scroll keys;
    // with alt or shift as well they do nothing.
    if (k.ctrl && (k.name === 'home' || k.name === 'end')) return;
    if (k.name === 'home') { this.pos = this.homePos(); this.goal = null; return; }
    if (k.name === 'end') { this.pos = this.endPos(); this.goal = null; return; }
    if (k.ctrl && k.name === 'a') { this.pos = ls; return; }
    if (k.ctrl && k.name === 'e') { this.pos = le; return; }
    if (k.ctrl && k.name === 'u') return this.kill(this.text[this.pos - 1] === '\n' ? this.pos - 1 : Math.min(this.pos, this.homePos()), this.pos);
    if (k.ctrl && k.name === 'k') { const rows = this.rows(); return this.kill(this.pos, this.pos === le ? Math.min(this.text.length, le + 1) : rows[rowAt(rows, this.pos)].end, true); }
    // With shift, ctrl or alt they stay in the draft: no history.
    const held = k.shift || k.ctrl || k.meta;
    if (k.name === 'up') { if (!this.moveRow(-1) && !held) this.historyUp(); return; }
    if (k.name === 'down') { if (!this.moveRow(1) && !held) this.historyDown(); return; }
    if (k.seq && !k.ctrl && !k.meta && k.seq >= ' ' && !k.name?.match?.(/^(up|down|left|right|tab|escape)$/)) this.add(k.seq);
  }
  wordLeft() { return Math.max(Math.min(this.base, this.pos), wordBefore(this.text, this.pos)); }
  delWord() { if (!this.pos) return; const m = /\S*\s*$/.exec(this.text.slice(this.pos > this.base ? this.base : 0, this.pos)); this.kill(this.pos - (m[0].length || 1), this.pos); }
}

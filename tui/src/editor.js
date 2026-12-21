// Prompt editor: multiline text, cursor, history, word ops, image attachments.
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import { graphemes } from './ansi.js';
import { wrapRows, rowAt, rowHome, rowEnd, colAt, offsetAt } from './inputwrap.js';

export class Editor {
  constructor(history = []) { this.history = history; this.hIdx = -1; this.text = ''; this.pos = 0; this.images = []; this.draft = '';
    this.width = Infinity; // columns per row of text (inputWidth), set at each draw
    this.goal = null; }
  // A leading '!' is drawn as the shell-mode prompt sign: the cursor stays after it.
  get base() { return this.text[0] === '!' ? 1 : 0; }
  view() { return { pos: Math.max(this.base, this.pos), text: this.text, base: this.base, rows: this.rows() }; }
  // The soft-wrapped rows of the text (inputwrap.js), kept until text or width changes.
  rows() {
    const c = this._rows;
    if (c && c.text === this.text && c.width === this.width) return c.rows;
    this._rows = { text: this.text, width: this.width, rows: wrapRows(this.text, this.width, this.base) };
    return this._rows.rows;
  }
  // Offsets of the next and previous whole character (emoji sequences are one).
  next(p = this.pos) { return p >= this.text.length ? p : p + graphemes(this.text.slice(p, p + 64))[0].length; }
  prev(p = this.pos) { return p <= 0 ? 0 : p - graphemes(this.text.slice(Math.max(0, p - 256), p)).at(-1).length; }
  set(t) { this.text = t; this.pos = t.length; }
  clear() { this.set(''); this.images = []; this.hIdx = -1; }
  commit() { if (this.text.trim()) this.history.push(this.text); this.text = ''; this.pos = 0; this.hIdx = -1; }
  insert(s) { this.text = this.text.slice(0, this.pos) + s + this.text.slice(this.pos); this.pos += s.length; this.hIdx = -1; }
  backspace() { if (this.pos > 0) { const p = this.prev(); this.text = this.text.slice(0, p) + this.text.slice(this.pos); this.pos = p; } }
  atLastRow() { const rows = this.rows(); return rowAt(rows, this.pos) === rows.length - 1; }
  browsingHistory() { return this.hIdx !== -1; }
  replaceToken(rep) { const m = /@\S*$/.exec(this.text.slice(0, this.pos)); if (!m) return; this.text = this.text.slice(0, m.index) + rep + this.text.slice(this.pos); this.pos = m.index + rep.length; }
  takeImages() { const i = this.images; this.images = []; return i; }
  pasteImage() {
    for (const [cmd, args] of [['wl-paste', ['--type', 'image/png']], ['xclip', ['-selection', 'clipboard', '-t', 'image/png', '-o']]]) {
      try {
        const buf = execFileSync(cmd, args, { timeout: 2000, stdio: ['ignore', 'pipe', 'ignore'] });
        if (buf.length > 8 && buf[0] === 0x89) { this.images.push({ mime: 'image/png', data: buf.toString('base64') }); this.insert(`[Image #${this.images.length}] `); return true; }
      } catch {}
    }
    return false;
  }
  paste(s) {
    // Pasted path to an image file becomes an attachment, as in Claude Code.
    const p = s.trim().replace(/^'(.*)'$/, '$1');
    if (/\.(png|jpe?g|gif|webp)$/i.test(p) && fs.existsSync(p)) {
      const ext = p.split('.').pop().toLowerCase();
      this.images.push({ mime: `image/${ext === 'jpg' ? 'jpeg' : ext}`, data: fs.readFileSync(p).toString('base64') });
      return this.insert(`[Image #${this.images.length}] `);
    }
    this.insert(s.replace(/\r\n?/g, '\n').replace(/\t/g, '    '));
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
  historyUp() {
    if (this.hIdx === -1) { if (!this.history.length) return; this.draft = this.text; this.hIdx = this.history.length; }
    if (this.hIdx > 0) { this.hIdx--; this.text = this.history[this.hIdx]; this.pos = this.text.length; }
  }
  historyDown() {
    if (this.hIdx === -1) return;
    this.hIdx++;
    if (this.hIdx >= this.history.length) { this.hIdx = -1; this.text = this.draft; } else this.text = this.history[this.hIdx];
    this.pos = this.base; // the start, so that Down goes on through a wrapped entry
  }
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
  cut(a, b) { this.text = this.text.slice(0, a) + this.text.slice(b); this.pos = a; }
  key(k) { this.edit(k); this.pos = Math.max(this.base, this.pos); }
  edit(k) {
    const [ls, le] = this.lineBounds();
    if (k.paste !== undefined) return this.paste(k.paste);
    if ((k.name === 'return' && (k.shift || k.meta)) || (k.ctrl && k.name === 'j')) return this.insert('\n');
    if (k.name === 'backspace') { if (k.meta || (k.ctrl && k.name === 'w')) return this.delWord(); return this.backspace(); }
    if (k.ctrl && k.name === 'w') return this.delWord();
    if (k.name === 'delete' || (k.ctrl && k.name === 'd')) return this.cut(this.pos, this.next());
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
    if (k.ctrl && k.name === 'u') return this.cut(this.text[this.pos - 1] === '\n' ? this.pos - 1 : Math.min(this.pos, this.homePos()), this.pos);
    if (k.ctrl && k.name === 'k') { const rows = this.rows(); return this.cut(this.pos, this.pos === le ? le + 1 : rows[rowAt(rows, this.pos)].end); }
    if (k.name === 'up') { if (!this.moveRow(-1)) this.historyUp(); return; }
    if (k.name === 'down') { if (!this.moveRow(1)) this.historyDown(); return; }
    if (k.seq && !k.ctrl && !k.meta && k.seq >= ' ' && !k.name?.match?.(/^(up|down|left|right|tab|escape)$/)) this.insert(k.seq);
  }
  delWord() { if (!this.pos) return; const m = /\S*\s*$/.exec(this.text.slice(this.pos > this.base ? this.base : 0, this.pos)); const n = m[0].length || 1; this.text = this.text.slice(0, this.pos - n) + this.text.slice(this.pos); this.pos -= n; }
}

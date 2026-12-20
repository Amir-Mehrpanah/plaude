// Prompt editor: multiline text, cursor, history, word ops, image attachments.
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';

export class Editor {
  constructor(history = []) { this.history = history; this.hIdx = -1; this.text = ''; this.pos = 0; this.images = []; this.draft = ''; }
  view() {
    const before = this.text.slice(0, this.pos).split('\n');
    return { text: this.text, cursorRow: before.length - 1, cursorCol: before[before.length - 1].length };
  }
  set(t) { this.text = t; this.pos = t.length; }
  clear() { this.set(''); this.images = []; this.hIdx = -1; }
  commit() { if (this.text.trim()) this.history.push(this.text); this.text = ''; this.pos = 0; this.hIdx = -1; }
  insert(s) { this.text = this.text.slice(0, this.pos) + s + this.text.slice(this.pos); this.pos += s.length; this.hIdx = -1; }
  backspace() { if (this.pos > 0) { this.text = this.text.slice(0, this.pos - 1) + this.text.slice(this.pos); this.pos--; } }
  atLastRow() { return !this.text.slice(this.pos).includes('\n'); }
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
    this.insert(s.replace(/\r\n?/g, '\n'));
  }
  lineBounds() {
    const s = this.text.lastIndexOf('\n', this.pos - 1) + 1;
    let e = this.text.indexOf('\n', this.pos); if (e < 0) e = this.text.length;
    return [s, e];
  }
  key(k) {
    const [ls, le] = this.lineBounds();
    if (k.paste !== undefined) return this.paste(k.paste);
    if ((k.name === 'return' && (k.shift || k.meta)) || (k.ctrl && k.name === 'j')) return this.insert('\n');
    if (k.name === 'backspace') { if (k.meta || (k.ctrl && k.name === 'w')) return this.delWord(); return this.backspace(); }
    if (k.ctrl && k.name === 'w') return this.delWord();
    if (k.name === 'delete' || (k.ctrl && k.name === 'd')) { this.text = this.text.slice(0, this.pos) + this.text.slice(this.pos + 1); return; }
    if (k.name === 'left' || (k.ctrl && k.name === 'b')) { this.pos = Math.max(0, this.pos - 1); return; }
    if (k.name === 'right' || (k.ctrl && k.name === 'f')) { this.pos = Math.min(this.text.length, this.pos + 1); return; }
    if (k.name === 'home' || (k.ctrl && k.name === 'a')) { this.pos = ls; return; }
    if (k.name === 'end' || (k.ctrl && k.name === 'e')) { this.pos = le; return; }
    if (k.ctrl && k.name === 'u') { this.text = this.text.slice(0, ls) + this.text.slice(this.pos); this.pos = ls; return; }
    if (k.ctrl && k.name === 'k') { this.text = this.text.slice(0, this.pos) + this.text.slice(le); return; }
    if (k.name === 'up') {
      if (ls > 0) { const col = this.pos - ls; const ps = this.text.lastIndexOf('\n', ls - 2) + 1; this.pos = Math.min(ps + col, ls - 1); return; }
      if (this.hIdx === -1) { if (!this.history.length) return; this.draft = this.text; this.hIdx = this.history.length; }
      if (this.hIdx > 0) { this.hIdx--; this.text = this.history[this.hIdx]; this.pos = this.text.length; }
      return;
    }
    if (k.name === 'down') {
      if (le < this.text.length) { const col = this.pos - ls; const ne = this.text.indexOf('\n', le + 1); this.pos = Math.min(le + 1 + col, ne < 0 ? this.text.length : ne); return; }
      if (this.hIdx === -1) return;
      this.hIdx++;
      if (this.hIdx >= this.history.length) { this.hIdx = -1; this.text = this.draft; } else this.text = this.history[this.hIdx];
      this.pos = this.text.length; return;
    }
    if (k.seq && !k.ctrl && !k.meta && k.seq >= ' ' && !k.name?.match?.(/^(up|down|left|right|tab|escape)$/)) this.insert(k.seq);
  }
  delWord() { const m = /\S*\s*$/.exec(this.text.slice(0, this.pos)); const n = m ? m[0].length || 1 : 1; this.text = this.text.slice(0, this.pos - n) + this.text.slice(this.pos); this.pos -= n; }
}

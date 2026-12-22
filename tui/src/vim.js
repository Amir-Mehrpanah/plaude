// Vim mode for the prompt editor (Claude Code's /vim / editorMode: "vim").
// INSERT mode passes keys to the normal editor; NORMAL mode handles motions,
// operators (d/c/y with w/b/e/$/0 and doubled for the line), x, p, u, i/a/I/A/o/O.
const isWord = c => /\w/.test(c);
export class Vim {
  constructor(ed) { this.ed = ed; this.mode = 'INSERT'; this.pending = ''; this.reg = ''; this.undo = []; }
  get mode() { return this._mode; }
  set mode(m) { if (m === this._mode) return; this._mode = m; this.onMode?.(); }
  snap() { this.undo.push([this.ed.text, this.ed.pos]); if (this.undo.length > 100) this.undo.shift(); }
  // returns true when the key was consumed
  key(k) {
    const was = this.ed.state(), used = this.handle(k);
    if (used && k.seq !== 'u') this.ed.undo.record(was, this.ed.text, 'set'); // for ctrl+_
    this.ed.pos = Math.max(this.ed.base, this.ed.pos); return used;
  }
  // Up/Down go by screen row, j/k by whole line, both on into the history.
  vertical(d, logical) {
    const ed = this.ed;
    if (ed.moveRow(d, logical)) { this.clamp(); ed.goal.pos = ed.pos; return true; }
    if (d < 0) ed.historyUp(); else ed.historyDown();
    this.clamp(); return true;
  }
  handle(k) {
    const ed = this.ed;
    if (this.mode === 'INSERT') {
      if (k.name === 'escape') { this.mode = 'NORMAL'; const [ls] = ed.lineBounds(); if (ed.pos > ls) ed.pos = ed.prev(); return true; }
      return false;
    }
    if (/^\x1b\[.*~$/.test(k.seq || '')) return true; // Delete, Insert, ... do nothing here, modified or not
    if (k.paste !== undefined || k.ctrl || k.meta) return false;
    if (k.name === 'up') return this.vertical(-1, false);
    // Down past the last row may go to the agent list: app.js decides.
    if (k.name === 'down') return ed.atLastRow() && !ed.browsingHistory() ? false : this.vertical(1, false);
    if (['return', 'tab'].includes(k.name)) return false;
    if (k.name === 'left') k = { seq: 'h' }; else if (k.name === 'right') k = { seq: 'l' };
    else if (k.name === 'escape') { this.pending = ''; return false; }
    const ch = k.seq || '';
    if (ch.length !== 1) return true;
    const p = this.pending + ch;
    if (/^[dcy]$/.test(p)) { this.pending = p; return true; }
    this.pending = '';
    const [ls, le] = ed.lineBounds(); const t = ed.text;
    if (/^[dcy]/.test(p)) {
      const op = p[0], m = p[1];
      let a, b;
      if (m === op) { a = ls; b = Math.min(t.length, le + (op === 'c' ? 0 : 1)); if (op !== 'c' && b === t.length && a > 0 && le === t.length) a--; }
      else { const to = this.motion(m, op === 'c'); if (to === null) return true; a = Math.min(ed.pos, to); b = Math.max(ed.pos, to); if (m === 'e' || m === '$') b = Math.min(t.length, b + (m === 'e' ? 1 : 0)); }
      this.reg = t.slice(a, b);
      if (op === 'y') return true;
      this.snap(); ed.text = t.slice(0, a) + t.slice(b); ed.pos = a;
      if (op === 'c') this.mode = 'INSERT'; else this.clamp();
      return true;
    }
    switch (ch) {
      case 'i': this.mode = 'INSERT'; return true;
      case 'a': if (ed.pos < le) ed.pos = ed.next(); this.mode = 'INSERT'; return true;
      case 'I': ed.pos = ls; this.mode = 'INSERT'; return true;
      case 'A': ed.pos = le; this.mode = 'INSERT'; return true;
      case 'o': this.snap(); ed.text = t.slice(0, le) + '\n' + t.slice(le); ed.pos = le + 1; this.mode = 'INSERT'; return true;
      case 'O': this.snap(); ed.text = t.slice(0, ls) + '\n' + t.slice(ls); ed.pos = ls; this.mode = 'INSERT'; return true;
      case 'x': if (ed.pos < le) { this.snap(); const n = ed.next(); this.reg = t.slice(ed.pos, n); ed.text = t.slice(0, ed.pos) + t.slice(n); this.clamp(); } return true;
      case 'D': this.snap(); this.reg = t.slice(ed.pos, le); ed.text = t.slice(0, ed.pos) + t.slice(le); this.clamp(); return true;
      case 'C': this.snap(); ed.text = t.slice(0, ed.pos) + t.slice(le); this.mode = 'INSERT'; return true;
      case 'p': if (this.reg) { this.snap(); const at = Math.min(ed.pos + 1, le); ed.text = t.slice(0, at) + this.reg + t.slice(at); ed.pos = at + this.reg.length - 1; } return true;
      case 'P': if (this.reg) { this.snap(); ed.text = t.slice(0, ed.pos) + this.reg + t.slice(ed.pos); ed.pos += this.reg.length - 1; } return true;
      case 'u': { const u = this.undo.pop(); if (u) [ed.text, ed.pos] = u; return true; }
      case 'j': return this.vertical(1, true);
      case 'k': return this.vertical(-1, true);
    }
    const to = this.motion(ch, false);
    if (to !== null) { ed.pos = to; this.clamp(); }
    if (ch === '$') ed.goal = { col: Infinity, logical: true, pos: ed.pos, text: ed.text }; // j and k go to the end of each line
    return true;
  }
  clamp() { const ed = this.ed; const [ls, le] = ed.lineBounds(); if (ed.pos >= le && le > ls) ed.pos = ed.prev(le); if (ed.pos > ed.text.length) ed.pos = ed.text.length; }
  motion(m, forChange) {
    const ed = this.ed, t = ed.text; const [ls, le] = ed.lineBounds(); let p = ed.pos;
    switch (m) {
      case 'h': return Math.max(ls, ed.prev());
      case 'l': return Math.min(Math.max(ls, ed.prev(le)), ed.next());
      case '0': return ls;
      case '^': { const m2 = /^\s*/.exec(t.slice(ls, le)); return ls + m2[0].length; }
      case '$': return Math.max(ls, ed.prev(le));
      case 'w': {
        if (forChange && p < t.length && !/\s/.test(t[p])) { const w = isWord(t[p]); while (p < t.length && !/\s/.test(t[p]) && isWord(t[p]) === w) p++; return p; }
        if (p < t.length && !/\s/.test(t[p])) { const w = isWord(t[p]); while (p < t.length && !/\s/.test(t[p]) && isWord(t[p]) === w) p++; }
        while (p < t.length && /\s/.test(t[p])) p++; return p;
      }
      case 'b': { if (p > 0) p--; while (p > 0 && /\s/.test(t[p])) p--; const w = isWord(t[p] || ''); while (p > 0 && !/\s/.test(t[p - 1]) && isWord(t[p - 1]) === w) p--; return p; }
      case 'e': { if (p < t.length - 1) p++; while (p < t.length - 1 && /\s/.test(t[p])) p++; const w = isWord(t[p] || ''); while (p < t.length - 1 && !/\s/.test(t[p + 1]) && isWord(t[p + 1]) === w) p++; return p; }
    }
    return null;
  }
}

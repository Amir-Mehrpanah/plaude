// What the input says about a draft, and the keys that keep one: "esc again to clear",
// ctrl+c, the stash (ctrl+s), ctrl+g, alt+p and the `?` list. As Claude Code 2.1.354 was
// seen to do it in a private tmux (test/drafts.test.js).
import { C, fg, width, truncate, wrap, padEnd } from './ansi.js';
import { editorCommand, editText } from './extedit.js';
import * as S from './settings.js';

const AGAIN_MS = 800, NOTE_MS = 5000;

export class Drafts {
  constructor(app) { this.app = app; this.note = null; this.exitKey = null; this.stash = null; this.help = false; this.multi = false; this.searchHint = false; }
  // ---- the row above the input
  say(text, ms = NOTE_MS) {
    this.note = { text, until: Date.now() + ms };
    this.later(ms);
  }
  later(ms) { setTimeout(() => this.app.render(), ms + 5).unref?.(); }
  // Drawn at the right; '' when there is nothing to say.
  line(cols) {
    const e = this.app.editor, multi = e.text.includes('\n');
    if (multi && !this.multi) this.say(`ctrl+g to edit in ${editorCommand().name}`);
    else if (!multi && this.multi && this.note?.text.startsWith('ctrl+g')) this.note = null;
    this.multi = multi;
    const word = this.app.keywords?.note();
    const note = word || (this.note && Date.now() < this.note.until ? this.note.text : '');
    const t = [note, this.stash ? 'draft stashed' : ''].filter(Boolean).join(' · ');
    return t && ' '.repeat(Math.max(0, cols - 2 - width(t))) + fg(C.dim, truncate(t, cols - 2));
  }
  // ---- pressed twice
  again(key) {
    const was = this.exitKey;
    if (was?.key === key && Date.now() < was.until) return true;
    this.exitKey = { key, until: Date.now() + AGAIN_MS };
    this.later(AGAIN_MS);
    return false;
  }
  exitHint() { return this.exitKey && Date.now() < this.exitKey.until ? `${this.exitKey.key} again to exit` : ''; }
  // ctrl+c: true if it is time to leave. A draft is cleared, and Up brings it back.
  ctrlC() {
    if (!this.app.editor.text && this.again('ctrl+c')) return true;
    if (this.app.editor.text) { this.exitKey = null; this.again('ctrl+c'); this.app.editor.setAside(); }
    return false;
  }
  // Escape on a draft: the second one clears it and leaves it in the history.
  escape() {
    const e = this.app.editor;
    if (!e.text) return;
    if (Date.now() < this.escUntil) { this.escUntil = 0; this.note = null; return e.discard(); }
    this.escUntil = Date.now() + AGAIN_MS;
    this.say('esc again to clear', AGAIN_MS);
  }
  // ---- the stash
  toggleStash() {
    const e = this.app.editor;
    if (e.text.trim()) { this.stash = { text: e.text, pos: e.pos }; e.put({ text: '', pos: 0 }); }
    else if (this.stash) { e.put(this.stash); this.stash = null; }
  }
  // After a message is sent the stashed draft is back in the input, and undo starts there.
  sent() {
    const e = this.app.editor;
    this.note = null;
    if (!this.stash || e.text) return;
    e.put(this.stash); e.undo.stack = []; this.stash = null;
    this.say('draft restored');
  }
  // ---- keys of the input. True if the key is dealt with.
  key(k) {
    const app = this.app, e = app.editor, normal = app.vim?.mode === 'NORMAL';
    const ask = k.seq === '?' && !k.ctrl && !k.meta && (!e.text || normal);
    if (this.help) { this.help = false; if (ask || k.name === 'escape') return true; }
    else if (ask) return this.help = true;
    if (k.ctrl && !k.meta && k.name === 's') { this.toggleStash(); return true; }
    if (k.ctrl && !k.meta && k.name === 'g') {
      const whole = e.pastes.written(e.text), edited = editText(whole, (cmd, args) => app.handOver(cmd, args));
      const text = edited === whole ? e.text : e.pastes.folded(edited, e.text);
      if (text !== e.text) e.put({ text, pos: text.length });
      this.multi = false; // back from it, a draft of several lines gets the note again
      return true;
    }
    if (k.meta && !k.ctrl && k.name === 'w') return app.keywords.toggle();
    if (k.meta && !k.ctrl && k.name === 'p') { app.modelPicker(true); return true; }
    return false;
  }
  // What the editor's own keys give rise to.
  after(k, was) {
    const e = this.app.editor;
    if (k.ctrl && k.name === 'u' && was.length - e.text.length > 2) this.say('ctrl+y to paste deleted text');
    if (!this.searchHint && k.name === 'up' && e.browsingHistory() && e.hIdx < e.past.length - 1) { this.searchHint = true; this.say('ctrl+r to search history'); }
  }
  // `\` + Enter was used: the list says it shorter from then on.
  usedBackslash() { try { if (!S.readGlobalConfig().hasUsedBackslashReturn) S.writeGlobalConfig({ hasUsedBackslashReturn: true }); } catch {} }
  helpRows(cols) { return shortcutRows(cols, { vim: !!this.app.vim, short: !!S.readGlobalConfig().hasUsedBackslashReturn }); }
}

// The `?` list, in three columns that narrow with the screen (seen at 40, 60, 80, 100 and 120).
export function shortcutRows(cols, { vim = false, short = false } = {}) {
  const f = Math.min(1, Math.max(0.2, (cols - 9) / 79.9));
  const x2 = Math.round(22 * f + 1.96), x3 = Math.round(55 * f + 4);
  const lists = [
    ['! for shell mode', '/ for commands', '@ for file paths', '/btw for side question', 'shift+← to select text', 'ctrl+] to open the link at the cursor'],
    [...(vim ? [] : ['esc twice to clear input']), 'shift+tab to cycle modes', 'ctrl+o to see full transcript', 'ctrl+t to toggle tasks',
      short ? '\\ then enter to add a line' : 'backslash (\\) then enter to add a line'],
    ['ctrl+shift+_ to undo', 'ctrl+z to suspend', 'ctrl+v to paste images', 'alt+p to switch model', 'ctrl+s to stash prompt', 'ctrl+g to edit in $EDITOR', '/keybindings to customize'],
  ];
  const at = [[0, x2 - 2], [x2, x3 - x2 - 2], [x3, cols - 4 - x3]];
  const col = lists.map((l, i) => l.flatMap(t => wrap(t, Math.max(4, at[i][1]))).map(s => s.trimEnd()));
  const rows = [];
  for (let i = 0; i < Math.max(...col.map(c => c.length)); i++) {
    const [a, b, c] = col.map(x => x[i] || '');
    rows.push('  ' + fg(C.dim, (padEnd(padEnd(a, x2) + b, x3) + c).trimEnd()));
  }
  return rows;
}

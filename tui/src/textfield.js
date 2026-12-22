// A text input inside a prompt ("Type something else" of a question; the plan and
// permission prompts have the same one). It holds the text and draws it; the prompt
// decides what Enter, Escape, Tab and Up/Down mean and hands over every other key.
import { fg, faint, graphemes, C } from './ansi.js';
import { Editor } from './editor.js';
import { wrapRows, rowAt, rowHome, shown } from './inputwrap.js';

const inv = s => `\x1b[7m${s}\x1b[0m`;

export class TextField {
  constructor(placeholder = '') { this.placeholder = placeholder; this.editor = new Editor(); }
  get text() { return this.editor.text; }
  get blank() { return !this.text.trim(); }
  set(text) { this.editor.set(text); }
  // `\` then Enter is a new line, as in the main input. False: Enter is the prompt's.
  newline() {
    const e = this.editor;
    if (e.text[e.pos - 1] !== '\\') return false;
    e.backspace(); e.insert('\n');
    return true;
  }
  // ctrl+_ undoes in the main input only.
  key(k) { if (!(k.ctrl && k.name === '_')) this.editor.key(k); }
  // Does this key type something, wherever in the prompt the focus is?
  static types(k) { return k.paste !== undefined || (!!k.seq && !k.ctrl && !k.meta && k.seq >= ' ' && k.name !== 'backspace' && !k.seq.startsWith('\x1b')); }
  // The rows of the field, `w` columns wide, with the cursor when it has the focus.
  rows(w, focused) {
    const { text, pos } = this.editor;
    if (!text) return wrapRows(this.placeholder, Math.max(1, w)).map((r, i) => {
      const l = this.placeholder.slice(rowHome(r), r.end).trimEnd();
      return !focused ? fg(C.dim, l) : i ? faint(l) : inv(l[0]) + faint(l.slice(1));
    });
    const rows = wrapRows(text, Math.max(1, w)), cur = rowAt(rows, pos);
    return rows.map((r, i) => {
      const home = rowHome(r);
      if (!focused || i !== cur) return shown(text.slice(home, r.end)).trimEnd();
      const c = Math.max(home, pos), ch = c < r.end ? graphemes(text.slice(c, r.end))[0] : '';
      return shown(text.slice(home, c)) + inv(shown(ch) || ' ') + shown(text.slice(c + ch.length, r.end));
    });
  }
}

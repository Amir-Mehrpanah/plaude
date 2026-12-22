// What a prompt's @mentions brought along: "⎿ Read b.txt (1 line)" under the prompt, as in
// Claude Code 2.1.354 (test/menu.test.js). The engine sends no message about it, but writes
// it into the session's transcript behind the prompt.
import fs from 'node:fs';
import { C, fg, truncate } from './ansi.js';

const KINDS = ['file', 'already_read_file', 'directory'];
const count = (n, what) => `${n} ${what}${n === 1 ? '' : 's'}`;
function size(n) {
  if (n < 1024) return `${n} bytes`;
  const [v, u] = n < 1 << 20 ? [n / 1024, 'KB'] : [n / (1 << 20), 'MB'];
  return v.toFixed(1).replace(/\.0$/, '') + u;
}
// { verb, name, note } of a transcript entry, kept with it in place of the file's content;
// null if it is about something else.
export function attached(e) {
  const a = e?.type === 'attachment' && !e.isSidechain ? e.attachment : null;
  if (!KINDS.includes(a?.type) || !a.displayPath) return null;
  if (a.said) return a.said;
  const { type, file = {} } = a.content || {};
  const said = a.type === 'directory' ? { verb: 'Listed directory', name: a.displayPath.replace(/\/?$/, '/'), note: '' }
    : { verb: 'Read', name: a.displayPath, note: type === 'text' ? count(Math.max(1, (file.numLines || 1) - (file.content?.endsWith('\n') ? 1 : 0)), 'line')
      : type === 'image' ? size(file.originalSize || 0) : type === 'notebook' ? count(file.cells?.length || 0, 'cell') : '' };
  e.attachment = { type: a.type, displayPath: a.displayPath, said };
  return said;
}
export const attachedRow = ({ verb, name, note }) => cols => [truncate(fg(C.dim, `  ⎿ \u00a0${verb} \x1b[1m${name}\x1b[0m\x1b[38;5;${C.dim}m${note && ` (${note})`}`), cols)];

// The rows of prompts sent from here: looked for each time the engine reports that their
// turn goes on.
export class Attached {
  // `file`: where the transcript is, null while the session has none; `read`: a reader of
  // it (JsonlTail) that keeps some entries.
  constructor(file, read) { this.file = file; this.read = read; this.open = []; }
  // Where the transcript ends now.
  here() { const file = this.file(); let size = 0; try { size = fs.statSync(file).size; } catch {} return { file, size }; }
  // `item`: the prompt's rows in the chat. Only what the transcript got after `since` is read:
  // a prompt that waited may be in it before its rows are in the chat.
  watch(item, text, since = this.here()) {
    if (!text.includes('@')) return;
    this.open.push({ item, text: text.trimEnd(), from: !since.file || since.file === this.file() ? since.size : 0 });
  }
  async check(redraw) {
    const file = this.open.length && this.file();
    if (file) for (const w of [...this.open]) {
      if (w.busy || !this.open.includes(w)) continue; // another check has it, or was done with it meanwhile
      if (!w.t) { w.t = this.read(file, e => e.type === 'user' || e.type === 'assistant' || !!attached(e)); w.t.offset = w.from; }
      w.busy = true;
      await w.t.update();
      w.busy = false;
      const at = w.t.entries.findIndex(e => e.type === 'user' && !e.isMeta && own(e.message?.content, w.text) >= 0);
      if (at < 0) continue;
      const rows = [], { content } = w.t.entries[at].message, mine = own(content, w.text);
      for (const e of w.t.entries.slice(at + 1)) { const a = attached(e); if (!a) break; if (belongs(a, content, mine)) rows.push(attachedRow(a)); }
      this.open = this.open.filter(x => x !== w);
      if (!rows.length) continue;
      const { render } = w.item;
      w.item.render = (cols, ...more) => [...render(cols, ...more), ...rows.flatMap(r => r(cols))];
      redraw();
    }
  }
}
// Which text of a message is the prompt; -1 if none. Prompts that waited are one message, a text each.
const own = (c, text) => (textOf(c).endsWith(text) ? texts(c).length - 1 : texts(c).findIndex(t => t.trimEnd().endsWith(text)));
const texts = c => (typeof c === 'string' ? [c] : Array.isArray(c) ? c.filter(b => b?.type === 'text').map(b => b.text) : []);
// A file belongs to the prompt that names it, one that none names to the last.
function belongs(a, c, i) {
  const all = texts(c), names = t => t.includes(a.name.replace(/\/$/, ''));
  return names(all[i]) || (i === all.length - 1 && !all.some(names));
}
const textOf = c => texts(c).join('\n').trimEnd();

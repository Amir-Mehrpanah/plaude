// Words in the prompt that do something: ultracode, ultrathink and /commands are coloured,
// and the row above the input says what the first two ask for. Which spellings count was
// seen in Claude Code 2.1.354 (test/inputbox.test.js).

const RAINBOW = [210, 216, 222, 151, 146, 146, 182], ULTRACODE = 147, COMMAND = 153;
const PAIRS = { '`': '`', '"': '"', "'": "'", '<': '>', '{': '}', '[': ']', '(': ')' };

// The parts of `text` between quotes or brackets.
function enclosed(text) {
  const out = [];
  for (let i = 0; i < text.length; i++) {
    const c = text[i], close = PAIRS[c];
    if (!close || (c === "'" && /\w/.test(text[i - 1] || '')) || (c === '<' && !/[a-z/]/i.test(text[i + 1] || ''))) continue;
    const e = text.indexOf(close, i + 1);
    if (e < 0) continue;
    out.push([i, e]); i = e;
  }
  return out;
}
// Where `word` stands as an instruction: not in a /command, not quoted, not in a path, a
// longer name or a question about it.
export function mentions(text, word) {
  if (text.trimStart()[0] === '/' || !text.toLowerCase().includes(word)) return [];
  const quoted = enclosed(text), out = [];
  for (const m of text.matchAll(new RegExp(`\\b${word}\\b`, 'gi'))) {
    const a = m.index, b = a + m[0].length;
    if (/[/\\-]/.test(text[a - 1] || '') || /[/\\?-]/.test(text[b] || '') || (text[b] === '.' && /\w/.test(text[b + 1] || ''))) continue;
    if (!quoted.some(([x, y]) => x < a && b <= y)) out.push([a, b]);
  }
  return out;
}

export class Keywords {
  constructor(app) { this.app = app; this.ignored = false; }
  get on() { return this.app.settings.workflowKeywordTriggerEnabled !== false; }
  ultracode() {
    const at = this.on ? mentions(this.app.editor.text, 'ultracode') : [];
    if (!at.length) this.ignored = false; // the next one counts again
    return at;
  }
  // [start, end, colour] of each coloured part, in order.
  spans() {
    const text = this.app.editor.text, out = [];
    if (text.includes('/')) {
      const names = new Set(this.app.commands.map(c => c.name));
      for (const m of text.matchAll(/(^|\s)(\/[^\s/]+)(?=\s|$)/g)) if (names.has(m[2])) out.push([m.index + m[1].length, m.index + m[0].length, COMMAND]);
    }
    const code = this.ultracode();
    if (!this.ignored) for (const [a, b] of code) out.push([a, b, ULTRACODE]);
    for (const [a, b] of mentions(text, 'ultrathink')) for (let i = a; i < b; i++) out.push([i, i + 1, RAINBOW[(i - a) % RAINBOW.length]]);
    return out.sort((x, y) => x[0] - y[0]);
  }
  // The row above the input, in place of any other note.
  note() {
    if (this.ultracode().length) return this.ignored ? 'Ultracode keyword ignored for this prompt · alt+w to undo' : 'Dynamic workflow requested for this turn · alt+w to ignore';
    return mentions(this.app.editor.text, 'ultrathink').length ? 'Deeper reasoning requested for this turn' : '';
  }
  // A prompt goes out. One whose ultracode is ignored must not set the engine off either: it
  // goes with the keyword switched off, until the next prompt. A promise when it has to wait.
  sending(text) {
    const off = this.on && this.ignored && mentions(text, 'ultracode').length > 0;
    this.ignored = false;
    if (off === !!this.off) return null;
    this.off = off;
    return this.app.engine.q.applyFlagSettings({ workflowKeywordTriggerEnabled: off ? false : null }).catch(() => {});
  }
  // alt+w. False when there is nothing to switch.
  toggle() { if (!this.ultracode().length) return false; this.ignored = !this.ignored; return true; }
}

// text.slice(a, b) through `show`, in the colours of `spans`.
export function painted(text, spans, a, b, show = s => s) {
  let out = '', at = a;
  for (const [x, y, col] of spans) {
    const from = Math.max(x, at), to = Math.min(y, b);
    if (from >= to) continue;
    out += show(text.slice(at, from)) + `\x1b[38;5;${col}m${show(text.slice(from, to))}\x1b[39m`;
    at = to;
  }
  return out + show(text.slice(at, Math.max(at, b)));
}

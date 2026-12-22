// How a tool call's outcome is drawn, as Claude Code 2.1.354 does: what the engine wrote
// for the model (tags, the text of a rejection, its own diagnostics) in the words the user
// sees, and long output cut with a "… +N lines" that ctrl+o undoes.
import fs from 'node:fs';
import path from 'node:path';
import { C, fg, bold, truncate, wrap } from './ansi.js';

export const INTERRUPTED = 'Interrupted · What should Claude do instead?';
const REJECTED = "The user doesn't want to proceed with this tool use.";
const RAN = 'this call was stopped while running';

// A tool_result block: { text, full (ctrl+o's), error, stopped: 'refused' | 'running',
// untitled: the call never was one, so no title stands above the error }.
export function readResult(b) {
  const raw = Array.isArray(b.content) ? b.content.filter(x => x.type === 'text').map(x => x.text).join('\n') : String(b.content ?? '');
  if (!b.is_error) return { text: raw, full: raw };
  if (raw.startsWith(REJECTED)) return { text: INTERRUPTED, full: INTERRUPTED, stopped: raw.includes(RAN) ? 'running' : 'refused' };
  const tag = /^\s*<tool_use_error>([\s\S]*?)<\/tool_use_error>\s*$/.exec(raw);
  const said = tag ? tag[1].trim() : raw;
  const full = /^Error: /.test(said) ? said : 'Error: ' + said;
  const invalid = !!tag && /^(Error: )?InputValidationError\b/.test(said);
  return { text: invalid ? 'Invalid tool parameters' : full, full, error: true, untitled: invalid || (!!tag && /^(Error: )?No such tool available\b/.test(said)) };
}

// Rows under a "⎿". `cut`: at most 4, the last then saying how many more there are.
export function resultRows(text, cols, colour, cut) {
  const all = wrap(text, cols - 6);
  const rows = cut && all.length > 4 ? [...all.slice(0, 3), `… +${all.length - 3} lines`] : all;
  return rows.map((l, i) => (i === 0 ? fg(C.dim, '  ⎿ \u00a0') : '     ') + fg(colour, l));
}

// A shell command that did not run to its end takes the place of its title.
export const stoppedRows = (command, stopped, cols) => ['',
  '  ' + fg(C.dim, stopped === 'running' ? 'No result recorded for ' : 'Did not run ') + bold(fg(C.dim, '1')) + fg(C.dim, ' call'),
  ...resultRows('$ ' + command, cols, C.dim, true)];

// Escape while Claude was answering.
export const interruptedRow = () => `\x1b[3m${fg(C.dim, '∷ ' + INTERRUPTED)}\x1b[23m`;

// A tool's argument on one line, marked when it was longer.
export function oneLine(s, max = 100) {
  const first = String(s).split('\n')[0], t = truncate(first, max).replace('\x1b[0m', '');
  return t === first && first !== String(s) ? t + '…' : t;
}

// The output of a `!` command. Claude Code keeps a long one in a file and shows its start.
const LIMIT = 30000, PREVIEW = 2000;
export function shellOutput(out, dir) {
  if (!out) return '(Bash completed with no output)';
  if (out.length <= LIMIT || !dir) return out;
  const file = path.join(dir, `b${Date.now().toString(36)}.txt`);
  try { fs.mkdirSync(dir, { recursive: true }); fs.writeFileSync(file, out); } catch { return out; }
  const start = out.slice(0, PREVIEW), nl = start.lastIndexOf('\n');
  return `Output too large (${(Buffer.byteLength(out) / 1024).toFixed(1)}KB). Full output saved to: ${file}\n\nPreview (first 2KB):\n${nl > PREVIEW / 2 ? start.slice(0, nl) : start}\n...`;
}
// Under a prompt, a row for each image that went with it.
export const imageRows = (images = []) => images.map(t => fg(C.dim, '  ⎿  ') + t);

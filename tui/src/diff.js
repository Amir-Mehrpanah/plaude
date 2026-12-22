// What an Edit or Write changes: in its permission prompt and under its title in the chat,
// as Claude Code 2.1.354 draws it (test/diff.test.js; the `diff` captures of test/parity).
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { C, fg, bg, bold, faint, graphemes, graphemeWidth, width, strip, wrap, SOFT, NOSEL } from './ansi.js';
import { readResult, resultRows } from './results.js';
import { colours, SCOPE, SCOPE_ADDED } from './highlight.js';
import { patch, changedWords } from './patch.js';

const RED = [174, 52], GREEN = [114, 22], WORD = 28, FAILED = 211, WARN = 220;
const SHOWN = 10; // lines of a new file under its title; ctrl+o shows all
const MAX = 32 << 20; // a bigger file on disk is not read to show a prompt

export const isEdit = b => b?.name === 'Edit' || b?.name === 'Write';

// ---- rows
// A tab goes to the next stop of 8, counted from `at`; nothing in a file may reach the terminal as a command.
function plain(segs, at) {
  let w = at;
  return segs.map(([t, k]) => {
    let out = '';
    for (const p of t.split(/(\t)/)) {
      const s = p === '\t' ? ' '.repeat(8 - w % 8) : p.replace(/[\x00-\x1f\x7f-\x9f]/g, '\ufffd');
      out += s; w += width(s);
    }
    return [out, k];
  });
}
// `segs` cut into rows of `w` columns, at any character: [[[text, key]...], columns].
function cut(segs, w) {
  const rows = []; let row = [], used = 0;
  for (const [t, k] of segs) {
    let part = '';
    for (const g of graphemes(t)) {
      const n = graphemeWidth(g);
      if (used + n > w && used) { if (part) row.push([part, k]); rows.push([row, used]); row = []; part = ''; used = 0; }
      part += g; used += n;
    }
    if (part) row.push([part, k]);
  }
  rows.push([row, used]);
  return rows;
}
const code = (segs, scope, back) => segs.map(([t, k]) => (k && scope[k] ? `\x1b[38;5;${scope[k]}m${t}${back}` : t)).join('');
const lead = t => t.replace(/^\t+/, m => '  '.repeat(m.length)); // as the engine does in its patches

// The rows of a patch. `width`: columns they fill, behind `indent` blank ones; `tabs`:
// where in the row's first tab stop the text starts.
export function patchRows(hunks, file, w, { indent = 0, tabs = 0 } = {}) {
  const pad = ' '.repeat(indent), out = [];
  hunks.forEach((h, n) => {
    if (n) out.push(NOSEL(pad) + fg(C.dim, '...'));
    const digits = String(Math.max(h.oldStart + h.oldLines - 1, h.newStart + h.newLines - 1, 1)).length;
    const room = Math.max(1, w - digits - 3), none = ' '.repeat(digits + 2);
    const row = (sign, no, segs) => cut(plain(segs, tabs), room).forEach(([r, used], i) => {
      const num = i ? none : ` ${String(no).padStart(digits)} `, soft = i ? SOFT(0) : '';
      if (sign === ' ') return out.push(NOSEL(pad + faint(num) + ' ') + soft + code(r, SCOPE, '\x1b[39m'));
      const [mark, back] = sign === '-' ? RED : GREEN, fill = ' '.repeat(Math.max(0, room - used));
      const text = r.map(([t, k]) => (k === '+' ? bg(WORD, t).replace(/\x1b\[49m$/, `\x1b[48;5;${back}m`) : code([[t, k]], SCOPE_ADDED, `\x1b[38;5;${C.userFg}m`))).join('');
      out.push(NOSEL(pad + `\x1b[38;5;${mark}m\x1b[48;5;${back}m${num}${sign}`) + soft + `\x1b[38;5;${C.userFg}m${text}${fill}\x1b[39m\x1b[49m`);
    });
    let from = h.oldStart, to = h.newStart;
    for (let i = 0; i < h.lines.length;) {
      const l = h.lines[i];
      if (l[0] === '\\') { out.push(NOSEL(pad + none) + faint(l)); i++; continue; }
      if (l[0] === ' ') { row(' ', to, colours(lead(l.slice(1)), file)); from++; to++; i++; continue; }
      // Removed lines and the ones added after them belong together, first to first.
      const gone = [], come = []; // [text, its "\ No newline"]
      const take = (sign, list) => { while (h.lines[i]?.[0] === sign) { list.push([lead(h.lines[i++].slice(1))]); if (h.lines[i]?.[0] === '\\') list.at(-1)[1] = h.lines[i++]; } };
      take('-', gone); take('+', come);
      const end = x => { if (x[1]) out.push(NOSEL(pad + none) + faint(x[1])); };
      for (const x of gone) { row('-', from++, [[x[0], null]]); end(x); }
      come.forEach((x, k) => {
        const words = gone[k] && changedWords(gone[k][0], x[0]);
        row('+', to++, words ? words.map(([t, on]) => [t, on ? '+' : null]) : colours(x[0], file)); end(x);
      });
    }
  });
  return out;
}
const linesOf = text => { const l = String(text ?? '').replace(/\r\n/g, '\n').split('\n'); if (l.length > 1 && l.at(-1) === '') l.pop(); return l; };
const count = text => (text ? linesOf(text).length : 0);
// The rows of a new file, all of them or the first `max` lines.
export function fileRows(text, file, w, { indent = 0, max = Infinity } = {}) {
  const pad = ' '.repeat(indent), all = text ? linesOf(text) : ['(No content)'], ls = all.slice(0, max);
  const digits = String(ls.length).length, room = Math.max(1, w - digits - 2);
  const out = ls.flatMap((l, n) => cut(plain(text ? colours(lead(l), file) : [[l, null]], 0), room).map(([r], i) =>
    NOSEL(pad + faint(i ? ' '.repeat(digits + 2) : ` ${String(n + 1).padStart(digits)} `)) + (i ? SOFT(0) : '') + code(r, SCOPE, '\x1b[39m')));
  if (all.length > max) out.push(pad + fg(C.dim, `… +${all.length - max} lines `));
  return out;
}

// ---- what a call would change
const read = file => { try { const s = fs.statSync(file); return s.isFile() && s.size <= MAX ? fs.readFileSync(file, 'utf8').replace(/\r\n/g, '\n') : null; } catch { return null; } };
const straight = s => s.replace(/[\u2018\u2019]/g, "'").replace(/[\u201c\u201d]/g, '"');
const times = (s, t) => { let n = 0; for (let i = s.indexOf(t); i >= 0; i = s.indexOf(t, i + t.length)) n++; return n; };
// { hunks, places }: the patch around the first place an Edit changes, and how many
// places there are when the patch does not show them all. A file without the text (it
// changed, or is gone) gives the texts of the call alone.
export function editPatch(input, cwd) {
  const old = String(input.old_string ?? '').replace(/\r\n/g, '\n'), text = read(path.resolve(cwd, String(input.file_path)));
  let next = String(input.new_string ?? '').replace(/\r\n/g, '\n');
  if (!old) return { hunks: patch(text || '', next), places: 0 };
  let was = old, at = text === null ? -1 : text.indexOf(old);
  if (at < 0 && text !== null && (at = straight(text).indexOf(straight(old))) >= 0) was = text.slice(at, at + old.length);
  if (at < 0) return { hunks: patch(old, next), places: 0 };
  // Nothing in place of whole lines takes their line end along, as in the engine.
  if (!next && !was.endsWith('\n') && text.includes(was + '\n')) { at = text.indexOf(was + '\n'); was += '\n'; }
  let start = text.lastIndexOf('\n', at - 1) + 1, end = at + was.length - 1;
  if (!at) start = 0;
  for (let i = 0; i < 3 && start > 0; i++) start = start > 1 ? text.lastIndexOf('\n', start - 2) + 1 : 0;
  for (let i = 0; i < 4 && end >= 0; i++) { end = text.indexOf('\n', end); if (end >= 0) end++; }
  const part = text.slice(start, end < 0 ? undefined : end), rel = at - start;
  const after = input.replace_all ? part.split(was).join(next) : part.slice(0, rel) + next + part.slice(rel + was.length);
  const skip = times(text.slice(0, start), '\n'), all = input.replace_all ? times(text, was) : 1;
  return { hunks: patch(part, after).map(h => ({ ...h, oldStart: h.oldStart + skip, newStart: h.newStart + skip })), places: input.replace_all && all > times(part, was) ? all : 0 };
}
const cached = make => { let at = null, kept = null; return cols => (cols === at ? kept : (kept = make(cols), at = cols, kept)); };

// The prompt for an Edit or Write: { head (see promptrows.js), question, partial }.
export function editPrompt(name, input, cwd) {
  const file = String(input.file_path ?? ''), base = path.basename(file), full = path.resolve(cwd, file);
  let title = 'Edit file', question = `Do you want to make this edit to ${base}?`, rows, places = 0;
  if (name === 'Write') {
    const was = read(full), text = String(input.content ?? '');
    const over = was !== null || fs.existsSync(full);
    title = over ? 'Overwrite file' : 'Create file';
    question = `Do you want to ${over ? 'overwrite' : 'create'} ${base}?`;
    const hunks = was !== null ? patch(was, text.replace(/\r\n/g, '\n')) : null;
    rows = cols => (hunks ? patchRows(hunks, file, cols - 2, { indent: 1 }) : fileRows(text, file, cols - 2, { indent: 1 }));
  } else {
    const p = editPatch(input, cwd);
    places = p.places;
    rows = cols => patchRows(p.hunks, file, cols, { tabs: 1 });
  }
  const dashes = cols => fg(239, '╌'.repeat(cols));
  return { question, partial: places > 0, head: [
    () => [' ' + `\x1b[1m\x1b[38;5;${C.select}m${title}\x1b[0m`], cols => cutPath(path.relative(cwd, full) || file, cols - 2).map(l => ' ' + fg(C.dim, l)), () => [''],
    cached(cols => [dashes(cols), ...rows(cols), dashes(cols), '']),
    ...(places ? [cols => cutPath(`The diff doesn't show all of what this edit changes: ${places} places in the file.`, cols - 2).map(l => ' ' + fg(WARN, l)), () => ['']] : []),
  ] };
}
const cutPath = (s, w) => cut(plain([[s, null]], 0), Math.max(1, w)).map(([r]) => r.map(x => x[0]).join(''));

// ---- in the chat
const link = (file, cwd, text) => { try { return `\x1b]8;;${pathToFileURL(path.resolve(cwd, file)).href}\x1b\\${text}\x1b]8;;\x1b\\`; } catch { return text; } };
const clean = s => s.replace(/[\x00-\x1f\x7f-\x9f]/g, '\ufffd');
function nameOf(file, cwd, whole) {
  const r = path.relative(cwd, path.resolve(cwd, file));
  // A path not written plainly ("a/../b") stays as it is, like one outside the project.
  return clean(whole || !r || r.startsWith('..') || path.isAbsolute(r) ? file : r);
}
// The title of an Edit or Write; the bullet's colour is the state's (editState).
export function editTitle(b, cwd, whole, cols = Infinity) {
  const file = String(b.input?.file_path ?? ''), name = nameOf(file, cwd, whole);
  const verb = b.name === 'Write' ? 'Write' : b.input?.old_string === '' ? 'Create' : 'Update';
  return `${bold(verb)}(${width(name) + verb.length + 2 <= cols && file ? link(file, cwd, name) : name})`;
}
export const editDot = state => (state === 'failed' ? FAILED : state === 'done' ? C.green : C.dim);

const n = (k, one) => `${bold(String(k))} ${one}${k === 1 ? '' : 's'}`;
// The rows under the title for tool_result `block` of `call`, whose outcome readResult
// (results.js) gave as `res`; `result` is the engine's own record of it (toolUseResult).
// { state, render(cols, whole) }, or null: not an Edit or Write, or drawn as any other result.
export function editResult(call, block, res, result, cwd) {
  if (!isEdit(call)) return null;
  const file = String(call.input?.file_path ?? ''), write = call.name === 'Write';
  const row = s => fg(C.dim, '  ⎿ \u00a0') + s;
  const named = whole => { const t = nameOf(file, cwd, whole); return bold(link(file, cwd, t)); };
  const drawn = (state, make) => {
    let key = '', kept = null;
    return { state, render: (cols, whole) => { const k = cols + (whole ? 'v' : ''); if (k !== key) { kept = make(cols, !!whole); key = k; } return kept; } };
  };
  const W = cols => cols - 12, indent = 5;
  const created = (text, what) => drawn(what ? 'failed' : 'done', (cols, whole) => [
    ...headed(what || `Wrote ${n(count(text), 'line')} to `, (what ? `\x1b[38;5;${C.dim}m` : '') + named(whole) + '\x1b[39m', cols),
    ...fileRows(text, file, W(cols), { indent, max: whole ? Infinity : SHOWN })]);
  const headed = (s, t, cols) => (width(s + t) + 5 <= cols ? [row(s + t)] : resultRows(strip(s + t), cols, C.userFg));
  if (res.stopped === 'refused') {
    const what = `${bold('Rejected')}${fg(C.dim, ` ${write ? 'write' : 'update'} to `)}`;
    if (write) return created(String(call.input?.content ?? ''), what);
    const { hunks } = editPatch(call.input || {}, cwd);
    return drawn('failed', (cols, whole) => [...headed(what, `\x1b[38;5;${C.dim}m${named(whole)}\x1b[39m`, cols), ...patchRows(hunks, file, W(cols), { indent })]);
  }
  if (res.stopped) return null;
  if (res.error) {
    const raw = typeof block.content === 'string' ? block.content : JSON.stringify(block.content);
    const short = !/<tool_use_error>/.test(raw) ? null : /File does not exist/.test(raw) ? 'File not found' : write ? "Couldn't write file" : "Couldn't edit file";
    return drawn('failed', (cols, whole) => resultRows(whole ? res.full : short || res.full, cols, FAILED, !whole));
  }
  if (!result || !Array.isArray(result.structuredPatch)) return null;
  if (result.type === 'create') return created(String(result.content ?? call.input?.content ?? ''));
  const hunks = result.structuredPatch;
  let add = 0, del = 0;
  for (const h of hunks) for (const l of h.lines) { if (l[0] === '+') add++; else if (l[0] === '-') del++; }
  const said = [add && `Added ${n(add, 'line')}`, del && `${add ? 'removed' : 'Removed'} ${n(del, 'line')}`].filter(Boolean).join(', ');
  return drawn('done', cols => [row(said), ...patchRows(hunks, file, W(cols), { indent })]);
}

// The Edits and Writes in one transcript entry, for the views drawn from a transcript:
// [{ title: the call, or none for its outcome, state(), lines(cols) }]. The outcome comes in
// a later entry and finds its call, and the title its colour, by the id.
const calls = new Map(); // tool_use id -> { call, state }
const kept = new WeakMap(); // entry -> its blocks by label: the agent view asks for them every frame
export function editBlocks(e, cwd, label = '') {
  const c = e?.message?.content;
  if (!Array.isArray(c)) return [];
  let m = kept.get(e); if (!m) kept.set(e, m = new Map());
  if (!m.has(label)) m.set(label, blocks(e, c, e.cwd || cwd || process.cwd(), label));
  return m.get(label);
}
function blocks(e, c, cwd, label) {
  const out = [];
  for (const b of c) {
    if (e.type === 'assistant' && b.type === 'tool_use' && isEdit(b)) {
      const it = calls.get(b.id) || { call: b };
      calls.set(b.id, it);
      out.push({ title: b, state: () => it.state, lines: cols => ['', ...wrap(label + editTitle(b, cwd, false, cols - 2 - width(label)), cols - 2).map((l, i) => (i ? '  ' : fg(editDot(it.state), '●') + ' ') + l)] });
    } else if (e.type === 'user' && b.type === 'tool_result' && calls.has(b.tool_use_id)) {
      const it = calls.get(b.tool_use_id), r = editResult(it.call, b, readResult(b), e.toolUseResult, cwd);
      it.state = r ? r.state : b.is_error ? 'failed' : 'done';
      if (r) out.push({ result: b, lines: cols => r.render(cols) });
    }
  }
  return out;
}

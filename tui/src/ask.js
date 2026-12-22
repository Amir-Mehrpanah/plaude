// AskUserQuestion: the prompt (state, keys, drawing) and what the chat shows of it
// afterwards. Layout, keys and texts are those of Claude Code 2.1.354, observed on the
// fake API (test/parity, prompts x:ask, x:askone, x:askmulti, x:asklong).
//
// p.tab is a question's index, or questions.length for the review page. A question's
// row (q.row) is an option's index, then "Type something else", then (several answers
// allowed) the button.
import { C, fg, bg, bold, width, padEnd } from './ansi.js';
import { TextField } from './textfield.js';
import { wrapRows, rowHome, shown, softMark } from './inputwrap.js';
import { readResult } from './results.js';

const ANSWERED = 114;
// Wrapped as Claude Code does: a row that is exactly full leaves its space to the next,
// where it takes a column without being drawn.
const wrap = (text, w) => wrapRows(String(text), Math.max(1, w)).map((r, i, all) => softMark(String(text), all, i, rowHome(r)) + shown(String(text).slice(rowHome(r), r.end)).trimEnd());
const REARM_MS = 800;  // how long "ctrl+c again to cancel" stands
const HELD_MS = 700;   // from an emptied draft to the question taking the keys

export function askScreen(input, { held = false } = {}) {
  const qs = input.questions.map(q => ({ q, multi: !!q.multiSelect, options: q.options || [], row: 0, picked: new Set(),
    other: false, field: new TextField('Type something else') }));
  return { ask: true, bare: true, input, qs, tab: 0, review: 0, hover: null, hits: [], held, tall: 0 };
}

const last = q => q.options.length + (q.multi ? 1 : 0);
const typing = q => q.row === q.options.length;
// The answer to one question as Claude reads it, or null. Of several, one with a comma
// or a quote in it is quoted.
const quoted = s => (/[,"]/.test(s) ? `"${s.replace(/["\\]/g, '\\$&')}"` : s);
export function answerOf(q) {
  if (!q.multi) return q.picked.size ? q.options[[...q.picked][0]].label : q.other ? q.field.text : null;
  const all = q.options.filter((_, i) => q.picked.has(i)).map(o => o.label);
  if (q.other && q.field.text) all.push(q.field.text);
  return all.length ? all.map(quoted).join(', ') : null;
}
// Text typed under a single-choice question that was answered with an option.
const noteOf = q => (!q.multi && q.picked.size && !q.field.blank ? q.field.text.trim() : '');

export function askResult(p) {
  const answers = {}, annotations = {};
  for (const q of p.qs) {
    const a = answerOf(q), note = noteOf(q);
    if (a !== null) answers[q.q.question] = a;
    if (note) annotations[q.q.question] = { notes: note };
  }
  return { ...p.input, answers, ...(Object.keys(annotations).length ? { annotations } : {}) };
}
// What had been typed when the prompt is closed without an answer: it goes to the input.
export const askTyped = p => p.qs.map(q => q.field.text).filter(t => t.trim()).join('\n');

// The tab under the mouse stays lit until the mouse moves; an answer's row is gone.
function goTab(p, tab) {
  p.tab = Math.max(0, Math.min(p.qs.length, tab)); if (p.hover?.[0] !== 't') p.hover = null; p.review = 0;
  const q = p.qs[p.tab];
  if (q) q.row = !q.multi && q.picked.size ? [...q.picked][0] : 0;
}
// On from an answered question: the next one, the review page, or done when it was the only one.
function onward(p) {
  if (p.qs.length === 1 && answerOf(p.qs[0]) !== null) return { type: 'submit' };
  goTab(p, p.tab + 1);
}
function choose(p, q, i) {
  if (q.multi) {
    if (i === q.options.length) q.other = !q.other;
    else if (!q.picked.delete(i)) q.picked.add(i);
    return;
  }
  if (i === q.options.length) { q.row = i; return; }
  q.picked = new Set([i]); q.other = false; q.row = i;
  return onward(p);
}
// The text changed: under several answers it counts as soon as there is any.
function typed(q) {
  if (q.multi) q.other = q.field.text !== '';
  else if (!q.field.text) q.other = false;
}

// A key. Returns { type: 'submit' | 'cancel' | 'edit' } when the app has something to do.
export function askKey(p, k, now = Date.now()) {
  const q = p.qs[p.tab], field = q && typing(q);
  const armed = now < (p.armed || 0);
  p.armed = 0; p.again = false;
  if (k.name === 'escape') return { type: 'cancel' };
  if (k.ctrl && k.name === 'c') {
    if (armed) return { type: 'cancel' };
    p.armed = now + REARM_MS;
    if (field && q.field.text) { q.field.set(''); typed(q); } else p.again = true;
    return;
  }
  const up = k.name === 'up' || (k.ctrl && k.name === 'p'), down = k.name === 'down' || (k.ctrl && k.name === 'n');
  const enter = k.name === 'return' && !k.shift && !k.meta;
  if (!q) {
    if (up || down) p.review = 1 - p.review;
    else if (enter) return { type: p.review ? 'cancel' : 'submit' };
    else if (k.seq === '1' || k.seq === '2') return { type: k.seq === '2' ? 'cancel' : 'submit' };
    else if (k.name === 'left' || (k.name === 'tab' && k.shift)) goTab(p, p.tab - 1);
    return;
  }
  const other = q.options.length, button = q.multi && q.row === other + 1;
  if (up) { q.row = q.row ? q.row - 1 : other; return; }
  if (down) { q.row = Math.min(last(q), q.row + 1); return; }
  if (field) {
    if (enter) {
      if (q.field.newline()) return typed(q);
      if (q.multi) { q.row++; return; }
      if (q.field.blank) return;
      q.picked = new Set(); q.other = true;
      return onward(p);
    }
    if (k.ctrl && k.name === 'g') return { type: 'edit', field: q.field, done: () => typed(q) };
    if (k.name === 'tab') return;
    q.field.key(k);
    return typed(q);
  }
  if (button) {
    if (enter) return onward(p);
    if (k.name === 'left') { q.row = q.from ?? other; return; }
    if (k.name === 'tab' && k.shift) { q.row--; return; }
    if (k.name === 'right' || k.name === 'tab' || /^[ 0-9]$/.test(k.seq || '')) return;
  }
  const n = !k.burst && /^[1-9]$/.test(k.seq || '') ? Number(k.seq) - 1 : -1;
  if (enter) return choose(p, q, q.row);
  if (k.name === 'left' || (k.name === 'tab' && k.shift)) return goTab(p, p.tab - 1);
  if (k.name === 'right' || k.name === 'tab') {
    if (p.qs.length > 1) goTab(p, p.tab + 1);
    else if (q.multi) { q.from = q.row; q.row = last(q); }
    return;
  }
  if (n >= 0) { if (n <= other) return choose(p, q, n); return; }
  if (k.seq === ' ') { if (q.multi) choose(p, q, q.row); return; }
  if (TextField.types(k)) { q.row = other; q.field.key(k); typed(q); }
}

// A click on a hit (renderAsk): same results as askKey.
export function askClick(p, id) {
  if (p.held) return;
  const [kind, i] = [id[0], Number(id.slice(1))], q = p.qs[p.tab];
  if (kind === 't') return goTab(p, i);
  if (kind === 'r') return { type: i ? 'cancel' : 'submit' };
  if (i === last(q) && q.multi) return onward(p);
  if (i === q.options.length) { q.row = i; return; }
  return choose(p, q, i);
}

// A draft was in the input when the question came: the keys stay with the input until
// it is sent, cleared or stashed, and a moment longer. Returns ms until the question's turn.
export function askHeld(p, text, now = Date.now()) {
  if (!p.held) return 0;
  if (text) { p.free = 0; return Infinity; }
  p.free ||= now + HELD_MS;
  if (now >= p.free) { p.held = false; return 0; }
  return p.free - now;
}

// ctrl+s is named unless a draft is put away already.
export const heldText = (p, stashed) => p.free ? 'You can answer in a moment' : 'Send or clear your message to answer' + (stashed ? '' : ' · ctrl+s to stash');

function hint(p, cols, editor) {
  const q = p.qs[p.tab], nav = '↑/↓ to navigate', sw = '←/→ to switch';
  let parts;
  if (p.held) return [heldText(p, p.stashed?.())];
  if (p.again && Date.now() < p.armed) return ['ctrl+c again to cancel'];
  if (!q) parts = [nav, p.qs.length > 1 ? sw : '← to go back', 'enter to select', 'esc to cancel'];
  else if (typing(q)) parts = [nav, q.multi ? 'enter to confirm' : 'enter to submit', `ctrl+g to edit in ${editor}`, 'esc to cancel'];
  else if (q.row > q.options.length) parts = [nav, 'enter to confirm', 'esc to cancel'];
  else parts = [nav, ...(p.qs.length > 1 ? [sw] : []), q.multi ? 'space to toggle' : 'enter to select', 'esc to cancel'];
  // Too narrow: the first parts go, but how to submit or confirm stays.
  while (parts.length > 1 && !/^(enter to (submit|confirm)|ctrl)/.test(parts[0]) && width(parts.join(' · ')) > cols - 4) parts.shift();
  return wrap(parts.join(' · '), cols - 4);
}

// The rows of the prompt. p.hits says what is where: { row (0-based), x0, x1, id }.
export function renderAsk(p, cols, { rows = Infinity, editor = 'VS Code' } = {}) {
  const right = cols - 2, out = ['─'.repeat(cols)], q = p.qs[p.tab], hits = [];
  const room = n => Math.max(8, right - n);
  // The tab line.
  if (p.qs.length === 1) out.push(...wrap(`Ask · ${p.qs[0].q.header || ''}`, room(2)).map((l, i) => '  ' + (i ? l : l.replace(/^Ask( ·)?/, (_, d) => bold('Ask') + (d ? fg(C.dim, d) : '')))));
  else {
    let line = '  ' + bold('Ask'), x = 5; // x: columns used
    [...p.qs.map(o => (o.q.header || '') + (answerOf(o) !== null ? ' ✔' : '')), 'Submit'].forEach((t, i) => {
      const cell = ` ${t} `, w = width(cell);
      if (x + 1 + w > cols - 2 && x > 2) { out.push(line); line = ' '; x = 1; }
      hits.push({ row: out.length, x0: x + 2, x1: x + 1 + w, id: 't' + i });
      line += ' ' + (i === p.tab ? `\x1b[1;${p.hover === 't' + i ? '4;' : ''}7m${cell}\x1b[0m` : p.hover === 't' + i ? `\x1b[4m${cell}\x1b[0m` : cell);
      x += 1 + w;
    });
    out.push(line);
  }
  out.push('');
  // One option: its lines, drawn from column 3, lit all along under the mouse.
  const option = (id, lines, focus, live = lines.length) => {
    lines.forEach((l, i) => {
      const s = (i === 0 && focus ? fg(C.select, '❯') : ' ') + ' ' + l;
      if (i < live) hits.push({ row: out.length, x0: 3, x1: cols - 2, id });
      out.push('  ' + (p.hover === id && i < live ? bg(C.userBg, padEnd(s, cols - 4).replace(/\x1b\[0m/g, `\x1b[0m\x1b[48;5;${C.userBg}m`)) : s));
    });
  };
  const paint = (s, focus, done) => (done ? fg(ANSWERED, s) : p.held ? fg(C.dim, s) : focus ? fg(C.select, s) : s);
  if (q) {
    const text = wrap(q.q.question || '', room(2));
    if (text.length === 1) out.push('  ' + text[0]);
    else for (const l of wrap(q.q.question, room(4))) out.push('  \x1b[2m│\x1b[0m ' + l);
    const box = on => (q.multi ? (on ? fg(ANSWERED, '[✔]') : '[ ]') + ' ' : '');
    const at = q.multi ? 9 : 5, pad = ' '.repeat(at - 2), w = room(at + 2);
    q.options.forEach((o, i) => {
      const focus = !p.held && q.row === i, done = !q.multi && q.picked.has(i);
      const label = wrap(o.label + (done ? ' ✔' : ''), w).map((l, j) => (j ? pad : fg(C.dim, `${i + 1}.`) + ' ' + box(q.picked.has(i))) + paint(l, focus, done));
      const desc = o.description ? wrap(o.description, w).map(l => pad + fg(C.dim, l)) : [];
      option('o' + i, [...label, ...desc], focus, q.multi ? undefined : label.length);
    });
    const n = q.options.length, focus = !p.held && typing(q), rowsOf = q.field.rows(w - 1, focus);
    option('o' + n, rowsOf.map((l, j) => (j ? pad : fg(C.dim, `${n + 1}. `) + box(q.other)) + l
      + (!q.multi && q.other && j === rowsOf.length - 1 ? ' ' + fg(ANSWERED, '✔') : '')), focus);
    if (q.multi) {
      const on = !p.held && q.row === n + 1, t = p.qs.length > 1 ? 'Next' : 'Submit';
      option('o' + (n + 1), ['   ' + (on ? `\x1b[1m${fg(C.select, t)}\x1b[0m` : bold(t))], on);
    }
  } else {
    const names = p.qs.map(o => `${o.q.header || ''}:`), at = Math.max(...names.map(width)) + 2;
    p.qs.forEach((o, i) => {
      const a = answerOf(o), all = [a ?? 'Not answered', ...(noteOf(o) ? [`Note: ${noteOf(o)}`] : [])];
      // Beside its name; under it when that leaves less than 20 columns and it needs more.
      const w = right - at - 2, under = w < 20 && all.some(t => wrap(t, w).length > 1);
      const lines = all.flatMap(t => wrap(t, under ? right - 2 : w)).map(l => (a === null ? fg(C.dim, l) : l));
      if (under) out.push('  ' + bold(names[i]), ...lines.map(l => '  ' + l));
      else lines.forEach((l, j) => out.push('  ' + (j ? ' '.repeat(at) : bold(names[i]) + ' '.repeat(at - width(names[i]))) + l));
    });
    out.push('');
    ['Submit answers', 'Cancel'].forEach((t, i) => option('r' + i, [fg(C.dim, `${i + 1}. `) + paint(t, p.review === i)], p.review === i));
  }
  out.push('', ...(p.held ? [''] : []), ...hint(p, cols, editor).map(l => '  ' + fg(C.dim, l)), ...(p.held ? [p.note?.(cols) || ''] : [])); // the row above the draft
  // It never gets shorter while it is open (at one width), so that its top stays in place.
  if (p.cols !== cols) { p.cols = cols; p.tall = 0; }
  p.tall = p.held ? 0 : Math.max(p.tall, Math.min(out.length, rows - 3));
  while (out.length < p.tall) out.push('');
  p.hits = hits;
  return out;
}

// Claude Code turns a question with previews down before asking it (its prompt has no
// place for them), and Claude asks again without; the SDK's engine lets it through.
export const refusal = input => (!input.questions.some(q => q.options?.some(o => o.preview)) ? null
  : '<tool_use_error>InputValidationError: Only an option\'s label and description are shown here, not previews. Write what the user needs to compare in your reply or in the descriptions, then ask again with those two fields alone.</tool_use_error>');

// ---- in the chat
// The questions of each call, by its id: a refused call's result does not repeat them.
const asked = new Map();
export const isAsk = b => b?.type === 'tool_use' && b.name === 'AskUserQuestion';
export function rememberAsk(b) { asked.set(b.id, Array.isArray(b.input?.questions) ? b.input.questions : []); }
// The rows for a tool result of AskUserQuestion, as a function of the width; null when the
// result is another tool's, or the call was refused as invalid and so never asked: that is
// drawn as any tool's error (results.js). `result`: Claude Code's { questions, answers }.
export function askLines(block, result) {
  const questions = asked.get(block.tool_use_id);
  if (!questions) return null;
  if (block.is_error && readResult(block).untitled) return null;
  const answers = result?.answers || {}, notes = result?.annotations || {};
  const items = block.is_error ? questions.map(q => `${q.question} (${(q.options || []).map(o => o.label).join(' / ')})`)
    : questions.filter(q => q.question in answers).map(q => `${q.question} → ${answers[q.question]}` + (notes[q.question]?.notes ? ` · note: ${notes[q.question].notes}` : ''));
  if (!items.length) return () => [];
  const title = block.is_error ? 'Declined to answer Claude\'s questions:' : 'Answered Claude\'s questions:';
  return cols => ['', ...wrap(title, cols - 2).map((l, i) => (i ? '  ' : fg(C.dim, '●') + ' ') + l),
    ...items.flatMap(t => wrap('· ' + t, cols - 5)).map((l, i) => (i ? '     ' : fg(C.dim, '  ⎿ \u00a0')) + fg(C.dim, l))];
}

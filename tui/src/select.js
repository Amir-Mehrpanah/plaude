// Selecting text with the mouse and copying it, as Claude Code 2.1.354 was seen to do it
// in a private tmux (test/select.test.js): drag, double click (word), triple click (row),
// live highlight, a drag held at the edge scrolls, copy on release (src/clipboard.js).
//
// A position is { foot, row, x }: a row of the scrolled body or of the fixed rows under
// it, and a 0-based column. Body rows keep their place in the chat while it scrolls.
// app.selection = { a, b: the ends as picked, both inclusive; copied }, app.selHeld the
// press being dragged, app.selFrame what draw() last put on screen.
import { C, fg, strip, width, padEnd, overlay, pieces, graphemes, SOFT_RE, NOSEL_RE, FRAME_RE } from './ansi.js';
import { rowHome, offsetAt } from './inputwrap.js';
import { SCREEN_HINT, remote } from './clipboard.js';
import * as S from './settings.js';

const BG = '\x1b[48;5;24m\x1b[27m';
const CLICK_MS = 500, EDGE_MS = 50, EDGE_ROWS = 2;

// ---- what of a row can be selected
const LOGO = /^(?: ▐▛███▛█ |▝▜██████▀| ▝▝   ▝▝ )/;
const RESULT = /^  ⎿[ \u00a0]{2}/, BULLET = /^[●✻✢✳✶✽·] /, TOOL = /^●\s\x1b\[1m[^\x1b(]*\x1b\[0m\(/;
const plainSgr = s => s.replace(/\x1b\[(?:38;5;\d+|39)m/g, '');
// How many columns at the left of rows from..to are the gutter ("● ", "  ⎿  " and the
// blanks under them), which is neither highlighted nor copied. A prompt's "❯ " and a tool
// call's "● " are text. `starts`: rows an item of the chat starts at.
export function gutters(rows, from, to, starts = new Set()) {
  const at = i => strip(rows[i] ?? '');
  let s = Math.min(from, rows.length - 1);
  while (s > 0 && !starts.has(s) && !/^[^ ]/.test(at(s))) s--;
  const out = [];
  let g = 0;
  for (let i = Math.max(0, s); i <= to; i++) {
    const t = at(i);
    let n;
    if (starts.has(i)) g = 0;
    if (t.trim() === '') {
      let j = i + 1;
      while (j < rows.length && !starts.has(j) && at(j).trim() === '') j++;
      n = g && j < rows.length && !starts.has(j) && at(j).startsWith(' '.repeat(g)) && !RESULT.test(at(j)) ? g : 0;
    } else if (LOGO.test(t)) { n = 9; g = 0; }
    else if (RESULT.test(t)) n = g = 5;
    else if (BULLET.test(t)) n = g = TOOL.test(plainSgr(rows[i])) ? 0 : 2;
    else n = g = g && t.startsWith(' '.repeat(g)) ? g : 0;
    if (i >= from) out.push(n);
  }
  return out;
}
// The characters of a row: { g, x, w }, without those that cannot be selected. `soft`:
// the row goes on from the one above, `soft` spaces between them (ansi.js: SOFT). `own`:
// where its text ends and only a frame follows.
function cells(line, gutter) {
  let x = 0, off = false, soft = null, out = [], own = null;
  for (const [t, w] of pieces(line ?? '')) {
    if (w === null) {
      const n = NOSEL_RE.exec(t), s = SOFT_RE.exec(t);
      if (n) off = n[1] === '1';
      if (FRAME_RE.test(t)) own = x;
      if (s) { soft = Number(s[1]); out = []; }
      continue;
    }
    if (!off && x >= gutter) out.push({ g: t, x, w });
    x += w;
  }
  return { cells: out, soft, end: x, own: own ?? x };
}
// Columns that a highlight leaves out: the gutter and what NOSEL marks.
function* open(line, gutter) {
  let x = 0, off = false;
  for (const [t, w] of pieces(line)) {
    if (w === null) { const n = NOSEL_RE.exec(t); if (n) off = n[1] === '1'; }
    yield [t, w, x, !off && x >= gutter];
    x += w || 0;
  }
}
// `line` with the columns x0..x1 highlighted, blank ones past its end too.
export function highlight(line, x0, x1, gutter = 0) {
  let out = '', codes = '', on = false;
  const set = want => {
    if (want === on) return;
    out += want ? BG : '\x1b[0m' + codes;
    on = want;
  };
  for (const [t, w, x, free] of open(padEnd(line, x1 + 1), gutter)) {
    if (w === null) {
      if (/^\x1b\[[\d;]*m$/.test(t)) { codes = /^\x1b\[0?m$/.test(t) ? '' : codes + t; out += on ? t + BG : t; } else out += t;
      continue;
    }
    set(free && x >= x0 && x <= x1);
    out += t;
  }
  set(false);
  return out;
}

// ---- positions
const before = (p, q) => (p.foot !== q.foot ? !p.foot : p.row !== q.row ? p.row < q.row : p.x < q.x);
const ordered = (p, q) => (before(q, p) ? [q, p] : [p, q]);
function posAt(app, x, y) {
  const f = app.selFrame;
  return y - 1 < f.avail ? { foot: false, row: f.start + y - 1, x: x - 1 } : { foot: true, row: y - 1 - f.avail, x: x - 1 };
}
// A plan that scrolls inside its prompt (plan.js: p.inner), among the fixed rows. An end
// picked in it goes with it (`inner`), also out of sight; its row is then one of the plan's.
const inPlan = (f, p) => !!f.inner && p.foot && (!!p.inner || (p.row >= f.inner.from && p.row <= f.inner.to));
const unseen = (f, p) => !!f.inner && !!p.inner && (p.row < f.inner.from || p.row > f.inner.to);
const lineAt = (f, p) => (unseen(f, p) ? f.inner.line(p.row) : lineOn(f, p));
const lineOn = (f, p) => (p.foot ? f.foot : f.body)[p.row] ?? '';
const gutterAt = (f, p) => (p.foot ? 0 : gutters(f.body, p.row, p.row, f.starts)[0]);
// The selected rows, top to bottom: { foot, row, x0, x1 }. One that goes on under the
// chat takes the chat's rows on screen, not those scrolled out below.
function* spans(sel, f) {
  const [lo, hi] = ordered(sel.a, sel.b), last = f.cols - 1;
  const parts = lo.foot === hi.foot ? [[lo.foot, lo.row, hi.row]] : [[false, lo.row, f.start + f.avail - 1], [true, 0, hi.row]];
  for (const [foot, from, to] of parts) for (let row = from; row <= to; row++) {
    yield { foot, row, inner: foot && ((lo.inner && row < f.inner?.from) || (hi.inner && row > f.inner?.to)), x0: foot === lo.foot && row === lo.row ? lo.x : 0, x1: foot === hi.foot && row === hi.row ? hi.x : last };
  }
}
// The selected text: rows without their gutter and the blanks at their end; a row that
// was only wrapped is joined to the one above, and as the last one keeps the blanks it was
// wrapped at, as far as the selection goes.
export function selectedText(app) {
  const f = app.selFrame, input = inputLine(app), all = [...spans(app.selection, f)], chat = all.filter(s => !s.foot);
  const guts = chat.length ? gutters(f.body, chat[0].row, chat.at(-1).row, f.starts) : [];
  let out = null;
  for (const [i, s] of all.entries()) {
    const row = i => cells(lineAt(f, all[i]), all[i].foot ? 0 : guts[i]);
    const { cells: cs, soft, own } = row(i), end = cs.findLast(c => c.g.trim());
    const last = own < cs.at(-1)?.x && i + 1 < all.length && row(i + 1).soft !== null ? own - 1 : s.x1;
    let t = cs.filter(c => c.x >= s.x0 && c.x <= Math.min(last, s.x1)).map(c => c.g).join('').trimEnd();
    if (s.foot && s.row === input && s.x0 < 2) t = t.replace(/^❯(?: |$)/, x => (x === '❯' ? x : '❯\u00a0')); // as Claude Code draws it
    out = out === null ? t : out + (soft === null ? '\n' : ' '.repeat(soft)) + t;
    if (i === all.length - 1 && !s.foot && t) out += ' '.repeat(Math.max(0, Math.min(cells(f.body[s.row + 1], 0).soft ?? 0, s.x1 + 1 - end.x - end.w)));
  }
  return out ?? '';
}

// ---- a double click's word: a web address, or a run of word characters, of blanks or
// of anything else.
const kind = g => (/^\s/.test(g) ? 0 : /^[\p{L}\p{N}_/\\+~.-]/u.test(g) ? 1 : 2);
function wordAt(f, p) {
  const gutter = gutterAt(f, p), { cells: cs, end } = cells(lineAt(f, p), gutter);
  for (let x = Math.max(end, gutter); x < f.cols; x++) cs.push({ g: ' ', x, w: 1 });
  const i = cs.findIndex(c => p.x >= c.x && p.x < c.x + c.w);
  if (i < 0) return null;
  const text = cs.map(c => c.g).join('');
  let from = i, to = i;
  const url = urls(text).find(([a, b]) => { const o = offset(cs, i); return o >= a && o < b; });
  const same = url ? k => k >= 0 && k < cs.length && offset(cs, k) >= url[0] && offset(cs, k) < url[1]
    : k => k >= 0 && k < cs.length && kind(cs[k].g) === kind(cs[i].g);
  while (same(from - 1)) from--;
  while (same(to + 1)) to++;
  return [{ ...p, x: cs[from].x }, { ...p, x: cs[to].x + Math.max(1, cs[to].w) - 1 }];
}
const offset = (cs, i) => { let n = 0; for (let k = 0; k < i; k++) n += cs[k].g.length; return n; };
function urls(text) {
  return [...text.matchAll(/https?:\/\/[^\s<>"'`]+/g)].map(m => {
    let u = m[0];
    for (;;) {
      if (/[.,;:!?]$/.test(u)) u = u.slice(0, -1);
      else if (u.endsWith(')') && u.split(')').length > u.split('(').length) u = u.slice(0, -1);
      else return [m.index, m.index + u.length];
    }
  });
}
const pick = (f, p, grain) => (grain === 'word' ? wordAt(f, p) : grain === 'line' ? [{ ...p, x: 0 }, { ...p, x: f.cols - 1 }] : [p, p]);

// ---- the mouse. True if the report is dealt with: the end of a drag is not a click.
export function mouse(app, m) {
  if (!app.selFrame || m.b & 64) return false;
  const held = app.selHeld, button = m.b & 3;
  if (m.b & 32) {
    if (!held || button !== 0 || (!held.moved && m.x === held.x && m.y === held.y)) return false;
    Object.assign(held, { x: m.x, y: m.y, moved: true });
    follow(app); edge(app);
    app.render();
    return false; // the pointer is where it is for the rows under it too
  }
  if (button === 2 && !m.up) clear(app);
  if (button !== 0) return false;
  if (m.up) {
    app.selHeld = null; edge(app);
    if (!held) return false;
    if (held.moved) app.press = app.pressed = null;
    if (app.selection && (held.moved || held.picked)) copy(app);
    return held.moved;
  }
  const p = posAt(app, m.x, m.y), now = Date.now(), last = app.selClick;
  if (m.b & 4 && app.selection) { // shift+click moves the end
    app.selection = { a: app.selection.a, b: p };
    app.selHeld = { x: m.x, y: m.y, moved: true }; app.render();
    return true;
  }
  const n = last && now - last.at <= CLICK_MS && Math.abs(m.x - last.x) <= 1 && Math.abs(m.y - last.y) <= 1 ? last.n + 1 : 1;
  app.selClick = { x: m.x, y: m.y, at: now, n };
  clear(app);
  const grain = n === 1 ? 'cell' : n === 2 ? 'word' : 'line', base = pick(app.selFrame, p, grain);
  app.selHeld = { x: m.x, y: m.y, moved: false, picked: n > 1, grain, base: base || [p, p] };
  if (n > 1 && base) { app.selection = { a: base[0], b: base[1] }; app.render(); }
  return false;
}
// The end of the selection goes with the pointer, also when the chat moves under it.
function follow(app) {
  const h = app.selHeld;
  if (!h?.moved || !app.selFrame) return;
  const p = posAt(app, h.x, h.y);
  if (!h.base) { if (app.selection) app.selection.b = p; return; } // shift+click
  const [lo, hi] = pick(app.selFrame, p, h.grain) || [p, p];
  app.selection = before(p, h.base[0]) ? { a: h.base[1], b: lo } : { a: h.base[0], b: before(hi, h.base[1]) ? h.base[1] : hi };
}
// Held on the first row, or under the chat with the start in it: the chat scrolls; so does
// a plan with the start in it, held above or under it.
function edge(app) {
  const h = app.selHeld, f = app.selFrame;
  const inner = h?.moved && app.selection && inPlan(f, app.selection.a) ? f.inner : null, at = h && h.y - 1 - f?.avail;
  const dir = inner ? (at < inner.from ? 1 : at > inner.to ? -1 : 0) : !h?.moved || !app.selection || app.selection.a.foot || !f.scrolls ? 0 : h.y <= 1 ? 1 : h.y > f.avail ? -1 : 0;
  if (inner && dir && !app.selTimer) inner.by(-EDGE_ROWS * dir); // at once
  if (dir && !app.selTimer) app.selTimer = setInterval(() => {
    const plan = inPlan(app.selFrame, app.selection.a) && app.selFrame.inner;
    if (plan) plan.by(-EDGE_ROWS * app.selEdge); else app.scrollBy(EDGE_ROWS * app.selEdge);
    app.render();
  }, EDGE_MS);
  else if (!dir) { clearInterval(app.selTimer); app.selTimer = null; }
  app.selEdge = dir;
}
export function clear(app) {
  const had = app.selection;
  app.selection = null;
  if (app.selHeld) { app.selHeld = null; edge(app); }
  if (had) app.render();
}

// ---- keys, while something is selected. True if the key is dealt with.
const NAV = ['left', 'right', 'up', 'down', 'home', 'end', 'pageup', 'pagedown'];
export function key(app, k) {
  if (!app.selection || k.paste !== undefined) return false;
  const c = k.ctrl && k.name?.toLowerCase() === 'c';
  if (c) {
    if (k.shift || !app.selection.copied) copy(app, true); // not copied yet: extended, or not copied on select
    clear(app);
    return true;
  }
  if (k.shift && NAV.includes(k.name)) return !k.ctrl && !k.meta && extend(app, k.name);
  // Escape does what it does without a selection, which stays. In ctrl+o so do its scroll keys.
  if (k.name === 'escape' || (app.transcriptMode && !app.shortcuts && app.scrollStep(k, true))) return false;
  if (['pageup', 'pagedown'].includes(k.name) || (k.ctrl && ['home', 'end'].includes(k.name))) return false;
  const cut = (k.name === 'backspace' || k.name === 'delete' || (k.ctrl && k.name === 'w')) && inputRange(app);
  clear(app);
  if (!cut) return false;
  app.editor.cut(...cut); app.editor.pos = Math.max(app.editor.base, app.editor.pos);
  app.sugSel = 0; app.render();
  return true;
}
function extend(app, name) {
  const f = app.selFrame, b = { ...app.selection.b, key: null }, max = f.cols - 1;
  if (name === 'home') b.x = 0;
  else if (name === 'end') b.x = max;
  else if (name === 'left') b.x--;
  else if (name === 'right') b.x++;
  else if (name === 'up') b.row--;
  else if (name === 'down') b.row++;
  else return false;
  if (b.x < 0) { b.row--; b.x = max; } else if (b.x > max) { b.row++; b.x = 0; }
  if (b.foot && b.row < 0) Object.assign(b, { foot: false, row: f.start + f.avail - 1 });
  else if (!b.foot && b.row >= f.start + f.avail) Object.assign(b, { foot: true, row: 0 });
  if (b.row < 0 || (b.foot && b.row >= f.foot.length)) return true;
  app.selection = { a: app.selection.a, b }; app.render();
  return true;
}
// Where the input's text starts among the fixed rows, or -1.
function inputLine(app) {
  const { at, top } = app.footAt || {};
  return at?.input && !app.prompt && !at.input.from ? top - 1 - app.selFrame.avail + at.input.line : -1;
}
// The part of the prompt text that is selected, if both ends are in the input.
function inputRange(app) {
  const { at, top } = app.footAt || {}, e = app.editor;
  const [lo, hi] = ordered(app.selection.a, app.selection.b);
  if (!at?.input || app.prompt || app.search || !lo.foot) return null;
  const row = p => p.row + app.selFrame.avail + 1 - top - at.input.line;
  if (row(lo) < 0 || row(hi) >= at.input.to - at.input.from) return null;
  const rows = e.rows(), of = p => rows[at.input.from + row(p)];
  const from = offsetAt(e.text, of(lo), Math.max(0, lo.x - 2));
  let to = hi.x < 2 ? rowHome(of(hi)) : offsetAt(e.text, of(hi), hi.x - 2);
  if (hi.x >= 2 && to < of(hi).end) to += graphemes(e.text.slice(to, of(hi).end))[0].length;
  return to > from ? [from, to] : null;
}

// ---- drawing: `screen` is changed in place; `frame` is kept for what is read later.
export function draw(app, screen, frame) {
  const was = app.selFrame, f = app.selFrame = { ...frame, starts: new Set(frame.marks.map(m => m.row)) };
  const sel = app.selection, old = app.selView;
  f.inner = !app.transcriptMode && !app.search && app.prompt?.inner || null;
  app.selView = { lines: app.lines, view: f.view, chat: f.chat, prompt: app.prompt };
  // Another conversation or width: the rows are not those that were picked. Nor are they
  // once the prompt or panel they were in has closed.
  const gone = p => p.foot || !was.marks.some(m => p.row >= m.row && p.row < m.row + m.n);
  if ((sel || app.selHeld) && (old?.lines !== app.lines || old.chat !== f.chat || (sel && old.prompt && old.prompt !== app.prompt && (gone(sel.a) || gone(sel.b))))) {
    app.selection = app.selHeld = null; edge(app); return;
  }
  // Out of ctrl+o or ctrl+r with Escape, the same cells of the screen stay highlighted.
  if (sel && old.view !== f.view) {
    for (const p of [sel.a, sel.b]) {
      const y = p.foot ? was.avail + p.row : p.row - was.start;
      Object.assign(p, posAt(app, p.x + 1, Math.max(0, Math.min(screen.length - 1, y)) + 1), { key: null });
    }
    app.selHeld = null; edge(app);
  }
  if (!sel) return;
  const ends = new Set([sel.a, sel.b, ...(app.selHeld?.base || [])]);
  for (const p of ends) settle(p, f);
  const by = f.inner && was.inner ? f.inner.top - was.inner.top : 0;
  if (by && inPlan(was, sel.a)) for (const p of ends) {
    // An end outside the plan comes along too, no further than the plan's edge.
    const { from, to } = f.inner, out = !inPlan(was, p), row = p.row - by;
    if (out && !p.foot) continue;
    p.row = row; p.inner = true;
    if (out && row > to) { p.row = to; p.x = f.cols - 1; } else if (out && row < from) { p.row = from; p.x = 0; }
  }
  follow(app); edge(app);
  const top = f.start, shown = [...spans(app.selection, f)].filter(s => (s.foot ? !unseen(f, s) : s.row >= top && s.row < top + f.avail));
  const first = shown.find(s => !s.foot), guts = first ? gutters(f.body, first.row, top + f.avail - 1, f.starts) : [];
  for (const s of shown) {
    const y = s.foot ? f.avail + s.row : s.row - top;
    if (y >= screen.length || (y === 0 && f.stuck)) continue;
    screen[y] = highlight(screen[y], s.x0, Math.min(s.x1, f.cols - 1), s.foot ? 0 : guts[s.row - first.row]);
  }
}
// Rows added or taken above an item move it: a position stays with its item.
function settle(p, f) {
  if (p.foot) return;
  const now = p.key && f.marks.find(m => m.key === p.key);
  if (now) p.row = now.row + p.off;
  const m = f.marks.findLast(m => m.row <= p.row);
  p.key = m?.key; p.off = m ? p.row - m.row : 0;
}

// ---- copying, and what the screen says about it
const HINT = 'auto-copy-config-hint';
const copyOnSelect = () => S.readGlobalConfig().copyOnSelect !== false;
export function copy(app, asked = false) {
  if (app.search || (!asked && !copyOnSelect())) return;
  const text = selectedText(app);
  if (!text.trim()) return;
  app.opts.clipboard?.(text, app.out);
  app.selection.copied = true;
  const n = graphemes(text).length, chars = `${n} char${n === 1 ? '' : 's'}`, where = remote();
  const hint = !where && configHint(app);
  app.copied = { text: where ? SCREEN_HINT[where](chars) : `copied ${chars} to clipboard` + (hint ? ' · turn off auto-copy in /config' : ''), until: Date.now() + (where || hint ? 4000 : 2000) };
  clearTimeout(app.copiedTimer);
  app.copiedTimer = setTimeout(() => app.render(), app.copied.until - Date.now() + 5); app.copiedTimer.unref?.();
  app.render();
}
// The way to the setting is shown for five copies of the first session that copies.
function configHint(app) {
  if (app.copyHints === undefined) {
    const g = S.readGlobalConfig();
    app.copyHints = g.tipsHistory?.[HINT] ? 0 : 5;
    if (app.copyHints && app.opts.clipboard) try { S.writeGlobalConfig({ tipsHistory: { ...g.tipsHistory, [HINT]: g.numStartups || 1 } }); } catch {}
  }
  return app.copyHints > 0 && app.copyHints-- > 0;
}
// On the blank row above the input, at the right, in place of a notice about workflows; over the top border of a screen that
// takes the input's place.
export function notice(app, foot, cols) {
  if (!app.copied || Date.now() >= app.copied.until || app.search || app.transcriptMode) return;
  let t = app.copied.text;
  if (width(t) > cols - 4) t = graphemes(t).slice(0, cols - 5).join('') + '…';
  if (foot[0] === '' || (app.workflows?.said && !app.prompt)) foot[0] = ' '.repeat(cols - 2 - width(t)) + fg(C.select, t);
  else if (/^▔/.test(strip(foot[0] ?? ''))) foot[0] = overlay(foot[0], Math.max(0, cols - 3 - width(t)), ` ${fg(C.select, t)} `);
}

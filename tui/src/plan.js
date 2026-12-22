// Leaving plan mode: "Ready to code?" with the plan, "Exit plan mode?" when there is none,
// and what the chat shows of both. Layout, keys and texts are those of Claude Code 2.1.354,
// observed on the fake API (test/parity, prompts x:plan, x:plan2, x:planlong, x:planbare).
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { C, fg, bg, bold, width, truncate, padEnd, wrap, marking, NOSEL, FRAME } from './ansi.js';
import { md } from './md.js';
import { TextField } from './textfield.js';
import { editorCommand } from './extedit.js';
import { readResult } from './results.js';
import { configDir } from './settings.js';

const EDGE = 239, MARK = 73; // the dashed lines; the box and the dots in the chat
const REARM_MS = 800;   // how long "ctrl+c again to cancel" stands
const SAVED_MS = 5000;  // and "plan saved"
const HELD_MS = 1500;   // from an emptied draft to the prompt
const EARLY_MS = 250;   // after it opens, no key meant for something else approves
const ROOMY = 27;       // on a lower screen the blank rows and the second heading go
export const REJECTED = 'The user doesn\'t want to proceed with this tool use. The tool use was rejected (eg. if it was a file edit, the new_string was NOT written to the file).';
export const STOP = ' STOP what you are doing and wait for the user to tell you how to proceed.';
const dim = s => fg(C.dim, s), sel = s => fg(C.select, s);

const homely = f => (f === os.homedir() || f.startsWith(os.homedir() + path.sep) ? '~' + f.slice(os.homedir().length) : f);
// A path in at most `max` columns: its middle goes first, then the start of the name.
export function shortPath(file, max) {
  if (width(file) <= max) return file;
  const name = '/' + path.basename(file), room = max - 1 - width(name);
  return room > 0 ? truncate(file, room + 1).replace('\x1b[0m', '') + name : '…' + file.slice(-(max - 1));
}

// ---- which mode a Yes sets
const settings = app => app.status?.effective || app.settings;
const off = (app, key) => settings(app).permissions?.[key] === 'disable' || settings(app)[key] === 'disable';
function modeAfter(app) {
  const bypass = app.opts.permissionMode === 'bypassPermissions' || settings(app).permissions?.defaultMode === 'bypassPermissions'
    || app.opts.pass?.includes('--allow-dangerously-skip-permissions');
  if (bypass && !off(app, 'disableBypassPermissionsMode')) return ['bypassPermissions', 'switch to BYPASS PERMISSIONS (no further prompts) for this session'];
  const now = app.models?.find(m => m.value === (app.model || 'default') || m.resolvedModel === app.model);
  if ((!now || now.supportsAutoMode) && !off(app, 'disableAutoMode')) return ['auto', 'use auto mode'];
  return ['acceptEdits', 'auto-accept edits'];
}

// Of the last reply's input, as Claude Code counts it here.
function contextUsed({ usage: u, sizes, applied }) {
  const input = (u?.input_tokens || 0) + (u?.cache_creation_input_tokens || 0) + (u?.cache_read_input_tokens || 0);
  return Math.min(100, Math.round(100 * input / (sizes[applied.model] || 200000)));
}
// The options: [mode or null for No, label, clear the context first].
export function planOptions(app) {
  const [mode, what] = modeAfter(app), list = [];
  if (settings(app).showClearContextOnPlanAccept) list.push([mode, `Yes, clear context (${contextUsed(app.status)}% used) and ${what}`, true]);
  list.push([mode, mode === 'acceptEdits' ? `Yes, ${what}` : `Yes, and ${what}`], ['default', 'Yes, manually approve edits']);
  return list;
}

// A row of the prompt whose two columns at either side cannot be selected (select.js).
function sided(l, cols) {
  const side = NOSEL('  ');
  return side === '  ' || !l.startsWith('  ') ? l : side + padEnd(l.slice(2), cols - 4) + (width(l) > cols - 2 ? '' : side);
}

// ExitPlanMode's permission request. `resolve` takes the answer for the SDK.
export function askPlan(app, input, o, resolve) {
  const p = { plan: String(input.plan || ''), file: input.planFilePath || '', onKey: null, planMode: true, sel: 0, top: 0, hover: null,
    hits: [], field: new TextField('Tell Claude what to change'), held: !!app.editor.text, get whole() { return !waiting(); } };
  const bare = !p.plan.trim();
  const options = bare ? [app.beforePlan === 'auto' ? ['auto', 'Yes, and use auto mode'] : ['default', `Yes, and switch to \x1b[1mdefault (ask each time)\x1b[22m for this session`], [null, 'No']]
    : planOptions(app);
  const count = options.length + (bare ? 0 : 1);
  const last = count - 1, typing = () => !bare && p.sel === last;
  const later = ms => setTimeout(() => app.render(), ms + 10).unref?.();
  // A draft was in the input when it came: the prompt waits until that is sent or cleared.
  function waiting() {
    if (!p.held) return false;
    if (app.editor.text) p.free = 0;
    else if (Date.now() >= (p.free ||= Date.now() + HELD_MS)) p.held = false;
    return p.held;
  }
  const early = () => !p.seen || Date.now() - p.seen < EARLY_MS;
  const close = answer => {
    if (p.closed) return;
    p.closed = true;
    if (app.prompt === p) app.prompt = null;
    app._revealed = false;
    if (answer) resolve(answer);
    app.render();
  };
  const refuse = said => {
    if (!said) app.declined = app.turnStart; // the turn ends here, without its summary line
    plans.set(o.toolUseID, { ...plans.get(o.toolUseID), plan: p.plan });
    close({ behavior: 'deny', message: REJECTED + (said ? ` To tell you how to proceed, the user said:\n${said}` : STOP), interrupt: !said });
  };
  const approve = ([mode, , clear]) => {
    if (!mode) return refuse();
    const said = p.field.text.trim();
    if (clear) { close(); return app.implementPlan(p.plan, mode, said); }
    // Before the answer, so that Claude reads it beside the tool's result, in the same request.
    if (said) { app.engine.send(said); plans.set(o.toolUseID, { ...plans.get(o.toolUseID), said }); }
    app.permissionMode = mode;
    close({ behavior: 'allow', updatedInput: p.edited ? { ...input, plan: p.plan } : input, updatedPermissions: [{ type: 'setMode', mode, destination: 'session' }] });
  };
  const choose = i => (i < options.length ? approve(options[i]) : p.field.blank ? refuse() : refuse(p.field.text.trim()));
  const edit = () => {
    if (!p.file) return;
    const { cmd, args } = editorCommand();
    app.handOver(cmd, [...args, p.file]);
    try {
      const now = fs.readFileSync(p.file, 'utf8');
      if (now !== p.plan) { p.plan = now; p.edited = true; }
      p.saved = Date.now() + SAVED_MS; later(SAVED_MS);
    } catch {}
  };
  const scroll = n => { p.top = Math.max(0, Math.min(p.most || 0, p.top + n)); };

  p.onKey = k => {
    const now = Date.now(), ctrl = c => k.ctrl && k.name === c, quit = ['c', 'd'].find(ctrl);
    const armed = now < (p.armed || 0) && p.again === quit, text = typing() && p.field.text;
    p.armed = 0;
    if (k.name === 'escape') return refuse();
    // Pasted before any other key it was meant for the input: a draft, and the prompt waits.
    if (k.paste !== undefined && !p.used && !bare) { app.editor.key(k); p.held = true; p.free = 0; return; }
    // So was text of more than one word that is read at once; other such text is for Claude,
    // and a number of several digits is nothing. None of it picks an option.
    const run = typing() ? '' : k.burst?.text.trim() || '';
    if (/\s/.test(run) && !p.used && !bare) { app.editor.key(k); p.held = true; p.free = 0; return; }
    p.used = true;
    if (run) {
      if (!bare && !/^\d+$/.test(run)) { p.sel = last; p.field.key(k); }
      return;
    }
    if (quit === 'c' || (quit && !text)) {
      if (armed) return refuse();
      p.armed = now + REARM_MS; p.again = quit; p.cleared = !!text;
      if (text) p.field.set('');
      return later(REARM_MS);
    }
    if (ctrl('o')) { app.transcriptMode = true; app.scroll = p.sel = p.top = 0; return; }
    if (k.name === 'up' || ctrl('p')) { p.sel = Math.max(0, p.sel - 1); return; }
    if (k.name === 'down' || ctrl('n')) { p.sel = Math.min(last, p.sel + 1); return; }
    if (k.name === 'return' && !k.shift && !k.meta) return early() || (typing() && p.field.newline()) ? undefined : choose(p.sel);
    if (bare) { if (!early() && /^[12]$/.test(k.seq || '')) choose(Number(k.seq) - 1); return; }
    if (k.name === 'tab') return k.shift && !early() ? approve(options[0]) : undefined;
    if (ctrl('g')) return edit();
    const half = Math.max(1, Math.floor((p.view || 2) / 2));
    if (!k.ctrl && !k.meta && (k.name === 'pageup' || k.name === 'pagedown')) {
      if (p.most) scroll(k.name === 'pageup' ? -half : half);
      else p.sel = k.name === 'pageup' ? 0 : last; // nothing to scroll: they are the options'
      return;
    }
    if (ctrl('home') || ctrl('end')) return scroll(k.name === 'home' ? -Infinity : Infinity);
    if (typing()) return p.field.key(k);
    const n = /^[1-9]$/.test(k.seq || '') ? Number(k.seq) - 1 : -1;
    if (n >= 0 && n <= last) { if (n === last) p.sel = last; else if (!early()) choose(n); return; }
    if (TextField.types(k)) { p.sel = last; p.field.key(k); }
  };
  // The wheel over the plan; a click on an option; the option under the mouse is lit.
  p.onMouse = m => {
    const y = m.y - p.offset;
    if (m.b & 64) {
      if (m.b & 2 || bare || y < 1 || y > p.view) return;
      const up = !(m.b & 1);
      return scroll(app.wheel.rows(up ? 1 : -1) * (up ? -1 : 1));
    }
    const hit = p.hits.find(h => y === h.row && m.x >= h.x0 && m.x <= h.x1)?.i ?? null;
    if (m.b & 32) { p.hover = hit; return; }
    if (m.b !== 0) return;
    if (!m.up) p.pressed = hit;
    else if (hit !== null && p.pressed === hit) { p.pressed = null; if (!bare && hit === last) p.sel = last; else choose(hit); }
  };

  // Rows of the options, and where they are (p.hits, rows counted from the bar, which is 0).
  function optionRows(cols, at, from, to) {
    const w = cols - 8, blocks = [];
    for (let i = from; i < to; i++) {
      const on = p.sel === i, no = dim(`${i + 1}. `);
      const text = !bare && i === last ? p.field.rows(w - 1, on)
        : wrap(options[i][1], w).map(l => (on ? sel(l.replace('\x1b[22m', `\x1b[0m\x1b[38;5;${C.select}m`)) : l.replace('\x1b[22m', '\x1b[0m')));
      const lead = on ? sel('❯') : i === from && from > 0 ? dim('↑') : i === to - 1 && to < count ? dim('↓') : ' ';
      blocks.push(text.map((l, j) => (j ? '     ' : lead + ' ' + no) + l));
    }
    const hint = '     ' + dim('shift+tab to approve with this feedback');
    const wide = Math.min(cols - 6, Math.max(...blocks.flat().map(width), bare ? 0 : width(hint)));
    const out = [];
    blocks.forEach((ls, b) => ls.forEach(l => {
      p.hits.push({ row: at + out.length, x0: 4, x1: 3 + wide, i: from + b });
      out.push('   ' + (p.hover === from + b ? bg(C.userBg, padEnd(l, wide).replace(/\x1b\[0m/g, `\x1b[0m\x1b[48;5;${C.userBg}m`)) : l));
    }));
    if (!bare && to === count) out.push('   ' + hint);
    return out;
  }
  function hintRows(cols) {
    if (!p.cleared && Date.now() < p.armed) return ['   ' + dim(`ctrl+${p.again} again to cancel`)];
    if (bare) return ['   ' + dim('enter to confirm · esc to cancel')];
    const w = cols - 6, saved = Date.now() < (p.saved || 0) ? '✔ plan saved' : '';
    const parts = [`ctrl+g to edit in ${editorCommand().name}`, saved, 'esc to cancel'].filter(Boolean);
    const room = w - parts.reduce((n, t) => n + width(t) + 3, 0);
    if (p.file) parts.splice(1, 0, shortPath(homely(p.file), Math.max(12, room)));
    return wrap(parts.join(' · '), w).map(l => '   ' + dim(l.replace(saved || '\0', `\x1b[38;5;${C.green}m${saved}\x1b[38;5;${C.dim}m`)));
  }
  p.render = cols => {
    if (waiting()) {
      if (p.free) later(p.free - Date.now());
      return p.free ? [app.drafts?.line(cols) || '', '  ' + dim('Waiting for permission…')]
        : [...wrap('Claude has a question for you. It shows once you send or clear what you\'re typing.', cols).map(dim), app.drafts?.line(cols) || ''];
    }
    if (!p.seen) { p.seen = Date.now(); app.scroll = 0; }
    p.hits = []; p.inner = null;
    const bar = sel('▔'.repeat(cols)), title = t => '   ' + bold(sel(t));
    if (bare) {
      const head = [bar, title('Exit plan mode?'), '', '   Claude wants to exit plan mode', ''], opts = optionRows(cols, head.length, 0, count);
      const out = [...head, ...opts, '', ...hintRows(cols)];
      p.offset = (p.rows || out.length) - out.length + 1;
      return out;
    }
    // Two rows of the chat stay above it. Inline there is no screen to fill.
    const rows = p.rows || 24, roomy = rows >= ROOMY, edge = '  ' + fg(EDGE, '╌'.repeat(Math.max(0, cols - 4)));
    const text = [title('Ready to code?'), ...(roomy ? ['   ' + dim('Here is Claude\'s plan:'), ''] : []), edge,
      ...md(p.plan, cols - 6).map(l => (l ? '   ' + l : '')), edge, ''];
    const hint = hintRows(cols), above = roomy ? 3 : 2; // the line, the question, a blank row
    let from = 0, to = count, opts, view;
    for (;;) {
      p.hits = []; opts = optionRows(cols, 0, from, to);
      view = rows - 3 - above - opts.length - 1 - hint.length;
      if (view >= 3 || to - from <= 1) break;
      if (to - 1 > p.sel) to--; else from++;
    }
    view = Math.max(1, app.fullscreen ? view : Math.min(view, text.length));
    p.view = view; p.most = Math.max(0, text.length - view); scroll(0);
    const shown = text.slice(p.top, p.top + view);
    while (shown.length < view) shown.push('');
    const mark = (i, c) => { shown[i] = padEnd(truncate(shown[i], cols - 2, ''), cols - 2) + NOSEL(' ' + dim(c)); };
    if (p.top > 0) mark(0, '↑');
    // On a low screen the edge and the blank row under the plan do not count as more.
    if (p.top + (roomy ? 0 : 2) < p.most) mark(view - 1, '↓');
    for (const h of p.hits) h.row += 1 + view + above;
    const top = p.top;
    p.inner = { from: 1, to: view, top, line: i => marking(() => sided(text[top + i - 1] || '  ', cols)), by: scroll }; // for select.js
    const out = [bar, ...shown, '  ' + sel('─'.repeat(Math.max(0, cols - 4))), '   Would you like to proceed?', ...(roomy ? [''] : []), ...opts, '', ...hint];
    p.offset = rows - out.length + 1;
    return out.map(l => sided(l || '  ', cols));
  };
  p.opened = () => { p.held = !!app.editor.text; p.free = p.seen = 0; };
  o.signal?.addEventListener?.('abort', () => { p.closed = true; });
  app.ask(p, o.signal);
}

// ---- in the chat
// Each call's plan by its id: a refused call's result does not repeat it.
const plans = new Map();
export const isPlanExit = b => b?.type === 'tool_use' && b.name === 'ExitPlanMode';
export function rememberPlan(b) { if (!plans.has(b.id)) plans.set(b.id, { plan: String(b.input?.plan || '') }); }
// What was typed with an approval, shown under the plan: ours, which `content` does not
// have, or the text Claude Code itself puts beside the result.
export function saidWith(id, content) {
  const call = plans.get(id), said = call?.said;
  if (said) call.said = null;
  return said || content.filter(b => b.type === 'text' && !b.text.startsWith('<system-reminder>')).map(b => b.text).join('\n').trim();
}

// Writing the plan's file, whichever tool did it, is "Updated plan".
export function isPlanFile(b) {
  const f = b?.input?.file_path;
  return ['Write', 'Edit', 'MultiEdit'].includes(b?.name) && typeof f === 'string' && f.endsWith('.md') && path.dirname(f) === path.join(configDir(), 'plans');
}
export const planTitle = () => ['', fg(C.green, '●') + ' ' + bold('Updated plan')];
export const planPreview = () => [dim('  ⎿ \u00a0/plan to preview')];

export function planBox(plan, cols, title) {
  const body = plan.trim() ? md(plan, Math.max(1, cols - 4)) : ['No plan found'];
  const text = title ? [bold(fg(MARK, title)), '', ...body] : body;
  // A row broken at a space counts that space, when there is room for it.
  const max = cols - 4, whole = new Set(plan.trim() ? md(plan, 9999) : text);
  const w = Math.max(title ? 0 : 19, ...text.map((l, i) => Math.min(Math.max(max, width(l)), width(l) + (i < text.length - body.length || whole.has(l) ? 0 : 1)))), side = fg(MARK, '│');
  return [fg(MARK, '╭' + '─'.repeat(w + 2) + '╮'), ...text.map(l => `${side} ${l}${FRAME()}${' '.repeat(Math.max(0, w - width(l)))} ${side}`), fg(MARK, '╰' + '─'.repeat(w + 2) + '╯')];
}
// The rows for a result of ExitPlanMode, as a function of the width; null when it is another
// tool's, or an error of the call itself. `result`: Claude Code's { plan, filePath }.
export function planLines(block, result) {
  const call = plans.get(block.tool_use_id);
  if (!call) return null;
  if (block.is_error) {
    if (!readResult(block).stopped) return null;
    return cols => [dim('  ⎿ \u00a0Rejected Claude\'s plan:'), ...planBox(call.plan, cols - 5).map(l => '     ' + l)];
  }
  const plan = String(result?.plan ?? call.plan), file = result?.filePath;
  const title = t => ['', fg(MARK, '●') + ' ' + t];
  if (!plan.trim()) return () => title('Exited plan mode');
  return cols => [...title('Approved Claude\'s plan'),
    ...(file ? wrap(`Plan saved to: ${homely(file)} · /plan to edit`, cols - 5).map((l, i) => (i ? '     ' : dim('  ⎿ \u00a0')) + dim(l)) : []),
    ...md(plan, cols - 5).map(l => (l ? '     ' + l : ''))];
}

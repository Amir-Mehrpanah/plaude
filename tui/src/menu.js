// The menus over the input: commands after "/", their values, files and agents after "@".
// As Claude Code 2.1.354 was seen to show them in a private tmux (test/menu.test.js); the
// commands and their texts are in src/commandlist.js, the ranking in src/fuzzy.js.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { C, fg, width, truncate, wrap, padEnd } from './ansi.js';
import { loadSettings } from './settings.js';
import { search } from './fuzzy.js';
import { commandList, rank, recent, values, isKnown, meant } from './commandlist.js';

const NAME = /^[a-zA-Z0-9][\w:-]*$/; // of a command; "/a.b" and "/usr/bin" are text
const NONE = { items: [] };

export class Menu {
  constructor(app, local) {
    this.app = app; this.local = local; this.engine = [];
    this.loaded = false; this.ready = null; // resolves once the engine has named its commands
    this.files = null; // { q, list }: the engine's last answer about "@q"
    this.closed = null; // the text Escape, or a key that only moved the cursor, closed it on
    this.at = null; this.key = null; this.held = null;
    this.show([]);
  }
  show(engine) { this.engine = engine; this.app.commands = commandList(this.local, engine); this.built = null; }
  load(q) {
    const ask = q.supportedCommands?.();
    this.loaded = false;
    this.ready = ask ? ask.then(cmds => { this.show(cmds); this.loaded = true; }).catch(() => {}) : null;
    this.q = q; this.files = null; this.asking = false;
  }
  changed(cmds) { this.show(cmds); this.loaded = true; this.app.render(); }

  // ---- what is offered for the text up to the cursor:
  // { items, pick: whether the first is selected, limit, none: said when there is nothing }
  state() { const e = this.app.editor; return e.pos + '\0' + e.text; }
  list() {
    const { app } = this, e = app.editor, key = this.state();
    if (this.closed !== key) this.closed = null;
    if (this.key !== key) { this.key = key; this.held = this.built = null; this.at = null; }
    if (app.focus !== 'input' || app.prompt || app.search || app.transcriptMode || this.closed) return NONE;
    if (this.built) return this.built;
    const made = this.make(e.text.slice(0, e.pos), e.text.slice(e.pos));
    this.built = { limit: 5, ...made };
    this.at ??= made.pick && made.items.length ? 0 : -1;
    this.at = Math.min(this.at, made.items.length - 1);
    return this.built;
  }
  make(text, rest) {
    let m = /^\/(\S*)$/.exec(text + rest);
    if (m && text) return NAME.test(m[1] || 'a') ? this.commands(m[1].toLowerCase(), m[1]) : NONE;
    m = /^(\/\S+) +(.*)$/.exec(text);
    if (m && !rest) {
      const c = this.command(m[1]), v = c && values(c.name, m[2], this.app);
      if (v?.items.length) {
        const items = v.items.filter(([t]) => t.startsWith(v.typed) && t !== v.typed);
        if (items.length) return { limit: v.limit, q: v.typed, pick: v.pick && !!v.typed, items: items.map(([t, d]) => ({ kind: 'value', label: t, description: d, from: text.length - v.typed.length })) };
      }
    }
    m = /(?:^|\s)@(?:"([^"]*)|([^\s"]*))$/.exec(text);
    if (m) return this.mentions(m[1] ?? m[2], text.length - (m[1] === undefined ? m[2].length + 1 : m[1].length + 2));
    this.files = null; // asked anew next time: there may be other files then
    m = /\s\/([a-zA-Z0-9][\w:-]*)$/.exec(text);
    if (!m) return NONE;
    const q = m[1].toLowerCase();
    return { q, items: this.found(q).filter(c => c.name.slice(1).toLowerCase().startsWith(q)).map(c => ({ ...this.row(c, ''), from: text.length - m[1].length - 1 })) };
  }
  command(name) { return this.app.commands.find(c => c.name === name || c.aliases.includes(name.slice(1))); }
  row(c, q) {
    const alias = q && c.aliases.find(a => a.startsWith(q));
    return { kind: 'command', name: c.name, label: c.name + (alias ? ` (${alias})` : ''), description: c.name === '/model' ? `Switch model (currently ${this.app.modelName || this.app.model})` : c.description, from: 0 };
  }
  found(q) {
    const words = c => c.find.slice(0, 250).split(' ').map(w => w.toLowerCase().replace(/[^a-z0-9]/g, '')).filter(Boolean);
    const parts = c => { const p = c.name.slice(1).split(/[:_-]/).filter(Boolean); return p.length > 1 ? p : []; };
    return search(q, this.app.commands, [[3, c => c.name.slice(1)], [2, parts], [2, c => c.aliases], [0.5, words, true]])
      .map(x => ({ ...x, at: rank(x.item, q) })).sort((a, b) => a.at[0] - b.at[0] || a.at[1] - b.at[1] || a.score - b.score).map(x => x.item);
  }
  commands(q, typed) {
    const list = q ? this.found(q) : recent(this.app.commands);
    if (!list.length) return { items: [], none: this.loaded ? `No commands match "/${typed}"` : '' };
    // One that only the engine knows (/plugin) is not taken for the start of another.
    const at = q ? rank(list[0], q)[0] : 0, pick = at < 2 || (at < 4 && !isKnown([], this.engine, q));
    return { q, items: list.map(c => this.row(c, q)), pick };
  }

  // ---- "@": files and folders as the engine ranks them, among them the agents; a path that
  // starts at /, ~/, ./ or ../ is read here.
  mentions(q, from) {
    if (/^(~|\.{1,2})?\//.test(q)) {
      const items = listPath(q, this.app.cwd).map(p => ({ kind: 'path', label: p, from }));
      if (items.length) return { items, pick: true };
    }
    if (/^agent-/.test(q)) return NONE;
    this.ask(q);
    const files = this.files?.list || [], agents = (this.app.agentTypes || []).map(a => ({ name: a.name, label: `* ${a.name} (agent)`, description: truncate((a.description || '').replace(/\s+/g, ' '), 60).replace(/\x1b\[0m$/, '') }));
    const rows = files.map((f, i) => ({ score: q ? i / files.length : 0, item: { kind: 'file', path: f, label: '+ ' + f } }));
    const found = q ? search(q, agents, [[3, a => a.name], [2, a => `${a.name} (agent)`]]) : agents.map(item => ({ item, score: 1 }));
    for (const { item, score } of found) rows.push({ score, item: { ...item, kind: 'agent' } });
    return { items: rows.sort((a, b) => a.score - b.score).slice(0, 15).map(r => ({ ...r.item, from })) };
  }
  // One question at a time; the list before stays until the answer is there.
  ask(q) {
    this.want = q;
    if (this.asking || this.files?.q === q || !this.q?.request) return;
    this.asking = true;
    const { q: engine } = this, done = list => {
      if (this.q !== engine) return;
      this.asking = false; this.files = { q, list }; this.built = null;
      if (this.want !== q) this.ask(this.want);
      this.app.render();
    };
    // `request` is not among the SDK's public methods, but the question is (SDKControlFileSuggestionsRequest).
    Promise.resolve(this.q.request({ subtype: 'file_suggestions', query: q })).then(r => done((r?.response?.suggestions || []).map(s => s.path)), () => done([]));
  }

  // ---- drawing: the rows over the input, and which item each is
  rows(cols) {
    const l = this.list(); this.drawn = [];
    if (!l.items.length) return l.none ? [fg(C.dim, '  ' + truncate(l.none, cols - 4))] : [];
    const files = ['file', 'agent', 'path'].includes(l.items[0].kind), all = l.items[0].kind === 'command' ? this.app.commands.map(c => c.name) : l.items.filter(i => i.description || !files).map(i => i.label);
    const col = Math.min(Math.max(0, ...all.map(width)) + 3, Math.floor(cols * (files ? 0.5 : 0.4)));
    const lay = l.items.map(it => {
      if (files) return [truncate(it.description ? padEnd(it.label, Math.max(col, width(it.label) + 3)) + it.description : it.label, cols - 6)];
      const tag = /^\[[^\]]*\] /.exec(it.description || '')?.[0] || '', room = Math.max(8, cols - 6 - col - tag.length);
      const text = wrap((it.description || '').slice(tag.length), room);
      if (text.length > 2) { text[1] = truncate(`${text[1]} ${text[2]}`, room); text.length = 2; }
      return text.map((t, i) => (i ? ' '.repeat(col + tag.length) : padEnd(truncate(it.label, col - 1), col) + tag) + t);
    });
    const [from, to] = this.held || this.window(lay.map(r => r.length), l.limit), out = [];
    this.range = [from, to];
    for (let i = from; i < to; i++) {
      const on = i === this.at, q = files ? '' : l.q, name = l.items[i].label.length;
      lay[i].forEach((row, n) => {
        const text = row.trimEnd();
        out.push('  ' + fg(on ? C.select : C.dim, (on && !n ? '❯ ' : '  ') + (n ? text : strong(text.slice(0, name), q, on) + strong(text.slice(name), q, on))));
        this.drawn.push(i);
      });
    }
    return out;
  }
  // Five items around the selected one, less those that make it more than `limit` rows.
  window(heights, limit) {
    const at = Math.max(0, this.at);
    let from = Math.max(0, Math.min(at - Math.floor(limit / 2), heights.length - limit)), to = Math.min(heights.length, from + limit);
    const sum = (a, b) => heights.slice(a, b).reduce((n, h) => n + h, 0);
    while (sum(from, to) > limit && to - from > 1) if (sum(from, at) > sum(at + 1, to) || to === at + 1) from++; else to--;
    return [from, to];
  }
  // The arguments a command takes, behind it while none is typed.
  hint() {
    const e = this.app.editor, m = /^(\/\S+) $/.exec(e.text);
    return (m && e.pos === e.text.length && this.command(m[1])?.hint) || '';
  }

  // ---- keys and the mouse. True if the key is dealt with.
  handles(k) {
    const { items } = this.list(), n = items.length;
    this.open = n > 0;
    if (!n || k.paste !== undefined) return false;
    const plain = !k.shift && !k.meta, up = plain && (k.ctrl ? k.name === 'p' : k.name === 'up'), down = plain && (k.ctrl ? k.name === 'n' : k.name === 'down');
    if (up || down) { this.held = null; this.at = up ? (this.at <= 0 ? n : this.at) - 1 : (this.at + 1) % n; return true; }
    if (!plain || k.ctrl) return false;
    if (k.name === 'escape') { this.closed = this.state(); return true; }
    if (k.name === 'tab') { this.take(items[Math.max(0, this.at)]); return true; }
    if (k.name !== 'return' || this.at < 0) return false;
    this.take(items[this.at], true);
    return true;
  }
  // The key went to the editor: a menu opens by typing, not when the cursor moves onto a
  // word or a prompt comes back from the history.
  after(was) { const e = this.app.editor; if (e.browsingHistory() || (e.text === was && !this.open)) this.closed = this.state(); }
  take(it, enter = false) {
    const { app } = this, e = app.editor, rest = it.kind === 'command' && it.from === 0 ? '' : e.text.slice(e.pos), gap = /^\s/.test(rest) ? '' : ' ';
    const put = t => { const text = e.text.slice(0, it.from) + t; e.put({ text: text + rest, pos: text.length }); };
    if (it.kind === 'command') {
      const whole = it.from === 0;
      put(it.name + (whole && enter ? '' : gap));
      if (whole && enter) this.send();
    } else if (it.kind === 'value') {
      const open = /=$/.test(it.label) || it.label.startsWith('--');
      put(it.label + (it.label.startsWith('--') ? gap : ''));
      if (!open) { this.closed = this.state(); if (enter) this.send(); }
    } else if (it.kind === 'agent') put(`@"${it.name} (agent)"${gap}`);
    else {
      const p = it.path ?? it.label, on = it.kind === 'path' && p.endsWith('/');
      put(/\s/.test(p) ? (on ? `@"${p}` : `@"${p}"${gap}`) : `@${p}${on ? '' : gap}`);
    }
  }
  send() {
    const { app } = this;
    if (app.viewing !== 'main') app.view('main');
    app.submit(); app.drafts.sent();
  }
  // The pointer selects the item under it, a click puts it into the input.
  mouse(m) {
    const { at, top } = this.app.footAt || {}, i = at?.menu === undefined || this.app.prompt || m.b & 64 ? undefined : this.drawn?.[m.y - top - at.menu];
    const item = i === undefined ? null : this.list().items[i];
    if (m.b & 32) {
      if (!item) return false;
      this.app.pointer = null;
      if (this.at !== i) { this.held = this.range; this.at = i; this.app.render(); }
      return true;
    }
    const pressed = this.pressed; this.pressed = null;
    if (m.b & 3 || !item) return false;
    if (!m.up) this.pressed = item;
    else if (pressed === item) { this.take(item); this.app.render(); }
    return true;
  }

  // ---- a "/name" that is no command is answered here, not sent to Claude. True if it was,
  // or if it waits until the commands are known. While Claude works it is queued instead
  // (src/queue.js) and answered in its turn.
  unknown(text) {
    const m = /^\/(\S+)(?:\s+([\s\S]*))?$/.exec(text.trim());
    return m && NAME.test(m[1]) && this.ready && !isKnown(this.app.commands, this.engine, m[1]) ? m : null;
  }
  refuse(text) {
    const { app } = this;
    if (!this.unknown(text)) return false;
    if (!this.loaded) {
      const was = app.editor.text, { ready } = this;
      if (this.waiting === ready) return false; // the list never came: the engine is asked
      ready.then(() => { this.waiting = this.loaded ? null : ready; if (app.editor.text === was) { app.submit(); app.drafts.sent(); app.render(); } });
      return true;
    }
    if (app.busy) return false;
    app.editor.commit(); app.scroll = 0;
    this.answer(text);
    return true;
  }
  answer(text) {
    const { app } = this, m = this.unknown(text);
    if (!m) return;
    const off = loadSettings(app.cwd).skillOverrides?.[m[1]] === 'off', like = !off && meant(app.commands, m[1]);
    const said = [off ? `Skill "${m[1]}" is disabled via skillOverrides. Re-enable it in /skills or remove the override from your settings to run it.`
      : `Unknown command: /${m[1]}${like ? `. Did you mean /${like}?` : ''}`, ...(m[2] ? [`Args from ${off ? 'disabled' : 'unknown'} skill: ${m[2]}`] : [])];
    for (const t of said) app.push({ render: cols => ['', ...wrap(t, cols - 4).map((l, i) => (i ? '  ' : fg(C.yellow, '∷') + ' ') + `\x1b[3m${fg(C.dim, l)}\x1b[0m`)] });
    if (app.tabs.sel) app.workflows.notice(said[0]); // a thread's chat shows the transcript only
  }
}

// `q` bold where it is first found in `text`.
function strong(text, q, on) {
  const i = q ? text.toLowerCase().indexOf(q.toLowerCase()) : -1;
  if (i < 0) return text;
  return `${text.slice(0, i)}\x1b[1m${on ? '' : '\x1b[39m'}${text.slice(i, i + q.length)}\x1b[0m\x1b[38;5;${on ? C.select : C.dim}m${text.slice(i + q.length)}`;
}

// What the folder part of `q` has that starts with the rest: folders first. Hidden names
// only for a rest that starts with a dot.
function listPath(q, cwd) {
  const cut = q.lastIndexOf('/') + 1, dir = q.slice(0, cut), part = q.slice(cut).toLowerCase();
  const full = path.resolve(cwd, dir.replace(/^~(?=\/)/, os.homedir()));
  let names = [];
  try { names = fs.readdirSync(full, { withFileTypes: true }); } catch { return []; }
  const isDir = d => { try { return d.isDirectory() || (d.isSymbolicLink() && fs.statSync(path.join(full, d.name)).isDirectory()); } catch { return false; } };
  return names.filter(d => d.name.toLowerCase().startsWith(part) && (part || d.name[0] !== '.')).map(d => [isDir(d), d.name])
    .sort((a, b) => b[0] - a[0] || a[1].localeCompare(b[1])).slice(0, 100).map(([d, n]) => dir + n + (d ? '/' : ''));
}

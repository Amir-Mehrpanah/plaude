// Prompts sent while Claude works, as Claude Code 2.1.354 was seen to treat them in a private
// tmux on the fake API (test/inputbox.test.js): they stand under the chat until Claude reads
// them, Up takes them back into the input, ctrl+x ctrl+s stops the turn to send them now.
//
// The engine has a queue of its own, which gives them to the model between two tool calls or
// all together after the turn. So they go to it at once, each under a uuid: a
// `command_lifecycle` message says when one is read, and cancelAsyncMessage takes one back.
// Only what the tui does itself, `!` commands, /clear and /resume, waits here, and whatever
// comes after one. So does a /name that is no command, but what comes after it goes on.
import { randomUUID } from 'node:crypto';
import { C, fg, bg, wrap, width } from './ansi.js';
import { promptHash } from './route.js';
import { tagged, untagged } from './pastes.js';
import { readJsonl, transcriptPath } from './settings.js';

const LATE_MS = 3000; // an engine that has not taken a prompt by then does not give it back
const SWITCH = ['/clear', '/resume']; // to another conversation, once what stands before is read
const ours = x => ['bash', 'switch', 'unknown'].includes(x.kind);
const textBlock = text => ({ type: 'text', text });
const imageBlock = i => ({ type: 'image', source: { type: 'base64', media_type: i.mime, data: i.data } });

// What the input holds, made ready to send. raw: with its chips; items: what is behind
// them; shown: as the chat shows it; text: as the model reads it.
export function prepare(editor, tab = 0) {
  const raw = editor.text, p = editor.pastes, items = p.of(raw);
  const plain = p.written(raw).trimEnd(), text = p.written(raw.trimEnd(), tagged);
  const kind = plain.trimStart()[0] === '!' ? 'bash' : SWITCH.includes(plain.trim()) ? 'switch' : plain.trimStart()[0] === '/' ? 'slash' : 'prompt';
  return { raw, items, kind, tab, text, shown: kind === 'bash' ? plain : untagged(text),
    images: Object.entries(items).filter(([, x]) => x.type === 'image').map(([id, x]) => ({ id, ...x })) };
}
// Its message: a string, or blocks when there are images or `blocks` is asked for.
export function content(p, context = '', blocks = false) {
  const text = context ? context + '\n' + p.text : p.text;
  return p.images.length || blocks ? [textBlock(text), ...p.images.map(imageBlock)] : text;
}
// Several as one message, parted as the engine does it.
const joined = all => all.map(c => (typeof c === 'string' ? [textBlock(c)] : c)).flatMap((c, i) => c.map((b, j) => (b.type === 'text' && i < all.length - 1 && !c.slice(j + 1).some(x => x.type === 'text') ? { ...b, text: b.text + '\n' } : b)));

export class PromptQueue {
  constructor(app) { this.app = app; this.items = []; this.taking = null; this.shell = null; this.marked = new Set(); }
  // Those the user typed; the tui's own (/workflows) are not shown and not taken back.
  get typed() { return this.items.filter(x => !x.silent); }
  get asked() { return this.items.filter(x => x.kind !== 'unknown'); }
  add(item) { this.items.push(item); this.give(); this.app.render(); }
  // The engine these were given to is gone: they are nobody's, and Up takes them back.
  stranded() { for (const x of this.items) x.uuid = null; }
  // Closes the engine for another conversation. It lives on for a moment and would send a last
  // request, with the prompts queued there: those are taken back and its turn is stopped.
  leave() {
    const { engine, busy } = this.app;
    if (!engine.ended) {
      for (const u of new Set(this.items.map(x => x.uuid).filter(Boolean))) engine.q.cancelAsyncMessage(u).catch(() => {});
      if (busy) engine.q.interrupt().catch(() => {});
    }
    engine.close();
  }
  // Another conversation is open: what was not read yet is read there, but for
  // the tui's own, and on main: the threads were those of the other one.
  moved() { this.stranded(); this.items = this.typed; for (const x of this.items) x.tab = 0; this.go(); }
  go() { this.shell = null; this.next(); this.give(); this.app.render(); }
  // To the engine, up to the first that is the tui's to do.
  give() {
    if (this.shell || this.app.engine.ended) return;
    for (const x of this.items) {
      if (x.kind === 'unknown') continue; // a /name that is no command: nothing waits for it
      if (ours(x)) break;
      if (x.uuid) continue;
      x.uuid = randomUUID();
      x.there = new Promise(yes => { x.arrived = yes; });
      x.content ??= x.kind === 'slash' && !x.images.length ? x.text : content(x, this.app.shellContext(), true);
      this.app.engine.send(x.content, { ...x.extra, uuid: x.uuid });
    }
    this.mark();
  }
  // The tab each was typed on, under the hash the hook will see: its own when it is read
  // between two tool calls, that of all of them together when they start a turn (route.js).
  mark() {
    const { route, opts } = this.app, run = [];
    route.forget(this.marked); this.marked = new Set();
    for (const x of this.asked) { if (x.kind !== 'prompt' || !x.uuid) break; run.push(x); }
    const last = run.findLast(x => x.tab);
    if (!last) return;
    const put = (c, tab) => { const h = promptHash(c); this.marked.add(h); route.submitted(tab, h); opts.selSignal?.mark?.(h, tab); };
    for (const x of run) if (x.tab) put(x.content, x.tab);
    if (run.length > 1) put(joined(run.map(x => x.content)), last.tab);
  }
  // command_lifecycle: the engine has begun to read one.
  lifecycle(m) {
    const mine = this.items.filter(x => x.uuid === m.command_uuid);
    for (const x of mine) x.arrived?.(true);
    if (!mine.length || m.state !== 'started') return;
    this.items = this.items.filter(x => !mine.includes(x));
    this.marked = new Set(); // read now: these wait for the sort as any other prompt does
    this.app.workflows.turn();
    if (!this.app.busy) this.app.messageTurn(mine[0].extra);
    for (const x of mine) if (!x.silent) this.app.typed(x);
  }
  // The turn is over: a `!` command, /clear or /resume that is next runs, and what waited behind it goes on.
  next() {
    const x = this.items[0];
    if (this.shell || this.app.busy || !x || !ours(x)) return;
    this.items.shift();
    this.app.editor.remember(x.raw, x.items);
    if (x.kind === 'unknown') { this.app.menu.answer(x.raw); return this.go(); }
    if (x.kind === 'switch') {
      if (x.shown.trim() === '/clear') return this.app.newSession();
      this.shell = 'picker';
      return this.app.resumePicker(() => this.go());
    }
    const run = this.shell = this.app.runBash(x.shown.trim().slice(1).trim()).then(() => {
      if (this.shell !== run) return; // another conversation by now
      this.go();
    });
  }
  // Takes `items` back from the engine; those it has begun to read stay. One must have got
  // there first: taken back before that, it would neither be read nor come back. Keys wait
  // meanwhile (App.onKey), so that none falls between the queue and the input.
  async takeBack(items) {
    const late = new Promise(no => { setTimeout(no, LATE_MS, false).unref?.(); });
    const got = await Promise.all(items.map(async x => !x.uuid || (await Promise.race([x.there, late]) && this.app.engine.q.cancelAsyncMessage(x.uuid).catch(() => false))));
    const back = items.filter((x, i) => got[i] && this.items.includes(x));
    this.items = this.items.filter(x => !back.includes(x));
    for (const x of back) x.uuid = null;
    return back;
  }
  holding(work) {
    this.taking = [];
    const done = () => { const keys = this.taking; this.taking = null; for (const k of keys) this.app.onKey(k); this.app.render(); };
    return this.work = work().then(done, done);
  }
  // A /compact that Escape took back leaves the conversation too, as any prompt does
  // (App.interrupt), but only once its turn is over (`stopped`). Then the note goes that the
  // engine puts in front of it, whose uuid is only in the transcript: the engine takes back
  // no other than the last. What was sent meanwhile would go as well, so the keys wait.
  forget(sent) {
    const { app } = this, { engine } = app;
    const rewind = async uuid => {
      const r = await engine.q.request({ subtype: 'rewind_conversation', target_message_uuid: uuid }).catch(() => null);
      return !!(r?.response ?? r)?.rewound;
    };
    this.holding(async () => {
      await Promise.race([new Promise(yes => { this.stopped = yes; }), new Promise(no => { setTimeout(no, LATE_MS).unref?.(); })]);
      this.stopped = null;
      for (let i = 0, gone = false; engine.q.request && app.engine === engine && !app.busy && i < 10; i++) {
        gone ||= await rewind(sent);
        const all = gone ? readJsonl(transcriptPath(app.cwd, app.sessionId)) : [], entry = all.findLast(e => e.uuid === sent);
        if (entry) {
          const note = all.findLast(e => e.uuid === entry.parentUuid && String(e.message?.content).startsWith('<local-command-caveat>'));
          if (!note || await rewind(note.uuid)) return;
        }
        await new Promise(yes => { setTimeout(yes, 50); }); // still ending the turn, or writing the transcript
      }
    });
  }
  // Up on the first row. `!` commands only when there is nothing else, and what stands
  // before a /command with arguments only when that is the last.
  recall() {
    const mine = this.typed.filter(x => x.kind !== 'bash'), pick = mine.length ? [] : this.typed;
    for (const x of mine.reverse()) {
      if (pick.length && ['slash', 'unknown'].includes(x.kind) && /\s/.test(x.raw.trim())) break;
      pick.unshift(x);
    }
    if (!pick.length) return false;
    this.holding(async () => {
      const back = await this.takeBack(pick), e = this.app.editor;
      this.mark();
      if (!back.length) return;
      const text = [...back.map(x => e.pastes.adopt(x.raw, x.items)), ...(e.text ? [e.text] : [])].join('\n');
      e.put({ text, pos: text.length });
    });
    return true;
  }
  // ctrl+x ctrl+s: the turn stops and what waits is read, together as after a turn.
  sendNow() {
    if (this.app.engine.ended) return;
    const run = [];
    for (const x of this.asked) { if (x.kind !== 'prompt' || x.silent) break; run.push(x); }
    if (!run.length && this.items.length && !ours(this.items[0])) run.push(this.items[0]);
    if (!run.length) return void (this.items.length && this.app.engine.q.interrupt().catch(() => {}));
    this.holding(async () => {
      const back = await this.takeBack(run);
      if (!back.length) return;
      const uuid = randomUUID(), one = back.length === 1;
      this.items.unshift(...back);
      for (const x of back) x.uuid = uuid;
      const c = one ? back[0].content : joined(back.map(x => x.content));
      this.app.engine.send(c, { ...back[0].extra, uuid, priority: 'now' });
      this.mark();
    });
  }
  // The rows under the chat; the first has no blank one above it.
  rows(cols) {
    const out = [];
    for (const x of this.typed) {
      const shell = x.kind === 'bash', text = shell ? x.shown.trimStart().slice(1).trimStart() : x.shown;
      if (out.length) out.push('');
      wrap(text, cols - 2).forEach((l, i) => {
        const s = (i ? '  ' : shell ? fg(211, '! ') : fg(C.dim, '❯ ')) + fg(shell ? C.userFg : C.dim, l);
        out.push(bg(C.userBg, s + ' '.repeat(Math.max(0, cols - width(s)))));
      });
    }
    if (out.length) out.push(fg(C.dim, '  ⎿  Queued · ctrl+x ctrl+s to send now'));
    return out;
  }
}

// One input, sorted to a thread (plan 06-ent-plaude-bandclick-route). The user
// types in one chat; the orchestrator's sort step picks the thread. The tab the
// user is on when typing reaches the model out of band, never in the message text:
// at submit this interface records the tab for that exact message as the pane option
// @plaude_tab_<promptHash> (src/plaude.js PaneSignal.mark) and the UserPromptSubmit
// hook hooks/tabhint.py hands it to Claude as context.
//
// When the sort lands the message on thread M while the user typed on tab N, the
// tui shows a short notice in tab N and stays there (no auto-switch).
import { createHash } from 'node:crypto';

// The identity of a typed message: the first 12 hex digits of the sha1 of its text
// (a string, or its text parts joined by newlines; pasted images carry none), CRLF as
// LF, leading and trailing spaces, tabs and newlines dropped. hooks/threads.py
// prompt_hash is the same function: the thread view's turns carry it as `h`, and the
// shared test vector is in tests/test_threadview.py and test/route.test.js.
export function promptHash(content) {
  const text = typeof content === 'string' ? content
    : Array.isArray(content) ? content.filter(p => p && p.type === 'text').map(p => p.text || '').join('\n') : '';
  const norm = text.replace(/\r\n/g, '\n').replace(/^[ \t\r\n]+|[ \t\r\n]+$/g, '');
  return createHash('sha1').update(norm, 'utf8').digest('hex').slice(0, 12);
}

// Sessions recorded before the hint moved out of band carry a `<plaude-tab>` note
// after the typed text; replay.js and tabs.js strip it so the chat shows the text.
const HINT_RE = /\s*<plaude-tab\b[^>]*>[\s\S]*?<\/plaude-tab>\s*/g;
export const stripTabHint = text => typeof text === 'string' && text.includes('<plaude-tab') ? text.replace(HINT_RE, '\n').trim() : text;

const prompts = view => (view?.turns || []).filter(t => t.kind === 'prompt' && t.uuid);

// What each submit on a thread tab waits for: the prompt turn with its text's hash
// (promptHash) and the thread the sort puts it on (from the thread view,
// hooks/threadview.py). Matching is by content, so a message that never gets a turn
// or a thread, or other turns in between, shift nothing: an entry only ever takes a
// turn with its own hash, opened after its submit, not taken by another entry.
// Unmatched entries expire silently. (Messages Claude Code merges into a running turn,
// queued_command attachments, never open a prompt turn, so their entries expire with no notice.)
const TTL = 10 * 60e3;
export class Route {
  constructor() { this.pending = []; this.taken = new Set(); this.notice = null; }
  submitted(tab, h, now = Date.now()) {
    this.notice = null;
    if (!tab || !h) return; // main shows no notice
    // A little slack for the transcript's clock and the write delay.
    this.pending.push({ tab, h, since: now / 1000 - 2, until: now + TTL });
  }
  // Prompts that were taken back, or will be read under another hash (src/queue.js).
  forget(hashes) { if (hashes.size) this.pending = this.pending.filter(p => !hashes.has(p.h)); }
  // Call on each fresh view; returns { tab, thread } when a message typed on tab N
  // was sorted to another thread M (and keeps it as the notice), else null.
  check(view, now = Date.now()) {
    this.pending = this.pending.filter(p => now <= p.until);
    const all = view?.turns || [];
    const turns = prompts(view).filter(t => t.h && t.at != null).sort((a, b) => a.at - b.at);
    this.taken = new Set([...this.taken].filter(u => all.some(t => t.uuid === u)));
    let found = null;
    for (const p of [...this.pending]) {
      const t = turns.find(x => x.h === p.h && x.at >= p.since && !this.taken.has(x.uuid));
      if (!t) continue;
      // Not sorted yet: wait, unless a later turn shows the sort passed it by.
      if (t.thread == null && !all.some(x => x.at != null && x.at > t.at)) continue;
      this.taken.add(t.uuid);
      this.pending.splice(this.pending.indexOf(p), 1);
      if (t.thread != null && t.thread !== p.tab) found = { tab: p.tab, thread: t.thread };
    }
    if (found) this.notice = found;
    return found;
  }
  // The notice's lines for tab `sel`; it goes once the user opens the sorted thread.
  lines(sel) {
    const n = this.notice;
    if (!n) return [];
    if (sel === n.thread) { this.notice = null; return []; }
    return sel === n.tab ? ['', `  → sorted to thread ${n.thread} · Alt+${n.thread}`] : [];
  }
}

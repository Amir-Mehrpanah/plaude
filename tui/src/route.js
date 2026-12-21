// One input, sorted to a thread (plan 06-ent-plaude-bandclick-route). The user
// types in one chat; the orchestrator's sort step picks the thread. The tab the
// user is on when typing reaches the model out of band, never in the message text:
// this interface publishes its tab as the pane option @plaude_sel (src/plaude.js)
// and the UserPromptSubmit hook hooks/tabhint.py hands it to Claude as context.
//
// When the sort lands the message on thread M while the user typed on tab N, the
// tui shows a short notice in tab N and stays there (no auto-switch).

// Sessions recorded before the hint moved out of band carry a `<plaude-tab>` note
// after the typed text; replay.js and tabs.js strip it so the chat shows the text.
const HINT_RE = /\s*<plaude-tab\b[^>]*>[\s\S]*?<\/plaude-tab>\s*/g;
export const stripTabHint = text => typeof text === 'string' && text.includes('<plaude-tab') ? text.replace(HINT_RE, '\n').trim() : text;

const prompts = view => (view?.turns || []).filter(t => t.kind === 'prompt' && t.uuid);

// What each submit waits for: the prompt turn it opens and the thread the sort puts
// it on (from the thread view, hooks/threadview.py). Every message sent to Claude is
// queued in order, whatever tab it was typed on, and the prompt turns that appear
// after it are matched to the queue in order: a quick earlier message typed on
// another tab takes its own turn, never the later one's. Turns already in the view
// at submit time, or older than the submit, never match.
export class Route {
  constructor() { this.queue = []; this.seen = new Set(); this.notice = null; }
  submitted(tab, view, now = Date.now()) {
    this.notice = null;
    for (const t of prompts(view)) this.seen.add(t.uuid);
    // A little slack for the transcript's clock and the write delay.
    this.queue.push({ tab: tab || 0, since: now / 1000 - 2, until: now + 10 * 60e3 });
  }
  // Call on each fresh view; returns { tab, thread } when a message typed on tab N
  // was sorted to another thread M (and keeps it as the notice), else null.
  check(view, now = Date.now()) {
    this.queue = this.queue.filter(p => now <= p.until);
    let found = null;
    const fresh = prompts(view).filter(t => !this.seen.has(t.uuid)).sort((a, b) => (a.at ?? 0) - (b.at ?? 0));
    for (let i = 0; i < fresh.length && this.queue.length; i++) {
      const t = fresh[i], p = this.queue[0];
      if (t.at == null || t.at < p.since) { this.seen.add(t.uuid); continue; }
      // Not sorted yet: wait, unless a later prompt turn shows the sort passed it by.
      if (t.thread == null && i === fresh.length - 1) break;
      this.seen.add(t.uuid);
      this.queue.shift();
      if (t.thread != null && p.tab && t.thread !== p.tab) found = { tab: p.tab, thread: t.thread };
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

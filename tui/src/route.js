// One input, sorted to a thread (plan 06-ent-plaude-bandclick-route). The user
// types in one chat; the orchestrator's sort step picks the thread. The tab the
// user is on when typing goes along as a hint the model sees but the chat does not:
// a `<plaude-tab n="N">` note after the text, stripped wherever a prompt is drawn
// (tabs.js, replay.js). Tab 0 (main) adds no note.
//
// When the sort lands the message on thread M while the user typed on tab N, the
// tui shows a short notice in tab N and stays there (no auto-switch).

const HINT_RE = /\s*<plaude-tab\b[^>]*>[\s\S]*?<\/plaude-tab>\s*/g;

export function tabHint(n, label) {
  const name = label ? ` "${String(label).replace(/\s+/g, ' ').trim()}"` : '';
  return `<plaude-tab n="${n}">The user typed this on tab ${n} (thread ${n}${name}). A hint for the sort step only; the sort decides the thread.</plaude-tab>`;
}

// `content` is a string or an array of content blocks (images first, text last).
export function withTabHint(content, n, label) {
  if (!n) return content;
  const hint = tabHint(n, label);
  if (typeof content === 'string') return content + '\n\n' + hint;
  if (Array.isArray(content)) return [...content, { type: 'text', text: hint }];
  return content;
}

export const stripTabHint = text => typeof text === 'string' && text.includes('<plaude-tab') ? text.replace(HINT_RE, '\n').trim() : text;

// The thread the first prompt turn at or after `since` (epoch seconds) was sorted
// to, from the thread view (hooks/threadview.py), else null (not sorted yet).
export function sortedThread(view, since) {
  for (const t of view?.turns || []) {
    if (t.kind !== 'prompt' || t.at == null || t.at < since) continue;
    return t.thread ?? null;
  }
  return null;
}

// What a submit typed on `tab` waits for: call check(view) on each fresh view;
// it returns { tab, thread } once the message is sorted to another thread, else null.
export class Route {
  constructor() { this.pending = null; this.notice = null; }
  submitted(tab, now = Date.now()) {
    this.notice = null;
    // A little slack for the transcript's clock and the write delay.
    this.pending = tab ? { tab, since: now / 1000 - 2, until: now + 10 * 60e3 } : null;
  }
  check(view, now = Date.now()) {
    const p = this.pending;
    if (!p) return null;
    if (now > p.until) { this.pending = null; return null; }
    const m = sortedThread(view, p.since);
    if (m == null) return null;
    this.pending = null;
    if (m === p.tab) return null;
    return (this.notice = { tab: p.tab, thread: m });
  }
  // The notice's lines for tab `sel`; it goes once the user opens the sorted thread.
  lines(sel) {
    const n = this.notice;
    if (!n) return [];
    if (sel === n.thread) { this.notice = null; return []; }
    return sel === n.tab ? ['', `  → sorted to thread ${n.thread} · Alt+${n.thread}`] : [];
  }
}

// What a workflow script says about itself, read without running it: its `meta`
// literal, and its agent() calls grouped into the steps Claude Code lists as phases in
// "Run a dynamic workflow?" (rules taken from its prompt for some thirty scripts).

const ID = /[\w$]/;
// The end of the string, template, comment or regex-free token starting at i, or i.
function skip(s, i) {
  const c = s[i];
  if (c === '"' || c === "'") { for (i++; i < s.length && s[i] !== c; i++) if (s[i] === '\\') i++; return i + 1; }
  if (c === '/' && s[i + 1] === '/') { const e = s.indexOf('\n', i); return e < 0 ? s.length : e; }
  if (c === '/' && s[i + 1] === '*') { const e = s.indexOf('*/', i + 2); return e < 0 ? s.length : e + 2; }
  if (c === '`') {
    for (i++; i < s.length && s[i] !== '`'; i++) {
      if (s[i] === '\\') i++;
      else if (s[i] === '$' && s[i + 1] === '{') i = close(s, i + 1) - 1;
    }
    return i + 1;
  }
  return i;
}
// Just past the bracket that closes the one at i.
function close(s, i) {
  let depth = 0;
  while (i < s.length) {
    const j = skip(s, i);
    if (j > i) { i = j; continue; }
    if ('([{'.includes(s[i])) depth++;
    else if (')]}'.includes(s[i]) && --depth === 0) return i + 1;
    i++;
  }
  return s.length;
}
const unescape = (t, n = 'n') => t.replace(/\\([\s\S])/g, (_, c) => (c === 'n' ? n : c));

// A pure JavaScript literal (object, array, string, number, true, false, null).
class Literal {
  constructor(s, i) { this.s = s; this.i = i; }
  ws() { for (;;) { while (/\s/.test(this.s[this.i] || '')) this.i++; if (this.s[this.i] !== '/') return; const j = skip(this.s, this.i); if (j === this.i) return; this.i = j; } }
  take(re) { re.lastIndex = this.i; const m = re.exec(this.s); if (!m) throw new Error('not a literal'); this.i += m[0].length; return m[0]; }
  string() {
    const from = this.i, to = skip(this.s, from), t = this.s.slice(from + 1, to - 1);
    if (this.s[from] === '`' && /(^|[^\\])\$\{/.test(t)) throw new Error('not a literal');
    this.i = to;
    return unescape(t, '\n');
  }
  value() {
    this.ws();
    const c = this.s[this.i];
    if (c === '{' || c === '[') {
      const list = c === '[', out = list ? [] : {}, end = list ? ']' : '}';
      this.i++;
      for (;;) {
        this.ws();
        if (this.s[this.i] === end) { this.i++; return out; }
        if (list) out.push(this.value());
        else {
          const key = '"\'`'.includes(this.s[this.i]) ? this.string() : this.take(/[\w$]+/y);
          this.ws(); this.take(/:/y);
          Object.defineProperty(out, key, { value: this.value(), enumerable: true, configurable: true, writable: true });
        }
        this.ws();
        if (this.s[this.i] === ',') this.i++; else if (this.s[this.i] !== end) throw new Error('not a literal');
      }
    }
    if (c === '"' || c === "'" || c === '`') return this.string();
    const w = this.take(/-?[\w.]+/y);
    if (Object.hasOwn(WORDS, w)) return WORDS[w];
    if (w === '' || Number.isNaN(Number(w))) throw new Error('not a literal');
    return Number(w);
  }
}
const WORDS = { true: true, false: false, null: null, undefined };

export function scriptMeta(script) {
  const m = /export\s+const\s+meta\s*=\s*/.exec(script || '');
  if (!m) return null;
  try {
    const v = new Literal(script, m.index + m[0].length).value();
    return v && typeof v === 'object' && !Array.isArray(v) ? v : null;
  } catch { return null; }
}

// What an agent() call is asked, as the prompt shows it.
function preview(arg) {
  arg = arg.trim();
  let t = arg;
  if (/^["'`]/.test(arg)) {
    t = arg.slice(1, skip(arg, 0) - 1);
    if (arg[0] === '`') {
      let out = '';
      for (let i = 0; i < t.length;) {
        if (t[i] === '$' && t[i + 1] === '{') { out += '${…}'; i = close(t, i + 1); }
        else if (t[i] === '\\') { out += t.slice(i, i + 2); i += 2; }
        else out += t[i++];
      }
      t = out;
    }
    t = unescape(t);
  }
  t = t.replace(/\s+/g, ' ').trim();
  return t.length > 60 ? t.slice(0, 59) + '…' : t;
}

// [{ title, agents: [preview] }]: neighbouring agent() calls make one step; calls in a
// parallel(), and those in a loop, make steps of their own.
function steps(s) {
  const out = [], stack = [];
  let loop = null; // a loop's title, between its header and its body
  const add = text => {
    const inside = stack.findLast(x => x);
    const title = inside || 'step';
    if (out.at(-1)?.title !== title) out.push({ title, agents: [] });
    if (!out.at(-1).agents.includes(text)) out.at(-1).agents.push(text); // told once
  };
  for (let i = 0; i < s.length;) {
    const j = skip(s, i);
    if (j > i) { i = j; continue; }
    if (ID.test(s[i]) && !ID.test(s[i - 1] || '')) {
      const w = /[\w$]+/y; w.lastIndex = i;
      const word = w.exec(s)[0], after = i + word.length;
      const open = after + /^\s*/.exec(s.slice(after, after + 200))[0].length;
      i = after;
      if (s[open] !== '(' || s[after - word.length - 1] === '.') continue;
      if (word === 'for' || word === 'while') {
        const end = close(s, open);
        loop = `loop ${s.slice(open + 1, end - 1).replace(/^[;\s]+$/, '').replace(/\s+/g, ' ').trim()}`.trim();
        i = end;
      } else if (word === 'parallel') { stack.push('parallel × N'); i = open + 1; }
      else if (word === 'agent') {
        let e = open + 1;
        while (e < s.length && s[e] !== ',' && s[e] !== ')') { const k = skip(s, e); e = k > e ? k : '([{'.includes(s[e]) ? close(s, e) : e + 1; }
        add(preview(s.slice(open + 1, e)));
        stack.push(null); i = e;
      }
      continue;
    }
    if ('([{'.includes(s[i])) { stack.push(s[i] === '{' ? loop : null); if (s[i] === '{') loop = null; }
    else if (')]}'.includes(s[i])) stack.pop();
    else if (s[i] === ';' || s[i] === '\n') loop = s[i] === ';' ? null : loop;
    i++;
  }
  return out;
}

// The phases the prompt lists: { title, detail, agents }. Titles come from meta.phases by
// position; steps beyond them keep their own. [] when the script starts no agent.
export function scriptPhases(script, meta = scriptMeta(script)) {
  const m = /export\s+const\s+meta\s*=\s*/.exec(script || '');
  const body = m ? script.slice(close(script, m.index + m[0].length)) : script || '';
  const found = steps(body);
  if (!found.length) return [];
  const named = (Array.isArray(meta?.phases) ? meta.phases : []).filter(p => typeof p?.title === 'string');
  return Array.from({ length: Math.max(found.length, named.length) }, (_, i) => ({
    title: named[i]?.title ?? found[i].title,
    detail: typeof named[i]?.detail === 'string' ? named[i].detail : '',
    agents: found[i]?.agents || [],
  }));
}

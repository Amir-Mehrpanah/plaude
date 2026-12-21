// Assistant text (markdown) -> styled terminal lines, laid out as Claude Code draws
// it; test/md.test.js compares with captures of the real one (docs/captures/md).
//   md(text, w)            lines of at most w columns, each self-contained: every
//                          style and hyperlink it opens is closed at its end
//   md(text, w, { lead })  `lead` (styled nodes, e.g. an agent's name) goes in front
//                          of the first paragraph, or on a line of its own
// A node is { t: text, b, d, i, u: on/off, c: colour SGR, l: link URL }.
import { C, strip, width, cpWidth } from './ansi.js';

const CODE = `38;5;${C.select}`, LINK = '94', DIM = `38;5;${C.dim}`;

// ---- inline
const SPACE = /^\s?$/u, PUNCT = /[\p{P}\p{S}]/u;
const URL_RE = /(?:https?:\/\/[^\s<`]+|www\.[^\s<`.]+\.[^\s<`]+)/y;
const ISSUE = /[\w-]+\/[\w.-]+#\d+\b/y, WINPATH = /[A-Za-z]:\\[^\s`]*/y;
const AUTOLINK = /<((?:https?|mailto|ftp):[^\s<>]*)>/y, ESCAPED = /\\([!-/:-@[-`{-~])/y;
const at = (re, s, i) => { re.lastIndex = i; return re.exec(s); };

// The code span opening at i: { end, text }, or null when its backticks never close.
function codeSpan(s, i) {
  let n = i; while (s[n] === '`') n++;
  n -= i;
  for (let j = s.indexOf('`', i + n); j >= 0; j = s.indexOf('`', j)) {
    let k = j; while (s[k] === '`') k++;
    if (k - j === n) {
      let t = s.slice(i + n, j).replace(/\n/g, ' ');
      if (/^ .*[^ ].* $/.test(t)) t = t.slice(1, -1);
      return { end: k, text: t };
    }
    j = k;
  }
  return null;
}
// [text](url "title") opening at i: { end, text, url }, or null.
const DEST = /\(\s*(?:<([^<>\n]*)>|((?:\\.|[^\s()\\]|\((?:\\.|[^\s()\\])*\))*))(?:\s+(?:"[^"]*"|'[^']*'|\([^()]*\)))?\s*\)/y;
function link(s, i) {
  let depth = 0, j = i;
  for (; j < s.length; j++) {
    if (s[j] === '\\') j++;
    else if (s[j] === '`') { const c = codeSpan(s, j); if (c) j = c.end - 1; else while (s[j + 1] === '`') j++; }
    else if (s[j] === '[') depth++;
    else if (s[j] === ']' && --depth === 0) break;
  }
  if (j >= s.length) return null;
  const m = at(DEST, s, j + 1);
  return m && { end: DEST.lastIndex, text: s.slice(i + 1, j), url: (m[1] ?? m[2]).replace(/\\([!-/:-@[-`{-~])/g, '$1') };
}
const linked = (nodes, url) => nodes.map(n => ({ ...n, l: url, c: n.c || LINK }));

export function inline(s, inLink = false) {
  const out = [], delims = [];
  let text = '';
  const flush = () => { if (text) { out.push({ t: text }); text = ''; } };
  const add = nodes => { flush(); out.push(...nodes); };
  let i = 0;
  while (i < s.length) {
    const ch = s[i], word = i > 0 && /[\w/]/.test(s[i - 1]);
    let m;
    if (!word && /[A-Za-z]/.test(ch) && (m = at(WINPATH, s, i))) { text += m[0]; i += m[0].length; continue; }
    if (!word && !inLink && (ch === 'h' || ch === 'w') && (m = at(URL_RE, s, i))) {
      let u = m[0];
      for (let prev; prev !== u;) {
        prev = u; u = u.replace(/[?!.,:;*_~'"\]]+$/, '');
        if (u.endsWith(')') && u.split(')').length > u.split('(').length) u = u.slice(0, -1);
      }
      add(linked([{ t: u }], ch === 'w' ? 'http://' + u : u)); i += u.length; continue;
    }
    if (!word && !inLink && /[\w-]/.test(ch) && s[i - 1] !== '-' && (m = at(ISSUE, s, i))) {
      add(linked([{ t: m[0] }], 'https://github.com/' + m[0].replace('#', '/issues/'))); i += m[0].length; continue;
    }
    if (ch === '\\') {
      if (s[i + 1] === '\n') { i++; continue; }
      if ((m = at(ESCAPED, s, i))) { text += m[1]; i += 2; continue; }
    } else if (ch === '`') {
      const c = codeSpan(s, i);
      if (c) { add([{ t: c.text, c: CODE }]); i = c.end; continue; }
      while (s[i] === '`') { text += '`'; i++; }
      continue;
    } else if (ch === '<' && !inLink && (m = at(AUTOLINK, s, i))) {
      add(linked([{ t: m[1] }], m[1])); i += m[0].length; continue;
    } else if (ch === '!' && s[i + 1] === '[') {
      const l = link(s, i + 1);
      if (l) { text += l.text ? `${l.text} (${l.url})` : l.url; i = l.end; continue; }
    } else if (ch === '[' && !inLink) {
      const l = link(s, i);
      if (l) {
        const inner = inline(l.text, true);
        if (l.url.startsWith('mailto:')) add([...inner, { t: ` (${l.url.slice(7)})` }]);
        else add(l.url ? linked(inner, l.url) : inner);
        i = l.end; continue;
      }
    } else if (ch === '*' || ch === '_') {
      let n = i; while (s[n] === ch) n++;
      const before = i ? [...s.slice(Math.max(0, i - 2), i)].pop() : '', after = n < s.length ? String.fromCodePoint(s.codePointAt(n)) : '';
      const sb = SPACE.test(before), sa = SPACE.test(after), pb = PUNCT.test(before), pa = PUNCT.test(after);
      const left = !sa && (!pa || sb || pb), right = !sb && (!pb || sa || pa);
      flush();
      const node = { t: s.slice(i, n) };
      delims.push({ ch, n: n - i, orig: n - i, at: out.length, node,
        open: left && (ch === '*' || !right || pb), close: right && (ch === '*' || !left || pa) });
      out.push(node); i = n; continue;
    }
    text += ch; i++;
  }
  flush();
  emphasis(out, delims);
  return out.filter(n => n.t);
}
// CommonMark's delimiter runs: each closer pairs with the nearest opener that fits.
function emphasis(out, delims) {
  const stack = [];
  for (const d of delims) {
    while (d.close && d.n) {
      let k = stack.length - 1;
      for (; k >= 0; k--) {
        const o = stack[k];
        if (o.ch === d.ch && !((o.close || d.open) && (o.orig + d.orig) % 3 === 0 && (o.orig % 3 || d.orig % 3))) break;
      }
      if (k < 0) break;
      const o = stack[k], use = o.n > 1 && d.n > 1 ? 2 : 1;
      for (let j = o.at + 1; j < d.at; j++) out[j][use === 2 ? 'b' : 'i'] = true;
      o.n -= use; d.n -= use;
      o.node.t = o.node.t.slice(use); d.node.t = d.node.t.slice(use);
      stack.length = o.n ? k + 1 : k;
    }
    if (d.open && d.n) stack.push(d);
  }
}

// ---- layout of nodes
const nodesWidth = nodes => nodes.reduce((a, n) => a + width(n.t), 0);
// Word-wrap nodes; the first line may have its own width. Returns arrays of nodes.
function wrapNodes(nodes, w, first = w) {
  const lines = [];
  let line = [], lw = 0, soft = false, max = Math.max(1, first);
  const end = isSoft => {
    if (isSoft) while (line.length && line.at(-1).ch === ' ') line.pop();
    lines.push(line); line = []; lw = 0; soft = isSoft; max = Math.max(1, w);
  };
  const put = c => { line.push(c); lw += c.w; };
  let tok = [], tw = 0;
  const flush = () => {
    if (!tok.length) return;
    if (tok[0].ch === ' ') {
      if (lw + tw <= max) { if (lw || !soft) tok.forEach(put); } else end(true);
    } else if (lw + tw <= max) tok.forEach(put);
    else {
      // A word longer than a line is cut; it starts on this line if that saves one.
      if (lw && (tw <= w || Math.floor((tw - 1) / w) < 1 + Math.floor((tw - (max - lw) - 1) / w))) end(true);
      for (const c of tok) { if (lw && lw + c.w > max) end(true); put(c); }
    }
    tok = []; tw = 0;
  };
  for (const n of nodes) for (const ch of n.t) {
    if (ch === '\n') { flush(); end(false); continue; }
    if (tok.length && (tok[0].ch === ' ') !== (ch === ' ')) flush();
    const c = { ch, w: cpWidth(ch.codePointAt(0)), n };
    tok.push(c); tw += c.w;
  }
  flush(); end(false);
  return lines.map(l => {
    const out = [];
    for (const c of l) { const p = out.at(-1); if (p?.n === c.n) p.t += c.ch; else out.push({ t: c.ch, n: c.n }); }
    return out.map(x => ({ ...x.n, t: x.t }));
  });
}
const urlSafe = u => u.replace(/[^\x21-\x7e]/gu, c => { try { return encodeURIComponent(c); } catch { return ''; } });
// One line of nodes as a string.
function paint(nodes, base = {}) {
  let s = '', cur = {};
  const to = n => {
    if (cur.l !== n.l && cur.l) s += '\x1b]8;;\x1b\\';
    if ((cur.b && !n.b) || (cur.d && !n.d)) { s += '\x1b[22m'; cur = { ...cur, b: false, d: false }; }
    if (cur.i && !n.i) s += '\x1b[23m';
    if (cur.u && !n.u) s += '\x1b[24m';
    if (cur.c && !n.c) s += '\x1b[39m';
    if (n.b && !cur.b) s += '\x1b[1m';
    if (n.d && !cur.d) s += '\x1b[2m';
    if (n.i && !cur.i) s += '\x1b[3m';
    if (n.u && !cur.u) s += '\x1b[4m';
    if (n.c && n.c !== cur.c) s += `\x1b[${n.c}m`;
    if (n.l && n.l !== cur.l) s += `\x1b]8;;${urlSafe(n.l)}\x1b\\`;
    cur = n;
  };
  for (const n of nodes) { to({ ...base, ...n }); s += n.t; }
  to({});
  return s;
}

// ---- blocks
const HR = /^ {0,3}([-*_])(?: *\1){2,} *$/, HEAD = /^ {0,3}(#{1,6})(?: +(.*?))??(?: +#+)? *$/;
const FENCE = /^( {0,3})(`{3,}(?=[^`]*$)|~{3,}) *(\S*)/, QUOTE = /^ {0,3}> ?/;
const ITEM = /^( {0,3})([-+*]|\d{1,9}[.)])(?:( +)(\S.*)| *)$/;
const DELIM = /^ {0,3}\|? *:?-+:? *(?:\| *:?-+:? *)*\|? *$/;
const blank = l => !l.trim();
function cells(row) {
  const out = []; let c = '';
  const s = row.trim().replace(/^\|/, '');
  for (let i = 0; i < s.length; i++) {
    if (s[i] === '\\' && s[i + 1] === '|') { c += '|'; i++; } else if (s[i] === '\\') { c += s[i] + (s[++i] ?? ''); } else if (s[i] === '|') { out.push(c.trim()); c = ''; } else c += s[i];
  }
  if (c.trim() || !out.length) out.push(c.trim());
  return out;
}
const isTable = (ls, i) => ls[i].includes('|') && i + 1 < ls.length && ls[i + 1].includes('|') && DELIM.test(ls[i + 1]) && cells(ls[i]).length === cells(ls[i + 1]).length;
// Whether line l ends a paragraph above it.
function interrupts(l) {
  if (HR.test(l) || HEAD.test(l) || FENCE.test(l) || QUOTE.test(l)) return true;
  const m = ITEM.exec(l);
  return !!(m && m[4] && (!/^\d/.test(m[2]) || parseInt(m[2], 10) === 1));
}
// Lines -> blocks { k: kind, gap: a blank line follows in the source, ... }.
function parse(ls) {
  const out = [];
  let i = 0;
  while (i < ls.length) {
    const l = ls[i];
    let m;
    if (blank(l)) { if (out.length) out.at(-1).gap = true; i++; continue; }
    if ((m = FENCE.exec(l))) {
      const close = new RegExp(`^ {0,3}\\${m[2][0]}{${m[2].length},} *$`), ind = new RegExp(`^ {0,${m[1].length}}`), body = [];
      for (i++; i < ls.length && !close.test(ls[i]); i++) body.push(ls[i].replace(ind, ''));
      i++; out.push({ k: 'code', lang: m[3], body }); continue;
    }
    if (/^ {4}/.test(l)) {
      const body = [];
      for (; i < ls.length && (/^ {4}/.test(ls[i]) || blank(ls[i])); i++) body.push(ls[i].slice(4));
      while (blank(body.at(-1))) body.pop();
      // Claude Code leaves no blank line after an indented block.
      out.push({ k: 'code', lang: 'text', body }); continue;
    }
    if (HR.test(l)) { out.push({ k: 'hr' }); i++; continue; }
    if ((m = HEAD.exec(l))) { out.push({ k: 'head', level: m[1].length, text: m[2] || '' }); i++; continue; }
    if (QUOTE.test(l)) {
      const body = [];
      for (; i < ls.length && (QUOTE.test(ls[i]) || (!blank(ls[i]) && !blank(body.at(-1)) && !interrupts(ls[i]))); i++) body.push(ls[i].replace(QUOTE, ''));
      out.push({ k: 'quote', body: parse(body) }); continue;
    }
    if ((m = ITEM.exec(l))) { const list = { k: 'list', items: [] }; i = parseList(ls, i, m, list); out.push(list); continue; }
    if (isTable(ls, i)) {
      const head = cells(l), align = cells(ls[i + 1]).map(c => (c.endsWith(':') ? (c.startsWith(':') ? 'c' : 'r') : 'l')), rows = [];
      for (i += 2; i < ls.length && !blank(ls[i]) && !interrupts(ls[i]); i++) { const r = cells(ls[i]); rows.push(head.map((_, c) => r[c] ?? '')); }
      out.push({ k: 'table', head, align, rows }); continue;
    }
    const p = [l.trim()];
    let level = 0;
    for (i++; i < ls.length && !blank(ls[i]); i++) {
      if ((m = /^ {0,3}(=+|--+) *$/.exec(ls[i]))) { level = m[1][0] === '=' ? 1 : 2; i++; break; }
      if (interrupts(ls[i]) || isTable(ls, i)) break;
      p.push(ls[i].trim());
    }
    out.push(level ? { k: 'head', level, text: p.join('\n') } : { k: 'para', text: p.join('\n') });
  }
  return out;
}
function parseList(ls, i, m, list) {
  const type = m[2].at(-1), num = /^\d/.test(m[2]) ? parseInt(m[2], 10) : null;
  const same = l => { const x = ITEM.exec(l); return x && !HR.test(l) && x[2].at(-1) === type ? x : null; };
  while (m) {
    const pad = m[3] ? (m[3].length > 4 ? 1 : m[3].length) : 1, ind = m[1].length + m[2].length + pad;
    const body = [m[4] ? ' '.repeat((m[3].length) - pad) + m[4] : ''];
    let fence = FENCE.exec(body[0])?.[2] || null;
    m = null;
    for (i++; i < ls.length; i++) {
      let l = ls[i];
      if (blank(l)) {
        let j = i; while (j < ls.length && blank(ls[j])) j++;
        // Blank lines belong to the item if its text goes on after them.
        if (j < ls.length && ls[j].search(/\S/) >= ind && !(body.length === 1 && !body[0])) { while (i < j) { body.push(''); i++; } i--; continue; }
        if (j < ls.length && (m = same(ls[j]))) i = j;
        break;
      }
      if (l.search(/\S/) >= ind) l = l.slice(ind);
      else if ((m = same(l))) break;
      else if (fence || !body.at(-1) || interrupts(l) || ITEM.exec(l)?.[4]) break;
      else l = l.trimStart();
      const f = FENCE.exec(l);
      if (f) fence = !fence ? f[2] : f[2].startsWith(fence) && !f[3] ? null : fence;
      body.push(l);
    }
    list.items.push({ mark: num === null ? '- ' : `${num + list.items.length}. `, body: parse(body) });
  }
  return i;
}

// ---- drawing
// Languages Claude Code knows; it names any other above the code.
const LANGS = new Set(('text txt plaintext js javascript jsx mjs cjs ts typescript tsx json json5 jsonc sh bash zsh shell console shellsession py python rb ruby go golang rs rust ' +
  'c h cpp cc hpp cxx cs csharp java kt kotlin swift php pl perl lua r scala sql html xml xhtml svg css scss sass less yaml yml toml ini diff patch md markdown make makefile mk ' +
  'dockerfile docker nginx graphql powershell ps1 vim latex tex haskell hs elixir ex erlang clojure clj dart julia objectivec objc groovy cmake protobuf awk http properties').split(' '));
const trimEnd = ls => { while (ls.length && ls.at(-1) === '') ls.pop(); return ls; };

// Blocks as lines. `ind`: the hanging indent of the list item they are in; as in
// Claude Code, code, quotes and tables ignore it. `st`: style inherited from a quote.
function draw(blocks, w, st = {}, ind = 0, lead = null) {
  const out = [], pad = ' '.repeat(ind);
  const gap = () => { if (out.length && out.at(-1) !== '') out.push(''); };
  const flow = (nodes, base = st) => { for (const l of wrapNodes(nodes, w - ind)) out.push(l.length ? pad + paint(l, base) : ''); };
  if (lead && blocks[0]?.k !== 'para') flow(lead);
  blocks.forEach((b, n) => {
    if (b.k === 'para') flow(lead && !n ? [...lead, ...inline(b.text)] : inline(b.text));
    else if (b.k === 'head') { flow(inline(b.text), b.level === 1 ? { ...st, b: true, i: true, u: true } : { ...st, b: true }); gap(); }
    else if (b.k === 'hr') out.push(pad + paint([{ t: '---' }], st));
    else if (b.k === 'code') {
      const known = !b.lang || LANGS.has(b.lang.toLowerCase());
      if (!known) for (const l of wrapNodes([{ t: b.lang, c: DIM }], w)) out.push(paint(l, st));
      for (const l of wrapNodes([{ t: b.body.join('\n'), c: b.lang ? undefined : CODE }], w)) out.push(paint(l, st));
    } else if (b.k === 'quote') {
      const bar = paint([{ t: '▎', d: true }], st);
      for (const l of trimEnd(draw(b.body, w - 2, { ...st, i: true }))) out.push(l ? bar + ' ' + l : bar);
    } else if (b.k === 'list') for (const it of b.items) {
      const mw = it.mark.length, sub = Math.min(ind + mw, Math.max(mw, w - 10));
      const ls = draw(it.body, w, st, sub), mark = ' '.repeat(sub - mw) + paint([{ t: it.mark }], st);
      if (it.body.at(-1)?.k !== 'table') trimEnd(ls);
      // The marker takes the place of the first line's indent, unless that line has none
      // (code, quotes, tables; lists nested past the width).
      if (!ls.length || ['code', 'quote', 'table'].includes(it.body[0]?.k) || (ls[0] && !ls[0].startsWith(' '.repeat(sub)))) out.push(mark.trimEnd(), ...ls);
      else out.push(mark + ls[0].slice(sub), ...ls.slice(1));
    } else if (b.k === 'table') { gap(); out.push(...table(b, w, st)); gap(); }
    if (b.gap) gap();
  });
  return out;
}
// Grid when it fits (columns shrink towards their longest word), else one
// "header: value" line per cell.
function table(b, w, st) {
  const head = b.head.map(c => inline(c)), rows = b.rows.map(r => r.map(c => inline(c)));
  const all = [head, ...rows], n = head.length;
  const ideal = head.map((_, c) => Math.max(3, ...all.map(r => nodesWidth(r[c]))));
  const least = head.map((_, c) => Math.max(3, ...all.map(r => Math.max(0, ...r[c].map(x => x.t).join('').split(/\s+/).map(width)))));
  const sum = a => a.reduce((x, y) => x + y, 0);
  const room = Math.max(w + 2 - (1 + 3 * n) - 4, 3 * n);
  let ws;
  if (sum(ideal) <= room) ws = ideal;
  else if (sum(least) <= room) { const over = sum(ideal) - sum(least); ws = ideal.map((x, c) => least[c] + Math.floor((x - least[c]) / over * (room - sum(least)))); }
  else ws = least.map(x => Math.max(3, Math.floor(x * room / sum(least))));
  const grid = all.map(r => r.map((c, i) => wrapNodes(c, ws[i])));
  if (sum(ws) + 1 + 3 * n > w || grid.some(r => r.some(c => c.length > 4))) {
    const out = [];
    rows.forEach((r, k) => {
      if (k) out.push(paint([{ t: '─'.repeat(Math.max(1, Math.min(w - 2, 40))) }], st));
      r.forEach((c, i) => {
        const label = wrapNodes([...head[i].map(x => ({ t: x.t, b: true })), { t: ':', b: true }, { t: ' ' }], w);
        const used = nodesWidth(label.at(-1));
        const [l0, ...rest] = wrapNodes(c, w - 3, w - used - 2);
        out.push(...label.slice(0, -1).map(l => paint(l, st)), paint([...label.at(-1), ...l0], st), ...rest.map(l => '  ' + paint(l, st)));
      });
    });
    return out;
  }
  const rule = (a, m, z) => paint([{ t: a + ws.map(x => '─'.repeat(x + 2)).join(m) + z }], st);
  const out = [rule('┌', '┬', '┐')];
  grid.forEach((r, k) => {
    if (k) out.push(rule('├', '┼', '┤'));
    const h = Math.max(...r.map(c => c.length));
    for (let y = 0; y < h; y++) out.push(paint([{ t: '│' }, ...r.flatMap((c, i) => {
      const l = c[y - Math.floor((h - c.length) / 2)] || [], free = Math.max(0, ws[i] - nodesWidth(l));
      const a = k === 0 ? 'c' : b.align[i], left = a === 'r' ? free : a === 'c' ? Math.floor(free / 2) : 0;
      return [{ t: ' '.repeat(left + 1) }, ...l, { t: ' '.repeat(free - left + 1) + '│' }];
    })], st));
  });
  out.push(rule('└', '┴', '┘'));
  return out;
}

export function md(text, w, { lead = null } = {}) {
  const src = strip(text).replace(/\r\n?/g, '\n').replace(/\t/g, '    ').replace(/[\x00-\x09\x0b-\x1f\x7f-\x9f]/g, '');
  return trimEnd(draw(parse(src.split('\n')), Math.max(1, w), {}, 0, lead));
}
// The same, kept per `key` object (a transcript's content block) for the last width.
const kept = new WeakMap();
export function mdKept(key, text, w) {
  let k = kept.get(key);
  if (!k || k.w !== w || k.text !== text) kept.set(key, k = { w, text, lines: md(text, w) });
  return k.lines;
}

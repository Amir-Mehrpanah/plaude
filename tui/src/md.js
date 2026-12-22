// Assistant text (markdown) -> styled terminal lines, laid out as Claude Code draws
// it; test/md.test.js compares with captures of the real one (docs/captures/md).
//   md(text, w)            lines of at most w columns, each self-contained: every
//                          style and hyperlink it opens is closed at its end
//   md(text, w, { lead })  `lead` (styled nodes, e.g. an agent's name) goes in front
//                          of the first paragraph, or on a line of its own
// A node is { t: text, b, d, i, u: on/off, c: colour SGR, l: link URL }.
import { C, strip, width, graphemes, graphemeWidth, SOFT, NOSEL } from './ansi.js';

const CODE = `38;5;${C.select}`, LINK = '94', DIM = `38;5;${C.dim}`;

// ---- inline
const SPACE = /^\s?$/u, PUNCT = /[\p{P}\p{S}]/u;
const URL_RE = /(?:https?:\/\/[^\s<`]+|www\.[^\s<`.]+\.[^\s<`]+)/y;
const ISSUE = /[\w-]+\/[\w.-]+#\d+\b/y, WINPATH = /[A-Za-z]:(?=\\(?!\\))/y;
// Letters and punctuation that Chinese, Japanese and Korean text is set in.
const CJK = /[\u1100-\u11ff\u2e80-\ua4cf\ua960-\ua97f\uac00-\ud7ff\uf900-\ufaff\ufe10-\ufe1f\ufe30-\ufe6f\uff00-\uffef\u{16fe0}-\u{1b2ff}\u{20000}-\u{3ffff}]/u;
const AUTOLINK = /<((?:https?|mailto|ftp):[^\s<>]*|[\w.!#$%&'*+/=?^{|}~-]+@[\w-]+(?:\.[\w-]+)+)>/y, ESCAPED = /\\([!-/:-@[-`{-~])/y;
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
// Where each [ of s has its ], leaving out escaped ones and code.
function brackets(s) {
  const ends = new Map(), open = [];
  for (let j = 0; j < s.length; j++) {
    if (s[j] === '\\') j++;
    else if (s[j] === '`') { const c = codeSpan(s, j); if (c) j = c.end - 1; else while (s[j + 1] === '`') j++; }
    else if (s[j] === '[') open.push(j);
    else if (s[j] === ']' && open.length) ends.set(open.pop(), j);
  }
  return ends;
}
function link(s, i, ends) {
  const j = ends.get(i);
  if (j === undefined) return null;
  const m = at(DEST, s, j + 1);
  return m && { end: DEST.lastIndex, text: s.slice(i + 1, j), url: (m[1] ?? m[2]).replace(/\\([!-/:-@[-`{-~])/g, '$1') };
}
const linked = (nodes, url) => nodes.map(n => ({ ...n, l: url, c: n.c || LINK }));

export function inline(s, inLink = false) {
  const out = [], delims = [];
  let text = '', ends = null, pathEnd = 0;
  const linkAt = i => link(s, i, ends ||= brackets(s));
  const flush = () => { if (text) { out.push({ t: text }); text = ''; } };
  const add = nodes => { flush(); out.push(...nodes); };
  let i = 0;
  while (i < s.length) {
    const ch = s[i], word = i > 0 && /[\w/]/.test(s[i - 1]);
    let m;
    if (!word && /[A-Za-z]/.test(ch) && (m = at(WINPATH, s, i))) {
      text += m[0]; i += 2; pathEnd = i + s.slice(i).search(/\s|$/); continue;
    }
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
      if (i >= pathEnd && !word && /^\\\\[\w.-]+\\/.test(s.slice(i, i + 80))) pathEnd = i + s.slice(i).search(/\s|$/); // \\server\share
      if (s[i + 1] === '\n') { i++; continue; }
      // In a Windows path a backslash is a separator, but not before its last character.
      if (i + 2 < pathEnd && at(ESCAPED, s, i) && !/[&%{+=~<|?;,"\\]/.test(s[i + 1]) && (s[i + 1] !== '*' || (s[i - 1] !== ':' && /^\.?\w/.test(s.slice(i + 2, i + 4))))) { text += s.slice(i, i + 2); i += 2; continue; }
      if ((m = at(ESCAPED, s, i))) { text += m[1]; i += 2; continue; }
    } else if (ch === '`') {
      const c = codeSpan(s, i);
      if (c) { add([{ t: c.text, c: CODE }]); i = c.end; continue; }
      while (s[i] === '`') { text += '`'; i++; }
      continue;
    } else if (ch === '&' && s.startsWith('&nbsp;', i)) {
      text += ' '; i += 6; continue;
    } else if (ch === '<' && !inLink && (m = at(AUTOLINK, s, i))) {
      add(/^\w+:/.test(m[1]) ? linked([{ t: m[1] }], m[1]) : [{ t: m[1] }]); i += m[0].length; continue;
    } else if (ch === '!' && s[i + 1] === '[') {
      const l = linkAt(i + 1);
      if (l) { text += l.text ? `${l.text} (${l.url})` : l.url; i = l.end; continue; }
    } else if (ch === '[' && !inLink) {
      const l = linkAt(i);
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
      // Bold next to Chinese, Japanese or Korean text needs no space: **「a」**は
      const cjk = ch === '*' && (n - i === 2 || n - i === 3) && (CJK.test(before) || CJK.test(after));
      const left = !sa && (!pa || sb || pb || cjk), right = !sb && (!pb || sa || pa || cjk);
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
// Tabs as spaces, to stops of 8 from the start of the text.
function untab(nodes) {
  if (!nodes.some(n => n.t.includes('\t'))) return nodes;
  let col = 0;
  return nodes.map(n => ({ ...n, t: graphemes(n.t).map(g => {
    if (g === '\t') g = ' '.repeat(8 - col % 8);
    col = g === '\n' ? 0 : col + (g[0] === ' ' ? g.length : graphemeWidth(g));
    return g;
  }).join('') }));
}
// Word-wrap nodes to arrays of nodes, with Claude Code's line breaks: the space after a
// line that is exactly full starts the next one, and takes up room there. Outside
// tables (`keep`) it is then left out, with the spaces at line ends.
function wrapNodes(nodes, w, keep = false) {
  const lines = [];
  let line = [], lw = 0, soft = false, cut = 0; // cut: blanks dropped at the last break
  w = Math.max(1, w);
  const end = isSoft => {
    if (!keep) {
      if (soft && line[0]?.ch === ' ') { line.shift(); cut++; }
      if (soft) line.soft = cut;
      cut = 0;
      while (line.at(-1)?.ch === ' ') { line.pop(); cut++; }
    }
    lines.push(line); line = []; lw = 0; soft = isSoft;
  };
  const put = c => { line.push(c); lw += c.w; };
  let word = [], ww = 0;
  const flush = () => {
    if (ww > w) {
      // A word longer than a line is cut; it starts on this line if that saves one.
      if (Math.floor((ww - 1) / w) < 1 + Math.floor((ww - (w - lw) - 1) / w)) end(true);
      for (const c of word) { if (lw && lw + c.w > w) end(true); put(c); }
    } else {
      if (lw && ww && lw + ww > w) end(true);
      word.forEach(put);
    }
    word = []; ww = 0;
  };
  for (const n of untab(nodes)) for (const ch of graphemes(n.t)) {
    if (ch === '\n') { flush(); end(false); continue; }
    const c = { ch, w: graphemeWidth(ch), n };
    if (ch === ' ') { flush(); if (lw >= w) end(true); put(c); } else { word.push(c); ww += c.w; }
  }
  flush(); end(false);
  return lines.map(l => Object.assign(joined(l), { soft: l.soft }));
}
const softly = l => (l.soft === undefined || !l.length ? '' : SOFT(l.soft)); // ansi.js
// Characters { ch, n: their node } -> nodes.
function joined(l) {
  const out = [];
  for (const c of l) { const p = out.at(-1); if (p?.n === c.n) p.t += c.ch; else out.push({ t: c.ch, n: c.n }); }
  return out.map(x => ({ ...x.n, t: x.t }));
}
// Nodes wrapped between words only; the first line has its own width.
function wrapWords(nodes, w, first) {
  const lines = [[]];
  let lw = 0;
  const words = [[]];
  for (const n of nodes) for (const ch of graphemes(n.t)) if (ch === ' ' || ch === '\n') words.push([]); else words.at(-1).push({ ch, n });
  for (const word of words.filter(x => x.length)) {
    const ww = word.reduce((a, c) => a + graphemeWidth(c.ch), 0);
    if (lw && lw + 1 + ww > (lines.length > 1 ? w : first)) { lines.push([]); lw = 0; }
    if (lw) { lines.at(-1).push({ ch: ' ', n: word[0].n === lines.at(-1).at(-1).n ? word[0].n : {} }); lw++; }
    lines.at(-1).push(...word); lw += ww;
  }
  return lines.map(joined);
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
const HR = /^ {0,3}([-*_])(?: *\1){2,} *$/, HEAD = /^ {0,3}(#{1,6})(?:[ \t]+(.*?))??(?:[ \t]+#+)?[ \t]*$/;
const FENCE = /^( {0,3})(`{3,}(?=[^`]*$)|~{3,})(.*)$/, QUOTE = /^ {0,3}> ?/;
const ITEM = /^( {0,3})([-+*]|\d{1,9}[.)])(?:( +)(\S.*)| *)$/;
const DELIM = /^ {0,3}\|? *:?-+:? *(?:\| *:?-+:? *)*\|? *$/;
const blank = l => !l.trim();
// Leading tabs, and those after a list marker, as 4 spaces each.
const indent = l => (l.includes('\t') ? l.replace(/^[ \t]+/, x => x.replace(/\t/g, '    ')) : l);
const CODE4 = /^(?: {4}| {0,3}\t)/;
// The cells of a table row. A | in a code span does not end the cell.
function cells(row) {
  const out = []; let c = '';
  const s = row.trim().replace(/^\|/, '');
  for (let i = 0; i < s.length; i++) {
    if (s[i] === '`') {
      let end = codeSpan(s, i)?.end;
      if (end) c += s.slice(i, end).replace(/\\\|/g, '|');
      else { end = i; while (s[end] === '`') end++; c += s.slice(i, end); }
      i = end - 1;
    } else if (s[i] === '\\' && s[i + 1] === '|') { c += '|'; i++; }
    else if (s[i] === '\\' && s[i + 1] === '\\') { c += '\\\\'; i++; }
    else if (s[i] === '|') { out.push(c.trim()); c = ''; } else c += s[i];
  }
  if (c.trim() || !out.length) out.push(c.trim());
  return out;
}
const isTable = (ls, i) => ls[i].includes('|') && i + 1 < ls.length && ls[i + 1].includes('|') && DELIM.test(ls[i + 1]) && cells(ls[i]).length === cells(ls[i + 1]).length;
// HTML blocks (CommonMark's kinds) are drawn as they are written. The text that ends
// the one starting at line l, or null.
const HTML = [
  [/^ {0,3}<(?:script|pre|style|textarea)(?:[\s>]|$)/i, /<\/(?:script|pre|style|textarea)>/i],
  [/^ {0,3}<!--/, /-->/], [/^ {0,3}<\?/, /\?>/], [/^ {0,3}<![A-Za-z]/, />/], [/^ {0,3}<!\[CDATA\[/, /\]\]>/],
  [/^ {0,3}<\/?(?:address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|meta|nav|noframes|ol|optgroup|option|p|param|search|section|summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul)(?:\s|\/?>|$)/i, /^\s*$/],
];
const TAG = /^ {0,3}<(?:[a-z][\w-]*(?:\s+[a-z:_][\w.:-]*(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'=<>`]+))?)*\s*\/?|\/[a-z][\w-]*\s*)>\s*$/i;
const htmlEnd = l => (/^ {0,3}</.test(l) && HTML.find(([start]) => start.test(l))?.[1]) || null;
// A list item's first line: [, indent, marker, spaces, text, whether a tab follows the marker].
function item(l) {
  const tab = /^[ \t]*(?:[-+*]|\d{1,9}[.)])\t/.test(l);
  const m = ITEM.exec(tab ? indent(l).replace(/^( *\S+)\t+/, '$1    ') : indent(l));
  if (m) m[5] = tab;
  return m;
}
// Whether line l ends a paragraph above it.
function interrupts(l) {
  if (HR.test(l) || HEAD.test(l) || FENCE.test(l) || QUOTE.test(l) || htmlEnd(l)) return true;
  const m = item(l);
  return !!(m && m[4] && (!/^\d/.test(m[2]) || parseInt(m[2], 10) === 1));
}
// Lines -> blocks { k: kind, gap: a blank line follows in the source, ... }.
// `starts` receives the line each block begins at.
const DEEP = 100;
export function parse(ls, depth = 0, inItem = false, starts = null) {
  const out = [];
  if (depth > DEEP) return [{ k: 'para', text: ls.join('\n').trim() }];
  let i = 0;
  while (i < ls.length) {
    const l = ls[i];
    let m;
    if (blank(l)) { if (out.length) out.at(-1).gap = true; i++; continue; }
    starts?.push(i);
    if ((m = FENCE.exec(l))) {
      const close = new RegExp(`^ {0,3}\\${m[2][0]}{${m[2].length},} *$`), ind = new RegExp(`^ {0,${m[1].length}}`), body = [];
      for (i++; i < ls.length && !close.test(ls[i]); i++) body.push(ls[i].replace(ind, ''));
      i++; out.push({ k: 'code', lang: m[3].trim(), body }); continue;
    }
    if (CODE4.test(l)) {
      const body = [];
      for (; i < ls.length && (CODE4.test(ls[i]) || blank(ls[i])); i++) body.push(ls[i].replace(/^(?: {1,4}| {0,3}\t)/, ''));
      while (blank(body.at(-1))) body.pop();
      // Claude Code leaves no blank line after an indented block.
      out.push({ k: 'code', lang: 'text', body }); continue;
    }
    if (HR.test(l)) { out.push({ k: 'hr' }); i++; continue; }
    if ((m = HEAD.exec(l))) { out.push({ k: 'head', level: m[1].length, text: m[2] || '' }); i++; continue; }
    if (QUOTE.test(l)) {
      const body = [];
      for (; i < ls.length && (QUOTE.test(ls[i]) || (!blank(ls[i]) && !blank(body.at(-1)) && !interrupts(ls[i]))); i++) body.push(ls[i].replace(QUOTE, ''));
      out.push({ k: 'quote', body: parse(body, depth + 1) }); continue;
    }
    if ((m = item(l))) { const list = { k: 'list', items: [] }; i = parseList(ls, i, m, list, depth); out.push(list); continue; }
    let end = htmlEnd(l);
    if (end || TAG.test(l)) {
      const from = i;
      end ||= /^\s*$/;
      while (i < ls.length && !end.test(ls[i])) i++;
      if (i < ls.length && !blank(ls[i])) i++;
      out.push({ k: 'html', text: ls.slice(from, i).join('\n') }); continue;
    }
    if (isTable(ls, i)) {
      const from = i, head = cells(l), align = cells(ls[i + 1]).map(c => (c.endsWith(':') ? (c.startsWith(':') ? 'c' : 'r') : 'l')), rows = [];
      for (i += 2; i < ls.length && !blank(ls[i]) && !interrupts(ls[i]); i++) { rows.push(cells(ls[i])); }
      // A row with more cells than the header: Claude Code leaves the table as text.
      if (rows.some(r => r.slice(head.length).some(Boolean))) { out.push({ k: 'para', text: ls.slice(from, i).join('\n') }); continue; }
      out.push({ k: 'table', head, align, rows: rows.map(r => head.map((_, c) => r[c] ?? '')) }); continue;
    }
    const p = [l.trimEnd()];
    let level = 0;
    for (i++; i < ls.length && !blank(ls[i]); i++) {
      if ((m = /^ {0,3}(=+|--+) *$/.exec(ls[i]))) { level = m[1][0] === '=' ? 1 : 2; i++; break; }
      if (interrupts(ls[i]) || isTable(ls, i) || (inItem && !out.length && item(ls[i])?.[4])) break;
      p.push(ls[i].trimEnd().replace(inItem && !out.length ? /^ {4}/ : '', ''));
    }
    out.push(level ? { k: 'head', level, text: p.map(x => x.trim()).join('\n') } : { k: 'para', text: p.join('\n') });
  }
  return out;
}
function parseList(ls, i, m, list, depth) {
  const type = m[2].at(-1), num = /^\d/.test(m[2]) ? parseInt(m[2], 10) : null;
  const same = l => { const x = item(l); return x && !HR.test(l) && x[2].at(-1) === type ? x : null; };
  while (m) {
    // After a tab Claude Code counts the marker alone as the indent.
    const pad = m[5] ? 0 : m[3] ? (m[3].length > 4 ? 1 : m[3].length) : 1, ind = m[1].length + m[2].length + pad;
    const body = [m[4] ? ' '.repeat(m[5] ? 3 : m[3].length - pad) + m[4] : ''];
    let fence = FENCE.exec(body[0])?.[2] || null;
    m = null;
    for (i++; i < ls.length; i++) {
      let l = ls[i].replace(/\t/g, '    ');
      if (blank(l)) {
        let j = i; while (j < ls.length && blank(ls[j])) j++;
        // Blank lines belong to the item if its text goes on after them.
        if (j < ls.length && indent(ls[j]).search(/\S/) >= ind && !(body.length === 1 && !body[0])) { while (i < j) { body.push(''); i++; } i--; continue; }
        if (j < ls.length && (m = same(ls[j]))) i = j;
        break;
      }
      if (l.search(/\S/) >= ind) l = l.slice(ind);
      else if ((m = same(ls[i]))) break;
      else if (fence || !body.at(-1) || interrupts(l) || item(l)?.[4]) break;
      const f = FENCE.exec(l);
      if (f) fence = !fence ? f[2] : f[2].startsWith(fence) && !f[3].trim() ? null : fence;
      body.push(l);
    }
    list.items.push({ num: num === null ? null : num + list.items.length, body: parse(body, depth + 1, true) });
  }
  return i;
}

// ---- drawing
// Languages Claude Code knows; it names any other above the code.
const LANGS = new Set(`c++ c# f# fsharp proto bat cmd dos ps nix gradle postgresql ocaml vbnet matlab wasm lisp scheme apache dns text txt plaintext js javascript jsx mjs cjs ts typescript
  tsx json jsonc sh bash zsh shell console shellsession py python rb ruby go golang rs rust c h cpp cc hpp cxx hxx cs csharp java kt kts kotlin swift php pl pm perl lua
  r scala sql html xhtml xml rss atom svg css scss less styl stylus yaml yml toml ini diff patch md markdown mkd mkdown make makefile mk mak dockerfile docker nginx
  nginxconf graphql gql powershell pwsh ps1 vim latex tex haskell hs elixir ex exs erlang erl clojure clj edn dart julia objectivec obj-c objc mm groovy cmake cmake.in
  protobuf awk http https properties v verilog sv plist wsf basic vb vbs vbscript pas pascal delphi ada armasm arm x86asm mips fortran f90 f95 crystal cr d elm tcl tk
  twig jinja django handlebars hbs haml erb smalltalk st sml ml applescript osascript arduino ino autohotkey ahk bnf ebnf abnf brainfuck bf capnp ceylon coffee
  coffeescript cson dts excel xls gherkin feature glsl haxe hx hy inform7 julia-repl lasso ldif leaf livescript ls llvm mel mercury mizar mojolicious monkey moonscript
  moon n1ql nim nsis openscad scad oxygene parser3 pf pgsql pony processing pde profile prolog puppet pp purebasic pb python-repl pycon q k kdb qml reasonml re rib
  roboconf routeros mikrotik rsl ruleslanguage sas scilab sci smali stan stata do step21 step stp subunit taggerscript tap thrift tp vala vhdl xl xquery xpath xq xqm
  zephir zep adoc asciidoc ipython thor gemspec irb axapta x++ h++ hh angelscript asc accesslog actionscript as arcade aspectj autoit cal cos cls crmsh crm pcmk csp
  dust dst bind zone erlang-repl fix flix gams gms gauss gss gcode nc golo hsp htmlbars xlsx livecodeserver lsl mipsasm nestedtext nt dpr dfm freepascal lazarus lpr lfm
  xjb xsd xsl vbscript-html wren`.split(/\s+/));
const trimEnd = ls => { while (ls.length && ls.at(-1) === '') ls.pop(); return ls; };

// A numbered item's number: 1, a and i for the first three levels of lists, then 1.
function ordinal(n, depth) {
  let s = '';
  if (n < 1 || n > 3999 || depth < 1 || depth > 2) return String(n);
  if (depth === 1) for (; n > 0; n = Math.floor((n - 1) / 26)) s = String.fromCharCode(97 + (n - 1) % 26) + s;
  else for (const [v, r] of [[1000, 'm'], [900, 'cm'], [500, 'd'], [400, 'cd'], [100, 'c'], [90, 'xc'], [50, 'l'], [40, 'xl'], [10, 'x'], [9, 'ix'], [5, 'v'], [4, 'iv'], [1, 'i']]) for (; n >= v; n -= v) s += r;
  return s;
}
// Blocks as lines. `ind`: the hanging indent of the list item they are in, `depth`: how many lists deep; as in
// Claude Code, code, quotes and tables ignore it. `st`: style inherited from a quote.
// `hold`: leave out the last row, which is still being written (src/stream.js); the
// marker of its list item stays. The lines are added to `out`.
export function draw(blocks, w, st = {}, ind = 0, lead = null, depth = 0, hold = false, out = []) {
  const pad = ' '.repeat(ind);
  const gap = () => { if (out.length && out.at(-1) !== '') out.push(''); };
  const flow = (nodes, base = st) => { for (const l of wrapNodes(nodes, w - ind)) out.push(l.length ? pad + softly(l) + paint(l, base) : ''); };
  if (lead && blocks[0]?.k !== 'para') flow(lead);
  blocks.forEach((b, n) => {
    const held = hold && n === blocks.length - 1, from = out.length;
    const drop = () => { if (held && out.length > from) out.pop(); };
    if (b.k === 'para') flow(lead && !n ? [...lead, ...inline(b.text)] : inline(b.text));
    else if (b.k === 'head') { flow(inline(b.text), b.level === 1 ? { ...st, b: true, i: true, u: true } : { ...st, b: true }); drop(); gap(); }
    else if (b.k === 'html') flow([{ t: b.text }]);
    else if (b.k === 'hr') out.push(pad + paint([{ t: '---' }], st));
    else if (b.k === 'code') {
      const known = !b.lang || LANGS.has(b.lang.toLowerCase());
      if (!known) for (const l of wrapNodes([{ t: b.lang, c: DIM }], w)) out.push(paint(l, st));
      for (const l of wrapNodes([{ t: b.body.join('\n'), c: b.lang ? undefined : CODE }], w)) out.push(softly(l) + paint(l, st));
    } else if (b.k === 'quote') {
      const bar = paint([{ t: '▎', d: true }], st);
      for (const l of trimEnd(draw(b.body, w - 2, { ...st, i: true }))) out.push(NOSEL(l ? bar + ' ' : bar) + l);
    } else if (b.k === 'list') for (const it of b.items) {
      const open = held && it === b.items.at(-1);
      if (open && !it.body.length) continue;
      // Lists nested deep in a narrow window stop moving right; their marker loses its space.
      let mk = it.num === null ? '- ' : ordinal(it.num, depth) + '. ', sub = ind + mk.length;
      const most = Math.max(2, w - 12);
      if (sub > most) { if (!mk.startsWith('-')) mk = mk.trimEnd(); sub = Math.max(mk.length, most); }
      const ls = draw(it.body, w, st, sub, null, depth + 1, open), mark = ' '.repeat(sub - mk.length) + paint([{ t: mk }], st);
      if (it.body.at(-1)?.k !== 'table') trimEnd(ls);
      // The marker takes the place of the first line's indent, unless that line has none
      // (code, quotes, tables; lists nested past the width).
      if (!ls.length || ['code', 'quote', 'table'].includes(it.body[0]?.k) || (ls[0] && !ls[0].startsWith(' '.repeat(sub)))) out.push(mark.trimEnd(), ...ls);
      else out.push(mark + ls[0].slice(sub), ...ls.slice(1));
    } else if (b.k === 'table') { gap(); out.push(...table(held ? { ...b, rows: b.rows.slice(0, -1) } : b, w, st)); gap(); }
    // A quote outside a list shows all that is written.
    if (!['head', 'list', 'table'].includes(b.k) && (b.k !== 'quote' || depth)) drop();
    if (b.gap) gap();
  });
  return out;
}
// Grid when it fits (columns shrink towards their longest word), else one
// "header: value" line per cell.
function table(b, w, st) {
  const cell = c => untab(inline(c)), head = b.head.map(cell), rows = b.rows.map(r => r.map(cell));
  const all = [head, ...rows], n = head.length;
  const ideal = head.map((_, c) => Math.max(3, ...all.map(r => nodesWidth(r[c]))));
  const least = head.map((_, c) => Math.max(3, ...all.map(r => Math.max(0, ...r[c].map(x => x.t).join('').split(/[ \n]+/).map(width)))));
  const sum = a => a.reduce((x, y) => x + y, 0);
  const room = Math.max(w + 2 - (1 + 3 * n) - 4, 3 * n);
  let ws;
  if (sum(ideal) <= room) ws = ideal;
  else if (sum(least) <= room) { const over = sum(ideal) - sum(least); ws = ideal.map((x, c) => least[c] + Math.floor((x - least[c]) / over * (room - sum(least)))); }
  else {
    // Narrow columns keep their longest word; the wider ones share what is left.
    let left = room, open = least.map((_, c) => c);
    for (let fit; (fit = open.filter(c => least[c] <= left / open.length)).length;) { left -= sum(fit.map(c => least[c])); open = open.filter(c => !fit.includes(c)); }
    ws = least.map((x, c) => (open.includes(c) ? Math.max(3, Math.floor(left / open.length)) : x));
  }
  const grid = all.map(r => r.map((c, i) => wrapNodes(c, ws[i], true)));
  if (sum(ws) + 1 + 3 * n > w || grid.some(r => r.some(c => c.length > 4))) {
    const out = [];
    rows.forEach((r, k) => {
      if (k) out.push(paint([{ t: '─'.repeat(Math.max(1, Math.min(w - 2, 40))) }], st));
      r.forEach((c, i) => {
        const label = [...head[i].map(x => ({ t: x.t, b: true })), { t: ':', b: true }, { t: ' ' }];
        const [l0, ...rest] = wrapWords(c, w - 4, Math.max(10, w - nodesWidth(label) - 2));
        for (const l of [[...label, ...l0], ...rest.map(l => [{ t: '  ' }, ...l])]) out.push(...wrapNodes(l, w).map(x => paint(x, st)));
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
  if (!rows.length) out.push(rule('├', '┼', '┤'));
  out.push(rule('└', '┴', '┘'));
  return out;
}

export const clean = text => strip(text).replace(/\r\n?/g, '\n').replace(/[\x00-\x08\x0b-\x1f\x7f-\x9f]/g, '');
export function md(text, w, { lead = null } = {}) {
  return trimEnd(draw(parse(clean(text).split('\n')), Math.max(1, w), {}, 0, lead));
}
// The same, kept per `key` object (a transcript's content block) for the last width.
const kept = new WeakMap();
export function mdKept(key, text, w) {
  let k = kept.get(key);
  if (!k || k.w !== w || k.text !== text) kept.set(key, k = { w, text, lines: md(text, w) });
  return k.lines;
}

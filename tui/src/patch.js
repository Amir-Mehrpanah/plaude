// The difference between two texts, with the choices Claude Code's own library (jsdiff)
// makes where several are equally short, so that the rows come out the same.

// [{ n, add, del }] over the token lists a and b; null when it would take longer than `ms`.
function walk(a, b, ms = 400) {
  const till = Date.now() + ms, best = new Map(), max = a.length + b.length;
  const common = (p, d) => {
    let i = p.i, n = 0;
    while (i + 1 < a.length && i - d + 1 < b.length && a[i + 1] === b[i - d + 1]) { i++; n++; }
    if (n) p.last = { n, prev: p.last };
    p.i = i;
    return i - d;
  };
  const step = (p, add, move) => {
    const l = p.last;
    return { i: p.i + move, last: l && !!l.add === add && !!l.del === !add ? { n: l.n + 1, add, del: !add, prev: l.prev } : { n: 1, add, del: !add, prev: l } };
  };
  const finish = p => { const out = []; for (let l = p.last; l; l = l.prev) out.push({ n: l.n, add: !!l.add, del: !!l.del }); return out.reverse(); };
  const first = { i: -1 };
  if (common(first, 0) + 1 >= b.length && first.i + 1 >= a.length) return finish(first);
  best.set(0, first);
  for (let len = 1; len <= max; len++) {
    if (!(len & 31) && Date.now() > till) return null;
    for (let d = -len; d <= len; d += 2) {
      const del = best.get(d - 1), add = best.get(d + 1);
      if (del) best.delete(d - 1);
      const at = add ? add.i - d : -1, canAdd = add && at >= 0 && at < b.length, canDel = del && del.i + 1 < a.length;
      if (!canAdd && !canDel) { best.delete(d); continue; }
      const p = !canDel || (canAdd && del.i < add.i) ? step(add, true, 0) : step(del, false, 1);
      if (common(p, d) + 1 >= b.length && p.i + 1 >= a.length) return finish(p);
      best.set(d, p);
    }
  }
  return null;
}

const NO_NEWLINE = '\\ No newline at end of file';
const linesOf = s => (s ? s.split(/(?<=\n)/) : []);
// As the SDK's structuredPatch: [{ oldStart, oldLines, newStart, newLines, lines }], the
// lines with ' ', '-' or '+' in front, 3 unchanged ones around each change.
export function patch(before, after, context = 3) {
  const a = linesOf(before), b = linesOf(after);
  if (before === after) return [];
  let end = 0; // the same end, left out: it would be compared again at every step
  while (a.length + b.length > 1000 && end < Math.min(a.length, b.length) && a[a.length - 1 - end] === b[b.length - 1 - end]) end++;
  end = Math.max(0, end - context);
  const x = a.slice(0, a.length - end), y = b.slice(0, b.length - end);
  let parts = walk(x, y);
  if (!parts) { // too different to look for what stayed
    let n = 0; while (n < x.length && x[n] === y[n]) n++;
    parts = [{ n }, { n: x.length - n, del: true }, { n: y.length - n, add: true }];
  }
  const hunks = [];
  let i = 0, j = 0, h = null;
  const put = (sign, l) => { h.lines.push(sign + l.replace(/\n$/, '')); if (!l.endsWith('\n')) h.lines.push(NO_NEWLINE); };
  const close = () => { h.oldLines = i - h.oldStart + 1; h.newLines = j - h.newStart + 1; hunks.push(h); h = null; };
  parts.forEach((p, k) => {
    if (!p.n) return;
    if (p.add || p.del) {
      if (!h) {
        const lead = Math.min(context, i);
        h = { oldStart: i - lead + 1, newStart: j - lead + 1, lines: [] };
        for (const l of a.slice(i - lead, i)) put(' ', l);
      }
      for (let q = 0; q < p.n; q++) { if (p.del) put('-', a[i++]); else put('+', b[j++]); }
      return;
    }
    const last = !parts.slice(k + 1).some(q => q.n), n = p.n + (last ? end : 0);
    const keep = h && !last && n <= 2 * context ? n : h ? Math.min(n, context) : 0;
    for (let q = 0; q < keep; q++) { put(' ', a[i++]); j++; }
    if (h && (last || n > 2 * context)) close();
    i += n - keep; j += n - keep;
  });
  if (h) close();
  return hunks;
}

const LIMIT = 0.4, WORDS = 2000;
// What to mark in a line that takes another's place: [[text, marked]], or null when more
// than LIMIT of both changed (such a line is coloured as code instead).
export function changedWords(before, after) {
  const split = s => s.match(/[\p{L}\p{N}_]+|\s+|[^]/gu) || [];
  const a = split(before), b = split(after);
  if (a.length + b.length > WORDS) return null;
  const parts = walk(a, b, 50);
  if (!parts) return null;
  let i = 0, j = 0, changed = 0;
  const out = [];
  for (const p of parts) {
    if (p.del) { changed += a.slice(i, i += p.n).join('').length; continue; }
    const t = b.slice(j, j += p.n).join('');
    if (p.add) changed += t.length; else i += p.n;
    out.push([t, !!p.add]);
  }
  return changed / (before.length + after.length) > LIMIT ? null : out;
}

// Fuzzy search in the menus over the input (src/menu.js). Claude Code ranks its commands as
// Fuse.js does (test/menu.test.js has what was seen): a Bitap search that allows errors and
// likes a match near the start, and a score over weighted fields. 0 is best.
const DISTANCE = 100, MIN = 0.001;

// How well `pattern` is found in `text` (both in lower case), or null: errors for its
// length, and a hundredth for each character before the match.
export function match(pattern, text, threshold = 0.3) {
  const len = pattern.length;
  if (!len || len > 32) return null;
  if (pattern === text) return 0;
  const score = (errors, at) => errors / len + at / DISTANCE;
  let limit = threshold, best = -1, found = 1;
  for (let i = text.indexOf(pattern); i > -1; i = text.indexOf(pattern, i + len)) limit = Math.min(limit, score(0, i));
  const bits = {};
  for (let i = 0; i < len; i++) bits[pattern[i]] = (bits[pattern[i]] || 0) | 1 << len - i - 1;
  const mask = 1 << len - 1;
  let last = [], max = len + text.length;
  for (let errors = 0; errors < len; errors++) {
    let lo = 0, mid = max;
    while (lo < mid) { if (score(errors, mid) <= limit) lo = mid; else max = mid; mid = Math.floor((max - lo) / 2 + lo); }
    max = mid;
    const end = Math.min(mid, text.length) + len, row = Array(end + 2).fill(0);
    row[end + 1] = (1 << errors) - 1;
    for (let j = end; j >= 1; j--) {
      row[j] = (row[j + 1] << 1 | 1) & (bits[text[j - 1]] || 0);
      if (errors) row[j] |= (last[j + 1] | last[j]) << 1 | 1 | last[j + 1];
      if (row[j] & mask) {
        const s = score(errors, j - 1);
        if (s <= limit) { limit = s; best = j - 1; found = s; if (best <= 0) break; }
      }
    }
    if (score(errors + 1, 0) > limit) break;
    last = row;
  }
  return best < 0 ? null : Math.max(MIN, found);
}

// The items that match, best first, as { item, score }. `keys`: [weight, item => text or texts,
// whether only a text that starts with the query counts].
export function search(query, items, keys, threshold = 0.3) {
  const q = query.toLowerCase(), all = keys.reduce((n, [w]) => n + w, 0), out = [];
  for (const item of items) {
    let total = 1, hit = false;
    for (const [weight, get, start] of keys) for (const t of [get(item) ?? []].flat()) {
      const text = t.toLowerCase(), s = !start ? match(q, text, threshold) : text.startsWith(q) ? 0 : null;
      if (s === null) continue;
      hit = true;
      const norm = Math.round(1000 / Math.sqrt(t.match(/[^ ]+/g)?.length || 1)) / 1000;
      total *= Math.pow(Math.max(MIN, s), weight / all * norm);
    }
    if (hit) out.push({ item, score: total });
  }
  return out.sort((a, b) => a.score - b.score);
}

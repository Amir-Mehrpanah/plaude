// Rows per wheel notch against measurements of Claude Code 2.1.354.
import test from 'node:test';
import assert from 'node:assert/strict';
import { Wheel } from '../src/wheel.js';

// Net rows up for [direction, ms since the notch before] events.
function run(w, events, t = 0) {
  let sum = 0;
  for (const [d, gap] of events) { t += gap; sum += d * w.rows(d, t); }
  return { sum, t };
}
const up = (n, gap, first = 2000) => Array.from({ length: n }, (_, i) => [1, i ? gap : first]);
const down = (...a) => up(...a).map(([, g]) => [-1, g]);

test('native terminal and tmux: a row a notch, faster under 40 ms, a turn costs a notch', () => {
  const env = {};
  for (const gap of [500, 200, 120, 80, 50]) for (const n of [1, 5, 20]) assert.equal(run(new Wheel(env), up(n, gap)).sum, n, `${n} at ${gap}`);
  for (const [n, rows] of [[1, 1], [3, 3], [5, 6], [6, 8], [10, 19], [12, 26], [20, 67]]) assert.equal(run(new Wheel(env), up(n, 16)).sum, rows, `${n} fast`);
  for (const [n, rows] of [[1, 0], [2, 1], [5, 4], [10, 16], [20, 61]]) {
    const w = new Wheel(env); const { t } = run(w, up(3, 300));
    assert.equal(0 - run(w, down(n, 16, 700), t).sum, rows, `${n} back`);
  }
  for (const [rest, rows] of [[1300, 0], [1600, 1]]) {
    const w = new Wheel(env); const { t } = run(w, up(3, 300));
    assert.equal(0 - run(w, down(1, 0, rest), t).sum, rows, `one back after ${rest} ms`);
  }
});

test('a bounce (up, down, up within 200 ms) turns on the decaying speed until the wheel rests', () => {
  const w = new Wheel({}), bounce = [[1, 100], [-1, 100], [1, 100]];
  let r = run(w, [[1, 2000], ...bounce.slice(1)]);
  assert.equal(r.sum, 5);
  r = run(w, [[1, 650], ...bounce.slice(1), [1, 100], ...up(4, 50, 50)], r.t); assert.equal(r.sum, 65);
  r = run(w, up(5, 50, 650), r.t); assert.equal(r.sum, 40);
  r = run(w, up(5, 100, 650), r.t); assert.equal(r.sum, 40);
  assert.equal(run(w, up(5, 50), r.t).sum, 5, 'after 1.5 s at rest');
});

test('CLAUDE_CODE_SCROLL_SPEED; VS Code\'s terminal', () => {
  const three = { CLAUDE_CODE_SCROLL_SPEED: '3' };
  assert.equal(run(new Wheel(three), up(12, 100)).sum, 36);
  assert.equal(run(new Wheel(three), up(6, 10)).sum, 20);
  assert.ok(Math.abs(run(new Wheel(three), up(12, 10)).sum - 50) <= 1);
  const vs = { TERM_PROGRAM: 'vscode' };
  assert.equal(run(new Wheel(vs), up(12, 120)).sum, 36);
  assert.equal(run(new Wheel(vs), up(6, 0)).sum, 8, 'a burst read at once');
  for (const [n, gap, rows] of [[3, 71, 21], [12, 71, 173], [3, 31, 25], [12, 31, 290], [12, 11, 327]]) {
    const got = run(new Wheel(vs), up(n, gap)).sum;
    assert.ok(Math.abs(got - rows) <= rows * 0.05, `${n} at ${gap}: ${got}, measured ${rows}`);
  }
});

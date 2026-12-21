// Rows one wheel notch scrolls, as Claude Code 2.1.354 answers timed SGR wheel
// events (measured in a private tmux; test/wheel.test.js holds the measurements):
// - one row a notch; notches under 40 ms apart gain 0.3 rows each, up to 6.
//   CLAUDE_CODE_SCROLL_SPEED is the starting value.
// - the first notch the other way does nothing yet. If the next one keeps to the new
//   direction it was a real turn; if it goes back within 200 ms it was a worn wheel's
//   bounce, and from then on speed follows a decaying average, up to 15 rows, until
//   the wheel sends a trackpad's burst. A wheel at rest for 1.5 s starts afresh.
// - in VS Code's terminal (TERM_PROGRAM=vscode, not under tmux) three rows a notch,
//   more when notches are under 80 ms apart. The two constants are fitted.
const decay = gap => Math.pow(0.5, gap / 150);

export class Wheel {
  constructor(env = process.env) {
    const speed = Number.parseFloat(env.CLAUDE_CODE_SCROLL_SPEED);
    this.base = speed > 0 ? Math.min(speed, 20) : 1;
    this.vscode = env.TERM_PROGRAM === 'vscode';
    this.dir = 0; this.at = -Infinity; this.rate = this.base;
    this.turning = false; this.bouncy = false; this.burst = 0;
  }
  // Rows for a notch in direction `dir` (1 up, -1 down) at `now` ms.
  rows(dir, now = Date.now()) {
    return this.vscode ? this.vscodeRows(dir, now) : this.nativeRows(dir, now);
  }
  nativeRows(dir, now) {
    if (now - this.at > 1500) { this.settle(); this.dir = 0; this.turning = false; }
    if (this.turning) {
      this.turning = false;
      if (dir !== this.dir || now - this.at > 200) {
        this.dir = dir; this.at = now; this.rate = this.base;
        return Math.floor(this.rate);
      }
      this.bouncy = true;
    }
    const gap = now - this.at;
    this.at = now;
    if (this.dir && dir !== this.dir) { this.turning = true; return 0; }
    this.dir = dir;
    if (this.bouncy) {
      if (gap >= 5) this.burst = 0;
      else if (++this.burst < 5) return 1;
      else this.settle();
    }
    if (this.bouncy) {
      const m = decay(gap);
      this.rate = Math.min(Math.max(15, this.base * 2), 1 + (this.rate - 1) * m + 15 * m, this.rate + 3);
    } else this.rate = gap > 40 ? this.base : Math.min(Math.max(6, this.base * 2), this.rate + 0.3);
    return Math.floor(this.rate);
  }
  settle() { this.bouncy = false; this.burst = 0; this.rate = this.base; }
  vscodeRows(dir, now) {
    const gap = now - this.at, same = dir === this.dir;
    this.at = now; this.dir = dir;
    if (same && gap < 5) return 1;
    const m = decay(gap);
    this.rate = !same || gap >= 80 ? 3 : Math.min(36, 1 + (this.rate - 1) * m + 7 * m);
    return Math.floor(this.rate);
  }
}

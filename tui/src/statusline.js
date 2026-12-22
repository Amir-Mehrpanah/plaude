// Runs the statusLine command as Claude Code 2.1.354 does and keeps the rows it printed.
// Once at the start, then 300 ms after the last of a burst of changes, never when idle
// (unless `refreshInterval` asks for it). A new run stops the one before, so a command that
// hangs costs one update only.
import { spawn } from 'node:child_process';
import fs from 'node:fs';

export const DELAY = 300;

export class StatusLine {
  // setting(): the statusLine setting now; input(): the JSON; env(): { cwd, columns, rows }.
  constructor({ setting, input, env, onRows = () => {} }) {
    Object.assign(this, { setting, input, env, onRows, out: [''], child: null, ran: false });
  }
  // The row is kept while there is nothing to show.
  get rows() { return this.setting()?.command ? this.out : []; }
  refresh() {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.run(), this.ran ? DELAY : 0);
  }
  run() {
    this.stop();
    const sl = this.setting();
    this.repeat(sl?.command ? sl.refreshInterval : 0);
    if (!sl?.command) return this.onRows();
    this.ran = true;
    const { cwd, columns, rows } = this.env();
    // In a session of its own, so that all of it can be stopped.
    const ch = this.child = spawn('sh', ['-c', sl.command], { cwd: fs.existsSync(cwd) ? cwd : undefined, detached: true, stdio: ['pipe', 'pipe', 'ignore'],
      env: { ...process.env, COLUMNS: String(columns), LINES: String(rows) } });
    let out = '';
    ch.stdout.setEncoding('utf8').on('data', d => out += d);
    const done = ok => {
      if (this.child !== ch) return; // stopped by a later run
      this.child = null;
      const lines = ok ? out.split('\n').map(l => l.trim()).filter(Boolean) : [];
      this.out = lines.length ? lines : [''];
      this.onRows();
    };
    ch.on('close', code => done(code === 0));
    ch.on('error', () => done(false));
    ch.stdin.on('error', () => {});
    ch.stdin.end(this.input());
  }
  repeat(seconds) {
    if (seconds === this.seconds) return;
    this.seconds = seconds; clearInterval(this.interval);
    if (seconds > 0) this.interval = setInterval(() => this.run(), Math.max(1, seconds) * 1000).unref();
  }
  stop() {
    const ch = this.child; this.child = null;
    if (ch?.pid) try { process.kill(-ch.pid); } catch {}
  }
  close() { clearTimeout(this.timer); this.repeat(0); this.stop(); }
}

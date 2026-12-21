#!/usr/bin/env node
// Key delivery probe: puts the tty in raw mode, prints the bytes of each key
// press and what tui/src/keys.js makes of them, and appends the same lines to a
// log file (argv[2], default /tmp/plaude-keyprobe.log). Not a test; run by hand.
// Asks for xterm modifyOtherKeys (CSI >4;2m) so tmux `extended-keys on` forwards
// modified keys; restores it on exit. Quit with q (or Ctrl+C twice).
import { appendFileSync, writeFileSync } from 'node:fs';
import { parseKeys } from '../src/keys.js';

const log = process.argv[2] || '/tmp/plaude-keyprobe.log';
const where = process.env.TMUX ? `tmux ${process.env.PLAUDE_PROBE_MODE || '?'}` : 'no tmux';
const head = `# keyprobe ${new Date().toISOString()} ${where} TERM=${process.env.TERM} TERM_PROGRAM=${process.env.TERM_PROGRAM || ''}`;
writeFileSync(log, '');
const out = (s) => { process.stdout.write(s + '\r\n'); appendFileSync(log, s + '\n'); };
const hex = (b) => [...b].map((c) => c.toString(16).padStart(2, '0')).join(' ');
const vis = (s) => s.replace(/[\x00-\x1f\x7f]/g, (c) => c === '\x1b' ? '\\e' : '^' + String.fromCharCode(c.charCodeAt(0) ^ 64));
const name = (k) => k.paste !== undefined ? 'paste' : (k.ctrl ? 'C-' : '') + (k.meta ? 'M-' : '') + (k.shift ? 'S-' : '') + k.name;

if (!process.stdin.isTTY) { console.error('keyprobe: stdin is not a tty; run it in a terminal'); process.exit(2); }
process.stdin.setRawMode(true);
const req = !process.env.PLAUDE_PROBE_NOREQ; // set it to see what an app that does not ask gets
if (req) process.stdout.write('\x1b[>4;2m');
const done = () => { if (req) process.stdout.write('\x1b[>4;0m'); process.stdin.setRawMode(false); out(`# log: ${log}`); process.exit(0); };
out(head + (req ? '' : ' (no modifyOtherKeys request)'));
out('Press, in order: Ctrl+Tab, Ctrl+Shift+Tab, Ctrl+1, Ctrl+2, Alt+1, Alt+2, Alt+`, Alt+0,');
out('Ctrl+Alt+1, Ctrl+PageUp, Ctrl+PageDown, Alt+Left, Alt+Right, then plain Tab. q quits.');
out('A key that prints no line never reached this program.');
let lastC = 0;
process.stdin.on('data', (b) => {
  const s = b.toString('utf8');
  out(`${hex(b).padEnd(30)} ${vis(s).padEnd(16)} -> ${parseKeys(s).map(name).join(' ')}`);
  if (s === 'q') done();
  if (s === '\x03') { if (Date.now() - lastC < 1500) done(); lastC = Date.now(); }
});

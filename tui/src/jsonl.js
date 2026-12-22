// Transcripts read incrementally and off the render path. A JsonlTail keeps the
// entries parsed so far and the byte offset it reached; update() reads only the
// bytes appended since, asynchronously and in chunks (each chunk's await lets
// keystrokes through, so even a first read of a 37 MB transcript does not block
// input), and starts over when the file was replaced, truncated or rewritten in place (the
// last bytes read are re-read and compared). Renders read `entries`, which fill
// progressively while a read runs, and never touch the disk.
import fs from 'node:fs';
import { StringDecoder } from 'node:string_decoder';
import { attached } from './attached.js';

export const CHUNK = 1 << 20;

export class JsonlTail {
  // keep(entry): which entries to hold (the rest are parsed and let go, which
  // keeps big progress/attachment entries out of memory).
  constructor(file, { keep = () => true } = {}) {
    this.file = file; this.keep = keep;
    this.reset(); this.running = null; this.version = 0;
  }
  reset() { this.entries = []; this.offset = 0; this.rest = ''; this.ino = null; this.check = Buffer.alloc(0); this.decoder = new StringDecoder('utf8'); }
  // Resolves to true when entries changed. Calls made while one runs share it.
  update() {
    if (!this.running) this.running = this._update().finally(() => { this.running = null; });
    return this.running;
  }
  async _update() {
    let fh;
    try { fh = await fs.promises.open(this.file, 'r'); } catch { return false; }
    try {
      const st = await fh.stat();
      let changed = false;
      let stale = (this.ino !== null && st.ino !== this.ino) || st.size < this.offset;
      if (!stale && this.check.length) {
        // Same inode, not shorter: still an in-place rewrite if the bytes just before our offset differ.
        const probe = Buffer.allocUnsafe(this.check.length);
        const { bytesRead } = await fh.read(probe, 0, probe.length, this.offset - probe.length);
        stale = bytesRead !== probe.length || !probe.equals(this.check);
      }
      if (stale) { this.reset(); changed = true; }
      this.ino = st.ino;
      const buf = Buffer.allocUnsafe(CHUNK);
      while (this.offset < st.size) {
        const { bytesRead } = await fh.read(buf, 0, Math.min(CHUNK, st.size - this.offset), this.offset);
        if (!bytesRead) break;
        this.offset += bytesRead;
        this.check = Buffer.concat([this.check, buf.subarray(0, bytesRead)]).subarray(-64);
        if (this.add(this.decoder.write(buf.subarray(0, bytesRead)))) changed = true;
      }
      if (changed) this.version++;
      return changed;
    } catch { return false; } finally { await fh.close().catch(() => {}); }
  }
  // Complete lines of `text` (after what was left over) become entries; a line
  // still being written waits for its newline.
  add(text) {
    const lines = (this.rest + text).split('\n');
    this.rest = lines.pop();
    let added = false;
    for (const l of lines) {
      if (!l) continue;
      let e; try { e = JSON.parse(l); } catch { continue; }
      if (e && typeof e === 'object' && this.keep(e)) { this.entries.push(e); added = true; }
    }
    return added;
  }
}

// One tail per file and filter, shared by the thread tabs, the agent view and the
// token poll.
const tails = new Map();
export function tail(file, keep, key = '') {
  const k = key + '\0' + file;
  let t = tails.get(k);
  if (!t) { t = new JsonlTail(file, { keep }); tails.set(k, t); }
  return t;
}
export function forget() { tails.clear(); }

// Transcript entries anything here draws: the conversation and turn openers.
export const chatEntry = e => e.type === 'user' || e.type === 'assistant' || !!e.turnPosition || e.attachment?.type === 'queued_command' || !!attached(e);

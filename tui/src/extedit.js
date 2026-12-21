// The editor ctrl+g opens, named as Claude Code names it.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { randomUUID } from 'node:crypto';

const NAMES = { code: 'VS Code', subl: 'Sublime Text', nano: 'nano' };
const onPath = c => (process.env.PATH || '').split(':').some(d => { try { fs.accessSync(path.join(d, c), fs.constants.X_OK); return true; } catch { return false; } });

let found = null;
// { cmd, args, name }: $VISUAL, $EDITOR, or the first there is of code, vi and nano.
export function editorCommand() {
  const set = process.env.VISUAL || process.env.EDITOR;
  const [cmd, ...args] = (set || (found ||= ['code', 'vi', 'nano'].find(onPath) || 'vi')).trim().split(/\s+/);
  const base = path.basename(cmd);
  // A window of its own returns at once unless told to wait.
  if (['code', 'subl', 'cursor'].includes(base) && !args.some(a => a === '-w' || a === '--wait')) args.push('-w');
  return { cmd, args, name: NAMES[base] || base[0].toUpperCase() + base.slice(1) };
}
// `text` as edited by the user; `run(cmd, args)` hands the terminal over meanwhile.
export function editText(text, run) {
  const file = path.join(os.tmpdir(), `claude-prompt-${randomUUID()}.md`);
  try {
    fs.writeFileSync(file, text, { mode: 0o600 });
    const { cmd, args } = editorCommand();
    run(cmd, [...args, file]);
    return fs.readFileSync(file, 'utf8');
  } catch { return text; } finally { fs.rmSync(file, { force: true }); }
}

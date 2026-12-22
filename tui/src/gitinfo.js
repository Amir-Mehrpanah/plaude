// What the status line's JSON tells of the git repository, read from its files: no git
// process is started for each run of the command.
import fs from 'node:fs';
import path from 'node:path';

const read = f => { try { return fs.readFileSync(f, 'utf8').trim(); } catch { return null; } };

// The .git directory of the checkout `dir` is in: a linked worktree has its own.
function gitDir(dir) {
  for (let d = dir; ; d = path.dirname(d)) {
    const at = path.join(d, '.git');
    let st = null;
    try { st = fs.statSync(at); } catch {}
    if (st?.isDirectory()) return at;
    const to = st && /^gitdir: (.*)/.exec(read(at) || '')?.[1];
    if (to) return path.resolve(d, to);
    if (path.dirname(d) === d) return null;
  }
}
export const branch = dir => /^ref: refs\/heads\/(.+)/.exec(read(path.join(gitDir(dir) || dir, 'HEAD')) || '')?.[1] ?? null;
// git's own name for a linked worktree, which stays when its folder is moved.
export const worktreeName = dir => /\/worktrees\/([^/]+)$/.exec(gitDir(dir) || '')?.[1] ?? null;
// Of the remote "origin", when its address is host, owner and name; else null.
export function repo(dir) {
  const own = gitDir(dir), common = own && read(path.join(own, 'commondir'));
  const config = own && read(path.join(common ? path.resolve(own, common) : own, 'config'));
  const url = /^\s*\[remote "origin"\][^[]*?^\s*url\s*=\s*(.+?)\s*$/m.exec(config || '')?.[1];
  const m = /^(?:[a-z+]+:\/\/(?:[^@/]*@)?([^/:]+)(?::\d+)?\/|(?:[^@/]*@)?([^/:]+):)([^/]+)\/([^/]+?)(?:\.git)?\/?$/.exec(url || '');
  return m ? { host: m[1] || m[2], owner: m[3], name: m[4] } : null;
}

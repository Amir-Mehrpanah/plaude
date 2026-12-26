#!/usr/bin/env python3
"""PreToolUse hook: a fenced session touches its own project's plans only.

A session whose environment sets `PLANS_DIR` (a project's `.claude/settings.json`
does) is fenced to that tree, and so is every subagent it spawns, since hooks run
with the session's environment. This hook refuses any file-tool or Bash call that
reaches a path inside the plans root (`~/.claude/plans`, or under
`CLAUDE_CONFIG_DIR`) but outside the fence: Read, Grep, Glob, Edit, Write,
NotebookEdit, MultiEdit on their path arguments, and Bash on every word of its
command -- `plans --plans-dir`, `cat`, `grep -r` alike.

What a Bash command is read for:

- every word, split the way the shell splits it, and again inside quoted strings
  (`bash -c "..."`, `sh -c '...'`, `eval`) and heredoc bodies -- every body but a
  `cat` or `git commit -F -` one whose output is not piped or run, and that
  (unquoted delimiter) runs no `$(...)`/backtick substitution;
- an option's attached value, as a path of its own: every place a short-option
  word could split (`-o../x`, `-ro../x`, `-t../dir`), what follows the `=` of a
  long one, each part after a `,`, and what follows a leading `@`;
- relative words against every directory the line may be in: the one it starts
  in and each a `cd`/`pushd`/`env -C` in it names, since a subshell, a pipe, a failed
  `cd`, `popd` or `cd -` leaves or brings back another one (a plain read, below,
  is judged from the one directory its leading `cd` names);
- in code handed to an interpreter (`python3 -c`, `node -e`, a heredoc) that names
  home, the configuration directory's name and the quoted parts joined to it
  (`Path.home() / '.claude' / 'plans'`), as a path of their own;
- glob and brace patterns (`plan?`, `*`, `**`, `{a,b}`) by what they can match: the
  pattern is matched component by component against the plans root by name, and
  on disk inside the root or when it has a single wildcard component (a
  many-level pattern from `/` is never walked) -- `~/.claude/*/other/x.md` is
  denied; a pattern matching nothing is also judged as the literal name, which is
  what the shell then hands on (`> other/new*` creates that file);
- a recursive reader (`grep -r`, `rg`, `find`, `tar`, `du`, `ls -R`, `cp -r`,
  anything not on a short list of non-recursive commands) pointed at an ancestor
  of the plans root inside the configuration directory (`~/.claude`); Grep's
  `path` likewise, and a Glob pattern that can descend into the root;
- a symlink inside the fence that resolves outside it: a recursive reader rooted
  at or above it (or run inside the fence with no path argument), Grep, and a
  `**` Glob are denied, naming the link to remove (`plans` and `git` never
  follow one and pass);
- an attempt to lift the fence itself in a command a shell runs (`unset
  PLANS_DIR`, `env -u PLANS_DIR`, `env -i`, `exec -c`, a `PLANS_DIR=` naming
  another directory). Defence in depth only: `plantree` takes the fence from its
  ancestor processes too, so a lifted child is still fenced; a quoted argument
  of a command that runs nothing (`grep 'env -u PLANS_DIR'`) is data.

The command line is lexed as bash would: `#` starts a comment only at the start
of a word, `$'...'` is decoded, `$"..."` read as `"..."`, extglob groups
(`+(a|b)`, `!(x)`) kept in their word and matched as globs. A recursive reader
given no path (`grep -r x`, `rg x`, `find`, `ls -R`) is judged on its working
directory. Grep rooted above `~/.claude` is denied (Claude Code's Grep searches
hidden directories) unless its `glob` matches no other project's file. The whole
call has a 3 s budget; past it the call is denied, never left to the timeout.

Fail-closed only where it matters: a path inside the plans root and outside the
fence is denied, the plans root itself included (listing or searching it reaches
every project). Everything else passes, as does every call in an unfenced
session. Two things inside the root stay readable: Claude Code's plan-mode
scratch files at its top level, which belong to no project, and of course the
fence itself. A hook that cannot read its input passes the call (fail-open). A
`git commit/tag -m` message and a heredoc printed by `cat` or read by
`git commit -F -` (how commit messages are written) are data, not paths, and are
not read.

The user may open paths of the plans root to one project, read-only, from an
unfenced terminal (`plaude --allow PATH PROJECT`; `plantree.allow_file()`). Read,
Grep and Glob then reach them, and so does a Bash line that is plainly a read: only
the commands in `READERS`, joined by `;`, `&&`, `||` or `|`, a `cd` only alone or
first and joined to the rest by `&&`, no substitution, parenthesis or heredoc, no `$` but
`$HOME`, `$PLANS_DIR` and `$CLAUDE_CONFIG_DIR`, and no redirection but from a file, to
`/dev/null` or between stdout and stderr. From a shell left inside an allowed path,
or inside the list's directory, only such a line runs. A symlink in an allowed path opens nothing
outside it. Every write stays denied. The list itself is the user's: a fenced
session's write tools and any Bash line that is not such a read are denied a word
reaching its directory, list or no list; such a line is also denied for a word
that merely names the directory (`plaude-fence`), however it would be used.

Known, accepted gaps -- this is a wall against reaching another project by
accident or by a plain command, not a sandbox:

- paths computed at run time: `$(...)` output, `$VAR` set earlier in the same
  command, `printf`/`base64`/`xxd` decoding, a path that python/perl/node code
  builds any other way than from home and quoted parts side by side, files of
  commands run with `sh script.sh`;
- another command's own directory option (`tar -C ~`, `sudo -D ~`): the words
  after it are not read from there;
- a process started outside the session's process tree (`sudo`, `ssh
  localhost`, `systemd-run`, `tmux new-window`, cron, `at`);
- Bash recursive searches rooted at `$HOME` or above (`grep -r x ~`, `find /`):
  denying every home-wide search would stop too much ordinary work; a search
  rooted at `~/.claude` itself is denied;
- symlinks outside the fence into another project, followed by a recursive
  search of their parent, or created and followed inside one command;
- a many-level glob outside the plans root that passes through a symlink into
  it (`cat ~/x/*/*/b1.md` with `~/x/l -> plans/beta`): matched by name only;
- an unquoted word that merely contains `env`/`unset` next to `-u PLANS_DIR` is
  refused even as data (`echo env -u PLANS_DIR`).
"""
import fnmatch
import glob
import itertools
import json
import os
import re
import shlex
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import plantree  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import rules  # noqa: E402

READ_TOOLS = ("Read", "Grep", "Glob")
TOOLS = ("Read", "Grep", "Glob", "Edit", "Write", "NotebookEdit", "MultiEdit", "Bash")
REASON = ("This session is fenced to the plan tree {fence} (PLANS_DIR): {path} is "
          "another project's plans. A fenced session and its agents read and write "
          "their own project's tree only.")
HINT = (" If this project needs it to work, that is the user's decision, not yours: ask "
        "them. In a normal terminal they can allow reading it with "
        "`plaude --allow {path} {project}`.")
READONLY = (" The user allowed it for reading only: use Read, Grep, Glob or a plain "
            "read command ({readers}) with nothing else on the line. Writing there "
            "stays refused.")
STORE = ("This session is fenced to the plan tree {fence} (PLANS_DIR): {path} reaches "
         "the list of what fenced sessions may read, which only the user changes, with "
         "`plaude --allow` and `plaude --disallow` in a normal terminal.")
ALLOWED_LINK = ("This session is fenced to the plan tree {fence} (PLANS_DIR): {link} is "
                "a symlink inside an allowed path to {target}, which is not allowed, and "
                "this command reads {path} recursively and can follow it. Point the "
                "command at a path that does not contain it.")
SEARCH = ("This session is fenced to the plan tree {fence} (PLANS_DIR): {path} holds "
          "every project's plans, and this command reads it recursively. Search your "
          "own tree ($PLANS_DIR) instead. For a repo's own files, drop the cd: use "
          "git -C <repo> or absolute paths.")
LINK = ("This session is fenced to the plan tree {fence} (PLANS_DIR): {link} is a "
        "symlink inside it to {target}, outside it, and this command reads {path} "
        "recursively and can follow that link out of the fence. Remove the link "
        "(`rm {link}`) or point the command at a path that does not contain it.")
UNFENCE = ("This session is fenced to the plan tree {fence} (PLANS_DIR): `{word}` "
           "would lift the fence. A fenced session and its agents keep PLANS_DIR.")
GLOB = re.compile(r"[*?\[]|[+@!]\(")
EXTGLOB = re.compile(r"[?*+@!]\(([^()]*)\)")
BUDGET = 3.0  # seconds for one whole call, well under the hook's 10 s timeout
TOO_MUCH = ("This command is too large for the plans fence to check in {budget:g} s "
            "(PLANS_DIR is set, and every word and pattern is checked against other "
            "projects' plans). Split it into smaller commands or narrow its globs.")
# Commands that read the directory they run in, recursively, when given no path.
BARE = {"rg", "ag", "ack", "find", "fd", "fdfind", "bfs", "tree", "du", "ug", "ugrep"}
GREPS = {"grep", "egrep", "fgrep", "zgrep"}
META = re.compile(r"\s|[;&|<>()`]|\$\(")
SEPARATORS = {";", "&&", "||", "|", "&", "(", ")", ";;", "|&"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish", "eval", "source", "."}
WRAPPERS = {"sudo", "nohup", "time", "command", "exec", "nice", "ionice", "timeout",
            "xargs", "stdbuf", "setsid", "watch", "builtin", "env", "doas"}
# Commands that do not read a directory recursively: pointing one of these at
# `~/.claude` is harmless. Anything else -- grep -r, rg, find, tar, du, cp -r,
# git -C -- reads below it.
FLAT = {"cd", "pushd", "popd", "ls", "stat", "test", "[", "[[", "echo", "printf",
        "mkdir", "realpath", "readlink", "dirname", "basename", "file", "export",
        "touch", "type", "which"}
DECLARERS = {"export", "declare", "typeset", "local", "readonly"}
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")
# Commands that never follow a symlink while recursing, or that apply the fence
# themselves: rooting them at a fence holding an outward symlink is harmless.
NOFOLLOW = {"plans", "plaude", "git"}
# The commands that may read an allowed path: none has an option that writes a file
# or runs a program.
READERS = ("cat", "head", "tail", "wc", "ls", "grep", "egrep", "fgrep", "stat", "diff",
           "cmp", "nl", "cut", "cd", "pwd", "echo", "true")
# the variables a plain read may name: set for the session, not by the line
VARIABLES = ("HOME", "PLANS_DIR", "CLAUDE_CONFIG_DIR")
VARIABLE = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))")
# what besides letters and digits can be a short option (`curl -#`, `zip -@`)
FLAGS = "#@?%!"
INTERPRETER = re.compile(r"^(python|pypy|perl|ruby|node|nodejs|deno|bun|php|lua)[\d.]*$")
NAMES_HOME = re.compile(r"home|expanduser|~", re.I)
# between two quoted parts of one path: `'a' / 'b'`, `"a", "b"`, `'a' + '/b'`
JOINT = re.compile(r"['\"`]\s*[,/+.]\s*['\"`]")
CHDIR = re.compile(r"^(?:-[A-Za-z0-9]*?C|--ch[dir]*(?:=|$))(.*)", re.S)
MAX_SCAN = 50000
MAX_DEPTH = 4
MAX_ALTERNATIVES = 64
MAX_MATCHES = 500
MAX_DIRS = 32  # directories one line may be in; past it, too much to check
# words bash puts before a command that still runs in this shell
KEYWORDS = {"{", "!", "if", "then", "elif", "else", "while", "until", "do"}


class OverBudget(Exception):
    """The call's work budget ran out: deny rather than race the hook timeout."""


DEADLINE = [None]


def tick():
    if DEADLINE[0] is not None and time.monotonic() > DEADLINE[0]:
        raise OverBudget()


def plans_root():
    return os.path.realpath(os.path.join(plantree.claude_dir(), "plans"))


def ancestors(root):
    """The directories a recursive read of reaches the plans root through: the
    configuration directory and every directory between it and the root."""
    top = os.path.realpath(plantree.claude_dir())
    found = {top, os.path.dirname(root)}
    walk = os.path.dirname(root)
    while walk.startswith(top + os.sep):
        found.add(walk)
        walk = os.path.dirname(walk)
    found.discard(root)
    return found


def braces(word):
    """Shell brace expansion of `word` ("a{b,c}d" -> "abd", "acd"), capped."""
    depth, start = 0, None
    for i, ch in enumerate(word):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0:
                inner, parts, level, last = word[start + 1:i], [], 0, 0
                for j, c in enumerate(inner):
                    level += c == "{"
                    level -= c == "}"
                    if c == "," and level == 0:
                        parts.append(inner[last:j])
                        last = j + 1
                if not parts:
                    continue
                parts.append(inner[last:])
                out = []
                for part in parts:
                    out.extend(braces(word[:start] + part + word[i + 1:]))
                    if len(out) >= MAX_ALTERNATIVES:
                        break
                return out[:MAX_ALTERNATIVES]
    return [word]


def attached(word):
    """What an option word may carry as a path. Where a short option's value
    starts depends on the command, so every place it could is returned: after
    any run of option letters (`-o../x`, `-ro../x`)."""
    if word.startswith("--"):
        found = [word.partition("=")[2]]
    else:
        end = 1
        while end < len(word) and (word[end].isalnum() or word[end] in FLAGS):
            end += 1
        found = [word[j:] for j in range(2, min(end + 1, len(word)))]
    return found + word.split(",")[1:]  # `-Wl,-o,../x`


def operands(word):
    """The paths one word of a call may name: itself, or for an option (`-...`)
    what is attached to it, or for `@file` the file too."""
    alts = braces(os.path.expandvars(word))
    if not any(a.startswith(("-", "@")) for a in alts):
        return [word]
    found = []
    for alt in alts:
        tick()
        if alt.startswith("-"):
            for value in attached(alt):
                if value:
                    found.extend(operands(value))
        else:
            found.append(alt)
            if alt.startswith("@") and "/" in alt:
                found.extend(operands(alt[1:]))
    return found


def component_match(pattern, name, dots=False):
    """A shell glob component against one name: a leading dot is matched only by
    a pattern that starts with one, as in the shell -- unless `dots`, for tools
    that match hidden names too."""
    if name.startswith(".") and not pattern.startswith(".") and not dots:
        return False
    if EXTGLOB.search(pattern):
        return re.fullmatch(extglob_regex(pattern), name, re.S) is not None
    return fnmatch.fnmatchcase(name, pattern)


def extglob_regex(pattern):
    """A regex for a component with bash extglob groups: `?(a|b)`, `*(..)`,
    `+(..)`, `@(..)` as in bash; `!(..)` as anything (a superset, so it can
    only deny more). Outside the groups, fnmatch's own translation."""
    out, last = [], 0
    for m in EXTGLOB.finditer(pattern):
        out.append(fnmatch.translate(pattern[last:m.start()])[4:-3])
        alts = "|".join(fnmatch.translate(a)[4:-3] for a in m.group(1).split("|"))
        kind = m.group(0)[0]
        out.append({"?": "(?:{})?", "*": "(?:{})*", "+": "(?:{})+", "@": "(?:{})",
                    "!": ".*"}[kind].format(alts))
        last = m.end()
    out.append(fnmatch.translate(pattern[last:])[4:-3])
    return "".join(out)


def symbolic(prefix, rest, root, dots=False):
    """What a glob `prefix/rest...` can reach on the way to the plans root,
    matched by name whether or not anything exists: the deepest ancestor of the
    root it can stop at, the root, or (when it gets there) paths below the root."""
    rel = os.path.relpath(root, prefix)
    if rel == ".":
        names = []
    elif rel.startswith(".."):
        return []
    else:
        names = rel.split(os.sep)
    for j, name in enumerate(names):
        if j == len(rest):
            return [os.path.join(prefix, *names[:j])]
        if "**" in rest[j]:
            if (not dots and any(n.startswith(".") for n in names[j:])
                    and not rest[j].startswith(".")):
                return []
            return [root]
        if not component_match(rest[j], name, dots):
            return []
    below = rest[len(names):]
    if not below:
        return [root]
    if any("**" in part for part in below):
        return [root]
    if not any(GLOB.search(part) for part in below):
        return [os.path.realpath(os.path.join(root, *below))]
    return matches(os.path.join(glob.escape(root), *below), dots)


def matches(pattern, dots=False):
    """What `pattern` matches on disk now, resolved and capped."""
    pattern = EXTGLOB.sub("*", pattern)  # glob has no extglob: match a superset
    try:
        found = glob.iglob(pattern, include_hidden=dots)
    except TypeError:  # before Python 3.11
        found = glob.iglob(pattern)
    out = []
    for p in itertools.islice(found, MAX_MATCHES):
        tick()
        out.append(os.path.realpath(p))
    return out


def clean(word):
    """`word` without what no file name can hold (NUL, a lone surrogate), which
    would otherwise raise in the path calls and let the whole line pass."""
    encoding = sys.getfilesystemencoding()
    return word.replace("\0", "").encode(encoding, "ignore").decode(encoding, "ignore")


def reach(word, cwd, dots=False, root=None):
    """Every resolved path `word` can denote: `~` and `$VARS` expanded, braces
    expanded, relative to `cwd`, globs matched (by name against the plans root
    and on disk), symlinks and `..` resolved."""
    found = []
    word = os.path.expanduser(os.path.expandvars(clean(word)))
    for alt in braces(word):
        tick()
        alt = os.path.expanduser(alt)
        if not os.path.isabs(alt):
            alt = os.path.join(cwd, alt)
        parts = alt.split(os.sep)
        first = next((i for i, part in enumerate(parts) if GLOB.search(part)), None)
        if first is None:
            found.append(os.path.realpath(alt))
            continue
        prefix = os.path.realpath(os.sep.join(parts[:first]) or os.sep)
        rest = [p for p in parts[first:] if p]
        root = root or plans_root()
        found.extend(symbolic(prefix, rest, root, dots))
        # On disk only where it is cheap: inside the root (one project's few
        # files), or a single wildcard component (one directory listing). A
        # many-level pattern from `/` or `~` is judged by name alone above --
        # `ls /*/*/*/*/*/*/zzz` would otherwise walk the whole disk.
        if (prefix == root or prefix.startswith(root + os.sep)
                or sum(1 for part in rest if GLOB.search(part)) <= 1):
            hits = matches(os.path.join(glob.escape(prefix), *rest), dots)
        else:
            hits = []
        found.extend(hits)
        # a pattern matching nothing is passed on as written: `> dir/new*`
        # creates that very file
        if not hits:
            found.append(os.path.realpath(alt))
    return found


def outside(real, root, fence):
    """Whether `real` is in the plans root but not in the fence."""
    if real == fence or real.startswith(fence + os.sep):
        return False
    if real == root:
        return True
    if not real.startswith(root + os.sep):
        return False
    rest = os.path.relpath(real, root)
    # plan mode's scratch file at the top of the root, owned by no project
    if os.sep not in rest and not rest.startswith(".") and not os.path.isdir(real):
        return False
    return True


def outward_links(tree, inside):
    """Every symlink in `tree` that resolves to an existing path outside all of
    `inside` (the fence and what the user allowed):
    a recursive reader that follows links (`grep -R`, `find -L`, `rg -L`,
    `cp -rL`, `tar -h`, `zip -r`) leaves the fence through one. Links are not
    followed while scanning, and the scan is capped."""
    found, stack, seen = [], [tree], 0
    while stack and seen < MAX_SCAN:
        try:
            entries = list(os.scandir(stack.pop()))
        except OSError:
            continue
        tick()
        for entry in entries:
            seen += 1
            if entry.is_symlink():
                real = os.path.realpath(entry.path)
                if os.path.exists(real) and not any(under(real, top) for top in inside):
                    found.append((entry.path, real))
            elif entry.is_dir(follow_symlinks=False):
                stack.append(entry.path)
    return sorted(found)


def under(path, top):
    """Whether `path` is `top` or below it (both resolved)."""
    return path == top or path.startswith(top.rstrip(os.sep) + os.sep)


class Check:
    """One call's checks against one fence."""

    def __init__(self, fence, allowed=(), guard=False):
        """`allowed`: paths this call may also read (empty for a write). `guard`:
        the call may write, so the allow list's own directory is refused."""
        self.fence = fence
        self.allowed = list(allowed)
        self.trees = [fence] + self.allowed
        store = plantree.allow_file()
        self.stores = ({os.path.realpath(os.path.dirname(store)), os.path.realpath(store)}
                       if guard else set())
        folder = os.path.basename(os.path.dirname(store))
        # the folder's name as a word of its own, not `plaude-fenceallow`
        self.named = re.compile(re.escape(folder) + r"(?![\w-])")
        self.root = plans_root()
        self.above = ancestors(self.root)
        self._links = None

    def links(self):
        """`outward_links` of the fence and of each allowed path, scanned once per
        call and only when a recursive read is rooted at or above part of them --
        most calls never pay for it."""
        if self._links is None:
            self._links = [pair for tree in self.trees
                           for pair in outward_links(tree, self.trees)]
        return self._links

    def link_below(self, real):
        """The first outward symlink at or below `real`, or None."""
        if not any(under(tree, real) or under(real, tree) for tree in self.trees):
            return None
        return next((pair for pair in self.links() if under(pair[0], real)), None)

    def followed(self, word, link):
        text = LINK if under(link[0], self.fence) else ALLOWED_LINK
        return text.format(fence=self.fence, link=link[0], target=link[1], path=word)

    def stored(self, value, cwd):
        """Whether `value` reaches the allow list or its directory."""
        return any(under(real, store) for store in self.stores
                   for real in reach(value, cwd, root=store))

    def anywhere(self, word, dirs, recursive=False, follows=False):
        """`path` from each directory the line may be in."""
        for cwd in list(dirs):
            reason = self.path(word, cwd, recursive, follows=follows)
            if reason:
                return reason
        return None

    def refusal(self, word, real):
        """The refusal for `word`, which resolves to `real` in another project, and
        what the user can do about it."""
        reason = REASON.format(fence=self.fence, path=word)
        if any(under(real, top) for top in plantree.allowed_paths(self.fence)):
            return reason + READONLY.format(readers=", ".join(READERS))
        project = os.path.basename(self.fence)
        if (real != self.root and os.path.exists(real)
                and os.path.realpath(os.path.join(self.root, project)) == self.fence):
            reason += HINT.format(path=shlex.quote(real), project=shlex.quote(project))
        return reason

    def path(self, word, cwd, recursive=False, dots=False, follows=False):
        """The refusal for `word` used as a path, or None. `recursive`: the
        command reads below it; `follows`: and may follow symlinks while doing so."""
        if not word:
            return None
        for value in operands(word):
            tick()
            if self.stores and self.stored(value, cwd):
                return STORE.format(fence=self.fence, path=word)
            # `cut -d.`, `sort -t/`: an attached delimiter is no tree to read
            read = value == word or value not in (".", "/", "./")
            for real in reach(value, cwd, dots):
                if (outside(real, self.root, self.fence)
                        and not any(under(real, top) for top in self.allowed)):
                    return self.refusal(word, real)
                if recursive and read and real in self.above:
                    return SEARCH.format(fence=self.fence, path=word)
                link = follows and read and self.link_below(real)
                if link:
                    return self.followed(word, link)
        return None

    def assignment(self, token):
        """The refusal for a `PLANS_DIR=...` naming anything but the fence."""
        name, _, value = token.partition("=")
        if name.rstrip("+") != "PLANS_DIR":
            return None
        value = os.path.expanduser(os.path.expandvars(clean(value)))
        if name.endswith("+") or not value or os.path.realpath(value) != self.fence:
            return UNFENCE.format(fence=self.fence, word=token)
        return None

    def env_option(self, tokens, i):
        """The refusal for `env`'s option at `tokens[i]`, and the next index."""
        flag = tokens[i]
        lifted = UNFENCE.format(fence=self.fence, word="env " + flag)
        if flag in ("-", "--ignore-environment"):
            return lifted, i + 1
        if flag.startswith("--unset"):
            name = flag.partition("=")[2] if "=" in flag else (
                tokens[i + 1] if i + 1 < len(tokens) else "")
            return (lifted if name == "PLANS_DIR" else None), i + (1 if "=" in flag else 2)
        if flag.startswith("--"):
            takes = flag in ("--chdir", "--split-string")
            return None, i + (2 if takes else 1)
        for k, letter in enumerate(flag[1:], 1):
            if letter == "i":
                return lifted, i + 1
            if letter in "uCS":
                value = flag[k + 1:]
                step = 1
                if not value:
                    value = tokens[i + 1] if i + 1 < len(tokens) else ""
                    step = 2
                if letter == "u" and value == "PLANS_DIR":
                    return lifted, i + step
                return None, i + step
        return None, i + 1

    def lift(self, tokens):
        """The refusal for an attempt anywhere in one simple command to drop
        `PLANS_DIR`, wherever the word sits: a wrapper's option values
        (`timeout -s KILL 5 env -u PLANS_DIR ...`) cannot hide it."""
        for k, token in enumerate(tokens):
            base, rest = os.path.basename(token), tokens[k + 1:]
            if base == "env":
                j = k + 1
                while j < len(tokens) and (tokens[j].startswith("-")
                                           or ASSIGNMENT.match(tokens[j])):
                    if not tokens[j].startswith("-"):
                        j += 1
                        continue
                    reason, j = self.env_option(tokens, j)
                    if reason:
                        return reason
            elif base == "unset" and "PLANS_DIR" in rest:
                return UNFENCE.format(fence=self.fence, word="unset PLANS_DIR")
            elif (base in DECLARERS and "PLANS_DIR" in rest
                  and any(re.match(r"^(-[A-Za-z]*n|\+[A-Za-z]*x)", a) for a in rest)):
                return UNFENCE.format(fence=self.fence, word=base + " -n PLANS_DIR")
            elif base == "exec" and any(re.match(r"^-[A-Za-z]*c", a) for a in
                                        itertools.takewhile(lambda a: a.startswith("-"), rest)):
                return UNFENCE.format(fence=self.fence, word="exec -c")
        return None

    def program(self, tokens):
        """Where the command of one simple command sits: its index, its name (None
        without one) and the assignments before it."""
        i, assigned = 0, []
        while i < len(tokens):
            token = tokens[i]
            if ASSIGNMENT.match(token):
                assigned.append(token)
                i += 1
                continue
            base = os.path.basename(token)
            if base == "env":
                i += 1
                while i < len(tokens) and tokens[i].startswith("-"):
                    i = self.env_option(tokens, i)[1]
                continue
            if base in WRAPPERS:
                i += 1
                while i < len(tokens) and (tokens[i].startswith("-")
                                           or re.match(r"^\d+[smhd]?$", tokens[i])):
                    i += 1
                continue
            return i, base, assigned
        return i, None, assigned

    def names(self, command, depth=0):
        """The refusal for a word naming the list's folder, anywhere on the line:
        a second wall for the list, run over the whole line before any path is
        judged, so nothing the path reading does or fails at gets round it."""
        if depth > MAX_DEPTH:
            return None
        command, bodies = heredocs(command)
        for body in bodies:
            reason = self.names(body, depth + 1)
            if reason:
                return reason
        for tokens in segments(command):
            tick()
            i, name, _ = self.program(tokens)
            skip = {i + 1 + k for k in git_message(name, tokens[i + 1:])}
            for k, token in enumerate(tokens):
                if k in skip:
                    continue
                if self.named.search(re.sub(r"['\"\\]", "", token)):
                    return STORE.format(fence=self.fence, path=token)
                reason = META.search(token) and self.names(token, depth + 1)
                if reason:
                    return reason
        return None

    def command(self, command, dirs, depth=0, lifts=True, parsed=None):
        """The refusal for a Bash command line, or None. `dirs`: the directories
        it may be in, to which its `cd`s are added. `lifts`: also refuse an
        attempt to drop `PLANS_DIR` -- off for a quoted argument of a command that
        does not run it (`grep 'env -u PLANS_DIR'` is a search, not a lift).
        `parsed`: the simple commands, when `plain_read` already split the line."""
        if depth > MAX_DEPTH:
            return None
        if depth == 0:
            self.plain = parsed is not None
        command, bodies = heredocs(command) if parsed is None else ("", [])
        coded = False
        for segment in segments(command) if parsed is None else parsed:
            tick()
            coded = coded or interprets(segment)
            reason = self.segment(segment, dirs, depth, lifts)
            if reason:
                return reason
        # after the line, so that a body is judged from where its `cd`s lead
        for body in bodies:
            reason = (coded and self.code(body)) or self.command(body, dirs, depth + 1)
            if reason:
                return reason
        return None

    def code(self, text):
        """The refusal for interpreter code that names home and, in quoted parts
        side by side, a path under the configuration directory."""
        if not NAMES_HOME.search(text):
            return None
        parent, name = os.path.split(os.path.normpath(plantree.claude_dir()))
        for part in re.findall(r"(?<![\w.-])" + re.escape(name) + r"(?![\w.-])[^'\"`\n]*",
                               JOINT.sub("/", text)):
            reason = self.path(os.path.join(parent, part), parent, recursive=True, follows=True)
            if reason:
                return reason
        return None

    def move(self, args, dirs):
        """Note where `cd args` may leave the shell. A plain read has one `cd`,
        first and `&&`-joined, so it is there and nowhere else; on any other line
        it may not happen, or not last (`(cd x)`, `cd x | ..`, `popd`, `cd -`),
        so where the line was stays possible."""
        targets = [a for a in args if not a.startswith("-")]
        if self.plain:
            targets = targets[:1] or ["~"]
            found = [os.path.realpath(os.path.join(
                dirs[0], os.path.expanduser(os.path.expandvars(targets[0]))))]
            dirs[:] = found
            return
        # `~` as well: `cd`, `cd >f` and `cd -P` go home
        for target in targets + ["~"]:
            for cwd in list(dirs):
                for real in reach(target, cwd):
                    if real not in dirs:
                        dirs.append(real)
                    if len(dirs) > MAX_DIRS:
                        raise OverBudget()

    def segment(self, tokens, dirs, depth, lifts=True):
        """The refusal for one simple command, or None."""
        if not self.plain:
            for target in env_chdirs(tokens):
                self.move([target], dirs)
        # the environment: assignments, wrappers and `env`'s own options
        i, name, assigned = self.program(tokens)
        for token in assigned:
            reason = (self.assignment(token)
                      or self.anywhere(token.partition("=")[2], dirs))
            if reason:
                return reason
        args = tokens[i + 1:] if name else []
        reason = lifts and self.lift(tokens)
        if reason:
            return reason
        # a quoted word is run as a command only by a shell or a runner on the line
        runs = any(os.path.basename(t) in SHELLS or os.path.basename(t) in RUNNERS
                   for t in tokens)
        for token in args:
            if re.match(r"^PLANS_DIR\+?=", token):
                reason = self.assignment(token)
                if reason:
                    return reason
        recursive = name is not None and (
            name not in FLAT or (name == "ls" and any(
                a.startswith("--recursive") or (re.match(r"^-[A-Za-z]*R", a))
                for a in args)))
        follows = recursive and name not in NOFOLLOW
        for here in [os.path.realpath(d) for d in dirs]:
            if recursive and reads_cwd(name, args) and not any(
                    os.path.lexists(os.path.join(here, os.path.expanduser(os.path.expandvars(a))))
                    for a in args if not a.startswith("-")):
                # no path argument: it reads the directory it runs in (`grep -r x`,
                # `rg x`, `find`, `ls -R`), judged as if it had been named
                reason = self.path(".", here, recursive=True, follows=follows)
                if reason:
                    return reason
        skip = {i + 1 + k for k in git_message(name, args)}
        if name:
            skip.add(i)
            # the command word itself, when it is a path: another project's script
            if "/" in tokens[i]:
                reason = self.anywhere(tokens[i], dirs)
                if reason:
                    return reason
        coded = not self.plain and interprets(tokens)
        for k, token in enumerate(tokens):
            if k in skip:
                continue
            reason = coded and self.code(token)
            if reason:
                return reason
            if META.search(token):
                # a `cd` in a string a shell runs (`eval`) moves this line too
                inner = dirs if runs and not self.plain else list(dirs)
                reason = self.command(token, inner, depth + 1, lifts and runs)
                if reason:
                    return reason
            pieces = re.split(r"[=:;|&<>()`\"']", token)
            if token.startswith("-") and len(pieces) > 1:
                pieces.append(token)  # `-o../a=b/..` is one value
            for piece in pieces:
                reason = self.anywhere(piece.strip(), dirs, recursive and k > i,
                                       follows=follows and k > i)
                if reason:
                    return reason
        moved = tokens[i:]
        while moved and moved[0] in KEYWORDS:
            moved = moved[1:]
        if moved and moved[0] in ("cd", "pushd"):
            self.move(moved[1:], dirs)
        return None

RUNNERS = {"su", "ssh", "watch", "xargs", "parallel", "tmux", "screen", "script",
           "nohup", "timeout", "setsid", "env", "sudo", "doas", "find", "exec", "flock",
           "systemd-run", "chroot", "unshare", "nice", "stdbuf", "time", "command"}


def interprets(tokens):
    """Whether one simple command runs a language whose code it may carry."""
    return any(INTERPRETER.match(os.path.basename(t)) for t in tokens)


def env_chdirs(tokens):
    """The directories `env -C DIR`/`--chdir=DIR` may name. Any `-C` after an `env`
    counts: one directory too many only denies more."""
    k = next((k for k, t in enumerate(tokens) if os.path.basename(t) == "env"), len(tokens))
    found = []
    for token, after in zip(tokens[k + 1:], tokens[k + 2:] + [""]):
        match = CHDIR.match(token)
        if match:
            found.append(match.group(1) or after)
    return found


def reads_cwd(name, args):
    """Whether `name args`, given no path, reads its working directory recursively."""
    if name in BARE:
        return True
    flags = [a for a in args if a.startswith("-")]
    if name in GREPS:
        return any(a in ("--recursive", "--dereference-recursive", "-d")
                   or a.startswith("--directories=rec")
                   or re.match(r"^-[A-Za-z]*[rR]", a) for a in flags)
    if name == "ls":
        return any(a == "--recursive" or re.match(r"^-[A-Za-z]*R", a) for a in flags)
    return name == "git" and args[:1] == ["grep"]


def git_message(name, args):
    """The positions in `args` holding a `git commit|tag|merge|stash -m` message,
    which is text rather than a path -- unless it runs a command substitution."""
    if name != "git":
        return set()
    sub = next((a for a in args if not a.startswith("-")), None)
    if sub not in ("commit", "tag", "merge", "stash", "notes", "revert"):
        return set()
    found = set()
    for k, arg in enumerate(args):
        if arg in ("-m", "--message") and k + 1 < len(args):
            found.add(k + 1)
        elif arg.startswith("--message=") or (arg.startswith("-m") and len(arg) > 2):
            found.add(k)
    return {k for k in found if "$(" not in args[k] and "`" not in args[k]}


RUNS = re.compile(r"(^|[\s|;&(`])(bash|sh|zsh|dash|ksh|fish|eval|source|\.)(\s|$)")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def heredocs(command):
    """`command` without its heredoc bodies, and the bodies worth reading as
    commands. A body is data -- not read -- only when all of these hold: it is fed
    to a plain `cat` or is a `git commit|tag -F -` message; the heredoc's output is
    not piped (`| sh`, `> >(sh)`) nor handed to a shell on the same line; and,
    with an unquoted delimiter, the body runs no `$(...)` or backtick
    substitution (which the shell would execute while expanding it)."""
    bodies, out, lines, k = [], [], command.split("\n"), 0
    while k < len(lines):
        line = lines[k]
        out.append(line)
        k += 1
        for match in HEREDOC.finditer(line):
            end, body = match.group(2), []
            while k < len(lines) and lines[k].strip() != end:
                body.append(lines[k])
                k += 1
            k += 1
            text = "\n".join(body)
            words = re.split(r"[;&|(`]", line[:match.start()])[-1].split()
            tail = line[match.end():]
            if k < len(lines) and lines[k].lstrip().startswith(")"):
                tail += lines[k]  # `$(cat <<EOF ... EOF\n) | sh`
            data = bool(words) and (os.path.basename(words[0].strip("\"'")) == "cat"
                                    or stdin_message(words))
            piped = "|" in tail or ">(" in tail or RUNS.search(line)
            runs = not match.group(1) and ("$(" in text or "`" in text)
            if not data or piped or runs:
                bodies.append(text)
    return "\n".join(out), bodies


def stdin_message(words):
    """Whether `words` is a `git commit|tag|notes|merge` taking its message from
    stdin (`-F -`, `--file=-`, `-F /dev/stdin`)."""
    if os.path.basename(words[0]) != "git" or not any(
            w in ("commit", "tag", "notes", "merge") for w in words):
        return False
    stdin = ("-", "/dev/stdin")
    for a, b in zip(words, words[1:] + [""]):
        if a in ("-F", "--file") and b in stdin:
            return True
        if a.startswith("--file=") and a[7:] in stdin or a.startswith("-F") and a[2:] in stdin:
            return True
    return False


ANSI_C = re.compile(r"\\(x[0-9A-Fa-f]{1,2}|u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8}|[0-7]{1,3}"
                    r"|c.|.)", re.S)
ANSI_C_SIMPLE = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f",
                 "v": "\v", "e": "\x1b", "E": "\x1b"}


def ansi_c(body):
    """The text of a `$'...'` word's body, bash's escapes decoded: it ends at a
    NUL, as in bash."""
    def one(m):
        code = m.group(1)
        if code[0] in "xuU":
            point = int(code[1:], 16)
            return chr(point) if point <= sys.maxunicode else "\ufffd"
        if code[0] in "01234567":
            return chr(int(code, 8))
        if code[0] == "c" and len(code) == 2:
            return chr(ord(code[1]) & 31)
        return ANSI_C_SIMPLE.get(code, code)
    return ANSI_C.sub(one, body).partition("\0")[0]


def single(text):
    return "'" + text.replace("'", "'\\''") + "'"


def prepare(command):
    """`command` as plain POSIX shell words for `shlex`: comments removed (a `#`
    starting a word, to the end of its line -- not `a#b`, not inside quotes),
    `$'...'` decoded into a single-quoted word, `$"..."` read as `"..."`, and
    extglob groups (`+(a|b)`) quoted so their `(`/`|` stay in the word."""
    out, i, n = [], 0, len(command)
    start = True  # at the start of a word
    while i < n:
        ch = command[i]
        if ch == "\\" and command[i + 1:i + 2] == "\n":
            i += 2  # a continued line
            continue
        if ch == "\\" and i + 1 < n:
            out.append(command[i:i + 2])
            i += 2
            start = False
            continue
        if ch == "#" and start:
            while i < n and command[i] != "\n":
                i += 1
            continue
        if ch == "$" and command[i + 1:i + 2] == "'":
            j, body = i + 2, []
            while j < n and command[j] != "'":
                body.append(command[j:j + 2] if command[j] == "\\" else command[j])
                j += 2 if command[j] == "\\" else 1
            out.append(single(ansi_c("".join(body))))
            i, start = j + 1, False
            continue
        if ch == "$" and command[i + 1:i + 2] == '"':
            i += 1
            continue
        if ch == "'":
            j = command.find("'", i + 1)
            j = n if j < 0 else j
            out.append(command[i:j + 1])
            i, start = j + 1, False
            continue
        if ch == '"':
            j = i + 1
            while j < n and command[j] != '"':
                j += 2 if command[j] == "\\" else 1
            out.append(command[i:j + 1].replace("\\\n", ""))
            i, start = j + 1, False
            continue
        if ch in "?*+@!" and command[i + 1:i + 2] == "(":
            m = EXTGLOB.match(command, i)
            if m:
                out.append(single(m.group(0)))
                i, start = m.end(), False
                continue
        out.append(ch)
        start = ch in " \t\n;&|()<>"
        i += 1
    return "".join(out)


def segments(command):
    """The simple commands of a command line, each as its list of words,
    redirection targets last: a leading one (`> f /bin/cat x`) is a path, never
    the command's name."""
    command = prepare(command).replace("\n", " ; ")
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.commenters = ""
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        tokens = command.split()
    words, targets, redirect = [], [], False
    for token in tokens + [";"]:
        if token in SEPARATORS or (token and set(token) <= set("();|&")):
            if words or targets:
                # redirections alone (`> f`) still name their targets as paths
                yield (words or ["test"]) + targets
            words, targets, redirect = [], [], False
        elif set(token) & set("<>") and set(token) <= set("<>&|0123456789"):
            redirect = True
            if words and words[-1].isdigit():  # `2> f`, or a word: checked either way
                targets.append(words.pop())
        elif redirect:
            targets.append(token)
            redirect = False
        else:
            words.append(token)


def lex(command):
    """A Bash line as `(operator, text)` pairs with quoting kept apart from syntax,
    so that a quoted `<` or `;` is a word, never an operator. None for anything bash
    could read otherwise than as written: a substitution, any `$` but a plain
    `$HOME`-like one, a parenthesis, `~+`/`~-`, a control character, an unclosed
    quote."""
    if any(ch < " " and ch not in "\t\n" for ch in command):
        return None
    tokens, word, quote, i = [], None, "", 0
    while i < len(command):
        ch, after = command[i], command[i + 1:i + 2]
        if quote == "'":
            if ch == quote:
                quote = ""
            else:
                word += ch
        elif ch == "`":
            return None
        elif ch == "$":
            found = VARIABLE.match(command, i)
            name = found and (found.group(1) or found.group(2))
            if name not in VARIABLES or name not in os.environ:
                return None
            word = (word or "") + found.group(0)
            i = found.end()
            continue
        elif ch == "\\":
            if after in ("", "\n"):
                return None
            if quote and after not in '$`"\\':
                word += ch
            else:
                word = (word or "") + after
                i += 1
        elif quote:
            if ch == quote:
                quote = ""
            else:
                word += ch
        elif ch in "'\"":
            quote, word = ch, word or ""
        elif ch in "()" or (ch == "~" and word is None and after not in ("", "/", " ", "\n")):
            return None
        elif ch == "#" and word is None:
            while i < len(command) and command[i] != "\n":
                i += 1
            continue
        elif ch in " \t\n;&|<>":
            if word is not None:
                # digits against a redirection are its descriptor, not a word
                if not (ch in "<>" and word.isdigit()):
                    tokens.append((False, word))
                word = None
            if ch == "\n":
                tokens.append((True, ";"))
            elif ch not in " \t":
                j = i
                while j < len(command) and command[j] in ";&|<>":
                    j += 1
                tokens.append((True, command[i:j]))
                i = j
                continue
        else:
            word = (word or "") + ch
        i += 1
    if quote:
        return None
    if word is not None:
        tokens.append((False, word))
    return tokens


def plain_read(command):
    """The simple commands of a Bash line that is clearly a read and nothing else --
    the only kind that may reach an allowed path or name the allow list -- each as
    its words, redirection targets last. None when unsure."""
    tokens = lex(command)
    if tokens is None:
        return None
    found, words, targets, redirect, broken = [], [], [], None, False
    for operator, text in tokens + [(True, ";")]:
        if redirect:
            if operator or (redirect == ">&" and text not in ("1", "2")
                            or redirect in (">", ">>", "&>") and text != "/dev/null"):
                return None
            targets.append(text)
            redirect = None
        elif not operator:
            # after `cd x ... ;` a command runs even where the `cd` failed, from
            # another directory than the one it is judged from
            if broken:
                return None
            words.append(text)
        elif text in ("<", ">", ">>", "&>", ">&"):
            redirect = text
        elif text not in (";", "&&", "||", "|"):
            return None
        elif words or targets or found:
            broken = broken or bool(found and found[0][0] == "cd" and text in (";", "||"))
            if not words and not targets:
                continue
            if not words or words[0] not in READERS:
                return None
            # a `cd` that may be skipped, fail or run in a pipe, or go elsewhere
            # than it says, would leave later relative words read from another
            # directory than judged
            if words[0] == "cd" and not (
                    not found and text in ("&&", ";") and len(words) == 2
                    and not re.search(r"^-|[*?\[{$]|(^|/)\.\.(/|$)", words[1])):
                return None
            found.append(words + targets)
            broken = broken or words[0] == "cd" and text == ";"
            words, targets = [], []
    return found


def denial(event):
    """The refusal reason for this call, or None to let it pass. The whole call
    has one time budget; running out of it denies (fail closed) instead of
    racing the hook's timeout."""
    DEADLINE[0] = time.monotonic() + BUDGET
    try:
        why = judge(event)
        return rules.tied("fence", why) if why else None
    except OverBudget:
        return rules.tied("hook", TOO_MUCH.format(budget=BUDGET))
    finally:
        DEADLINE[0] = None


def grep_reaches(check, base, args):
    """The refusal for a Grep rooted above the configuration directory (`~`,
    `/`): Claude Code's Grep runs ripgrep with `--hidden`, so it reaches
    `~/.claude/plans`, unless its `glob` matches no file under the plans root
    outside the fence (checked on disk, by name, within the budget)."""
    top = os.path.realpath(plantree.claude_dir())
    if under(base, top) or not under(top, base):
        return None
    pattern = args.get("glob")
    if pattern and not pattern.startswith("!") and not args.get("type"):
        names = braces(pattern)
        hit = False
        for folder, dirs, files in os.walk(check.root):
            tick()
            if under(os.path.realpath(folder), check.fence):
                dirs[:] = []
                continue
            rel = os.path.relpath(folder, check.root)
            for f in files:
                path = f if rel == "." else os.path.join(rel, f)
                if any(fnmatch.fnmatchcase(f, n) or fnmatch.fnmatchcase(path, n.lstrip("/"))
                       or fnmatch.fnmatchcase(path, n.replace("**/", "")) for n in names):
                    hit = True
                    break
            if hit:
                break
        if not hit:
            return None
    return SEARCH.format(fence=check.fence, path=base) + (
        " Claude Code's Grep searches hidden directories, so a search rooted here "
        "reaches every project's plans; give a narrower path, or a `glob` that "
        "matches none of their files.")


def judge(event):
    fence = plantree.fence()
    tool = event.get("tool_name")
    if fence is None or tool not in TOOLS:
        return None
    cwd = event.get("cwd") or os.getcwd()
    args = event.get("tool_input") or {}
    parsed = plain_read(args.get("command") or "") if tool == "Bash" else None
    reads = parsed is not None if tool == "Bash" else tool in READ_TOOLS
    check = Check(fence, plantree.allowed_paths(fence) if reads else (), guard=not reads)
    if tool == "Bash":
        if (args.get("command") or "").strip() == "cd":
            return None  # what the refusals below say to run
        # a shell left in an allowed path or in the list's directory: a command
        # that names no file (`tar x`) would still write there
        here = os.path.realpath(cwd)
        if not reads and any(under(here, store) for store in check.stores):
            return (STORE.format(fence=fence, path=cwd)
                    + " Run `cd` alone to leave it first.")
        if not reads and not under(here, fence) and any(
                under(here, top) for top in plantree.allowed_paths(fence)):
            return check.refusal(cwd, here) + " Run `cd` alone to leave it first."
        command = args.get("command") or ""
        return ((check.stores and check.names(command))
                or check.command(command, [cwd], parsed=parsed) or None)
    if tool in ("Grep", "Glob"):
        base = args.get("path") or cwd
        pattern = args.get("pattern") or ""
        reason = check.path(base, cwd, recursive=tool == "Grep",
                            follows=tool == "Grep" or "**" in pattern)
        if reason:
            return reason
        if tool == "Grep":
            real = os.path.realpath(os.path.join(cwd, os.path.expanduser(base)))
            return grep_reaches(check, real, args) or (
                args.get("glob") and check.path(args["glob"], real, dots=True)) or None
        if not pattern:
            return None
        base = os.path.join(cwd, os.path.expanduser(base))
        return check.path(pattern if os.path.isabs(os.path.expanduser(pattern))
                          else os.path.join(base, pattern), cwd, dots=True)
    path = args.get("file_path") or args.get("notebook_path") or args.get("path")
    return check.path(path, cwd) if path else None


def decide(event):
    return "deny" if denial(event) else None


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    if (event.get("hook_event_name") or "PreToolUse") != "PreToolUse":
        return
    try:
        reason = denial(event)
    except Exception:  # fail-open: a broken hook must not stall every call
        return
    if reason:
        json.dump(rules.deny(reason.rules, reason), sys.stdout)


if __name__ == "__main__":
    main()

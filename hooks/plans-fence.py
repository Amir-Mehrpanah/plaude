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
  (`bash -c "..."`, `sh -c '...'`, `eval`) and heredocs fed to anything but `cat`;
- relative words against the directory a `cd`/`pushd` earlier in the line moved to;
- glob and brace patterns (`plan?`, `*`, `**`, `{a,b}`) by what they can match: the
  pattern is matched component by component against the plans root and, below
  it, against what is on disk -- `~/.claude/*/other/x.md` is denied;
- a recursive reader (`grep -r`, `rg`, `find`, `tar`, `du`, `ls -R`, `cp -r`,
  anything not on a short list of non-recursive commands) pointed at an ancestor
  of the plans root inside the configuration directory (`~/.claude`); Grep's
  `path` likewise, and a Glob pattern that can descend into the root;
- an attempt to lift the fence itself: `unset PLANS_DIR`, `env -u PLANS_DIR`,
  `env -i`, `export -n PLANS_DIR`, or a `PLANS_DIR=` assignment naming any other
  directory than the fence.

Fail-closed only where it matters: a path inside the plans root and outside the
fence is denied, the plans root itself included (listing or searching it reaches
every project). Everything else passes, as does every call in an unfenced
session. Two things inside the root stay readable: Claude Code's plan-mode
scratch files at its top level, which belong to no project, and of course the
fence itself. A hook that cannot read its input passes the call (fail-open). A
`git commit/tag -m` message and a heredoc fed to `cat` (how commit messages are
written) are data, not paths, and are not read.

Known, accepted gaps -- this is a wall against reaching another project by
accident or by a plain command, not a sandbox:

- paths computed at run time: `$(...)` output, `$VAR` set earlier in the same
  command, `printf`/`base64`/`xxd` decoding, string building in python/perl/node
  `-c` scripts, files of commands run with `sh script.sh`;
- a process started with a fresh environment that drops `PLANS_DIR` without
  saying so (`sudo`, `su -`, `ssh localhost`, `systemd-run`, cron, `at`);
- recursive searches rooted at `$HOME` or above (`grep -r x ~`, `find / ...`):
  denying every home-wide search would stop too much ordinary work, and the
  plans live under a hidden directory that shell globs, `rg` and Glob skip by
  default; a search rooted at `~/.claude` itself is denied;
- symlinks created and followed inside one command (`ln -s ... l && cat l/x`).
"""
import fnmatch
import glob
import itertools
import json
import os
import re
import shlex
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import plantree  # noqa: E402

TOOLS = ("Read", "Grep", "Glob", "Edit", "Write", "NotebookEdit", "MultiEdit", "Bash")
REASON = ("This session is fenced to the plan tree {fence} (PLANS_DIR): {path} is "
          "another project's plans. A fenced session and its agents read and write "
          "their own project's tree only.")
SEARCH = ("This session is fenced to the plan tree {fence} (PLANS_DIR): {path} holds "
          "every project's plans, and this command reads it recursively. Search your "
          "own tree ($PLANS_DIR) instead.")
UNFENCE = ("This session is fenced to the plan tree {fence} (PLANS_DIR): `{word}` "
           "would lift the fence. A fenced session and its agents keep PLANS_DIR.")
GLOB = re.compile(r"[*?\[]")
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
MAX_DEPTH = 4
MAX_ALTERNATIVES = 64
MAX_MATCHES = 500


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


def component_match(pattern, name, dots=False):
    """A shell glob component against one name: a leading dot is matched only by
    a pattern that starts with one, as in the shell -- unless `dots`, for tools
    that match hidden names too."""
    if name.startswith(".") and not pattern.startswith(".") and not dots:
        return False
    return fnmatch.fnmatchcase(name, pattern)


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
    try:
        found = glob.iglob(pattern, include_hidden=dots)
    except TypeError:  # before Python 3.11
        found = glob.iglob(pattern)
    return [os.path.realpath(p) for p in itertools.islice(found, MAX_MATCHES)]


def reach(word, cwd, dots=False):
    """Every resolved path `word` can denote: `~` and `$VARS` expanded, braces
    expanded, relative to `cwd`, globs matched (by name against the plans root
    and on disk), symlinks and `..` resolved."""
    found = []
    word = os.path.expanduser(os.path.expandvars(word))
    for alt in braces(word):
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
        found.extend(symbolic(prefix, rest, plans_root(), dots))
        found.extend(matches(os.path.join(glob.escape(prefix), *rest), dots))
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


class Check:
    """One call's checks against one fence."""

    def __init__(self, fence):
        self.fence = fence
        self.root = plans_root()
        self.above = ancestors(self.root)

    def path(self, word, cwd, recursive=False, dots=False):
        """The refusal for `word` used as a path, or None."""
        if not word or word.startswith("-"):
            return None
        for real in reach(word, cwd, dots):
            if outside(real, self.root, self.fence):
                return REASON.format(fence=self.fence, path=word)
            if recursive and real in self.above:
                return SEARCH.format(fence=self.fence, path=word)
        return None

    def assignment(self, token):
        """The refusal for a `PLANS_DIR=...` naming anything but the fence."""
        name, _, value = token.partition("=")
        if name.rstrip("+") != "PLANS_DIR":
            return None
        value = os.path.expanduser(os.path.expandvars(value))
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

    def command(self, command, cwd, depth=0):
        """The refusal for a Bash command line, or None."""
        if depth > MAX_DEPTH:
            return None
        command, bodies = heredocs(command)
        for body in bodies:
            reason = self.command(body, cwd, depth + 1)
            if reason:
                return reason
        for segment in segments(command):
            reason, cwd = self.segment(segment, cwd, depth)
            if reason:
                return reason
        return None

    def segment(self, tokens, cwd, depth):
        """The refusal for one simple command, and the directory it leaves."""
        # the environment: assignments, wrappers and `env`'s own options
        i, name = 0, None
        while i < len(tokens):
            token = tokens[i]
            if "=" in token and re.match(r"^[A-Za-z_][A-Za-z0-9_]*\+?=", token):
                reason = (self.assignment(token)
                          or self.path(token.partition("=")[2], cwd))
                if reason:
                    return reason, cwd
                i += 1
                continue
            base = os.path.basename(token)
            if base == "env":
                i += 1
                while i < len(tokens) and tokens[i].startswith("-"):
                    reason, i = self.env_option(tokens, i)
                    if reason:
                        return reason, cwd
                continue
            if base in WRAPPERS:
                i += 1
                while i < len(tokens) and (tokens[i].startswith("-")
                                           or re.match(r"^\d+[smhd]?$", tokens[i])):
                    i += 1
                continue
            name = base
            break
        args = tokens[i + 1:] if name else []
        if name == "unset" and "PLANS_DIR" in args:
            return UNFENCE.format(fence=self.fence, word="unset PLANS_DIR"), cwd
        if (name in ("export", "declare", "typeset", "local", "readonly")
                and "PLANS_DIR" in args
                and any(a in ("-n", "+x") or a.startswith("-n") for a in args)):
            return UNFENCE.format(fence=self.fence, word=name + " -n PLANS_DIR"), cwd
        for token in args:
            if re.match(r"^PLANS_DIR\+?=", token):
                reason = self.assignment(token)
                if reason:
                    return reason, cwd
        recursive = name is not None and (
            name not in FLAT or (name == "ls" and any(
                a.startswith("--recursive") or (re.match(r"^-[A-Za-z]*R", a))
                for a in args)))
        skip = {i + 1 + k for k in git_message(name, args)}
        if name:
            skip.add(i)
            # the command word itself, when it is a path: another project's script
            if "/" in tokens[i]:
                reason = self.path(tokens[i], cwd)
                if reason:
                    return reason, cwd
        for k, token in enumerate(tokens):
            if k in skip:
                continue
            if META.search(token):
                reason = self.command(token, cwd, depth + 1)
                if reason:
                    return reason, cwd
            for piece in re.split(r"[=:;|&<>()`\"']", token):
                reason = self.path(piece.strip(), cwd, recursive and k > i)
                if reason:
                    return reason, cwd
        if name in ("cd", "pushd"):
            target = next((a for a in args if not a.startswith("-")), "~")
            if not GLOB.search(target):
                cwd = os.path.realpath(os.path.join(
                    cwd, os.path.expanduser(os.path.expandvars(target))))
        return None, cwd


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
    commands: those fed to anything but a plain `cat` (which only prints its text,
    unless the line hands that text to a shell)."""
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
            words = re.split(r"[;&|(`]", line[:match.start()])[-1].split()
            printed = (words and os.path.basename(words[0].strip("\"'")) == "cat"
                       and not RUNS.search(line))
            if not printed:
                bodies.append("\n".join(body))
    return "\n".join(out), bodies


def segments(command):
    """The simple commands of a command line, each as its list of words."""
    command = command.replace("\n", " ; ")
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        tokens = command.split()
    current = []
    for token in tokens:
        if token in SEPARATORS or (token and set(token) <= set("();|&")):
            if current:
                yield current
            current = []
        elif token and set(token) <= set("<>&0123456789") and not token.isdigit():
            continue  # a redirection operator; the word after it is a path
        else:
            current.append(token)
    if current:
        yield current


def denial(event):
    """The refusal reason for this call, or None to let it pass."""
    fence = plantree.fence()
    tool = event.get("tool_name")
    if fence is None or tool not in TOOLS:
        return None
    check = Check(fence)
    cwd = event.get("cwd") or os.getcwd()
    args = event.get("tool_input") or {}
    if tool == "Bash":
        return check.command(args.get("command") or "", cwd)
    if tool in ("Grep", "Glob"):
        base = args.get("path") or cwd
        reason = check.path(base, cwd, recursive=tool == "Grep")
        if reason or tool == "Grep":
            return reason
        pattern = args.get("pattern") or ""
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
        json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                          "permissionDecision": "deny",
                                          "permissionDecisionReason": reason}},
                  sys.stdout)


if __name__ == "__main__":
    main()

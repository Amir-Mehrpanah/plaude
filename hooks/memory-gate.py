#!/usr/bin/env python3
"""PreToolUse hook: Claude writes auto-memory only with the user's say-so.

Auto-memory lives in ${CLAUDE_CONFIG_DIR:-~/.claude}/projects/<project>/memory/
(MEMORY.md and one .md file per memory). A file tool (Edit, Write, MultiEdit,
NotebookEdit) aimed inside such a directory, or a Bash command that may write in
one, gets permissionDecision "ask": Claude Code shows the user a prompt and the
write runs only if they approve. Everything else, and unparseable hook input,
passes silently.

A Bash command that names a memory path (or runs inside one) is split as the shell
splits it, and passes only when every part is known not to write there:
  * a reader (cat, grep, git log ...) with no redirection into memory;
  * git add, commit or push in a repository elsewhere;
  * tee or cp whose destination is a plain path elsewhere;
  * a command that does not get the path at all;
  * a script file that gets the path on stdin only, as data (a hook under test).
Whatever is unclear asks: inline code, an unknown program given the path, a
variable as destination or as the script fed such text, xargs, writing text that names memory into a file that
could be a script, a line this hook cannot parse. A script file whose own code
writes to memory is not seen when it is run by name alone.
"""
import json
import os
import re
import sys

FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
MEMORY = re.compile(r"(?<![\w.-])projects/+[^/\s]+/+memory(?![\w.-])")
PROJECTS = re.compile(r"(?:\.claude|CLAUDE_CONFIG_DIR\}?)/+projects(?![\w.-])")
REASON = "This writes to Claude's auto-memory; it needs the user's approval."

TEXT = {"echo", "printf"}
READERS = TEXT | {
    "cat", "head", "tail", "wc", "ls", "grep", "egrep", "fgrep", "rg", "stat", "file",
    "diff", "cmp", "cut", "tr", "test", "[", "[[", "true", "false", ":", "basename",
    "dirname", "realpath", "readlink", "jq", "md5sum", "sha256sum", "du", "pwd", "sleep",
    "exit", "comm", "nl", "od", "which", "date", "sort", "cd", "pushd", "popd", "set",
    "break", "continue", "return", "wait", "case"}
GIT_READS = {"status", "log", "diff", "show", "grep", "blame", "rev-parse", "ls-files"}
GIT_ELSEWHERE = {"add", "commit", "push"}       # pass only outside memory
GH_KEEPS_FILES = {"view", "list", "status", "diff", "checks", "create", "comment", "edit",
                  "review", "ready", "reopen"}
KEYWORDS = {"if", "then", "else", "elif", "while", "until", "do", "!", "{", "}", "fi",
            "done", "esac", "time", "nohup"}
EXPORTS = {"export", "declare", "typeset", "local", "readonly"}
LOOPS = {"for", "read", "mapfile", "readarray", "unset"}
INTERPRETER = re.compile(r"(?:(?:plaude-)?python[\d.]*|node|perl|ruby|bash|sh|zsh|dash|ksh)$")
ASSIGN = re.compile(r"[A-Za-z_]\w*\+?=")
REDIRECT = re.compile(r"(?:\d+|&)?(<<<|<<-?|<>|<&|<|>>|>\||>&|>)")
FIND_WRITES = re.compile(r"-(?:delete|exec|ok|fprint|fls)")
DATA_FILE = re.compile(r"\.(?:md|txt|json|jsonl|log|out|tex|csv|ya?ml)$|^/dev/")


def hot(text):
    """The text names auto-memory, or the projects directory above it."""
    return bool(MEMORY.search(text) or PROJECTS.search(text))


class Unsure(Exception):
    """The line cannot be read with certainty."""


class Part:
    """One simple command: its words, write targets, stdin text, place in a pipe."""

    def __init__(self, piped=False):
        self.words, self.targets, self.stdin, self.piped = [], [], None, piped


class Lexer:
    """Split a command line into Parts, those of its substitutions included."""

    def __init__(self, text):
        self.s, self.i, self.parts, self.pending = text, 0, [], []

    def backtick(self):
        """A `...` at self.i, returned as written after a $."""
        end = re.compile(r"(?:[^`\\]|\\.)*`", re.S).match(self.s, self.i + 1)
        if not end:
            raise Unsure
        self.parts += Lexer(re.sub(r"\\([`\\$])", r"\1", end.group()[:-1])).run()
        self.i = end.end()
        return "$" + end.group()

    def dollar(self):
        """An expansion at self.i, returned as written."""
        start, s = self.i, self.s
        if s.startswith("$(", start):
            self.i += 2
            self.run(nested=True)
        elif s.startswith("${", start):
            end = s.find("}", start)
            if end < 0 or re.search(r"\$\(|`", s[start:end]):
                raise Unsure
            self.i = end + 1
        else:
            self.i += 1
        return s[start:self.i]

    def quoted(self):
        """The text of the "..." at self.i."""
        s, out = self.s, ""
        self.i += 1
        while s[self.i:self.i + 1] != '"':
            if self.i >= len(s):
                raise Unsure
            if s[self.i] == "\\":
                out += s[self.i + 1:self.i + 2]
                self.i += 2
            elif s[self.i] == "$":
                out += self.dollar()
            elif s[self.i] == "`":
                out += self.backtick()
            else:
                out += s[self.i]
                self.i += 1
        self.i += 1
        return out

    def word(self):
        s, out, start = self.s, "", self.i
        while self.i < len(s):
            c = s[self.i]
            if c in "<>" and s.startswith("(", self.i + 1) and self.i == start:
                self.i += 2                 # <(...) or >(...)
                self.run(nested=True)
                out += "$" + s[start:self.i]
            elif c in " \t\n;&|()<>":
                break
            elif c == "\\":
                out += s[self.i + 1:self.i + 2].replace("\n", "")
                self.i += 2
            elif c == "'" or s.startswith("$'", self.i):
                begin = s.index("'", self.i) + 1
                end = s.find("'", begin)
                if end < 0 or c == "$" and "\\" in s[begin:end]:
                    raise Unsure
                out += s[begin:end]
                self.i = end + 1
            elif c == '"':
                out += self.quoted()
            elif c == "$":
                out += self.dollar()
            elif c == "`":
                out += self.backtick()
            else:
                out += c
                self.i += 1
        return out

    def heredocs(self):
        """Read the bodies due after the newline just passed."""
        for part, end, literal in self.pending:
            body = []
            while True:
                if self.i >= len(self.s):
                    raise Unsure
                stop = self.s.find("\n", self.i)
                stop = len(self.s) if stop < 0 else stop
                line = self.s[self.i:stop]
                self.i = stop + 1
                if line.lstrip("\t") == end:
                    break
                body.append(line)
            text = "\n".join(body)
            if not literal and re.search(r"\$\(|`", text):
                raise Unsure
            part.stdin = (part.stdin or "") + text
        self.pending = []

    def redirection(self, part, match):
        op, self.i = match.group(1), match.end()
        while self.s[self.i:self.i + 1] in (" ", "\t"):
            self.i += 1
        at = self.i
        target = self.word()
        if op in ("<<", "<<-"):
            literal = bool(re.search(r"['\"\\]", self.s[at:self.i]))
            self.pending.append((part, target, literal))
        elif op in ("<<<", "<"):
            part.stdin = (part.stdin or "") + target
        elif op != "<&" and not (op == ">&" and re.match(r"(?:\d+-?|-)$", target)):
            part.targets.append(target)

    def run(self, nested=False):
        s, depth, part = self.s, 0, Part()
        self.parts.append(part)
        while self.i < len(s):
            c = s[self.i]
            redirect = REDIRECT.match(s, self.i)
            if c in " \t":
                self.i += 1
            elif s.startswith("\\\n", self.i):
                self.i += 2
            elif c == "#":
                end = s.find("\n", self.i)
                self.i = len(s) if end < 0 else end
            elif c in "<>" and s.startswith("(", self.i + 1):
                part.words.append(self.word())
            elif redirect:
                self.redirection(part, redirect)
            elif c in ";&|()\n":
                self.i += 1
                piped = False
                if c == ")":
                    if nested and depth == 0:
                        return self.parts
                    depth -= 1
                elif c == "(":
                    depth += 1
                    piped = part.piped and not part.words
                elif c == "\n":
                    self.heredocs()
                elif c == "|":
                    piped = not s.startswith("|", self.i)
                    if s[self.i:self.i + 1] in ("|", "&"):
                        self.i += 1
                part = Part(piped)
                self.parts.append(part)
            else:
                part.words.append(self.word())
        if nested or self.pending:
            raise Unsure
        return self.parts


def elsewhere(target, moved):
    """A write target that is surely outside memory; `moved`: the cwd may be in it."""
    path = re.sub(r"^(?:\$HOME|\$\{HOME\}|~)/", "/home/", target)
    if not path or re.search(r"[$*?\[{~]|\.\.", path) or hot(target):
        return False
    return path.startswith("/") or not moved


def command_words(words):
    """(assignments, the rest) with keywords and plain wrappers taken off."""
    words, assigned = list(words), []
    while words:
        name = os.path.basename(words[0])
        if ASSIGN.match(words[0]):
            assigned.append(words.pop(0))
        elif words[0] in KEYWORDS or name == "env":
            words.pop(0)
        elif name == "timeout" and len(words) > 1 and words[1][:1].isdigit():
            del words[:2]
        else:
            break
    return assigned, words


def script_of(args):
    """The script file an interpreter runs; None for inline code, stdin or an unclear option."""
    for arg in args:
        if not re.match(r"-[uBnvx]+$", arg):    # these take no value
            return None if re.match(r"[-+]|/+(?:dev/+(?:stdin|fd/)|proc/)", arg) else arg
    return None


def sed_reads(args, risky):
    """sed without -i, and without a `w file` in a script that could reach memory."""
    scripts, rest, n = [], [], 0
    while n < len(args):
        if re.match(r"-[nErzus]*e$", args[n]):
            scripts += args[n + 1:n + 2]
            n += 1
        elif not args[n].startswith("-"):
            rest.append(args[n])
        elif not re.match(r"-[nErzus]+$", args[n]):
            return False
        n += 1
    return not any((risky or hot(t)) and re.search(r"[wW]\s*[\w/~$.]", t)
                   for t in scripts or rest[:1])


def git_passes(args, held, there):
    """git that only reads, or writes a repository elsewhere; `there`: it may start in memory."""
    while args[:1] == ["-C"] and len(args) > 1:
        path = args[1]
        there = (hot(path) or held and "$" in path
                 or there and not elsewhere(path, there))
        args = args[2:]
    if not args or any(re.match(r"--output|-O|--open", a) for a in args):
        return False
    return args[0] in GIT_READS or args[0] in GIT_ELSEWHERE and not there


def reads_only(name, args, risky):
    """A known command that writes no file its arguments name (redirections aside)."""
    if name in READERS:
        return not (name == "sort" and any(re.match(r"-[a-zA-Z]*o|--o", a) for a in args))
    if name == "find":
        return not any(FIND_WRITES.match(a) for a in args)
    if name == "uniq":
        return all(a.startswith("-") for a in args)
    if name == "gh":
        return args[:1] in (["pr"], ["issue"]) and args[1:2] and args[1] in GH_KEEPS_FILES
    if name == "awk":
        return not any(re.search(r"[>|]|system|inplace|^-f", a) for a in args)
    return name == "sed" and sed_reads(args, risky)


def reach(runs, inside):
    """(held, moved, exported): memory paths may sit in a variable, the cwd, the environment."""
    held, moved, exported = False, inside, False
    for _, assigned, words in runs:
        name, named = words[0] if words else "", any(hot(w) for w in words)
        if any(hot(a) for a in assigned):
            held, exported = True, exported or bool(words)
        if name in EXPORTS and named:
            held = exported = True
        if (name == "for" and named or name in LOOPS - {"for", "unset"}
                or words[:2] == ["printf", "-v"]):
            held = True
        if name == "set" and "-a" in words:
            exported = True
    for _, _, words in runs:
        if words[:1] in (["cd"], ["pushd"]) and any(
                hot(w) or held and "$" in w for w in words[1:]):
            moved = True
    return held, moved, exported and held


def runs_blind(part, words, fed):
    """An unknown command, not given the path by name, that could still act on it."""
    name, args = os.path.basename(words[0]), words[1:]
    if name in ("xargs", "parallel"):
        run = [a for a in args if not re.match(r"-|\d+$|\{\}$", a)]
        return not run or run[0] not in READERS
    if INTERPRETER.match(name):
        inline = (any(re.match(r"-[a-zA-Z]*[ce]", a) for a in args)
                  or "python" in name and args[:1] == ["-m"])
        script = script_of(args)
        if script is None:
            return fed or part.stdin is None and not inline
        # An expansion may be a stdin device, unless it ends in a script's name: $D/x.py
        return fed and "$" in script and not re.search(r"\.[a-z]\w*$", script)
    # A program given by path is a script fed data, unless it is a system one or a wrapper.
    return fed and ("/" not in words[0] or bool(re.search(r"(?:^|/)s?bin/", words[0]))
                    or any(INTERPRETER.match(os.path.basename(a)) for a in args))


def may_write(command, cwd=""):
    """The command may write inside auto-memory."""
    plain = re.sub(r"['\"\\]", "", command)
    inside = bool(MEMORY.search(cwd) or PROJECTS.search(cwd) and "memory" in plain)
    if not (inside or MEMORY.search(plain) or PROJECTS.search(plain) and "memory" in plain):
        return False
    try:
        parts = Lexer(command).run()
    except (Unsure, RecursionError):
        return True
    runs = [(part,) + command_words(part.words) for part in parts]
    held, moved, exported = reach(runs, inside)

    seen, saved, unknown = False, set(), []
    for part, _, words in runs:
        name, args = (os.path.basename(words[0]), words[1:]) if words else ("", [])
        text = part.stdin or ""
        given = any(hot(w) or held and "$" in w for w in words)
        fed = hot(text) or held and "$" in text or part.piped and seen
        targets = list(part.targets)
        known = (not words or name in EXPORTS or name in LOOPS
                 or name == "git" and git_passes(args, held, moved or exported)
                 or reads_only(name, args, moved or held))
        operands = [a for a in args if not a.startswith("-")]
        if name == "tee":
            targets, known = targets + operands, True
        elif name == "cp" and not any(re.match(r"-[a-zA-Z]*t|--t", a) for a in args):
            targets, known = targets + operands[-1:], True
        if not all(elsewhere(t, moved) for t in targets):
            return True
        # Text naming memory saved to a file: a script, unless the name says data.
        if ((name in TEXT and given or name in ("cat", "tee") and fed)
                and not all(DATA_FILE.search(t) for t in targets)):
            return True
        if given or fed:
            seen = True
            saved.update(os.path.basename(t) for t in targets if not t.startswith("/dev/"))
        if not known:
            if given or moved or exported or runs_blind(part, words, fed):
                return True
            unknown.append(" ".join(words) + " " + text)
    return any(name and name in line for name in saved for line in unknown)


def decide(event):
    tool, args = event.get("tool_name"), event.get("tool_input") or {}
    if tool in FILE_TOOLS:
        path = args.get("file_path") or args.get("notebook_path") or ""
        return bool(MEMORY.search(path))
    if tool == "Bash":
        return may_write(args.get("command") or "", event.get("cwd") or "")
    return False


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    if isinstance(event, dict) and decide(event):
        json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                          "permissionDecision": "ask",
                                          "permissionDecisionReason": REASON}},
                  sys.stdout)


if __name__ == "__main__":
    main()

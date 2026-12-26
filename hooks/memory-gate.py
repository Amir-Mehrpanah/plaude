#!/usr/bin/env python3
"""PreToolUse hook: Claude writes auto-memory only with the user's say-so.

Auto-memory lives in ${CLAUDE_CONFIG_DIR:-~/.claude}/projects/<project>/memory/
(MEMORY.md and one .md file per memory). A file tool (Edit, Write, MultiEdit,
NotebookEdit) aimed inside such a directory, or a Bash command that names one or
runs in one, gets permissionDecision "ask": Claude Code shows the user a prompt
and the call runs only if they approve. Everything else, and unparseable hook
input, passes silently.

Such a Bash command passes without a question only when all of it, split at |, &&,
; and newline, is made of these forms:
  * a reader: cat, ls, head, tail, wc, grep, jq, diff, stat, cd;
  * git status, log, diff or show, without --output or --ext-diff;
  * git commit with only -m <message> or -F -, outside memory;
  * a script outside memory fed test input: `python3 x.py`, `bash x.sh` or `./x.py`,
    no other argument, with a quoted heredoc or with echo, printf or cat <<'EOF'
    piped into it.
Words are literal: an expansion, a glob, a comment or an output redirection (except
to /dev/null, or 2>&1) asks, like all else that is not listed. To allow more, add a
form; there is no list of dangerous commands. Two gaps: a script run by name whose
own code writes to memory is not seen, nor is a path that does not spell out the folder
(a glob, a variable, several cd steps).
"""
import json
import re
import sys

FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
MEMORY = re.compile(r"(?<![\w.-])projects/+[^/\s]+/+memory(?![\w.-])")
PROJECTS = re.compile(r"(?:\.claude|CLAUDE_CONFIG_DIR\}?)/+projects(?![\w.-])")
REASON = "This may write to Claude's auto-memory; it needs the user's approval."

READERS = {"cat", "ls", "head", "tail", "wc", "grep", "jq", "stat"}
DIFF_OPTION = re.compile(r"-[abBciNqrsuwy]+|-U\d+|--brief|--unified|--recursive")
GIT_READS = {"status", "log", "diff", "show"}
INTERPRETER = re.compile(r"python(?:3(?:\.\d+)?)?|bash|sh")
SCRIPT = re.compile(r"[\w./~][\w./~-]*\.(?:py|sh)")

PIECE = r"""[\w./,:=@%+~^-]|'[^']*'|"(?:[^"$`\\]|\\[^\n])*\""""
TOKEN = re.compile(r"""
    (?P<blank>[ \t]+)
  | (?P<quiet>(?:2>&1|[12&]?>>?[ \t]*/dev/null)(?=[\s;|&]|\Z))
  | <<[ \t]*(?P<q>['"])(?P<heredoc>\w+)(?P=q)(?=[\s;|&]|\Z)
  | (?P<join>\|(?![|&])|&&|;|\n)
  | (?P<word>(?:%s)+)
""" % PIECE, re.X)


def hot(text):
    """The text names auto-memory, or the projects directory above it."""
    return bool(MEMORY.search(text) or PROJECTS.search(text))


def literal(word):
    """The word as the program gets it, quotes removed."""
    def unquote(match):
        piece = match.group()
        if piece[0] == '"':
            return re.sub(r'\\(["\\$`])', r"\1", piece[1:-1])
        return piece.strip("'") if piece[0] == "'" else piece
    return re.sub(PIECE, unquote, word)


class Simple:
    """One simple command: its words, whether a heredoc feeds it, the command piped in."""

    def __init__(self, source=None):
        self.words, self.heredoc, self.source = [], False, source


def split(command):
    """The command line as a list of Simple; None when it holds anything but plain words."""
    commands, at, end = [Simple()], 0, None         # end: the heredoc delimiter due
    while at < len(command):
        token = TOKEN.match(command, at)
        if not token:
            return None
        at, now = token.end(), commands[-1]
        if token["word"]:
            if end and "\n" in token["word"]:       # where the heredoc starts is unclear
                return None
            now.words.append(literal(token["word"]))
        elif token["heredoc"]:
            if end:
                return None
            end, now.heredoc = token["heredoc"], True
        elif token["join"]:
            if token["join"] == "\n" and end:
                body = re.compile(r"(?:.*\n)*?%s(?:\n|\Z)" % end).match(command, at)
                if not body:
                    return None
                at, end = body.end(), None
            if now.words or now.heredoc:
                commands.append(Simple(now if token["join"] == "|" else None))
    return None if end else commands


def is_script(words):
    """A script file run by its path, alone or as an interpreter's only argument."""
    if len(words) == 2 and INTERPRETER.fullmatch(words[0]):
        path = words[1]
    elif len(words) == 1 and "/" in words[0]:
        path = words[0]
    else:
        return False
    return bool(SCRIPT.fullmatch(path)) and not hot(path)


def is_input(command):
    """echo, printf or cat <<'EOF': text for a script under test."""
    return bool(command and command.words) and (
        command.words[0] in ("echo", "printf")
        or command.words[0] == "cat" and command.heredoc)


def is_message(args):
    """Arguments of git commit that are only -m <message> and -F -."""
    return bool(args) and len(args) % 2 == 0 and all(
        flag == "-m" or (flag, value) == ("-F", "-")
        for flag, value in zip(args[::2], args[1::2]))


def leaves_outside(words):
    """cd to a full path that is surely not in memory."""
    path = words[1] if len(words) == 2 else ""
    return (path.startswith(("/", "~/")) and not hot(path)
            and not re.search(r"/\.\.?(?:/|\Z)", path))


def all_listed(commands, inside):
    """Every command has one of the forms in the docstring; inside: the cwd is in memory."""
    # A cd out of memory may fail or run in a pipe, so `inside` is never taken back.
    inside = inside or any(c.words[:1] == ["cd"] and not leaves_outside(c.words)
                           for c in commands)
    fed = [c.source for c in commands if is_script(c.words)]
    for c in commands:
        name, args = (c.words[0], c.words[1:]) if c.words else ("", [])
        if is_script(c.words):
            listed = not inside and (c.heredoc or is_input(c.source))
        elif name in ("echo", "printf"):
            listed = c in fed
        elif name == "diff":
            listed = all(DIFF_OPTION.fullmatch(a) for a in args if a.startswith("-"))
        elif name == "git" and args[:1] == ["commit"]:
            listed = not inside and is_message(args[1:])
        elif name == "git":
            # git takes shortened options, so all of --o... and --e... but --oneline
            listed = args[:1] and args[0] in GIT_READS and not any(
                a.startswith(("--o", "--e")) and a != "--oneline" for a in args)
        else:
            listed = not name or name == "cd" or name in READERS
        if not listed:
            return False
    return True


def may_write(command, cwd=""):
    """The command names auto-memory or runs in it, and is not surely harmless."""
    plain = re.sub(r"\\\n|['\"\\]", "", command)
    inside = bool(MEMORY.search(cwd) or PROJECTS.search(cwd) and "memory" in plain)
    if not (inside or MEMORY.search(plain) or PROJECTS.search(plain) and "memory" in plain):
        return False
    commands = split(command)
    return commands is None or not all_listed(commands, inside)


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

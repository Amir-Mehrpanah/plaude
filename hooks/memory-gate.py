#!/usr/bin/env python3
"""PreToolUse hook: auto-memory is read and written in standard forms; only writing asks.

Auto-memory lives in ${CLAUDE_CONFIG_DIR:-~/.claude}/projects/<project>/memory/
(MEMORY.md and one .md file per memory). A call that touches it gets one of three answers:
  * a read passes silently: Read, Grep and Glob (this hook is not run for them), or a Bash
    command made only of readers: cat, ls, head, tail, wc, grep, jq, diff, stat, cd;
  * a write gets "ask", so the user decides: Edit, Write, MultiEdit or NotebookEdit on a
    file in the folder, or a Bash command that is only `rm <full literal file paths>`;
  * anything else that names the folder or runs in it is denied (rules.MEMORY_REASON).
All other calls, and unparseable hook input, pass silently.

These forms only mention memory, and pass alone or next to readers:
  * git status, log, diff or show, without --output or --ext-diff;
  * git commit with only -m <message> or -F -, outside memory;
  * a script outside memory fed test input: `python3 x.py`, `bash x.sh` or `./x.py`,
    no other argument, with a quoted heredoc or with echo, printf or cat <<'EOF'
    piped into it.
Commands are joined by |, &&, ; or newline. Words are literal, except that a reader's
arguments may hold the globs * ? [ ] (for diff not as the first character, where a file
name could become an option). An expansion, a comment or an output redirection (except to
/dev/null, or 2>&1) is no form. To allow more, add a form; there is no list of dangerous
commands.

The rule is stated to the main session by the briefing (planbrief.py) and to every
subagent by this script on SubagentStart; both print rules.MEMORY_RULE.

Not seen: a script run by name whose own code writes to memory; a path that does not
spell out the folder (a variable, several cd steps, a link; a glob outside .claude/projects);
a command on a folder above it, such as `rm -r` of the project's folder.
"""
import fnmatch
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import rules  # noqa: E402

FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
MEMORY = re.compile(r"(?<![\w.-])projects/+[^/\s]+/+memory(?![\w.-])")
PROJECTS = re.compile(r"(?:\.claude|CLAUDE_CONFIG_DIR\}?)/+projects(?![\w.-])")
# <config>/<projects>/<project>/<memory>, any of the parts perhaps a glob
GLOBBED = re.compile(r"(?:\.claude|CLAUDE_CONFIG_DIR\}?)/+([^/\s]+)/+[^/\s]+/+([^/\s;|&<>()]+)")
WORD = re.compile(r"(?<![\w.-])memory(?![\w.-])")
MEMORY_FILE = re.compile(r"(?:/|~/)(?:.*/)?projects/+[^/\s]+/+memory/+[^/].*")
ASK = "This writes to Claude's auto-memory; it needs the user's approval."

READERS = {"cat", "ls", "head", "tail", "wc", "grep", "jq", "stat"}
DIFF_OPTION = re.compile(r"-[abBciNqrsuwy]+|-U\d+|--brief|--unified|--recursive")
GIT_READS = {"status", "log", "diff", "show"}
INTERPRETER = re.compile(r"python(?:3(?:\.\d+)?)?|bash|sh")
SCRIPT = re.compile(r"[\w./~][\w./~-]*\.(?:py|sh)")

PIECE = r"""[\w./,:=@%+~^*?\[\]-]|'[^']*'|"(?:[^"$`\\]|\\[^\n])*\""""
TOKEN = re.compile(r"""
    (?P<blank>[ \t]+)
  | (?P<quiet>(?:2>&1|[12&]?>>?[ \t]*/dev/null)(?=[\s;|&]|\Z))
  | <<[ \t]*(?P<q>['"])(?P<heredoc>\w+)(?P=q)(?=[\s;|&]|\Z)
  | (?P<join>\|(?![|&])|&&|;|\n)
  | (?P<word>(?:%s)+)
""" % PIECE, re.X)


def named(text):
    """The text names a memory folder, spelled out or by a glob."""
    return bool(MEMORY.search(text)) or any(
        fnmatch.fnmatchcase("projects", m[1]) and fnmatch.fnmatchcase("memory", m[2])
        for m in GLOBBED.finditer(text.replace("[^", "[!")))


def hot(text):
    """The text names auto-memory, or the projects directory above it."""
    return named(text) or bool(PROJECTS.search(text))


class Word(str):
    """One word as the program gets it; `glob`: the shell expands it to file names."""
    glob = False


def literal(word):
    """The Word of a shell word: quotes removed, unquoted globs noted."""
    def unquote(match):
        piece = match.group()
        if piece[0] == '"':
            return re.sub(r'\\(["\\$`])', r"\1", piece[1:-1])
        return piece.strip("'") if piece[0] == "'" else piece
    out = Word(re.sub(PIECE, unquote, word))
    out.glob = any(piece in ("*", "?", "[") for piece in re.findall(PIECE, word))
    return out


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
    path = words[1] if len(words) == 2 and not words[1].glob else ""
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
        if any(w.glob for w in c.words) and not (
                name == "cd" or name in READERS
                or name == "diff" and not any(a[:1] in ("*", "?", "[") for a in args)):
            return False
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


def is_delete(commands):
    """Only `rm` of files in memory, each by its full path."""
    commands = [c for c in commands if c.words or c.heredoc]
    if len(commands) != 1 or commands[0].heredoc or commands[0].words[0] != "rm":
        return False
    paths = commands[0].words[1:]
    return bool(paths) and all(
        not p.glob and MEMORY_FILE.fullmatch(p) and not re.search(r"/\.\.?(?:/|\Z)", p)
        for p in paths)


def judge(command, cwd=""):
    """None, "ask" or "deny" for a Bash command."""
    plain = re.sub(r"\\\n|['\"\\]", "", command)
    inside = named(cwd) or bool(PROJECTS.search(cwd) and WORD.search(plain))
    if not (inside or named(plain) or PROJECTS.search(plain) and WORD.search(plain)):
        return None
    commands = split(command)
    if commands is None:
        return "deny"
    if is_delete(commands):
        return "ask"
    return None if all_listed(commands, inside) else "deny"


def decide(event):
    tool, args = event.get("tool_name"), event.get("tool_input") or {}
    cwd = event.get("cwd") or ""
    if tool in FILE_TOOLS:
        path = args.get("file_path") or args.get("notebook_path") or ""
        full = os.path.join(cwd, os.path.expanduser(path))
        paths = (path, os.path.normpath(full), os.path.realpath(full))
        return "ask" if any(MEMORY.search(p) for p in paths) else None
    if tool == "Bash":
        return judge(args.get("command") or "", cwd)
    return None


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    if not isinstance(event, dict):
        return
    if event.get("hook_event_name") == "SubagentStart":
        json.dump({"hookSpecificOutput": {"hookEventName": "SubagentStart",
                                          "additionalContext": rules.MEMORY_RULE}}, sys.stdout)
        return
    answer = decide(event)
    if answer == "ask":
        json.dump(rules.ask(ASK), sys.stdout)
    elif answer:
        json.dump(rules.deny("memory", rules.MEMORY_REASON), sys.stdout)


if __name__ == "__main__":
    main()

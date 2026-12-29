#!/usr/bin/env python3
"""PreToolUse hook: auto-memory is read and written in standard forms; only writing asks.
`memory-gate.py --check` prints the existing files that break the layout; it changes nothing.

Auto-memory lives in ${CLAUDE_CONFIG_DIR:-~/.claude}/projects/<project>/memory/
(MEMORY.md and one .md file per memory). A call that touches it gets one of three answers:
  * a read passes silently: Read, Grep and Glob (this hook is not run for them), or a Bash
    command made only of readers: cat, ls, head, tail, wc, grep, jq, diff, stat, cd;
  * a write gets "ask", so the user decides: Edit, Write or MultiEdit on a file in the folder,
    or a Bash command that is only `rm <full literal file paths>`. A write whose result
    breaks the layout (hooks/memorylayout.py) is denied instead, with what to fix; one whose
    result cannot be told (the old text is not in the file) asks. A write or delete in the
    memory of another project than the session's own (hooks/memoryowner.py) is denied
    (rules.OTHER_REASON), also an `rm` that names files of both; when the own project
    cannot be told, it asks;
  * anything else that names the folder or runs in it is denied (rules.MEMORY_REASON).
The global MEMORY.md, directly in the config dir, holds the user's rules for all projects. It is
gated the same way, with a layout of its own, and a session of any project may ask to write it.
PLAUDE_MEMORY_DIR, the full path of a projects/<project>/memory folder in the config dir, makes
that folder the session's only own one, wherever the session started.
All other calls, and unparseable hook input, pass silently. So does a like-named folder
outside the config dir (~/projects/foo/memory) when its path clearly leads there (elsewhere).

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
subagent by this script on SubagentStart; both print rules.MEMORY_RULE. The text of the global
MEMORY.md goes to every subagent here too, and to the main session by notify.py.

Not seen: a script run by name whose own code writes to memory; a path that does not
spell out the folder (a variable, several cd steps, a link; a glob outside .claude/projects);
a command on a folder above it, such as `rm -r` of the project's folder; memory
that Claude Code's autoMemoryDirectory setting puts outside the config dir.
"""
import fnmatch
import glob
import json
import os
import re
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import memorylayout  # noqa: E402
import memoryowner  # noqa: E402
import rules  # noqa: E402

FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
MEMORY = re.compile(r"(?<![\w.-])projects/+[^/\s]+/+memory(?![\w.-])")
PROJECTS = re.compile(r"(?:\.claude|CLAUDE_CONFIG_DIR\}?)/+projects(?![\w.-])")
# <config>/<projects>/<project>/<memory>, any of the parts perhaps a glob
GLOBBED = re.compile(r"(?:\.claude|CLAUDE_CONFIG_DIR\}?)/+([^/\s]+)/+[^/\s]+/+([^/\s;|&<>()]+)")
WORD = re.compile(r"(?<![\w.-])memory(?![\w.-])")
BELOW = re.compile(r"/projects/([^/]+)/memory(?:/(.*))?", re.S)
SHELL_WORD = re.compile(r"[^\s;|&<>()=`]+")
PLAIN_PATH = re.compile(r"(?:(?:~[\w-]*|\$HOME|\$\{HOME\})(?=/))?[\w./+@%*?\[\]-]+")
# a command with MOVES may read a relative path from another folder; with REMAPS, any path
MOVES = re.compile(r"(?<![\w.-])(?:cd|pushd|popd|chdir)(?![\w.-])|(?<!\S)-\w*C"
                   r"|--(?:directory|chdir|git-dir|work-tree)")
REMAPS = re.compile(r"(?<![\w.-])(?:ln|mount)(?![\w.-])|HOME=")
MEMORY_FILE = re.compile(r"(?:/|~/)(?:.*/)?projects/+[^/\s]+/+memory/+[^/].*")
# the global MEMORY.md: spelled out or by a glob that is more than a bare *; or, in a command
# that names the config dir, reached through a cd or a variable
CONFIG = r"(?:\.claude|CLAUDE_CONFIG_DIR\}?)"
IN_CONFIG = re.compile(CONFIG + r"/+(?:\./+)*([^/\s;|&<>()]+)(?![^\s;|&<>()])")
CONFIG_ITSELF = re.compile(CONFIG + r"/*(?![\w./*?\[-])")
LOOSE = re.compile(r"(?<![\w./-])(?:\./+)?MEMORY\.md(?![\w.-])")
THROUGH = re.compile(r"\$(?:\w+|\{\w+\})/+MEMORY\.md(?![\w.-])")
GLOBAL = "/" + memorylayout.INDEX
ASK = "This writes to Claude's auto-memory; it needs the user's approval."
ASK_GLOBAL = "This writes the rules for all your projects (MEMORY.md in the config dir)."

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


def config_dir():
    return os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")


def below_config(path):
    """The full path's part below the config dir, from "/" on; None outside it."""
    for config in (os.path.abspath(config_dir()), os.path.realpath(config_dir())):
        for each in (os.path.normpath(path), os.path.realpath(path)):
            if (each + "/").startswith(config + "/"):
                return each[len(config):] or "/"
    return None


def own_projects(event):
    """The names below projects/ that the session owns; None when they cannot be told."""
    given = os.environ.get("PLAUDE_MEMORY_DIR") or ""
    if given.startswith("/"):
        found = [BELOW.fullmatch(below_config(each) or "")
                 for each in (os.path.normpath(given), os.path.realpath(given))]
        names = {m[1] for m in found if m and not m[2]}
        if names:
            return names
    path = event.get("transcript_path")
    path = os.path.expanduser(path) if isinstance(path, str) else ""
    found = re.match(r"/projects/([^/]+)/", below_config(path) or "") if path[:1] == "/" else None
    return memoryowner.owned(found[1], path, event.get("cwd")) if found else None


def is_other(paths, own):
    """One of the full paths is in the memory of a project outside `own`."""
    found = [BELOW.fullmatch(below_config(each) or "")
             for path in paths for each in (os.path.normpath(path), os.path.realpath(path))]
    return own is not None and any(m and m[1] not in own for m in found)


def is_global(path):
    """The full path is the global MEMORY.md."""
    return path.startswith("/") and below_config(path) == GLOBAL


def names_global(plain, cwd):
    """A word of the unquoted command leads to the global MEMORY.md, or may."""
    return (bool(CONFIG_ITSELF.search(plain)) and bool(
                THROUGH.search(plain) or MOVES.search(plain) and LOOSE.search(plain))
            or any(is_global(os.path.join(cwd, os.path.expanduser(word)))
                   for word in SHELL_WORD.findall(plain) if word.endswith(memorylayout.INDEX)))


def elsewhere(plain, start, end, cwd):
    """The word of the unquoted command is a path that surely lies outside the config dir."""
    path = plain[start:end]
    if (plain[:start].endswith((")", "`")) or plain.startswith(("(", "=", "`"), end)
            or not PLAIN_PATH.fullmatch(path) or REMAPS.search(plain)):
        return False
    full = os.path.expanduser(re.sub(r"^\$(?:HOME|\{HOME\})", "~", path))
    if not full.startswith("/"):
        if full.startswith("~") or not cwd.startswith("/") or MOVES.search(plain):
            return False
        full = os.path.join(cwd, full)
    if full.startswith(("/proc/", "/dev/")):
        return False
    found = [full]
    if glob.has_magic(full):
        fixed = os.path.dirname(re.split(r"[*?\[]", full)[0])
        config = os.path.realpath(config_dir()) + "/"
        if "/.." in full or config.startswith(os.path.realpath(fixed).rstrip("/") + "/"):
            return False
        found = [fixed]
        while glob.has_magic(full):             # a folder it matches may be a link
            found += glob.glob(full)
            full = os.path.dirname(full)
    return all(below_config(each) is None for each in found)


def whole_words(command):
    """The command's words, to tell a relative path from the end of a quoted one."""
    words = shlex.shlex(command, posix=True, punctuation_chars=True)
    words.whitespace_split, words.commenters = True, ""
    try:
        return set(words)
    except ValueError:
        return set()


def without_elsewhere(command, cwd):
    """The command unquoted, less the paths that surely lie outside the config dir."""
    plain = re.sub(r"\\\n|['\"\\]", "", command)
    if not hot(plain):
        return plain
    words = whole_words(command)

    def keep(word):
        whole = word[0].startswith(("/", "~", "$")) or word[0] in words
        gone = hot(word[0]) and whole and elsewhere(plain, word.start(), word.end(), cwd)
        return "" if gone else word[0]
    return SHELL_WORD.sub(keep, plain)


def named(text):
    """The text names a memory folder or the global MEMORY.md, spelled out or by a glob."""
    globs = text.replace("[^", "[!")
    return bool(MEMORY.search(text)) or any(
        fnmatch.fnmatchcase("projects", m[1]) and fnmatch.fnmatchcase("memory", m[2])
        for m in GLOBBED.finditer(globs)) or any(
        m[1].strip("*") and fnmatch.fnmatchcase(memorylayout.INDEX, m[1])
        for m in IN_CONFIG.finditer(globs))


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
    """Only `rm` of files in memory or of the global MEMORY.md, each by its full path."""
    commands = [c for c in commands if c.words or c.heredoc]
    if len(commands) != 1 or commands[0].heredoc or commands[0].words[0] != "rm":
        return False
    paths = commands[0].words[1:]
    return bool(paths) and all(
        not p.glob and (MEMORY_FILE.fullmatch(p) or is_global(os.path.expanduser(p)))
        and not re.search(r"/\.\.?(?:/|\Z)", p)
        for p in paths)


def judge(command, cwd="", own=None):
    """None, "ask", "global" (ask, for the global MEMORY.md), "deny" or "other" (another
    project's memory) for a Bash command."""
    plain = without_elsewhere(command, cwd)
    here = below_config(cwd) if cwd else None
    inside = here is not None and bool(
        BELOW.fullmatch(here) or re.match(r"/projects(?:/|\Z)", here) and WORD.search(plain))
    if not (inside or named(plain) or names_global(plain, cwd) or PROJECTS.search(plain) and WORD.search(plain)):
        return None
    commands = split(command)
    if commands is None:
        return "deny"
    if is_delete(commands):
        paths = [os.path.expanduser(p) for c in commands for p in c.words[1:]]
        if is_other(paths, own):
            return "other"
        return "global" if any(map(is_global, paths)) else "ask"
    return None if all_listed(commands, inside) else "deny"


def judge_file(tool, args, cwd, own=None):
    """(judge()'s answer, what is wrong with the layout) for a file tool."""
    path = args.get("file_path") or args.get("notebook_path") or ""
    full = os.path.join(cwd, os.path.expanduser(path))
    if is_other([full], own):
        return "other", ""
    for each in (os.path.normpath(full), os.path.realpath(full)):
        found = BELOW.fullmatch(below_config(each) or "")
        if found:
            wrong = memorylayout.write_problems(tool, args, each, found[2] or "")
            return ("deny", "; ".join(wrong)) if wrong else ("ask", "")
    if is_global(full):
        wrong = memorylayout.global_write_problems(tool, args, full)
        return ("deny", "; ".join(wrong)) if wrong else ("global", "")
    return None, ""


def decide(event):
    """(judge()'s answer, what is wrong with the layout) for a call."""
    tool, args = event.get("tool_name"), event.get("tool_input") or {}
    cwd = event.get("cwd") or ""
    if tool in FILE_TOOLS:
        return judge_file(tool, args, cwd, own_projects(event))
    if tool == "Bash":
        return judge(args.get("command") or "", cwd, own_projects(event)), ""
    return None, ""


def main():
    if sys.argv[1:] == ["--check"]:
        found, count = memorylayout.check(config_dir())
        print("\n".join(found + [count]))
        return
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    if not isinstance(event, dict):
        return
    if event.get("hook_event_name") == "SubagentStart":
        text = rules.MEMORY_RULE + memorylayout.global_context(config_dir())
        json.dump({"hookSpecificOutput": {"hookEventName": "SubagentStart",
                                          "additionalContext": text}}, sys.stdout)
        return
    answer, wrong = decide(event)
    if answer == "ask":
        json.dump(rules.ask(ASK), sys.stdout)
    elif answer == "global":
        json.dump(rules.ask(ASK_GLOBAL), sys.stdout)
    elif answer == "other":
        json.dump(rules.deny("own", rules.OTHER_REASON), sys.stdout)
    elif wrong:
        json.dump(rules.deny("layout", "Memory layout: " + wrong + "."), sys.stdout)
    elif answer:
        json.dump(rules.deny("memory", rules.MEMORY_REASON), sys.stdout)


if __name__ == "__main__":
    main()

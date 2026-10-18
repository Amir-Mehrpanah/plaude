#!/usr/bin/env python3
"""PreToolUse hook: the planner agent owns the plan trees.

A tool call that would change a file under `~/.claude/plans/<project>/` is refused
unless it comes from the planner agent -- hook input carries `agent_type` for a
subagent, and the main session has none. Two writers are legitimately someone
else, and pass:

  * a hand-off record: a Write whose content declares `progress_for:` -- the
    executing session is the only actor holding the context, so it writes it;
  * Claude Code's plan mode, which drops scratch files at the top level of
    `~/.claude/plans/`, outside every project tree.

Edit/Write/NotebookEdit are decided on their path. A Bash command cannot be read
that precisely, so one that names the plans directory and may write gets a
permission prompt rather than a refusal: a copy *out* of the tree, such as
mirroring it to the notes vault, is legitimate and looks the same. Reads pass.
"May write" is a HEURISTIC over command words, not a parse of the shell: the
command passes only when every pipeline segment starts with a word on the
read-only list (READ_ONLY) and no unquoted redirection or substitution appears;
anything else, an unknown command or an interpreter included, asks.
"""
import json
import os
import re
import sys

PLANS = os.path.realpath(os.path.expanduser("~/.claude/plans"))
REASON = ("The planner agent owns the plan tree: creating, changing, moving and "
          "deleting plans all go through it. Hand it the facts and let it edit.")
# Bash asks use this: the word-list check is a heuristic, so the reason says so.
BASH_REASON = ("This command names the plan tree and is not on the read-only word list "
               "(a heuristic over command words, not a parse), so it may write a plan. "
               + REASON)
FILE_TOOLS = ("Edit", "Write", "NotebookEdit", "MultiEdit")
# Redirections that write nowhere, stripped before looking for a real write.
HARMLESS = re.compile(r"\d*>\s*/dev/null|\d*>&\d")
# Command words the read-only heuristic trusts; flags that write are checked in
# read_only_segment.
READ_ONLY = frozenset("""grep egrep fgrep rg cat head tail wc ls find sed cut tr uniq
                      sort basename dirname stat file echo printf true cd pwd test
                      diff cmp git plans""".split())
FIND_WRITES = ("-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0",
               "-fprintf", "-fls")
GIT_READS = ("log", "diff", "show", "status", "ls-files", "blame", "grep")


def segments(command):
    """The heuristic's splitter: (word lists per pipeline segment, unsafe flag).

    Splits on unquoted `| ; & newline`; flags an unquoted `>` (a redirection to
    anywhere but /dev/null or an fd), a `$(` or backtick (a hidden command), and
    an unterminated quote.
    """
    command = HARMLESS.sub("", command)
    segs, words, cur = [], [], []
    quote, unsafe, i = None, False, 0

    def end_word():
        if cur:
            words.append("".join(cur))
            del cur[:]

    def end_seg():
        end_word()
        if words:
            segs.append(list(words))
            del words[:]

    while i < len(command):
        c = command[i]
        if quote == "'":
            if c == "'":
                quote = None
            else:
                cur.append(c)
        elif c == "\\" and i + 1 < len(command):
            i += 1
            cur.append(command[i])
        elif c == "`" or (c == "$" and command[i + 1:i + 2] == "("):
            unsafe = True
        elif quote == '"':
            if c == '"':
                quote = None
            else:
                cur.append(c)
        elif c in "'\"":
            quote = c
        elif c == ">":
            unsafe = True
        elif c in "|;&\n":
            end_seg()
        elif c in " \t":
            end_word()
        else:
            cur.append(c)
        i += 1
    end_seg()
    return segs, unsafe or quote is not None


def read_only_segment(words):
    while words and re.match(r"^\w+=", words[0]):  # leading VAR=value
        words = words[1:]
    if not words:
        return True
    name, rest = os.path.basename(words[0]), words[1:]
    if name not in READ_ONLY:
        return False
    if name == "find":
        return not any(w in FIND_WRITES for w in rest)
    if name == "sed":
        return not any(w == "--in-place" or w.startswith("--in-place=")
                       or (w.startswith("-") and not w.startswith("--") and "i" in w)
                       for w in rest)
    if name == "sort":
        return not any(w in ("-o", "--output") or w.startswith("--output=") for w in rest)
    if name == "git":
        return bool(rest) and rest[0] in GIT_READS
    if name == "plans":
        return not rest or rest[0] in ("path", "check")
    return True


def may_write(command):
    """The read-only-words heuristic: True unless every segment is a known read."""
    segs, unsafe = segments(command)
    return unsafe or not all(read_only_segment(s) for s in segs)


def in_a_tree(path):
    """Under `~/.claude/plans/<project>/`, not a top-level scratch file."""
    real = os.path.realpath(os.path.expanduser(path))
    if not real.startswith(PLANS + os.sep):
        return False
    return os.sep in os.path.relpath(real, PLANS)


def decide(event):
    if event.get("agent_type") == "planner":
        return None
    tool, args = event.get("tool_name"), event.get("tool_input") or {}
    if tool in FILE_TOOLS:
        path = args.get("file_path") or args.get("notebook_path") or ""
        if not path or not in_a_tree(path):
            return None
        if tool == "Write" and re.search(r"^progress_for:", args.get("content", ""), re.M):
            return None
        return "deny"
    if tool == "Bash":
        command = args.get("command", "")
        if ".claude/plans" in command and may_write(command):
            return "ask"
    return None


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    verdict = decide(event)
    if verdict:
        json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                          "permissionDecision": verdict,
                                          "permissionDecisionReason":
                                              BASH_REASON if verdict == "ask" else REASON}},
                  sys.stdout)


if __name__ == "__main__":
    main()

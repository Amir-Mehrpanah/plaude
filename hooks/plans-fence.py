#!/usr/bin/env python3
"""PreToolUse hook: a fenced session touches its own project's plans only.

A session whose environment sets `PLANS_DIR` (a project's `.claude/settings.json`
does) is fenced to that tree, and so is every subagent it spawns, since hooks run
with the session's environment. This hook refuses any file-tool or Bash call that
reaches a path inside the plans root (`~/.claude/plans`, or under
`CLAUDE_CONFIG_DIR`) but outside the fence: Read, Grep, Glob, Edit, Write,
NotebookEdit, MultiEdit on their path arguments, and Bash on every path-like word
in its command -- `plans --plans-dir`, `cat`, `grep -r` alike.

Fail-closed only where it matters: a path inside the plans root and outside the
fence is denied, the plans root itself included (listing or searching it reaches
every project). Everything else passes, as does every call in an unfenced
session. Two things inside the root stay readable: Claude Code's plan-mode
scratch files at its top level, which belong to no project, and of course the
fence itself. A hook that cannot read its input passes the call (fail-open).
"""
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
GLOB = re.compile(r"[*?\[{]")


def plans_root():
    return os.path.realpath(os.path.join(plantree.claude_dir(), "plans"))


def expand(word, cwd):
    """`word` as a path: `~`, `$HOME` and friends expanded, relative to `cwd`, cut
    at the first glob component, symlinks and `..` resolved."""
    word = os.path.expanduser(os.path.expandvars(word))
    if not os.path.isabs(word):
        word = os.path.join(cwd or os.getcwd(), word)
    parts = word.split(os.sep)
    for i, part in enumerate(parts):
        if GLOB.search(part):
            word = os.sep.join(parts[:i]) or os.sep
            break
    return os.path.realpath(word)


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


def words(command):
    """The path-like words of a Bash command: each shell word, and the value of
    any `--opt=value`, `>file` and the like, that holds a `/` or starts with `~`
    or `$`. A command shlex cannot split is split on whitespace."""
    try:
        tokens = shlex.split(command, comments=True)
    except ValueError:
        tokens = command.split()
    found = []
    for token in tokens:
        for piece in re.split(r"[=:;|&<>()`\"']", token):
            piece = piece.strip()
            if piece and ("/" in piece or piece.startswith(("~", "$"))):
                found.append(piece)
    return found


def paths(event):
    tool, args = event.get("tool_name"), event.get("tool_input") or {}
    if tool == "Bash":
        return words(args.get("command") or "")
    if tool in ("Grep", "Glob"):
        found = [args.get("path") or event.get("cwd") or os.getcwd()]
        pattern = args.get("pattern") or ""
        if tool == "Glob" and (pattern.startswith(("/", "~", "$")) or "/" in pattern):
            found.append(pattern if os.path.isabs(os.path.expanduser(pattern))
                         else os.path.join(found[0], pattern))
        return found
    path = args.get("file_path") or args.get("notebook_path") or args.get("path")
    return [path] if path else []


def denial(event):
    """The refusal reason for this call, or None to let it pass."""
    fence = plantree.fence()
    if fence is None or event.get("tool_name") not in TOOLS:
        return None
    root = plans_root()
    cwd = event.get("cwd") or os.getcwd()
    for word in paths(event):
        real = expand(word, cwd)
        if outside(real, root, fence):
            return REASON.format(fence=fence, path=word)
    return None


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

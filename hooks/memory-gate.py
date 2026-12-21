#!/usr/bin/env python3
"""PreToolUse hook: Claude writes auto-memory only with the user's say-so.

Auto-memory lives in ${CLAUDE_CONFIG_DIR:-~/.claude}/projects/<project>/memory/
(MEMORY.md and one .md file per memory). A file tool (Edit, Write, MultiEdit,
NotebookEdit) aimed inside such a directory, or a Bash command whose text names
a path in one together with a writing word (>, tee, cp, mv, rm, sed -i), gets
permissionDecision "ask": Claude Code shows the user a prompt and the write runs
only if they approve. Everything else, and unparseable input, passes silently.
"""
import json
import re
import sys

FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
MEMORY = re.compile(r"/projects/[^/\s]+/memory(?:/|\s|$|['\"])")
WRITES = re.compile(r">|(?:^|[\s;&|(])(?:tee|cp|mv|rm|sed\s+(?:\S+\s+)*?-[a-zA-Z]*i)(?=\s)")
HARMLESS = re.compile(r"\d*>&\d|&?\d*>>?\s*/dev/null")   # 2>&1, 2>/dev/null
REASON = "This writes to Claude's auto-memory; it needs the user's approval."


def decide(event):
    tool, args = event.get("tool_name"), event.get("tool_input") or {}
    if tool in FILE_TOOLS:
        path = args.get("file_path") or args.get("notebook_path") or ""
        return bool(MEMORY.search(path + " "))
    if tool == "Bash":
        command = HARMLESS.sub(" ", args.get("command") or "")
        return bool(MEMORY.search(command) and WRITES.search(command))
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

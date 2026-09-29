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
that precisely, so one that names the plans directory beside anything that
writes gets a permission prompt rather than a refusal: a copy *out* of the tree,
such as mirroring it to the notes vault, is legitimate and looks the same.
"""
import json
import os
import re
import sys

PLANS = os.path.realpath(os.path.expanduser("~/.claude/plans"))
REASON = ("The planner agent owns the plan tree: creating, changing, moving and "
          "deleting plans all go through it. Hand it the facts and let it edit.")
FILE_TOOLS = ("Edit", "Write", "NotebookEdit", "MultiEdit")
# Redirections that write nowhere, stripped before looking for a real write.
HARMLESS = re.compile(r"\d*>\s*/dev/null|\d*>&\d")
WRITES = re.compile(r">|\btee\b|\bsed\s+-i|\b(?:cp|mv|rm|ln|touch|mkdir)\b"
                    r"|\.write\(|write_text|os\.replace|os\.rename|shutil\.")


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
        if ".claude/plans" in command and WRITES.search(HARMLESS.sub("", command)):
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
                                          "permissionDecisionReason": REASON}},
                  sys.stdout)


if __name__ == "__main__":
    main()

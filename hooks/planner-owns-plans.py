#!/usr/bin/env python3
"""PreToolUse hook: the planner agent owns the plan trees.

A file-tool call that would change a file under `~/.claude/plans/<project>/` is
refused unless it comes from the planner agent -- hook input carries `agent_type`
for a subagent, and the main session has none. Two writers are legitimately
someone else, and pass:

  * a hand-off record: a Write whose content declares `progress_for:` -- the
    executing session is the only actor holding the context, so it writes it;
  * Claude Code's plan mode, which drops scratch files at the top level of
    `~/.claude/plans/`, outside every project tree.

Edit/Write/NotebookEdit/MultiEdit are decided on their real `file_path`. Bash is
not examined at all: a command's text cannot be read precisely, and a heuristic
over it blocked legitimate commands (an `ask` that auto mode does not override
stalls an unattended agent). Every Bash call passes: no output, exit 0.

A tree guarded by `plans lock` is read-only on disk, so a non-planner's Bash write
fails in the OS instead (see planlock.py). The writers this hook lets through hold
the tree open for their one call: PreToolUse holds, PostToolUse and
PostToolUseFailure release, keyed by the call's tool_use_id. The planner's Bash
calls hold its own project's tree -- the `PLANS_DIR` its session is fenced to; an
unfenced session's planner writes plans with the file tools. With `PLANS_DIR` set,
a planner's file-tool write into another project's tree is refused: each project's
planner writes its own tree only.

A shared tree (plansync: a git clone with an origin) is pulled before a planner's
call when its last fetch is a minute old, and pushed in the background after any
call this hook let write into it.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import planlock  # noqa: E402
import plansync  # noqa: E402
import plantree  # noqa: E402

PLANS = os.path.realpath(os.path.join(plantree.claude_dir(), "plans"))

REASON = ("The planner agent owns the plan tree: creating, changing, moving and "
          "deleting plans all go through it. Hand it the facts and let it edit.")
OTHER_PROJECT = ("This session is fenced to the plan tree {}; each project's planner "
                 "writes its own tree only.")
FILE_TOOLS = ("Edit", "Write", "NotebookEdit", "MultiEdit")


def in_a_tree(path):
    """Under `~/.claude/plans/<project>/`, not a top-level scratch file."""
    real = os.path.realpath(os.path.expanduser(path))
    if not real.startswith(PLANS + os.sep):
        return False
    return os.sep in os.path.relpath(real, PLANS)


def fenced_tree():
    named = os.environ.get("PLANS_DIR")
    if not named:
        return None
    real = os.path.realpath(os.path.expanduser(os.path.expandvars(named)))
    return real if in_a_tree(os.path.join(real, "x")) else None


def target(event):
    """`(refusal, tree)`: the refusal reason or None, and the tree this call may hold
    open for writing, or None."""
    tool, args = event.get("tool_name"), event.get("tool_input") or {}
    planner = re.sub(r"^[\u266a\u266b\u2801-\u28ff]+-", "", event.get("agent_type") or "") == "planner"
    if tool == "Bash":
        return None, (fenced_tree() if planner else None)
    if tool not in FILE_TOOLS:
        return None, None
    path = args.get("file_path") or args.get("notebook_path") or ""
    if not path or not in_a_tree(path):
        return None, None
    tree = planlock.tree_of(path)
    if planner:
        fence = fenced_tree()
        if fence and fence != tree:
            return OTHER_PROJECT.format(fence), None
        return None, tree
    if tool == "Write" and re.search(r"^progress_for:", args.get("content", ""), re.M):
        # orchestrator-no-edits refuses this call in the main session (no agent_id,
        # no CLAUDE_ALLOW_DIRECT_EDITS=1); a refused call gets no Post event, so a
        # hold taken here would never be released
        main = not event.get("agent_id") and os.environ.get("CLAUDE_ALLOW_DIRECT_EDITS") != "1"
        return None, (None if main else tree)
    return REASON, None


def decide(event):
    return "deny" if target(event)[0] else None


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    reason, tree = target(event)
    key = event.get("tool_use_id") or "no-id"
    phase = event.get("hook_event_name") or "PreToolUse"
    if phase != "PreToolUse":
        if tree:
            planlock.release(tree, key)
            plansync.after_write(tree)
        return
    if reason:
        json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                          "permissionDecision": "deny",
                                          "permissionDecisionReason": reason}},
                  sys.stdout)
    elif tree:
        try:
            # a planner writes on the tree as the team left it, not as it was here
            if re.sub(r"^[\u266a\u266b\u2801-\u28ff]+-", "", event.get("agent_type") or "") == "planner":
                plansync.pull_if_stale(tree)
            planlock.hold(tree, key)
        except OSError:
            pass


if __name__ == "__main__":
    main()

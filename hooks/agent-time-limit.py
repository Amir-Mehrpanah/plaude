#!/usr/bin/env python3
"""PreToolUse hook: a subagent task runs at most PLAUDE_AGENT_TIME_LIMIT.

Who is who: hook input from a subagent (Agent tool or Workflow agent) carries
`agent_id` (and `agent_type`); a call without `agent_id` is the main session,
which is never limited.

The first call seen for an agent id is recorded in a state file under
${TMPDIR:-/tmp}/plaude-agent-time-limit-<uid>/ (entries older than a day are
removed). Once PLAUDE_AGENT_TIME_LIMIT seconds (default 600, i.e. 10 minutes) have passed since
that first call, every tool call is denied except the wrap-up: Bash
git add/commit/status/diff, StructuredOutput and SubagentHandback.
Any error fails open (exit 0, no output).
"""
import json
import os
import re
import sys
import tempfile
import time

LIMIT_ENV = "PLAUDE_AGENT_TIME_LIMIT"
DEFAULT_LIMIT = 600
DAY = 86400
REASON = ("Time limit: this task has run %s. Stop now: commit what works "
          "if your task allows commits, then reply with what is done and what is left.")


def describe(seconds):
    if seconds >= 60 and seconds % 60 == 0:
        m = int(seconds // 60)
        return "%d minute%s" % (m, "" if m == 1 else "s")
    return "%g seconds" % seconds
ALLOWED_TOOLS = ("StructuredOutput", "SubagentHandback")
GIT_OK = re.compile(r"^git(\s+-C\s+\S+)?\s+(add|commit|status|diff)(\s|$)")
SHELL_META = re.compile(r"[;&|`<>]|\$\(|\n")


def state_dir():
    path = os.path.join(os.environ.get("TMPDIR") or tempfile.gettempdir(),
                        "plaude-agent-time-limit-%d" % os.getuid())
    os.makedirs(path, exist_ok=True)
    return path


def first_seen(agent_id, now):
    d = state_dir()
    for name in os.listdir(d):
        p = os.path.join(d, name)
        try:
            if now - os.path.getmtime(p) > DAY:
                os.remove(p)
        except OSError:
            pass
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", agent_id)[:200]
    p = os.path.join(d, safe)
    try:
        with open(p) as f:
            return float(f.read().strip())
    except (OSError, ValueError):
        with open(p, "w") as f:
            f.write(repr(now))
        return now


def wrap_up_call(data):
    if data.get("tool_name") in ALLOWED_TOOLS:
        return True
    if data.get("tool_name") == "Bash":
        cmd = ((data.get("tool_input") or {}).get("command") or "").strip()
        parts = re.split(r"\s*&&\s*", cmd)
        return all(GIT_OK.match(p) and not SHELL_META.search(re.sub(r"""(["']).*?\1""", "", p))
                   for p in parts)
    return False


def main():
    data = json.load(sys.stdin)
    agent_id = data.get("agent_id")
    if not agent_id:
        return
    now = time.time()
    start = first_seen(str(agent_id), now)
    limit = float(os.environ.get(LIMIT_ENV) or DEFAULT_LIMIT)
    if now - start < limit or wrap_up_call(data):
        return
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": REASON % describe(limit)}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)

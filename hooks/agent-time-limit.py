#!/usr/bin/env python3
"""PreToolUse hook: a subagent task runs at most PLAUDE_AGENT_TIME_LIMIT.

Who is who: hook input from a subagent (Agent tool or Workflow agent) carries
`agent_id` (and `agent_type`); a call without `agent_id` is the main session,
which is never limited.

The first call seen for an agent id is recorded in a state file under
${TMPDIR:-/tmp}/plaude-agent-time-limit-<uid>/ (entries older than a day are
removed). The limit is PLAUDE_AGENT_TIME_LIMIT seconds (default 600, i.e. 10 minutes) from
that first call.

  * Before the limit, a Bash call whose timeout (the one asked for, else the default of
    BASH_DEFAULT_TIMEOUT_MS or 120 s) reaches past it gets the time left as its timeout,
    through updatedInput with every other field kept. No permissionDecision is set, so the
    permission flow is unchanged and nothing is approved that would have been asked about.
  * From the limit on, every tool call is denied except StructuredOutput and
    SubagentHandback, and, for GRACE (60) more seconds, the wrap-up: Bash
    git add/commit/status/diff. A wrap-up call's timeout ends with the grace.

Nothing of an agent outlives it: a subagent's Bash call with run_in_background is always
denied (a background shell keeps running after the agent's reply, so the finished agent
stays listed, "waiting on 1 shell", long past its time limit, and keeps its thread's queue
open). The agent runs the command in the foreground with a timeout instead; only the main
session starts background shells.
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
GRACE = 60  # seconds past the limit in which the git wrap-up still runs
BASH_DEFAULT_MS = 120000  # Claude Code's own, unless the two env variables say otherwise
BASH_MAX_MS = 600000
BACKGROUND_REASON = ("Agents never start background shells: one would outlive you and keep "
                     "you listed after your reply. Run the command in the foreground with a "
                     "timeout (at most your time limit); split a long job into steps.")
REASON = ("Time limit: this task has run %s. Stop now: commit what works "
          "if your task allows commits (git add/commit/status/diff run for %s more), then "
          "reply with what is done and what is left for a fresh agent.")
OVER = ("Time limit: this task has run %s and the wrap-up time is over. Reply now with what "
        "is done and what is left for a fresh agent.")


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


def milliseconds(value, fallback):
    try:
        ms = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return fallback
    return ms if ms > 0 else fallback


def capped_input(tool_input, left):
    """`tool_input` with its timeout cut to `left` seconds; None when it already ends in
    time."""
    default = milliseconds(os.environ.get("BASH_DEFAULT_TIMEOUT_MS"), BASH_DEFAULT_MS)
    most = max(default, milliseconds(os.environ.get("BASH_MAX_TIMEOUT_MS"), BASH_MAX_MS))
    runs = min(milliseconds(tool_input.get("timeout"), default), most)
    # Never under a second: 0 would read as "no timeout given", i.e. the default.
    room = max(1000, int(left * 1000))
    return dict(tool_input, timeout=room) if runs > room else None


def answer(**fields):
    print(json.dumps({"hookSpecificOutput": dict(hookEventName="PreToolUse", **fields)}))


def wrap_up_call(data):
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
    bash = data.get("tool_name") == "Bash"
    tool_input = data.get("tool_input") or {}
    if bash and tool_input.get("run_in_background") is True:
        answer(permissionDecision="deny", permissionDecisionReason=BACKGROUND_REASON)
        return
    now = time.time()
    start = first_seen(str(agent_id), now)
    if data.get("tool_name") in ALLOWED_TOOLS:
        return
    limit = float(os.environ.get(LIMIT_ENV) or DEFAULT_LIMIT)
    ran = now - start
    end = limit + GRACE if wrap_up_call(data) else limit
    if ran >= end:
        reason = (REASON % (describe(limit), describe(GRACE)) if ran < limit + GRACE
                  else OVER % describe(limit))
        answer(permissionDecision="deny", permissionDecisionReason=reason)
        return
    updated = capped_input(tool_input, end - ran) if bash else None
    if updated is not None:
        answer(updatedInput=updated)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)

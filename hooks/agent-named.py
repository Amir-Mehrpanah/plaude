#!/usr/bin/env python3
"""PreToolUse / PostToolUse / PostToolUseFailure hook (matcher "Agent|Workflow"): the one
place that decides agent names.

PreToolUse, every session:
  Agent: denied when tool_input.subagent_type is missing, empty, "general-purpose" or
  "claude" (a missing type defaults to general-purpose). Any other type passes, "fork"
  included.
  Workflow: denied when the inline script (tool_input.script) or the file at
  tool_input.scriptPath sets agentType to 'general-purpose' or 'claude'.
  The reason lists the named types in ~/.claude/agents (CLAUDE_CONFIG_DIR honoured).

PreToolUse, the main session (a payload with a session_id and no agent_id), unless muted,
unattended (CLAUDE_CODE_SESSION_ATTENDED=0, CLAUDE_CODE_ENTRYPOINT sdk-*) or inside the
plan autosync run, where `plaude-thread` cannot declare:
  * Every launch belongs to a thread: the turn's latest `plaude-thread` declaration
    (hooks/threads.py declared(), since the transcript's last user prompt). Without one
    the call is denied: run `plaude-thread N "<label>"` first.
  * The agent's name is `<thread glyph>-<role>` (♪ 1, ♫ 2, ♫♪ 3, ♫♫ 4, ♫♫♪ 5 ...), the
    role being subagent_type, or "workflow" for a Workflow call: e.g. ♫♫-implementer.
  * One live agent per thread: while ♫♫-implementer (or a workflow, ♫♫-workflow) runs or
    is launching on thread 4, any second Agent or Workflow launch on thread 4 is denied:
    parallel agents in a thread must run as a Workflow, whose own agents may run side by
    side (the workflow is one task on the thread's queue; it ends, and the thread may
    ring, when its last agent has ended). So live names are unique: the glyph names the
    thread, and a thread holds one.
  * Agent: the call goes on with updatedInput (no permissionDecision, so the permission
    flow is unchanged): `name` set to the name (the label Claude Code lists the agent
    under instead of its type; PLAUDE_AGENT_SET_NAME=0 leaves `name` alone) and
    `description` led by it, `♫♫-implementer: <short task>`. A Workflow call keeps its
    input (it has no label field); its name is held on the thread all the same.
  The name is reserved on the thread (threads.reserve(); pending, not yet a task).

PostToolUse (main session): an async launch (the response's agentId, or a workflow's
"Task ID") joins its thread's queue under its name (threads.bind()); a foreground call has
ended already and only lapses its reservation. PostToolUseFailure lapses it. A reservation
whose call returned without a PostToolUse (refused by another hook or the user) lapses at
the next launch on the thread, and every one lapses at the turn's Stop.

Any error fails open (exit 0, no output).
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import threads  # noqa: E402

GENERIC = ("general-purpose", "claude")
SCRIPT_GENERIC = re.compile(r"""agentType\s*:\s*(['"`])(general-purpose|claude)\1""")
TOOLS = ("Agent", "Workflow")
WORKFLOW_ROLE = "workflow"


def named_types():
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    try:
        names = sorted(n[:-3] for n in os.listdir(os.path.join(home, "agents"))
                       if n.endswith(".md"))
    except OSError:
        names = []
    return names


def reason(what):
    names = named_types()
    have = ", ".join(names) if names else "none found in ~/.claude/agents"
    return ("Generic agents are not allowed: {}. Spawn a named role type instead "
            "(available: {}; built-ins Explore and Plan also pass).".format(what, have))


def check(data):
    """The generic-type refusal, or None."""
    tool = data.get("tool_name")
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    if tool == "Agent":
        kind = tool_input.get("subagent_type")
        kind = kind.strip() if isinstance(kind, str) else kind
        if not kind:
            return reason("no subagent_type (it defaults to general-purpose)")
        if kind in GENERIC:
            return reason("subagent_type " + repr(kind))
        return None
    if tool == "Workflow":
        script = tool_input.get("script")
        if not isinstance(script, str) or not script:
            path = tool_input.get("scriptPath")
            if not isinstance(path, str) or not path:
                return None
            with open(os.path.expanduser(path), encoding="utf-8") as f:
                script = f.read()
        m = SCRIPT_GENERIC.search(script)
        if m:
            return reason("the workflow script sets agentType " + repr(m.group(2)))
    return None


def threaded(data):
    """True when this call is held to the thread rules (see the module doc)."""
    if data.get("agent_id") or not data.get("session_id") or threads.muted():
        return False
    if os.environ.get("PLAUDE_AUTOSYNC_CHILD", "").strip() not in ("", "0"):
        return False
    return not (os.environ.get("CLAUDE_CODE_SESSION_ATTENDED", "").strip() == "0"
                or os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").strip().startswith("sdk"))


def role_of(data):
    if data.get("tool_name") == "Workflow":
        return WORKFLOW_ROLE
    kind = data["tool_input"].get("subagent_type")
    return re.sub(r"\s+", "-", kind.strip()) if isinstance(kind, str) else ""


def strip_name(text):
    """A description without a leading `<glyph>-<role>` (a retried call keeps one)."""
    return re.sub(r"^[\u266a\u266b]+-\S+:?\s*", "", text or "").strip()


def label(name, tool_input):
    """updatedInput for an Agent call named `name`."""
    out = dict(tool_input)
    task = strip_name(tool_input.get("description") if isinstance(
        tool_input.get("description"), str) else "")
    out["description"] = name + (": " + task if task else "")
    if os.environ.get("PLAUDE_AGENT_SET_NAME", "1").strip() != "0":
        out["name"] = name
    return out


def name_launch(data):
    """(deny reason, None) or (None, updatedInput or None) for a main-session launch."""
    session = data["session_id"]
    path = data.get("transcript_path")
    since, done_tools = None, set()
    if isinstance(path, str) and path:
        try:
            since = threads.turn_start(path)
            done_tools = threads.returned_tools(path)
        except OSError:
            pass
    role = role_of(data)
    with threads.locked(session):
        record = threads.load(session)
        n = threads.declared(record, since)
        if n is None:
            return ("Every agent launch belongs to a thread, and none is declared in this "
                    "turn. Run `plaude-thread N \"<label>\"` first (Bash; N 1..9, the thread "
                    "this work is for; `plaude-thread list` shows the live ones), then "
                    "launch again."), None
        name, taken = threads.reserve(record, n, role, data.get("tool_use_id") or "",
                                      done_tools=done_tools)
        if name is None:
            return ("{0} is live on thread {1}, and a thread runs one agent at a time. "
                    "Parallel agents in a thread must run as a Workflow (its agents may run "
                    "side by side). Otherwise wait for {0} to end, or give this work to it "
                    "(SendMessage).".format(taken, n)), None
        threads.save(session, record)
    if data["tool_name"] == "Agent":
        return None, label(name, data["tool_input"])
    return None, None


def pre(data):
    why = check(data)
    if why or not threaded(data) or not isinstance(data.get("tool_input"), dict):
        return why, None
    return name_launch(data)


def post(data):
    """Bind (PostToolUse) or lapse (PostToolUseFailure) the call's reservation."""
    if not threaded(data) or not data.get("tool_use_id"):
        return
    session = data["session_id"]
    if not os.path.exists(threads.state_path(session)):
        return
    ids = []
    if data.get("hook_event_name") == "PostToolUse":
        ids = threads.response_ids(data.get("tool_response"))
    with threads.locked(session):
        record = threads.load(session)
        if ids:
            threads.bind(record, data["tool_use_id"], ids[0])
        else:
            threads.unreserve(record, data["tool_use_id"])
        threads.save(session, record)


def main():
    data = json.load(sys.stdin)
    if not isinstance(data, dict) or data.get("tool_name") not in TOOLS:
        return
    if data.get("hook_event_name") in ("PostToolUse", "PostToolUseFailure"):
        post(data)
        return
    why, updated = pre(data)
    out = {"hookEventName": "PreToolUse"}
    if why:
        out.update(permissionDecision="deny", permissionDecisionReason=why)
    elif updated is not None:
        out["updatedInput"] = updated
    else:
        return
    print(json.dumps({"hookSpecificOutput": out}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)

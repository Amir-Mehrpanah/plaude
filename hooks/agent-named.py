#!/usr/bin/env python3
"""PreToolUse / PostToolUse / PostToolUseFailure hook (matcher "Agent|Workflow|SendMessage"):
the one place that decides agent names.

PreToolUse, every session:
  Agent: denied when tool_input.subagent_type is missing, empty, "general-purpose" or
  "claude" (a missing type defaults to general-purpose). Any other type passes, "fork"
  included.
  Workflow: denied when the inline script (tool_input.script) or the file at
  tool_input.scriptPath sets agentType to 'general-purpose' or 'claude'.
  The reason lists the named types in ~/.claude/agents (CLAUDE_CONFIG_DIR honoured).

PreToolUse, the main session (a payload with a session_id and no agent_id), unless
unattended (CLAUDE_CODE_SESSION_ATTENDED=0, CLAUDE_CODE_ENTRYPOINT sdk-*) or inside the
plan autosync run, where `plaude-thread` cannot declare:
  * Every launch belongs to a thread: the turn's latest `plaude-thread` declaration
    (hooks/threads.py declared(), since the transcript's last user prompt). Without one
    the call is denied: run `plaude-thread N "<label>"` first.
  * The agent's name is `<thread glyph>-<role>` (♪ 1, ♫ 2, ♫♪ 3, ♫♫ 4, ♫♫♪ 5 ...), the
    role being subagent_type, or "workflow" for a Workflow call: e.g. ♫♫-implementer.
    Muted, the glyph is braille dots, as on the band (⠁ 1, ⠃ 2, ⠇ 3, ⡇ 4 ...): ⡇-implementer.
  * Muted, a launch with no declaration in the turn passes as it is (no refusal: a
    session started muted never learnt `plaude-thread`); a declared one is named.
  * One live agent per thread: while ♫♫-implementer (or a workflow, ♫♫-workflow) runs or
    is launching on thread 4, any second Agent or Workflow launch on thread 4 is denied:
    parallel agents in a thread must run as a Workflow, whose own agents may run side by
    side (the workflow is one task on the thread's queue; it ends, and the thread may
    ring, when its last agent has ended). So live names are unique: the glyph names the
    thread, and a thread holds one.
  * Agent: the call goes on with updatedInput (no permissionDecision, so the permission
    flow is unchanged). With the thread's own agent type (below), whose name the agent
    list's first column already shows, `description` is the task only: a leading
    `<glyph>-<role>` the caller typed is removed (an empty one becomes the role).
    Without that type (thread 9, another role) the name shows nowhere else, so
    `description` is led by it, `♫♫-implementer: <short task>` (one already led by it is
    kept as is). Only `description` is touched: the Agent
    tool's schema allows no extra key (additionalProperties false), so an unknown `name`
    would fail every launch. PLAUDE_AGENT_SET_NAME=1 also sets `name`, for a Claude Code
    whose Agent schema has it. A Workflow call keeps its
    input (it has no label field); its name is held on the thread all the same.
  * The thread's own agent type: when install.sh wrote <config dir>/agents/
    ♫♫-implementer.md (hooks/threadagents.py: one copy of each role per thread 1..8,
    marked as ours: threadagents.ours(); a user's unmarked file of that name is never
    used; its braille twin ⡇-implementer.md while muted), subagent_type becomes it, so the agent list's first column, which shows the type,
    reads ♫♫-implementer. Without the copy (thread 9, another role) the type stays.
  * The model is a deliberate pick: an Agent call without `model` is refused (fable
    for writing, haiku or sonnet for simple tasks, opus for complex work). Agents a
    Workflow script starts are not Agent calls and are not checked here.
  The name is reserved on the thread (threads.reserve(); pending, not yet a task).

PreToolUse on SendMessage (main session, same exemptions): a message to an ended agent
(tool_input.to: its id or `<glyph>-<role>` name, threads.find_agent()) resumes it on its
thread (threads.resume_target()). It is denied when another agent is live or launching on
that thread (threads.resume_conflict()): one live agent per thread, parallel agents must
run as a Workflow. A message to a running agent, a resume onto a free thread, or to an
unknown recipient passes; a resume that passes reserves its thread under the agent's name
(threads.reserve_resume()), so a launch or another resume in the same message is refused,
until its PostToolUse or PostToolUseFailure drops the reservation (or it lapses).

PostToolUse on SendMessage (main session): a reply that resumed an ended agent
(tool_response.resumedAgentId) puts it back on its thread's queue (the thread it first
ran for, else the turn's declaration) under its `<glyph>-<role>` name (its role is kept
past its end, threads.remember()) until its SubagentStop, so it holds the thread like a
launch; the Stop reads the same from the transcript (threads.resumes()).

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
import threadagents  # noqa: E402
import threads  # noqa: E402

GLYPH_CHARS = threads.threadsound.GLYPH_CHARS  # notes and braille: a name's glyph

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
    if data.get("agent_id") or not data.get("session_id"):
        return False
    if os.environ.get("PLAUDE_AUTOSYNC_CHILD", "").strip() not in ("", "0"):
        return False
    return not (os.environ.get("CLAUDE_CODE_SESSION_ATTENDED", "").strip() == "0"
                or os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").strip().startswith("sdk"))


def role_of(data):
    if data.get("tool_name") == "Workflow":
        return WORKFLOW_ROLE
    kind = data["tool_input"].get("subagent_type")
    kind = re.sub(r"\s+", "-", kind.strip()) if isinstance(kind, str) else ""
    return threadagents.base_role(kind)


def thread_type(n, role):
    """The thread's own agent type for `role` (♫♫-implementer), when installed
    (hooks/threadagents.py wrote <config dir>/agents/<it>.md), else None."""
    name = threads.agent_name(n, role)
    path = os.path.join(threads.config_dir(), "agents", name + ".md")
    return name if os.path.isfile(path) and threadagents.ours(path) else None


def strip_name(text):
    """A description without a leading `<glyph>-<role>` (a retried call keeps one)."""
    return re.sub("^[" + GLYPH_CHARS + r"]+-[^\s:]+:?\s*", "", text or "").strip()


def label(name, tool_input, kind=None):
    """updatedInput for an Agent call named `name`, run as agent type `kind` (the
    thread's own copy of the role, which the agent list shows) when given. With `kind`
    the description is the task only (the name is in the first column); without it the
    description is led by the name."""
    out = dict(tool_input)
    if kind:
        out["subagent_type"] = kind
    given = tool_input.get("description") if isinstance(tool_input.get("description"), str) else ""
    if kind:  # the first column shows the name: the description is the task only
        out["description"] = strip_name(given) or name.split("-", 1)[1]
    elif given.strip() != name and not given.startswith(name + ":"):
        task = strip_name(given)
        out["description"] = name + (": " + task if task else "")
    if os.environ.get("PLAUDE_AGENT_SET_NAME", "").strip() == "1":
        out["name"] = name  # opt-in: only where the Agent tool's schema has `name`
    return out


def name_launch(data):
    """(deny reason, None) or (None, updatedInput or None) for a main-session launch."""
    session = data["session_id"]
    since, done_tools = transcript_state(data)
    role = role_of(data)
    with threads.locked(session):
        record = threads.load(session)
        n = threads.declared(record, since)
        if n is None and threads.muted():
            return None, None  # muted: an undeclared launch passes unnamed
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
        return None, label(name, data["tool_input"], thread_type(n, role))
    return None, None


MODEL_REASON = ("Pick the model for this agent deliberately and pass it as `model`: "
                "fable for writing, haiku or sonnet for simple tasks, opus for complex "
                "work. A launch without one is refused.")


def no_model(data):
    """The refusal of a main-session Agent call that leaves `model` unset, or None."""
    if data.get("tool_name") != "Agent":
        return None
    model = data["tool_input"].get("model")
    return None if isinstance(model, str) and model.strip() else MODEL_REASON


def transcript_state(data):
    """(turn start, tool_use_ids already returned) from the payload's transcript."""
    path = data.get("transcript_path")
    since, done_tools = None, set()
    if isinstance(path, str) and path:
        try:
            since = threads.turn_start(path)
            done_tools = threads.returned_tools(path)
        except OSError:
            pass
    return since, done_tools


def check_resume(data):
    """The refusal of a main-session SendMessage that would resume an ended agent onto a
    thread where another agent is live, or None."""
    if not threaded(data) or not isinstance(data.get("tool_input"), dict):
        return None
    session = data["session_id"]
    if not os.path.exists(threads.state_path(session)):
        return None
    since, done_tools = transcript_state(data)
    with threads.locked(session):
        record = threads.load(session)
        agent = threads.find_agent(record, data["tool_input"].get("to"))
        if agent is None:
            return None
        n, taken = threads.reserve_resume(record, agent, threads.declared(record, since),
                                          data.get("tool_use_id"), done_tools=done_tools)
        if n and not taken:
            threads.save(session, record)
    if not taken:
        return None
    return ("{0} is live on thread {1}, and a thread runs one agent at a time: resuming "
            "{2} there would run two. Parallel agents in a thread must run as a Workflow "
            "(its agents may run side by side). Otherwise wait for {0} to end, or give "
            "this work to it (SendMessage).".format(taken, n, data["tool_input"].get("to")))


def pre(data):
    if data.get("tool_name") == "SendMessage":
        return check_resume(data), None
    why = check(data)
    if why or not threaded(data) or not isinstance(data.get("tool_input"), dict):
        return why, None
    if threads.muted() and not declared_now(data):
        return None, None  # muted and undeclared: passes as it is, unnamed
    why = no_model(data)
    if why:
        return why, None
    return name_launch(data)


def declared_now(data):
    """Whether the turn has a thread declaration (the session's record, since the turn's
    last user prompt)."""
    session = data["session_id"]
    if not os.path.exists(threads.state_path(session)):
        return False
    since, _ = transcript_state(data)
    return threads.declared(threads.load(session), since) is not None


def post(data):
    """Bind (PostToolUse) or lapse (PostToolUseFailure) the call's reservation; a
    SendMessage that resumed an ended agent puts it back on its thread's queue."""
    if not threaded(data) or not data.get("tool_use_id"):
        return
    session = data["session_id"]
    if not os.path.exists(threads.state_path(session)):
        return
    if data.get("tool_name") == "SendMessage":
        resumed = threads.resumes({"type": "user", "toolUseResult": data.get("tool_response")})
        with threads.locked(session):  # its PreToolUse reservation is done either way
            record = threads.load(session)
            if threads.unreserve(record, data["tool_use_id"]):
                threads.save(session, record)
        if data.get("hook_event_name") != "PostToolUse" or not resumed:
            return
        since = None
        if isinstance(data.get("transcript_path"), str) and data["transcript_path"]:
            try:
                since = threads.turn_start(data["transcript_path"])
            except OSError:
                pass
        with threads.locked(session):
            record = threads.load(session)
            threads.attribute(record, [(resumed[0][0], None, data["tool_use_id"])],
                              threads.declared(record, since), since)
            threads.save(session, record)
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
    if not isinstance(data, dict) or data.get("tool_name") not in TOOLS + ("SendMessage",):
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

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
    flow is unchanged). With the thread's own agent type (below), whose name the agent
    list's first column already shows, `description` is the task only: a leading
    `<glyph>-<role>` the caller typed is removed (an empty one becomes the role).
    Without that type (thread 9, another role) the name shows nowhere else, so
    `description` is led by it, `♫♫-implementer: <short task>` (one already led by it is
    kept as is). Only `description` is touched: the Agent
    tool's schema allows no extra key (additionalProperties false), so an unknown `name`
    would fail every launch. PLAUDE_AGENT_SET_NAME=1 also sets `name`, for a Claude Code
    whose Agent schema has it.
  * Workflow (workflow_input()): its agents run as the thread's own types too. The
    script is read (tool_input.script, the file at scriptPath, or a saved workflow
    `name`: <cwd>/.claude/workflows/<name>.js, then <config dir>/workflows/<name>.js);
    every agent() call in it (planround.scan()/agent_calls(), a text heuristic) must
    pass an agentType that is
      - a literal plaude role (threadagents.ROLES: the code roles auditor,
        implementer, planner, verifier, and the writing roles outliner, writer,
        critic, reader, runner; a type of
        another thread, ♪-verifier, reads as its role): rewritten to the thread's own
        type, ♫♫-verifier. Only an inline script is rewritten: a saved workflow would
        lose its name (and the `Workflow(<name>)` permission rule), and whether Claude
        Code takes an updatedInput that swaps scriptPath for script is not measured, so
        a named or scriptPath script with literal types is refused: it must use
        plaudeType;
      - or `plaudeType(<anything>)`, with the script carrying PLAUDE_TYPE_HELPER byte
        for byte, once (workflows/plaude-step-loop.js and plaude-round.js do). It maps
        a role, or another thread's type, through args.plaudeTypes and throws on any
        other type; without args.plaudeTypes (an exempt session) it returns the type
        unchanged.
    Anything else is refused with the line of the call: no agentType (the generic
    workflow subagent), a role plaude does not know, or a type from a variable or an
    expression the hook cannot resolve. A script the hook cannot find or read is
    refused too, and so is every Workflow when the check itself fails (the planround
    import or the scan raises): it fails closed, unlike the rest of this hook. Every passing call gets args.plaudeTypes = {role: the thread's own
    type, or the bare role where none is installed} (a caller's own value is replaced),
    and args.stages.*.agentType (plaude-round's role map) must be plaude roles. Several
    agents of one role in one workflow are fine: they all show as ♫♫-<role>. A resume
    (resumeFromRunId) reruns a script checked at its start: it is not read again, and
    gets args.plaudeTypes all the same. The Workflow's own name, ♫♫-workflow, is held on
    the thread.
  * The thread's own agent type: when install.sh wrote <config dir>/agents/
    ♫♫-implementer.md (hooks/threadagents.py: one copy of each role per thread 1..8,
    marked as ours: threadagents.ours(); a user's unmarked file of that name is never
    used), subagent_type becomes it, so the agent list's first column, which shows the type,
    reads ♫♫-implementer. Without the copy (thread 9, another role) the type stays.
  * The model is a deliberate pick: an Agent call without `model` is refused (fable
    for writing, haiku or sonnet for simple tasks, opus for complex work). The model
    of an agent a Workflow script starts is not checked here (only its type, above).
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
    return re.sub(r"^[\u266a\u266b]+-[^\s:]+:?\s*", "", text or "").strip()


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


# The one definition of plaudeType a workflow script may carry (byte for byte; the shipped
# workflows/*.js hold it): with args.plaudeTypes (filled by this hook) a role, or a type of
# another thread, becomes this thread's own type, and anything else throws; without it (a
# session this hook exempts) the type passes unchanged.
PLAUDE_TYPE_HELPER = (
    "const plaudeType = (type) => { const own = args && typeof args === 'object' && "
    "args.plaudeTypes; if (!own) return type; const role = String(type || '')"
    ".replace(/^[\\u266a\\u266b]+-/, ''); if (!Object.prototype.hasOwnProperty.call(own, role)) "
    "throw new Error(`agentType ${JSON.stringify(type)} is not a plaude role: "
    "${Object.keys(own).join(', ')}`); return own[role] }")
TYPES_ARG = "plaudeTypes"
WORKFLOW_HOW = ("Every agent() in a thread's workflow runs as one of plaude's roles ({roles}), "
                "shown as the thread's own type (e.g. \u266b\u266b-implementer): pass "
                "`agentType: 'implementer'` as a literal, or `agentType: plaudeType(x)` with "
                "the plaudeType helper workflows/plaude-step-loop.js carries.")


def thread_types(n):
    """{role: the thread's own type, or the bare role where none is installed}."""
    return {role: thread_type(n, role) or role for role in sorted(threadagents.ROLES)}


def workflow_source(data):
    """(how, text, None) for the call's script: how is 'script', 'scriptPath' or 'name';
    (None, None, reason) when it cannot be read; (None, None, None) when there is none."""
    tool_input = data["tool_input"]
    script = tool_input.get("script")
    if isinstance(script, str) and script:
        return "script", script, None
    path, how = tool_input.get("scriptPath"), "scriptPath"
    if not isinstance(path, str) or not path:
        name, how = tool_input.get("name"), "name"
        if not isinstance(name, str) or not name:
            return None, None, None
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*$", name) or ".." in name:
            return None, None, "the workflow name {!r} is not one this hook can look up".format(name)
        cwd = data.get("cwd") if isinstance(data.get("cwd"), str) and data["cwd"] else os.getcwd()
        path = None
        for base in (os.path.join(cwd, ".claude", "workflows"),
                     os.path.join(threads.config_dir(), "workflows")):
            if os.path.isfile(os.path.join(base, name + ".js")):
                path = os.path.join(base, name + ".js")
                break
        if path is None:
            return None, None, ("no .claude/workflows/{0}.js in the project or the config "
                                "directory, so its agent types cannot be checked; pass "
                                "scriptPath".format(name))
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as f:
            return how, f.read(), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, None, "cannot read the workflow script {}: {}".format(path, exc)


def agent_types_in(src, types):
    """(deny reason, rewritten src) for a workflow script: every agent() call passes an
    agentType that is a literal plaude role (rewritten to the thread's own type) or
    plaudeType(...) with the canonical helper. src is returned unchanged when nothing
    needed a rewrite."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    import planround  # the Workflow round lint's JavaScript scanner
    nc, code, literals = planround.scan(src)
    by_start = {lit[0]: lit for lit in literals}
    roles = ", ".join(sorted(threadagents.ROLES))
    how = WORKFLOW_HOW.format(roles=roles)
    edits, helper = [], False
    for start, end in planround.agent_calls(code):
        line = planround.line_of(src, start)
        found = list(re.finditer(r"(?<![A-Za-z0-9_$.])agentType\b(\s*:\s*)?", code[start:end]))
        if not found:
            return ("the workflow's agent() call on line {} passes no agentType (it would run "
                    "as the generic workflow subagent). {}".format(line, how)), src
        for m in found:
            if not m.group(1):
                return ("the workflow's agent() call on line {} sets agentType from a "
                        "variable. {}".format(line, how)), src
            at = start + m.end()
            lit = by_start.get(at)
            if lit is not None and not lit[3]:
                value = src[lit[0] + 1:lit[1] - 1]
                role = threadagents.base_role(value.strip())
                if role not in types:
                    return ("the workflow's agent() call on line {} sets agentType {!r}, "
                            "not a plaude role. {}".format(line, value, how)), src
                if value != types[role]:
                    edits.append((lit[0] + 1, lit[1] - 1, types[role]))
            elif re.match(r"plaudeType\s*\(", code[at:]):
                helper = True
            else:
                return ("the workflow's agent() call on line {} sets agentType from an "
                        "expression this hook cannot resolve. {}".format(line, how)), src
    if helper:
        defined = re.findall(r"(?<![A-Za-z0-9_$.])(?:const|let|var|function)\s+plaudeType\b", code)
        if len(defined) != 1 or src.count(PLAUDE_TYPE_HELPER) != 1:
            return ("the workflow uses plaudeType but does not define it as plaude's helper "
                    "does, byte for byte (workflows/plaude-step-loop.js): one definition, "
                    "`{}`".format(PLAUDE_TYPE_HELPER)), src
    for a, b, text in sorted(edits, reverse=True):
        src = src[:a] + text + src[b:]
    return None, src


def workflow_input(data, n):
    """(deny reason, updatedInput) for a main-session Workflow call on thread n: the
    script's agent() calls are checked, literal role types become the thread's own, and
    args.plaudeTypes carries the thread's types for plaudeType()."""
    tool_input = data["tool_input"]
    types = thread_types(n)
    out = dict(tool_input)
    resume = tool_input.get("resumeFromRunId")
    if not (isinstance(resume, str) and resume):  # a resume reruns a script checked at its start
        how, src, why = workflow_source(data)
        if why:
            return "Workflow refused: " + why + ".", None
        if src is not None:
            try:
                why, new = agent_types_in(src, types)
            except Exception as exc:  # fail closed: an unchecked script would run unnamed agents
                return ("Workflow refused: the agent-type check of the workflow script could not "
                        "run ({}: {}), so its agents' types are unknown.".format(
                            type(exc).__name__, exc)), None
            if why:
                return "Workflow refused: " + why, None
            if new != src:
                if how != "script":
                    what = ("the saved workflow {!r}".format(tool_input.get("name")) if how == "name"
                            else "the script at {}".format(tool_input.get("scriptPath")))
                    return ("Workflow refused: {} sets literal agent types, which this hook can "
                            "only rewrite in an inline script. Have it take them from "
                            "plaudeType(role) with the helper line of "
                            "workflows/plaude-step-loop.js, or pass the script inline."
                            .format(what)), None
                out["script"] = new
    args = out.get("args")
    if isinstance(args, str) and args.strip():
        try:
            args = json.loads(args)
        except ValueError:
            return ("Workflow refused: args is text this hook cannot read as JSON, so it "
                    "cannot add args.plaudeTypes; pass args as an object."), None
    if args is None or args == "":
        args = {}
    if not isinstance(args, dict):
        return "Workflow refused: args is not an object, so args.plaudeTypes cannot be added.", None
    stages = args.get("stages")
    if isinstance(stages, dict):  # workflows/plaude-round.js takes its types from here
        for stage, st in sorted(stages.items()):
            kind = st.get("agentType") if isinstance(st, dict) else None
            if isinstance(kind, str) and threadagents.base_role(kind.strip()) not in types:
                return ("Workflow refused: args.stages.{}.agentType {!r} is not a plaude role. "
                        "{}".format(stage, kind, WORKFLOW_HOW.format(roles=", ".join(types)))), None
    args = dict(args)
    args[TYPES_ARG] = types
    out["args"] = args
    return None, out


def name_launch(data):
    """(deny reason, None) or (None, updatedInput or None) for a main-session launch."""
    session = data["session_id"]
    since, done_tools = transcript_state(data)
    role = role_of(data)
    with threads.locked(session):
        record = threads.load(session)
        n = threads.declared(record, since)
        if n is None:
            return ("Every agent launch belongs to a thread, and none is declared in this "
                    "turn. Run `plaude-thread N \"<label>\"` first (Bash; N 1..9, the thread "
                    "this work is for; `plaude-thread list` shows the live ones), then "
                    "launch again."), None
        updated = None
        if data["tool_name"] == "Workflow":
            why, updated = workflow_input(data, n)
            if why:
                return why, None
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
    return None, updated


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
    why = no_model(data)
    if why:
        return why, None
    return name_launch(data)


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

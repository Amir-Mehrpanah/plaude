#!/usr/bin/env python3
"""PreToolUse / PostToolUse / PostToolUseFailure hook (matcher "Agent|Workflow|SendMessage";
PostToolUse on TaskStop too):
the one place that decides agent names.

PreToolUse, every session:
  Agent: denied when tool_input.subagent_type is missing, empty, "general-purpose" or
  "claude" (a missing type defaults to general-purpose). Any other type passes, "fork"
  included.
  Workflow: denied when the inline script (tool_input.script) or the file at
  tool_input.scriptPath sets agentType to 'general-purpose' or 'claude'.
  No refusal lists the types there are: one about a type or a name shows the name's template
  once, `♫♫-<name>` (threadagents.name_form(); `<thread>-<name>` while no thread is known).
  Every refusal goes through refusal(): what failed, the fix for each, one pointer line to
  the rules (POINTER), under REASON_LIMIT characters.

PreToolUse, every session but an unattended one (threads.unattended(), the same test
hooks/notify.py uses: CLAUDE_CODE_SESSION_ATTENDED=0 or CLAUDE_CODE_ENTRYPOINT sdk-*; the
plan autosync run is one). It is the one exemption. A payload with an agent_id (an agent
launching) is refused, and so is one without a session_id or a readable tool_input:
  * Every launch belongs to a thread: the turn's latest `plaude-thread` declaration
    (hooks/threads.py turn_thread(), since the transcript's last user prompt). In a turn
    Claude Code opened itself (a task's notice, an agent's hand-back, a /loop fire) and
    that declares nothing, it is the thread of the task the notice names, else the latest
    declaration since the user's last message. With none of these the call is denied: run
    `plaude-thread N "<label>"` first.
  * The agent's name is `<thread glyph>-<name>` (♪ 1, ♫ 2, ♫♪ 3, ♫♫ 4, ♫♫♪ 5 ...), the
    name being the one the caller led `description` with (`♫♫-short-refusals: <task>`: any
    name from the task; given_name()), else subagent_type, or "workflow" for a Workflow
    call: e.g. ♫♫-implementer. The agent type stays a loaded one: it decides the tools.
    Muted, the glyph is braille dots, as on the band (⠁ 1, ⠃ 2, ⠇ 3, ⡇ 4 ...): ⡇-implementer;
    the agent type (below) stays in notes.
  * Muted or not, the same: mute silences sounds and pop-ups only. A launch that passes
    is always reserved on its declared thread and recorded there (bind()), never as
    thread 0, so the band lists every running agent's thread; a launch this hook cannot
    record (no declaration, or the hook itself failed) is denied, never let through.
  * One agent per thread: outside a Workflow a thread has one agent for its current piece
    of work. Once an agent has run on thread 4, live or ended (threads.worker()), any other
    Agent launch there is denied: implement, verify, fix and land run as one Workflow,
    whose own agents may run side by side or in turn (the workflow is one task on the
    thread's queue; it ends, and the thread may ring, when its last agent has ended). The
    same agent goes on by SendMessage. A Workflow is denied only while something is live
    or launching on the thread; after one ran, the next work there is a Workflow again (or
    its resume). A thread that rang (`--done`, freed), or whose number goes to another
    label, starts clean. A launch refused, or failed before it started an agent, does not
    count. So live names are unique: the glyph names the thread, and a thread holds one.
  * A call that is already right passes with no output: auto mode gives no verdict on a
    call whose input a hook changed after its review.
  * Agent: a call that needs a change goes on with updatedInput (no permissionDecision, so
    the permission flow is unchanged). With the thread's own agent type (below), whose
    name the agent list's first column already shows, `description` is the task only: that
    name typed in front is removed (an empty description becomes the role).
    With a name of the caller's own, or without that type (another role, not installed),
    the name shows nowhere else, so
    `description` is led by it, `♫♫-implementer: <short task>` (one already led by it is
    kept as is). Only `description` is touched: the Agent
    tool's schema allows no extra key (additionalProperties false), so an unknown `name`
    would fail every launch. PLAUDE_AGENT_SET_NAME=1 also sets `name`, for a Claude Code
    whose Agent schema has it.
  * Workflow (workflow_input()): its agents run as the thread's own types too. The
    script is read (tool_input.script, the file at scriptPath, or a saved workflow
    `name`: <cwd>/.claude/workflows/<name>.js, then <config dir>/workflows/<name>.js; a
    call that sets more than one of the three is refused, since Claude Code prefers
    scriptPath and the hook could check another script than the one that runs; a name
    with no such file, a built-in workflow, is refused: its script cannot be read). The
    check (agent_types_in(), on planround.scan()'s text: comments, strings and regexes
    apart) refuses any nested workflow(), any use of `agent` other than a direct call
    agent(prompt, {...}) (an alias, .map(agent), agent?.(, agent.call, globalThis.agent,
    a declaration), and the words globalThis, eval, Function, Reflect, Proxy, prototype,
    defineProperty, ... outside the helper. Each call's options must be one plain object
    literal whose entries are all `name: value` or `name` (no spread, no quoted, computed
    or accessor key) with exactly one agentType, whose value is exactly
      - a literal plaude role (threadagents.ROLES: the code roles auditor,
        implementer, planner, verifier, researcher, and the writing roles outliner, writer,
        critic, reader, runner; a type of
        another thread, ♪-verifier, reads as its role): rewritten to the thread's own
        type, ♫♫-verifier. Only an inline script is rewritten: a saved workflow would
        lose its name (and the `Workflow(<name>)` permission rule), so
        a named or scriptPath script with literal types is refused: it must use
        plaudeType;
      - or `plaudeType(<a string literal or a name such as st.agentType>)`, with the
        script carrying PLAUDE_TYPE_HELPER (or OLD_TYPE_HELPER) byte for byte, once, at the top level, in code
        (workflows/plaude-step-loop.js and plaude-round.js do). It maps a role, or another
        thread's type, through args.plaudeTypes and throws on any other type; without
        args.plaudeTypes (an exempt session) it returns the type unchanged. plaudeType may
        appear nowhere else (no redefinition, shadowing or alias), plaudeTypes nowhere
        outside the helper but in longer text such as a prompt (names_map()), and
        `args` is never assigned or declared. An inline script that calls plaudeType without defining it gets the
        helper added right after its opening `export const meta = {...}` (with_helper());
        where that is not safe, and in a saved script, it is refused, naming the file
        whose helper line to copy.
    Anything else is refused with the line of the call. A script the hook cannot find or
    read is refused too, and so is every Workflow when the check itself fails (the
    planround import or the scan raises): it fails closed, unlike the rest of this hook.
    It is a text check, not a JavaScript evaluator: it keeps plaude's own scripts honest
    and refuses the evasions above, not every one a determined script could write.
    args.plaudeTypes = {role: the thread's own type} is added where it is missing or wrong,
    to an inline script only when it calls plaudeType;
    args.stages.*.agentType (plaude-round's role map) must be plaude roles. Several
    agents of one role in one workflow are fine: they all show as ♫♫-<role>. A thread
    whose copies of the types are missing takes no Workflow (install.sh writes them). The
    Workflow's own name, ♫♫-workflow, is held on the thread.
  * The workflow's row (row_refusal()): Claude Code's agent list shows a workflow by its
    script's meta.name, so that must be ♫♫-<name> (threadagents.name_problem(), which
    refuses a saved workflow's own name as a task name). It is checked, never rewritten.
    The refusal gives the `plaude-thread workflow` command that writes a named copy. A
    resume (resumeFromRunId) alone or with a workflow's name would show the old run's name
    unread: it must pass a script or scriptPath, checked like a fresh call.
  * The thread's own agent type: when install.sh wrote <config dir>/agents/
    ♫♫-implementer.md (hooks/threadagents.py: one copy of each role per thread 1..9,
    marked as ours: threadagents.ours(); a user's unmarked file of that name is never
    used), subagent_type becomes it, muted or not, so the agent list's first column,
    which shows the type, reads ♫♫-implementer. Without the copy (another role) the type
    stays.
  * The model is a deliberate pick: an Agent call without `model` is refused (fable
    for writing, haiku or sonnet for simple tasks, opus for complex work). The model
    of an agent a Workflow script starts is not checked here (only its type, above).
  The name is reserved on the thread (threads.reserve(); pending, not yet a task).

PreToolUse on SendMessage (main session, same exemptions): a message to an ended agent
(tool_input.to: its id or `<glyph>-<name>` name, threads.find_agent()) resumes it on its
thread (threads.resume_target()). It is denied when another agent is live or launching on
that thread, or another agent or a workflow has run there for its current piece of work
(threads.resume_conflict()): one agent per thread, more work is a Workflow. An agent id
plaude never recorded (a workflow's own agent) counts as another agent on the declared
thread, and is refused while no thread is declared, as is a recorded ended agent whose own
thread is gone. An agent itself resumes none. A message to a running agent, a resume of the thread's own agent or onto a thread
nothing ran on, or to any other unknown recipient passes; a resume that passes reserves its thread under the agent's name
(threads.reserve_resume()), so a launch or another resume in the same message is refused,
until its PostToolUse or PostToolUseFailure drops the reservation (or it lapses).

PostToolUse on SendMessage (main session): a reply that resumed an ended agent
(tool_response.resumedAgentId) puts it back on its thread's queue (the thread it first
ran for, else the turn's declaration) under its `<glyph>-<name>` name (kept
past its end, threads.remember()) until its SubagentStop, so it holds the thread like a
launch; the Stop reads the same from the transcript (threads.resumes()).

PostToolUse (main session): an async launch (the response's agentId, or a workflow's
"Task ID") joins its thread's queue under its name (threads.bind()); a foreground call
that has ended (its reply's status completed, failed, ...: threads.ended_response())
lapses its reservation, and counts as the thread's agent when it ran (completed, or an
agentId in the reply: threads.ran_foreground()). Any other reply, one naming no task id this hook can read, keeps
the reservation on its thread as a running launch (threads.keep()): it holds the thread
and shows on the band until the turn's Stop settles it (threads.adopt_kept(): the running
ids still untracked join that thread). PostToolUseFailure lapses it. A reservation
whose call returned without a PostToolUse (refused by another hook or the user) lapses at
the next launch on the thread, and every one lapses at the turn's Stop.

PostToolUse on TaskStop (main session): the stopped agent, workflow or shell leaves its
thread's queue and the band at once (threads.stopped()), so the thread takes a Workflow, or
a message to that agent, in the same turn. No sound plays here, and a thread already called
done is open again, unless the stopped task was a shell. A failed stop
(PostToolUseFailure, or a reply that is not a success) releases nothing.

PreToolUse waits at most LOCK_WAIT (3 s) for the session record's lock, well inside the
hook's 10 s timeout (a hook Claude Code kills counts as no answer, and the launch would run
unrecorded): a lock held longer refuses the launch (or the SendMessage) with BUSY_REASON.
Any other error in a PreToolUse refuses the call too (failed()), a failed import of plaude's
own modules and a run past DEADLINE (8 s) included: a launch this hook could not record
never runs. Only an unattended session passes then, when the test for one could be loaded.
An error in the Post events fails open (exit 0, no output): the launch already ran.
"""
import json
import os
import re
import shlex
import signal
import sys

# Up to the imports of plaude's own modules only the standard library is used: failed() must
# refuse also when those modules do not load.
TOOLS = ("Agent", "Workflow")
MESSAGE = "SendMessage"
POSTS = ("PostToolUse", "PostToolUseFailure")
INSTALL = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "install.sh")
# A refusal says what failed and its fix, then points here for the rest of the rules.
POINTER = "Rules: templates/launch-rules.md"
REASON_LIMIT = 399
DEADLINE = 8.0  # seconds; Claude Code kills the hook at 10 (hooks/hooktable.py), unblocked
PAYLOAD = [None]  # the call's payload once read, for a refusal at the deadline


class BadPayload(Exception):
    """The hook was given a payload it cannot check."""


def clip(text, size, tail=False):
    """`text` cut to `size` characters (`tail`: its end is kept, as for a path)."""
    text = str(text)
    if len(text) <= size:
        return text
    return "..." + text[3 - size:] if tail else text[:size - 3] + "..."


def refusal(why):
    """`why` and the one pointer line, within REASON_LIMIT."""
    return clip(why, REASON_LIMIT - len(POINTER) - 1) + "\n" + POINTER


def failed(data, error):
    """The deny answer for a call this hook failed on, or None for one it does not hold
    (a Post event, an unattended session, another tool)."""
    if sys.argv[1:] == ["stop"]:  # the TaskStop row
        return None
    if isinstance(data, dict) and (
            data.get("hook_event_name") in POSTS
            or data.get("tool_name") and data["tool_name"] not in TOOLS + (MESSAGE,)):
        return None
    loaded = globals()
    if "threads" in loaded and threads.unattended():
        return None
    why = refusal("plaude's agent-naming hook is broken ({}: {}), so this call was refused. Run {}, "
                  "then try again.".format(type(error).__name__, clip(error, 120),
                                           clip(INSTALL, 110, tail=True)))
    if "rules" in loaded:
        return rules.deny("hook", why)
    return json.loads('{"hookSpecificOutput": {"hookEventName": "PreToolUse", '
                      '"permissionDecision": "deny", "permissionDecisionReason": %s}}'
                      % json.dumps(why))


def out_of_time(*_):
    """SIGALRM at DEADLINE: refuse and end here, whatever the hook is in."""
    try:
        answer = failed(PAYLOAD[0], TimeoutError("no answer within {:g} s".format(DEADLINE)))
        if answer:
            os.write(1, (json.dumps(answer) + "\n").encode())
    finally:
        os._exit(0)


def set_deadline(seconds):
    """Refuse `seconds` from now; 0 lifts it."""
    if hasattr(signal, "setitimer"):
        signal.signal(signal.SIGALRM, out_of_time)
        signal.setitimer(signal.ITIMER_REAL, seconds)


if __name__ == "__main__":
    set_deadline(DEADLINE)

IMPORT_ERROR = None
try:
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import rules  # noqa: E402
    import threadagents  # noqa: E402
    import threads  # noqa: E402
    GLYPH_CHARS = threads.threadsound.GLYPH_CHARS  # notes and braille: a name's glyph
    IDENT = threadagents.IDENT
    _split_top, _strip = threadagents.split_top, threadagents.strip_span
except (Exception, SystemExit) as import_error:
    IMPORT_ERROR = import_error

GENERIC = ("general-purpose", "claude")
SCRIPT_GENERIC = re.compile(r"""agentType\s*:\s*(['"`])(general-purpose|claude)\1""")
WORKFLOW_ROLE = "workflow"


def reason(what, n, field="lead `description` with"):
    return "Generic agent: {}. Use a type the declaration printed, and {} {}.".format(
        what, field, threadagents.name_form(n))


def check(data, n=None):
    """The generic-type refusal (n: the launch's thread, when known), or None."""
    tool = data.get("tool_name")
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    if tool == "Agent":
        kind = tool_input.get("subagent_type")
        kind = kind.strip() if isinstance(kind, str) else kind
        if not kind:
            return rules.tied("role", reason("no subagent_type", n))
        if kind in GENERIC:
            return rules.tied("role", reason("subagent_type " + repr(kind), n))
        return None
    if tool == "Workflow":
        script = tool_input.get("script")
        if not isinstance(script, str) or not script:
            path = tool_input.get("scriptPath")
            if not isinstance(path, str) or not path:
                return None
            try:
                with open(os.path.expanduser(path), encoding="utf-8") as f:
                    script = f.read()
            except (OSError, UnicodeDecodeError):
                return None  # workflow_source() refuses it, and names the path
        m = SCRIPT_GENERIC.search(script)
        if m:
            return rules.tied("workflow", reason("the workflow script sets agentType "
                                                 + repr(m.group(2)), n, "set `meta.name` to"))
    return None


def threaded(data):
    """True for a main-session call held to the thread rules (see the module doc)."""
    if data.get("agent_id") or not data.get("session_id"):
        return False  # before a launch, pre_checked() has refused these
    return not threads.unattended()  # the test hooks/notify.py uses


def role_of(data):
    if data.get("tool_name") == "Workflow":
        return WORKFLOW_ROLE
    kind = data["tool_input"].get("subagent_type")
    kind = re.sub(r"\s+", "-", kind.strip()) if isinstance(kind, str) else ""
    return threadagents.base_role(kind)


def thread_type(n, role):
    """The thread's own agent type for `role` (♫♫-implementer), when installed
    (hooks/threadagents.py wrote <config dir>/agents/<it>.md), else None."""
    name = threadagents.variant(n, role)
    path = os.path.join(threads.config_dir(), "agents", name + ".md")
    return name if os.path.isfile(path) and threadagents.ours(path) else None


def led_by(text):
    """(the name, the task) of a description led by `<glyph>-<name>`; (None, text) without."""
    m = re.match(r"\s*[" + GLYPH_CHARS + r"]+-([^\s:]+):?", text)
    return (m.group(1), text[m.end():].strip()) if m else (None, text.strip())


def given_name(data):
    """The name an Agent call's description is led by, whatever its glyph, else None. One
    that would read as a Workflow's ("workflow") does not count."""
    text = data["tool_input"].get("description")
    if data.get("tool_name") != "Agent" or not isinstance(text, str):
        return None
    name = led_by(text)[0]
    return name if name != WORKFLOW_ROLE else None


def label(name, tool_input, kind=None):
    """updatedInput for an Agent call named `name`, run as agent type `kind` (the
    thread's own copy of the role, which the agent list shows) when given. The description
    is the task only when `kind` shows the name in the first column, else led by the name."""
    out = dict(tool_input)
    if kind:
        out["subagent_type"] = kind
    given = tool_input.get("description") if isinstance(tool_input.get("description"), str) else ""
    own = name.split("-", 1)[1]
    if kind and own == threadagents.base_role(kind):  # the first column shows the name
        out["description"] = led_by(given)[1] or own
    elif given.strip() != name and not given.startswith(name + ":"):
        task = led_by(given)[1]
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
    ".replace(/^[\\u266a\\u266b\\u2801-\\u28ff]+-/, ''); if (!Object.prototype.hasOwnProperty.call(own, role)) "
    "throw new Error(`agentType ${JSON.stringify(type)} is not a plaude type. Use one that "
    "plaude-thread printed; a name from the task, <thread>-<name>, goes in meta.name`); "
    "return own[role] }")
# The line as plaude shipped it before: the same mapping, another error text. Scripts written
# with it (saved workflows, copies, resumed runs) stay valid.
OLD_TYPE_HELPER = PLAUDE_TYPE_HELPER[:PLAUDE_TYPE_HELPER.index("is not a plaude type")] + (
    "is not a plaude role: ${Object.keys(own).join(', ')}`); return own[role] }")
TYPES_ARG = "plaudeTypes"
WORKFLOW_HOW = ("An inline script may use a literal role, agentType: 'implementer' (the plaudeType "
                "helper is added); a scriptPath script must carry the helper line of "
                "workflows/plaude-step-loop.js and use plaudeType('implementer').")


def type_how(n):
    """The fix of an agentType plaude does not know."""
    return "Use one the declaration printed; the workflow's meta.name is {}.".format(
        threadagents.name_form(n))


def thread_types(n):
    """{role: the thread's own type, or the bare role where none is installed}."""
    return {role: thread_type(n, role) or role for role in sorted(threadagents.ROLES)}


SCRIPT_KEYS = ("script", "scriptPath", "name")


def workflow_source(data):
    """(how, text, None) for the call's script: how is 'script', 'scriptPath' or 'name';
    (None, None, reason) when it cannot be read or the call names more than one script;
    (None, None, None) when there is none."""
    tool_input = data["tool_input"]
    given = [k for k in SCRIPT_KEYS if tool_input.get(k) not in (None, "")]
    if len(given) > 1:  # Claude Code prefers scriptPath: the hook would check another script
        return None, None, ("it sets {} together; pass exactly "
                            "one".format(" and ".join(given)))
    script = tool_input.get("script")
    if isinstance(script, str) and script:
        return "script", script, None
    if given and given[0] == "script":
        return None, None, "its script is not text"
    path, how = tool_input.get("scriptPath"), "scriptPath"
    if not isinstance(path, str) or not path:
        name, how = tool_input.get("name"), "name"
        if given and not isinstance(tool_input.get(given[0]), str):
            return None, None, "its {} is not text".format(given[0])
        if not isinstance(name, str) or not name:
            return None, None, None
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*$", name) or ".." in name:
            return None, None, "the workflow name {!r} is not one this hook can look up".format(clip(name, 60))
        cwd = data.get("cwd") if isinstance(data.get("cwd"), str) and data["cwd"] else os.getcwd()
        path = None
        for base in (os.path.join(cwd, ".claude", "workflows"),
                     os.path.join(threads.config_dir(), "workflows")):
            if os.path.isfile(os.path.join(base, name + ".js")):
                path = os.path.join(base, name + ".js")
                break
        if path is None:
            return None, None, (
                "no saved workflow {0}.js in .claude/workflows (project or config directory); a "
                "built-in's agent types cannot be checked. Run a script, or a saved workflow "
                "whose agent() calls use plaudeType('<role>')".format(clip(name, 60)))
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as f:
            return how, f.read(), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, None, "cannot read the workflow script {}: {}".format(
            clip(path, 100, tail=True), clip(getattr(exc, "strerror", None) or exc, 80))


# Identifiers a thread's workflow script may not use outside the plaudeType helper: a nested
# workflow() runs a script this hook never reads, and these reach agent(), the helper or its
# inputs by a way the text check cannot follow.
FORBIDDEN_WORDS = ("workflow", "globalThis", "eval", "Function", "Reflect", "Proxy", "prototype",
                   "__proto__", "defineProperty", "defineProperties", "setPrototypeOf",
                   "__defineGetter__", "__defineSetter__", "with")


def _words(code, word):
    return list(re.finditer(r"(?<![A-Za-z0-9_$])" + re.escape(word) + r"(?![A-Za-z0-9_$])", code))


def _depth0(code, at):
    """True when offset `at` is outside every bracket of code."""
    depth = 0
    for ch in code[:at]:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
    return depth == 0


def with_helper(src):
    """`src` with plaude's plaudeType helper added after its opening `export const meta =
    {...}`, when it calls plaudeType and never defines or otherwise names it; else src
    unchanged (the check then says what is wrong). Added on the meta block's last line, so
    line numbers stay."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    import planround
    code = planround.scan(src)[1]
    uses = _words(code, "plaudeType")
    if not uses or any(not re.match(r"\s*\(", code[m.end():])
                       or re.search(r"(?:\.|(?<![A-Za-z0-9_$])function\s*\*?)\s*$", code[:m.start()])
                       for m in uses):
        return src
    meta = re.match(r"\s*export\s+const\s+meta\s*=\s*\{", code)
    end = planround.match_close(code, meta.end() - 1, "{", "}") if meta else -1
    if end < 0:
        return src
    at = end + 1
    semi = re.match(r"\s*;", code[at:])
    if semi:
        return src[:at + semi.end()] + " " + PLAUDE_TYPE_HELPER + ";" + src[at + semi.end():]
    # no `;`: only where the next line clearly starts a new statement
    if not re.match(r"[^\S\n]*(?:\n\s*(?!(?:in|instanceof)\b)[A-Za-z_$]|\s*$)", code[at:]):
        return src
    return src[:at] + "; " + PLAUDE_TYPE_HELPER + ";" + src[at:]


def calls_type(src):
    """True when a script agent_types_in() passed calls plaudeType: its code names it past
    the helper's own definition."""
    import planround  # agent_types_in() put it on the path
    return len(_words(planround.scan(src)[1], "plaudeType")) > 1


def names_map(nc, code, literals):
    """The offset where a script (planround.scan()'s texts, the helper blanked) names
    plaudeTypes as code, as a whole string (args['plaudeTypes']) or as a key of JSON text it
    could parse; None when it is only words in longer text, such as a prompt."""
    for m in re.finditer(TYPES_ARG, nc):
        at = m.start()
        text = max((lit for lit in literals if lit[0] < at < lit[1]), default=None)
        if text is None or code[at] != " ":
            return at
        whole = re.sub(r"\$\{[^}]*\}", "", nc[text[0] + 1:text[1] - 1])
        if threadagents.js_text(whole) == TYPES_ARG or (
                _words(code, "parse") and re.match(r"""\\*"\s*:""", nc[m.end():])):
            return at
    return None


def agent_types_in(src, types, n=None):
    """(deny reason, rewritten src) for a workflow script: every agent() call passes, as its
    second and last argument, one plain object literal whose single agentType entry is a
    literal plaude role (rewritten to the thread's own type) or plaudeType(<literal or
    name>) with the canonical helper. Every other use of `agent`, a nested workflow, and
    any text that could reach the helper's map (plaudeTypes, prototype, ...) is refused.
    src is returned unchanged when nothing needed a rewrite."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    import planround  # the Workflow round lint's JavaScript scanner
    nc, code, literals = planround.scan(src)
    by_start = {lit[0]: lit for lit in literals}
    how = WORKFLOW_HOW

    # The helper, byte for byte, once at the top level, in code (not a comment or a string).
    helpers = []
    for text in (PLAUDE_TYPE_HELPER, OLD_TYPE_HELPER):
        pos = nc.find(text)
        while pos >= 0:
            if not any(lit[0] <= pos < lit[1] for lit in literals):  # not text in a string
                helpers.append((pos, pos + len(text)))
            pos = nc.find(text, pos + 1)
    if len(helpers) > 1:
        return ("the workflow defines plaude's plaudeType helper more than once; keep one "
                "definition at the top level."), src
    if helpers and not _depth0(code, helpers[0][0]):
        return ("the workflow's plaudeType helper on line {} is inside a block or a function; "
                "define it once at the top level.".format(planround.line_of(src, helpers[0][0]))), src
    outside, nc_outside = code, nc
    if helpers:  # the helper's own words do not count
        a, b = helpers[0]
        outside = code[:a] + " " * (b - a) + code[b:]
        nc_outside = nc[:a] + " " * (b - a) + nc[b:]
    elif _words(code, "plaudeType"):  # before the words check: a changed helper holds some
        return ("the workflow uses plaudeType but does not define it byte for byte as "
                "plaude does. Copy the `const plaudeType = ...` line of "
                "workflows/plaude-step-loop.js to the top level, right after the "
                "`export const meta = {...}` block."), src

    for word in FORBIDDEN_WORDS:
        found = _words(outside, word)
        if found:
            off = found[0].start()
            if word == "workflow":
                why = ("names workflow(): a nested workflow runs a script this hook cannot "
                       "check. Start its agents here with agent() instead")
            else:
                why = ("uses `{}`, which can reach agent() or the plaudeType helper unchecked. "
                       "Remove it".format(word))
            return "the script, line {}, {}.".format(planround.line_of(src, off), why), src
    at = names_map(nc_outside, outside, literals)
    if at is not None:
        return ("the script, line {}, names plaudeTypes outside the plaudeType helper; only the "
                "hook sets args.plaudeTypes. Remove it.".format(planround.line_of(src, at))), src
    for m in re.finditer(r"(?<![A-Za-z0-9_$.])args\s*(?:=(?![=>])|[-+*/%&|^]=|\+\+|--)|"
                         r"(?:const|let|var|function|class)\s+args(?![A-Za-z0-9_$])|"
                         r"(?:\+\+|--)\s*args(?![A-Za-z0-9_$])", outside):
        return ("the script, line {}, assigns or declares `args`, which the plaudeType helper "
                "reads. Use another name.".format(planround.line_of(src, m.start()))), src

    edits, uses = [], 0
    for m in _words(outside, "agent"):
        start = m.start()
        line = planround.line_of(src, start)
        before = outside[:start].rstrip()
        after = re.match(r"\s*\(", outside[m.end():])
        if (before.endswith(".") or re.search(r"(?<![A-Za-z0-9_$])(?:function\*?|const|let|var|"
                                                r"class|new|async)\s*\*?$", before)
                or not after):
            return ("the script uses `agent` on line {} other than as a direct call. Start every "
                    "agent with agent(prompt, {{ agentType: ... }}), no alias, reference or "
                    "declaration.".format(line)), src
        open_ = m.end() + after.end() - 1
        close = planround.match_close(outside, open_, "(", ")")
        if close < 0:
            return "the agent() call on line {} is not closed. Close it.".format(line), src
        args = _split_top(outside, open_ + 1, close)
        if len(args) == 1:
            return "the agent() call on line {} passes no agentType. {}".format(line, how), src
        if len(args) != 2:
            return ("the agent() call on line {} passes {} arguments. Pass the prompt and one "
                    "options object literal.".format(line, len(args))), src
        oa, ob = _strip(outside, *args[1])
        if not (oa < ob and outside[oa] == "{"
                and planround.match_close(outside, oa, "{", "}") == ob - 1):
            return ("the agent() call on line {} passes options that are not one plain object "
                    "literal. Write them in the call: agent(prompt, {{ agentType: ... }})."
                    .format(line)), src
        typed = []
        for ea, eb in _split_top(outside, oa + 1, ob - 1):
            ea, eb = _strip(outside, ea, eb)
            entry = outside[ea:eb]
            if not entry:
                return ("the agent() call on line {} has an empty entry in its options. Remove "
                        "it.".format(line)), src
            key = re.match(r"(" + IDENT + r")\s*(:)?", entry)
            if not key or (not key.group(2) and key.end() != len(entry)):
                return ("the agent() call on line {} has an options entry that is not "
                        "`name: value` or `name`. Write out each option: no spread, quoted or "
                        "computed key, method or accessor.".format(line)), src
            if key.group(1) == "agentType":
                if not key.group(2):
                    return ("the agent() call on line {} sets agentType from a variable. "
                            "{}".format(line, how)), src
                typed.append(_strip(outside, ea + key.end(), eb))
        if not typed:
            return "the agent() call on line {} passes no agentType. {}".format(line, how), src
        if len(typed) > 1:
            return ("the agent() call on line {} sets agentType more than once. Keep "
                    "one.".format(line)), src
        va, vb = typed[0]
        lit = by_start.get(va)
        if lit is not None and lit[1] == vb and not lit[3]:
            value = src[lit[0] + 1:lit[1] - 1]
            role = threadagents.base_role(value.strip())
            if role not in types:
                return ("the agent() call on line {} sets agentType {!r}, not a plaude type. {}"
                        .format(line, clip(value, 40), type_how(n))), src
            if value != types[role]:
                edits.append((lit[0] + 1, lit[1] - 1, types[role]))
            continue
        call = re.match(r"plaudeType\s*\(\s*", outside[va:vb])
        arg_end = None
        if call:
            aa = va + call.end()
            lit = by_start.get(aa)
            if lit is not None and not lit[3]:
                arg_end = lit[1]
            else:
                name = re.match(IDENT + r"(?:\s*\.\s*" + IDENT + r")*", outside[aa:vb])
                arg_end = aa + name.end() if name else None
        if arg_end is None or not re.fullmatch(r"\s*\)", outside[arg_end:vb]):
            return ("the agent() call on line {} sets agentType to a value this hook cannot "
                    "resolve. {}".format(line, how)), src
        uses += 1
    named = len(_words(outside, "plaudeType"))
    if named != uses:
        return ("the workflow names plaudeType other than in an agent() call's agentType. Remove "
                "the redefinition, shadowing name or alias; only the helper line defines "
                "it."), src
    for a, b, text in sorted(edits, reverse=True):
        src = src[:a] + text + src[b:]
    return None, src


def workflow_input(data, n):
    """(deny reason, the input to run) for a main-session Workflow call on thread n: the
    script's agent() calls are checked, literal role types become the thread's own, and
    args.plaudeTypes carries the thread's types where plaudeType() may read them."""
    tool_input = data["tool_input"]
    types = thread_types(n)
    if any(role == kind for role, kind in types.items()):
        return TYPES_MISSING.format(n, INSTALL), None
    out, needs_map = dict(tool_input), True
    resume = tool_input.get("resumeFromRunId")
    # A resume without a script or scriptPath has none to check: row_refusal() refuses it.
    if not (isinstance(resume, str) and resume) or any(
            tool_input.get(k) not in (None, "") for k in ("script", "scriptPath")):
        how, src, why = workflow_source(data)
        if why:
            return "Workflow refused: " + why + ".", None
        if src is not None:
            try:
                why, new = agent_types_in(with_helper(src) if how == "script" else src, types, n)
            except Exception as exc:  # fail closed: an unchecked script would run unnamed agents
                return ("Workflow refused: the agent-type check of the workflow script could not "
                        "run ({}: {}). Try again; if it keeps failing, tell the user.".format(
                            type(exc).__name__, clip(exc, 120))), None
            if why:
                return "Workflow refused: " + why, None
            if new != src:
                if how != "script":
                    what = ("the saved workflow {}".format(clip(tool_input.get("name"), 60))
                            if how == "name" else "the script at {}".format(
                                clip(tool_input.get("scriptPath"), 60, tail=True)))
                    return ("Workflow refused: {} sets literal agent types. Pass it inline, or have "
                            "it carry the helper line of workflows/plaude-step-loop.js and use "
                            "plaudeType('<role>').".format(what)), None
                out["script"] = new
            needs_map = how != "script" or calls_type(new)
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
                return ("Workflow refused: args.stages.{}.agentType {!r} is not a plaude type. "
                        "{}".format(clip(stage, 40), clip(kind, 40), type_how(n))), None
    if needs_map:
        out["args"] = dict(args, **{TYPES_ARG: types})
    return None, out


TYPES_MISSING = ("Workflow refused: thread {}'s agent types are not all installed, so its agents "
                 "would show no thread. Run {}, then launch again.")
SOURCE_LIMIT = 180  # a longer path does not fit in a refusal


def row_refusal(data, n):
    """The refusal of a Workflow whose row in the agent list would not show thread n and its
    task, or None: its script's meta.name must pass threadagents.name_problem()."""
    tool_input = data["tool_input"]
    how, src, _ = workflow_source(data)
    resume = tool_input.get("resumeFromRunId")
    resume = resume if isinstance(resume, str) else ""
    more = " with resumeFromRunId" if resume else ""
    if resume and how not in ("script", "scriptPath"):
        return rules.tied("name", "Workflow refused: a resume must pass a script named "
                          + threadagents.name_form(n) + ". " + copy_command(n, shlex.quote(resume), more))
    if src is None:
        return rules.tied("name", "Workflow refused: it names no script. "
                          + copy_command(n, "<saved name | path | run id>"))
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) and data["cwd"] else os.getcwd()
    why = threadagents.name_problem(src, n, cwd)
    if not why:
        return None
    names = threadagents.meta_names(src)
    if how == "script" or len(names) != 1 or names[0] is None:  # the command needs one name
        return rules.tied("name", "Workflow refused: " + why + ".")
    return rules.tied("name", "Workflow refused: its meta.name must be {}. "
                      .format(threadagents.name_form(n)) + copy_command(n, shlex.quote(tool_input[how]), more))


def copy_command(n, source, more=""):
    """The one fix of a bare row: the command that writes a named copy of `source`."""
    if len(source) > SOURCE_LIMIT:
        source = "<path>"
    return "Run `plaude-thread workflow {} {} <task-name>` and launch what it prints{}.".format(
        n, source, more)


def name_launch(data):
    """(deny reason, None) or (None, updatedInput or None) for a main-session launch."""
    session = data["session_id"]
    turn, done_tools = transcript_state(data)
    role = role_of(data)
    with threads.locked(session, LOCK_WAIT):
        record = threads.load(session)
        over = {i for i in (turn or {}).get("over", ()) if record["tasks"].get(i)}
        if over:  # a workflow's end fires no hook: its notice tells
            threads.finish(record, ended=over)
        n = threads.turn_thread(record, turn)
        if n is None:
            return rules.tied("thread", NO_THREAD), None
        updated = None
        if data["tool_name"] == "Workflow":
            why, updated = workflow_input(data, n)
            if why:
                return rules.tied("workflow", why), None
            row = row_refusal(data, n)
            if row:
                return row, None
        name, taken = threads.reserve(record, n, given_name(data) or role, data.get("tool_use_id") or "",
                                      done_tools=done_tools,
                                      workflow=data["tool_name"] == "Workflow")
        if name is None:
            return rules.tied("agent", busy(record, n, taken) + " "
                              + current_note(record, n)), None
        threads.save(session, record)
    if data["tool_name"] == "Agent":
        updated = label(name, data["tool_input"], thread_type(n, role))
    return None, updated if updated != data["tool_input"] else None


def busy(record, n, taken):
    """Why thread n takes no other agent: `taken` is live there, or has run there."""
    workflow = (threads.parse_name(taken) or (n, ""))[1] == WORKFLOW_ROLE
    if taken in threads.live_names(record, n):
        if workflow:
            return ("{} is live on thread {}. Let it end or stop it (TaskStop), then run the next "
                    "Workflow there.".format(taken, n))
        return ("{} is live on thread {}: one agent per thread. Continue it with SendMessage, or "
                "once it has ended or is stopped (TaskStop) run the rest as one "
                "Workflow.".format(taken, n))
    if workflow:
        return ("{} has run on thread {} and ended or failed. Run the Workflow again, or resume it "
                "with resumeFromRunId, on the same thread.".format(taken, n))
    return ("{} has already run on thread {}: one agent per thread, whatever its label. Continue it "
            "with SendMessage, or run the work (implement, verify, fix, land) as one "
            "Workflow.".format(taken, n))


MODEL_REASON = "Pass `model`, chosen for the task (launch rule 4)."
NO_THREAD = ("A launch needs a thread and none is declared in this turn: run "
             "`plaude-thread N \"<label>\"` first.")


def current_note(record, n):
    """Which declaration made thread n the one this launch counts for."""
    label = ((record.get("threads") or {}).get(str(n)) or {}).get("label") or ""
    call = "plaude-thread {}".format(n) + (" \"{}\"".format(clip(label, 40)) if label else "")
    return "Thread {} is current (`{}`); for other work declare its thread first.".format(n, call)


def launch_problems(data):
    """Every launch requirement this main-session Agent/Workflow call misses, as one
    refusal (generic type, no model, no thread declared), or None."""
    problems, n = [], None
    try:
        n = threads.turn_thread(threads.load(data["session_id"]), transcript_state(data)[0])
        no_thread = n is None
    except Exception:
        no_thread = False
    why = check(data, n)
    if why:
        problems.append(why)
    why = no_model(data)
    if why:
        problems.append(why)
    if problems and no_thread:
        problems.append(rules.tied("thread", NO_THREAD))
    return rules.joined(problems)


def no_model(data):
    """The refusal of a main-session Agent call that leaves `model` unset, or None."""
    if data.get("tool_name") != "Agent":
        return None
    model = data["tool_input"].get("model")
    return None if isinstance(model, str) and model.strip() else rules.tied("model", MODEL_REASON)


def transcript_state(data):
    """(the turn, threads.read_turn(), or None; tool_use_ids already returned) from the
    payload's transcript."""
    path = data.get("transcript_path")
    turn, done_tools = None, set()
    if isinstance(path, str) and path:
        try:
            turn = threads.read_turn(path)
            done_tools = threads.returned_tools(path)
        except OSError:
            pass
    return turn, done_tools


AGENT_ID = re.compile(r"a[0-9a-f]{16}")  # an agent id as Claude Code makes them
UNKNOWN_AGENT = (
    "plaude has no record of agent {0}: resuming it could put a second agent on thread {1}, "
    "{2}'s. If it is a Workflow's own agent, let that Workflow end, or stop it (TaskStop) and "
    "run `plaude-thread workflow {1} <run id> <task-name>`; else continue {2} or run one Workflow.")
NO_RESUME_THREAD = ("Resuming agent {} needs a thread and none is declared in this turn: run "
                    "`plaude-thread N \"<label>\"` first.")
AGENT_LAUNCH = ("An agent launches no agents and no workflows, and resumes none. Report what you "
                "need to the orchestrator, which launches it.")


def names_agent(to):
    """True when a SendMessage `to` has the form of an agent's id or thread name."""
    return isinstance(to, str) and bool(AGENT_ID.fullmatch(to.strip())
                                        or threads.parse_name(to.strip()))


def agent_call(data):
    """The refusal of a launch, or of a message that would resume an agent, made by an agent;
    None for its ordinary message (to a running agent, `main`, another session)."""
    if data["tool_name"] == MESSAGE:
        record, to = threads.load(data["session_id"]), data["tool_input"].get("to")
        agent = threads.find_agent(record, to)
        if agent in record["tasks"] or (agent is None and not names_agent(to)):
            return None
    return rules.tied("nested", AGENT_LAUNCH)


def bad_record(data):
    """The refusal when the session's thread record is unreadable or cannot be written, so
    a declaration in it does not count; None when it is fine or the message needs none."""
    if data["tool_name"] == MESSAGE and not names_agent(data["tool_input"].get("to")):
        return None
    path = clip(threads.state_path(data["session_id"]), 130, tail=True)
    kind, error = threads.record_problem(data["session_id"])
    if kind == "read":
        return rules.tied("hook", "plaude's thread record {} is broken ({}). Run `plaude-thread N "
                          "\"<label>\"` to write a new one.".format(path, clip(error, 80)))
    if kind == "write":
        return rules.tied("hook", "plaude's thread record {} cannot be written ({}). Ask the user "
                          "to make it writable.".format(path, clip(error, 80)))
    return None


def check_resume(data):
    """The refusal of a main-session SendMessage that would resume an ended agent onto a
    thread where another agent is live or has run, or None. An agent id plaude never
    recorded (a Workflow's own agent, say) is refused too while the declared thread is
    another's, for its own reason (UNKNOWN_AGENT)."""
    session = data["session_id"]
    turn, done_tools = transcript_state(data)
    with threads.locked(session, LOCK_WAIT):
        record = threads.load(session)
        to = data["tool_input"].get("to")
        agent = threads.find_agent(record, to)
        if agent is None:
            n = threads.turn_thread(record, turn)
            last = threads.worker(record, n) if n else None
            if not (isinstance(to, str) and AGENT_ID.fullmatch(to.strip())):
                return None
            if not n:
                return rules.tied("thread", NO_RESUME_THREAD.format(to.strip()))
            if not (last and last["id"]):
                return None
            return rules.tied("agent", UNKNOWN_AGENT.format(to.strip(), n, last["name"]))
        else:
            n, taken = threads.reserve_resume(record, agent, threads.turn_thread(record, turn),
                                              data.get("tool_use_id"), done_tools=done_tools)
            if n is None and agent not in record["tasks"]:  # ended, and its thread is gone
                return rules.tied("thread", NO_RESUME_THREAD.format(clip(to, 40)))
        if n and not taken:
            threads.save(session, record)
        if not taken:
            return None
        return rules.tied("agent", "Resuming {} would put another agent on thread {}. {}".format(
            clip(to, 40), n, busy(record, n, taken)))


# PreToolUse waits this long at most for the session record's lock, well inside the hook's
# 10 s timeout (hooks/hooktable.py): Claude Code treats a killed hook as no answer and would
# run the launch unrecorded, so a lock held longer refuses the launch instead (BUSY_REASON).
LOCK_WAIT = 3.0
BUSY_REASON = ("plaude's thread record stayed locked for {:g} s, so this {} could not be recorded on "
               "its thread. Try the same call again; if it keeps happening, tell the user.")


def pre(data):
    """(the whole refusal, None) or (None, updatedInput or None) for a PreToolUse."""
    try:
        why, updated = pre_checked(data)
    except threads.LockBusy:
        what = "message" if data.get("tool_name") == "SendMessage" else "launch"
        why, updated = rules.tied("hook", BUSY_REASON.format(LOCK_WAIT, what)), None
    return (rules.tied(why.rules, refusal(why)) if why else None), updated


def pre_checked(data):
    message = data["tool_name"] == MESSAGE
    if threads.unattended():
        return (None if message else check(data)), None
    if not isinstance(data.get("tool_input"), dict):
        raise BadPayload("the payload's tool_input is not an object")
    if not isinstance(data.get("session_id"), str) or not data["session_id"].strip():
        raise BadPayload("the payload has no session_id")
    if data.get("agent_id"):
        return agent_call(data), None
    why = bad_record(data)
    if why:
        return why, None
    if message:
        return check_resume(data), None
    why = launch_problems(data)
    if why:
        return why, None
    return name_launch(data)


def stopped_id(data):
    """The task id a successful TaskStop's PostToolUse reports, else None."""
    if data.get("hook_event_name") != "PostToolUse":
        return None
    reply = data.get("tool_response")
    if isinstance(reply, str):
        try:
            reply = json.loads(reply)
        except ValueError:
            reply = {"message": reply}
    if not isinstance(reply, dict) or reply.get("error") or not re.match(
            r"Successfully stopped", str(reply.get("message") or "")):
        return None
    given = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    for value in (reply.get("task_id"), given.get("task_id")):
        if isinstance(value, str) and value:
            return value
    return None


def stopped_shell(data):
    """True when that TaskStop's reply says the task was a shell, not an agent or a
    workflow; an unknown type counts as an agent, whose stop never rings."""
    reply = data.get("tool_response")
    if isinstance(reply, str):
        try:
            reply = json.loads(reply)
        except ValueError:
            return False
    return isinstance(reply, dict) and reply.get("task_type") == "local_bash"


def post_stop(data):
    """A TaskStop that succeeded releases its task from its thread and the band."""
    task = stopped_id(data)
    if not task or not threaded(data) or not os.path.exists(threads.state_path(data["session_id"])):
        return
    with threads.locked(data["session_id"]):
        record = threads.load(data["session_id"])
        changed = threads.stopped(record, task, stopped_shell(data))
        if changed:
            threads.save(data["session_id"], record)
    if changed:
        import notify  # its tmux push only: nothing rings here
        notify.sync_cue()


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
        turn = transcript_state(data)[0]
        with threads.locked(session):
            record = threads.load(session)
            threads.attribute(record, [(resumed[0][0], None, data["tool_use_id"])],
                              threads.turn_thread(record, turn))
            threads.save(session, record)
        return
    ids, ended = [], True
    if data.get("hook_event_name") == "PostToolUse":
        ids = threads.response_ids(data.get("tool_response"))
        ended = threads.ended_response(data.get("tool_response"))
    with threads.locked(session):
        record = threads.load(session)
        if ids:
            threads.bind(record, data["tool_use_id"], ids[0])
        elif ended:  # failed, or a foreground call that has ended: nothing runs on
            found = threads.unreserve(record, data["tool_use_id"])
            reply = data.get("tool_response")
            reply = reply if isinstance(reply, dict) else {}
            agent = reply.get("agentId") if isinstance(reply.get("agentId"), str) else ""
            if found and (agent or reply.get("status") == "completed"):  # it ran
                threads.ran_foreground(record, found[0], found[1], agent)
        else:  # a reply naming no task id: it may run on, so it stays on its thread
            threads.keep(record, data["tool_use_id"])
        threads.save(session, record)


def main():
    """The hook's answer to print, or None."""
    data = json.load(sys.stdin)
    if not isinstance(data, dict):
        raise BadPayload("the payload is not an object")
    PAYLOAD[0] = data
    if data.get("tool_name") == "TaskStop" or data.get("hook_event_name") in POSTS:
        set_deadline(0)  # nothing to refuse any more
    if IMPORT_ERROR is not None:
        raise IMPORT_ERROR
    if data.get("tool_name") == "TaskStop":
        post_stop(data)
        return None
    if not data.get("tool_name"):
        raise BadPayload("the payload has no tool_name")
    if data["tool_name"] not in TOOLS + (MESSAGE,):
        return None
    if data.get("hook_event_name") in POSTS:
        post(data)
        return None
    why, updated = pre(data)
    if why:
        return rules.deny(why.rules, why)
    if updated is not None:
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": updated}}
    return None


if __name__ == "__main__":
    try:
        answer = main()
    except (Exception, SystemExit) as error:
        answer = failed(PAYLOAD[0], error)
    set_deadline(0)
    if answer:
        print(json.dumps(answer))
    sys.exit(0)

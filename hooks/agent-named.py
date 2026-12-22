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
  The reason lists the named types in ~/.claude/agents (CLAUDE_CONFIG_DIR honoured).

PreToolUse, the main session (a payload with a session_id and no agent_id), unless
unattended (threads.unattended(), the same test hooks/notify.py uses:
CLAUDE_CODE_SESSION_ATTENDED=0 or CLAUDE_CODE_ENTRYPOINT sdk-*) or inside the
plan autosync run, where `plaude-thread` cannot declare:
  * Every launch belongs to a thread: the turn's latest `plaude-thread` declaration
    (hooks/threads.py turn_thread(), since the transcript's last user prompt). In a turn
    Claude Code opened itself (a task's notice, an agent's hand-back, a /loop fire) and
    that declares nothing, it is the thread of the task the notice names, else the latest
    declaration since the user's last message. With none of these the call is denied: run
    `plaude-thread N "<label>"` first.
  * The agent's name is `<thread glyph>-<role>` (♪ 1, ♫ 2, ♫♪ 3, ♫♫ 4, ♫♫♪ 5 ...), the
    role being subagent_type, or "workflow" for a Workflow call: e.g. ♫♫-implementer.
    Muted, the glyph is braille dots, as on the band (⠁ 1, ⠃ 2, ⠇ 3, ⡇ 4 ...): ⡇-implementer.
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
        implementer, planner, verifier, and the writing roles outliner, writer,
        critic, reader, runner; a type of
        another thread, ♪-verifier, reads as its role): rewritten to the thread's own
        type, ♫♫-verifier. Only an inline script is rewritten: a saved workflow would
        lose its name (and the `Workflow(<name>)` permission rule), so
        a named or scriptPath script with literal types is refused: it must use
        plaudeType;
      - or `plaudeType(<a string literal or a name such as st.agentType>)`, with the
        script carrying PLAUDE_TYPE_HELPER byte for byte, once, at the top level, in code
        (workflows/plaude-step-loop.js and plaude-round.js do). It maps a role, or another
        thread's type, through args.plaudeTypes and throws on any other type; without
        args.plaudeTypes (an exempt session) it returns the type unchanged. plaudeType may
        appear nowhere else (no redefinition, shadowing or alias), the text plaudeTypes
        nowhere outside the helper (strings included), and `args` is never assigned or
        declared. An inline script that calls plaudeType without defining it gets the
        helper added right after its opening `export const meta = {...}` (with_helper());
        where that is not safe, and in a saved script, it is refused with the helper's
        text to paste.
    Anything else is refused with the line of the call. A script the hook cannot find or
    read is refused too, and so is every Workflow when the check itself fails (the
    planround import or the scan raises): it fails closed, unlike the rest of this hook.
    It is a text check, not a JavaScript evaluator: it keeps plaude's own scripts honest
    and refuses the evasions above, not every one a determined script could write. Every
    passing call gets args.plaudeTypes = {role: the thread's own
    type, or the bare role where none is installed} (a caller's own value is replaced),
    and args.stages.*.agentType (plaude-round's role map) must be plaude roles. Several
    agents of one role in one workflow are fine: they all show as ♫♫-<role>. A resume
    (resumeFromRunId) alone, or with its name, reruns a script checked at its start: it
    is not read again, and gets args.plaudeTypes all the same; a resume that supplies a
    script or scriptPath is checked like a fresh call. The Workflow's own name,
    ♫♫-workflow, is held on the thread. Claude Code's agent list shows a workflow by its
    script's meta.name, so an inline script's name gets the thread's glyph in front
    (glyph_named(): ♫♫-docs-check), and a script at scriptPath is passed inline with it
    (Claude Code 2.1.355 takes that swap, resumeFromRunId included). A saved `name` keeps
    its row: passed inline it would lose the name and its permission rule.
  * The thread's own agent type: when install.sh wrote <config dir>/agents/
    ♫♫-implementer.md (hooks/threadagents.py: one copy of each role per thread 1..8,
    marked as ours: threadagents.ours(); a user's unmarked file of that name is never
    used; its braille twin ⡇-implementer.md while muted), subagent_type becomes it, so the agent list's first column, which shows the type,
    reads ♫♫-implementer. Without the copy (thread 9, another role) the type stays.
  * The model is a deliberate pick: an Agent call without `model` is refused (fable
    for writing, haiku or sonnet for simple tasks, opus for complex work). The model
    of an agent a Workflow script starts is not checked here (only its type, above).
  The name is reserved on the thread (threads.reserve(); pending, not yet a task).

PreToolUse on SendMessage (main session, same exemptions): a message to an ended agent
(tool_input.to: its id or `<glyph>-<role>` name, threads.find_agent()) resumes it on its
thread (threads.resume_target()). It is denied when another agent is live or launching on
that thread, or another agent or a workflow has run there for its current piece of work
(threads.resume_conflict()): one agent per thread, more work is a Workflow. An agent id
plaude never recorded (a workflow's own agent) counts as another agent on the declared
thread. A message to a running agent, a resume of the thread's own agent or onto a thread
nothing ran on, or to any other unknown recipient passes; a resume that passes reserves its thread under the agent's name
(threads.reserve_resume()), so a launch or another resume in the same message is refused,
until its PostToolUse or PostToolUseFailure drops the reservation (or it lapses).

PostToolUse on SendMessage (main session): a reply that resumed an ended agent
(tool_response.resumedAgentId) puts it back on its thread's queue (the thread it first
ran for, else the turn's declaration) under its `<glyph>-<role>` name (its role is kept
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
Any other error in a main-session Agent or Workflow PreToolUse refuses the launch too
(failed()): a launch this hook could not record never runs. Every other error fails open
(exit 0, no output).
"""
import io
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


# The one definition of plaudeType a workflow script may carry (byte for byte; the shipped
# workflows/*.js hold it): with args.plaudeTypes (filled by this hook) a role, or a type of
# another thread, becomes this thread's own type, and anything else throws; without it (a
# session this hook exempts) the type passes unchanged.
PLAUDE_TYPE_HELPER = (
    "const plaudeType = (type) => { const own = args && typeof args === 'object' && "
    "args.plaudeTypes; if (!own) return type; const role = String(type || '')"
    ".replace(/^[\\u266a\\u266b\\u2801-\\u28ff]+-/, ''); if (!Object.prototype.hasOwnProperty.call(own, role)) "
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


SCRIPT_KEYS = ("script", "scriptPath", "name")


def workflow_source(data):
    """(how, text, None) for the call's script: how is 'script', 'scriptPath' or 'name';
    (None, None, reason) when it cannot be read or the call names more than one script;
    (None, None, None) when there is none."""
    tool_input = data["tool_input"]
    given = [k for k in SCRIPT_KEYS if tool_input.get(k) not in (None, "")]
    if len(given) > 1:  # Claude Code prefers scriptPath: the hook would check another script
        return None, None, ("it sets {} together; pass exactly one of script, scriptPath "
                            "and name".format(" and ".join(given)))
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
            return None, None, "the workflow name {!r} is not one this hook can look up".format(name)
        cwd = data.get("cwd") if isinstance(data.get("cwd"), str) and data["cwd"] else os.getcwd()
        path = None
        for base in (os.path.join(cwd, ".claude", "workflows"),
                     os.path.join(threads.config_dir(), "workflows")):
            if os.path.isfile(os.path.join(base, name + ".js")):
                path = os.path.join(base, name + ".js")
                break
        if path is None:
            return None, None, (
                "no saved workflow {0!r} (.claude/workflows/{0}.js in the project or the config "
                "directory). A built-in workflow's script cannot be read, so its agent types "
                "cannot be checked: run a script or a saved workflow whose agent() calls take "
                "agentType from plaudeType(role) (workflows/plaude-step-loop.js)".format(name))
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as f:
            return how, f.read(), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, None, "cannot read the workflow script {}: {}".format(path, exc)


IDENT = r"[A-Za-z_$][A-Za-z0-9_$]*"
# Identifiers a thread's workflow script may not use outside the plaudeType helper: a nested
# workflow() runs a script this hook never reads, and these reach agent(), the helper or its
# inputs by a way the text check cannot follow.
FORBIDDEN_WORDS = ("workflow", "globalThis", "eval", "Function", "Reflect", "Proxy", "prototype",
                   "__proto__", "defineProperty", "defineProperties", "setPrototypeOf",
                   "__defineGetter__", "__defineSetter__", "with")


def _words(code, word):
    return list(re.finditer(r"(?<![A-Za-z0-9_$])" + re.escape(word) + r"(?![A-Za-z0-9_$])", code))


def _split_top(code, a, b):
    """[(start, end)] of the comma-separated parts of code[a:b] at bracket depth 0."""
    parts, depth, start = [], 0, a
    for i in range(a, b):
        ch = code[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append((start, i))
            start = i + 1
    parts.append((start, b))
    if len(parts) > 1 and not code[parts[-1][0]:parts[-1][1]].strip():
        parts.pop()  # a trailing comma
    return parts


def _strip(code, a, b):
    """(a, b) narrowed past the whitespace at both ends of code[a:b]."""
    while a < b and code[a].isspace():
        a += 1
    while b > a and code[b - 1].isspace():
        b -= 1
    return a, b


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


GLYPH_PREFIX = re.compile(r"(?:[" + GLYPH_CHARS + r"]|\\u(?:266[abAB]|28[0-9a-fA-F]{2}))+-")


def glyph_named(src, n):
    """`src` with thread n's glyph in front of the `name` string of its opening `export
    const meta = {...}` (replacing one already there): the name Claude Code's agent list
    shows. Only the text inside that one literal changes; src unchanged when there is none."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    import planround
    _, code, literals = planround.scan(src)
    meta = re.match(r"\s*export\s+const\s+meta\s*=\s*\{", code)
    end = planround.match_close(code, meta.end() - 1, "{", "}") if meta else -1
    if end < 0:
        return src
    by_start = {lit[0]: lit for lit in literals}
    for a, b in _split_top(code, meta.end(), end):
        a, b = _strip(code, a, b)
        key = by_start.get(a)
        word = re.match(IDENT, code[a:b])
        if not key and not word:
            continue
        after = key[1] if key else a + word.end()
        if src[a:after].strip("'\"") != "name":
            continue
        colon = re.match(r"\s*:\s*", code[after:b])
        value = by_start.get(after + colon.end()) if colon else None
        if value and value[1] == b and not value[3]:
            at = value[0] + 1
            old = GLYPH_PREFIX.match(src[at:b - 1])
            glyph = threads.threadsound.glyph(n, threads.muted())
            return src[:at] + glyph + "-" + src[at + (old.end() if old else 0):]
        break
    return src


def agent_types_in(src, types):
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
    roles = ", ".join(sorted(threadagents.ROLES))
    how = WORKFLOW_HOW.format(roles=roles)

    # The helper, byte for byte, once at the top level, in code (not a comment or a string).
    helpers = []
    pos = nc.find(PLAUDE_TYPE_HELPER)
    while pos >= 0:
        if not any(lit[0] <= pos < lit[1] for lit in literals):  # not text in a string
            helpers.append(pos)
        pos = nc.find(PLAUDE_TYPE_HELPER, pos + 1)
    if len(helpers) > 1:
        return ("the workflow defines plaude's plaudeType helper more than once; keep one "
                "definition at the top level"), src
    if helpers and not _depth0(code, helpers[0]):
        return ("the workflow's plaudeType helper on line {} is inside a block or a function; "
                "define it once at the top level".format(planround.line_of(src, helpers[0]))), src
    outside = code
    if helpers:  # the helper's own words do not count
        h = helpers[0]
        outside = code[:h] + " " * len(PLAUDE_TYPE_HELPER) + code[h + len(PLAUDE_TYPE_HELPER):]
    nc_outside = nc if not helpers else (nc[:helpers[0]] + " " * len(PLAUDE_TYPE_HELPER)
                                         + nc[helpers[0] + len(PLAUDE_TYPE_HELPER):])

    for word in FORBIDDEN_WORDS:
        found = _words(outside, word)
        if found:
            off = found[0].start()
            if word == "workflow":
                why = ("calls or names workflow(): a nested workflow runs a script this hook "
                       "cannot check, so a thread's workflow may not start one")
            else:
                why = ("uses `{}`, which can reach agent() or the plaudeType helper in a way "
                       "this hook cannot check".format(word))
            return "the workflow script, line {}, {}. {}".format(
                planround.line_of(src, off), why, how), src
    m = re.search(r"plaudeTypes", nc_outside)
    if m:
        return ("the workflow script, line {}, names plaudeTypes outside plaude's plaudeType "
                "helper: args.plaudeTypes is the hook's alone. {}".format(
                    planround.line_of(src, m.start()), how)), src
    for m in re.finditer(r"(?<![A-Za-z0-9_$.])args\s*(?:=(?![=>])|[-+*/%&|^]=|\+\+|--)|"
                         r"(?:const|let|var|function|class)\s+args(?![A-Za-z0-9_$])|"
                         r"(?:\+\+|--)\s*args(?![A-Za-z0-9_$])", outside):
        return ("the workflow script, line {}, assigns or declares `args`, which the plaudeType "
                "helper reads. {}".format(planround.line_of(src, m.start()), how)), src

    edits, uses = [], 0
    for m in _words(outside, "agent"):
        start = m.start()
        line = planround.line_of(src, start)
        before = outside[:start].rstrip()
        after = re.match(r"\s*\(", outside[m.end():])
        if (before.endswith(".") or re.search(r"(?<![A-Za-z0-9_$])(?:function\*?|const|let|var|"
                                                r"class|new|async)\s*\*?$", before)
                or not after):
            return ("the workflow script uses `agent` on line {} other than as a direct call "
                    "agent(prompt, {{...}}) (an alias, a reference, a declaration or a "
                    "property); every agent must be started by a direct call. {}".format(
                        line, how)), src
        open_ = m.end() + after.end() - 1
        close = planround.match_close(outside, open_, "(", ")")
        if close < 0:
            return "the workflow's agent() call on line {} is not closed. {}".format(line, how), src
        args = _split_top(outside, open_ + 1, close)
        if len(args) == 1:
            return ("the workflow's agent() call on line {} passes no agentType (it would run "
                    "as the generic workflow subagent). {}".format(line, how)), src
        if len(args) != 2:
            return ("the workflow's agent() call on line {} passes {} arguments; it must pass "
                    "the prompt and one options object literal. {}".format(
                        line, len(args), how)), src
        oa, ob = _strip(outside, *args[1])
        if not (oa < ob and outside[oa] == "{"
                and planround.match_close(outside, oa, "{", "}") == ob - 1):
            return ("the workflow's agent() call on line {} passes options that are not one "
                    "plain object literal (a variable, Object.assign, a call), so its agentType "
                    "cannot be checked. {}".format(line, how)), src
        typed = []
        for ea, eb in _split_top(outside, oa + 1, ob - 1):
            ea, eb = _strip(outside, ea, eb)
            entry = outside[ea:eb]
            if not entry:
                return ("the workflow's agent() call on line {} has an empty entry in its "
                        "options. {}".format(line, how)), src
            key = re.match(r"(" + IDENT + r")\s*(:)?", entry)
            if not key or (not key.group(2) and key.end() != len(entry)):
                return ("the workflow's agent() call on line {} has an options entry that is "
                        "not `name: value` or `name` (a spread `...`, a quoted or computed key, "
                        "a method or accessor), so its agentType cannot be checked. {}".format(
                            line, how)), src
            if key.group(1) == "agentType":
                if not key.group(2):
                    return ("the workflow's agent() call on line {} sets agentType from a "
                            "variable. {}".format(line, how)), src
                typed.append(_strip(outside, ea + key.end(), eb))
        if not typed:
            return ("the workflow's agent() call on line {} passes no agentType (it would run "
                    "as the generic workflow subagent). {}".format(line, how)), src
        if len(typed) > 1:
            return ("the workflow's agent() call on line {} sets agentType more than "
                    "once. {}".format(line, how)), src
        va, vb = typed[0]
        lit = by_start.get(va)
        if lit is not None and lit[1] == vb and not lit[3]:
            value = src[lit[0] + 1:lit[1] - 1]
            role = threadagents.base_role(value.strip())
            if role not in types:
                return ("the workflow's agent() call on line {} sets agentType {!r}, "
                        "not a plaude role. {}".format(line, value, how)), src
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
            return ("the workflow's agent() call on line {} sets agentType from an expression "
                    "this hook cannot resolve; it must be a role literal or "
                    "plaudeType(<a literal or a name>). {}".format(line, how)), src
        uses += 1
    named = len(_words(outside, "plaudeType"))
    if named and not helpers:
        return ("the workflow uses plaudeType but does not define it as plaude's helper "
                "does, byte for byte (workflows/plaude-step-loop.js). Paste this line at the top "
                "level, right after the `export const meta = {{...}}` block: `{}`".format(PLAUDE_TYPE_HELPER)), src
    if named != uses:
        return ("the workflow names plaudeType other than in an agent() call's agentType "
                "(a redefinition, a shadowing name or an alias); only plaude's helper line "
                "may define it. {}".format(how)), src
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
    # A resume alone (or with its workflow's name) reruns a script checked at its start; one
    # that also supplies a script or scriptPath is checked like a fresh call: that may run.
    if not (isinstance(resume, str) and resume) or any(
            tool_input.get(k) not in (None, "") for k in ("script", "scriptPath")):
        how, src, why = workflow_source(data)
        if why:
            return "Workflow refused: " + why + ".", None
        if src is not None:
            try:
                why, new = agent_types_in(with_helper(src) if how == "script" else src, types)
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
            if how != "name":
                shown = glyph_named(new, n)
                if shown != src:
                    out["script"] = shown
                    out.pop("scriptPath", None)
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
    turn, done_tools = transcript_state(data)
    role = role_of(data)
    with threads.locked(session, LOCK_WAIT):
        record = threads.load(session)
        over = {i for i in (turn or {}).get("over", ()) if record["tasks"].get(i)}
        if over:  # a workflow's end fires no hook: its notice tells
            threads.finish(record, ended=over)
        n = threads.turn_thread(record, turn)
        if n is None:
            return NO_THREAD + " " + LAUNCH_RULES, None
        updated = None
        if data["tool_name"] == "Workflow":
            why, updated = workflow_input(data, n)
            if why:
                return why, None
        name, taken = threads.reserve(record, n, role, data.get("tool_use_id") or "",
                                      done_tools=done_tools,
                                      workflow=data["tool_name"] == "Workflow")
        if name is None:
            return " ".join((busy(record, n, taken), current_note(record, n),
                             LAUNCH_RULES)), None
        threads.save(session, record)
    if data["tool_name"] == "Agent":
        return None, label(name, data["tool_input"], thread_type(n, role))
    return None, updated


def busy(record, n, taken):
    """Why thread n takes no other agent: `taken` is live there, or has run there."""
    if taken in threads.live_names(record, n):
        return ("{0} is live on thread {1}, and outside a Workflow a thread has one agent. "
                "Give this work to {0} (SendMessage), or, once it has ended or you stopped it "
                "(TaskStop), run the rest (implement, verify, fix, land) as one "
                "Workflow.".format(taken, n))
    if (threads.parse_name(taken) or (n, ""))[1] == WORKFLOW_ROLE:
        return ("{0} has run on thread {1}, so further work there is a Workflow again: run the "
                "work (implement, verify, fix, land) as one Workflow, or resume that one "
                "(resumeFromRunId).".format(taken, n))
    return ("{0} has already run on thread {1}, and outside a Workflow a thread has one agent "
            "for its piece of work, live or ended. Run the work (implement, verify, fix, land) "
            "as one Workflow, or continue {0} itself (SendMessage). Rewording the thread's label "
            "does not make it another piece of work.".format(taken, n))


MODEL_REASON = ("Pick the model for this agent deliberately and pass it as `model`: "
                "fable for writing, haiku or sonnet for simple tasks, opus for complex "
                "work. A launch without one is refused.")
NO_THREAD = ("Every agent launch belongs to a thread, and none is declared in this turn. "
             "Run `plaude-thread N \"<label>\"` first (Bash; N 1..9, the thread this work "
             "is for; `plaude-thread list` shows the live ones), then launch again.")
# Every launch refusal ends with the whole rule, so one refusal teaches all of it.
LAUNCH_RULES = (
    "All launch requirements: (1) a named role as subagent_type, never general-purpose; "
    "(2) `model` set deliberately (fable writing, haiku/sonnet simple, opus complex); "
    "(3) the thread declared since the user's last message with `plaude-thread N \"<label>\"` "
    "(or `plaude-thread <label>`) before the launch -- the latest declaration owns the "
    "launch, and a bare `plaude-thread N --task`/`--close` (no label) does not change it; (4) one agent "
    "per thread, live or ended: continue it with SendMessage; work that needs another "
    "agent (implement, verify, fix, land) runs as one Workflow, which the user has asked "
    "for as a standing rule; the same work under a reworded label is still that piece of "
    "work, so never relabel a thread to launch another agent. Queue your own pending work with `plaude-thread N --task "
    "\"<text>\"`, close it with `--close`/`--done`, and use `--wait \"<why>\"` when "
    "you need the user.")


def current_note(record, n):
    """Which declaration made thread n the one this launch counts for."""
    label = ((record.get("threads") or {}).get(str(n)) or {}).get("label") or ""
    call = "plaude-thread {}".format(n) + (" \"{}\"".format(label) if label else "")
    return ("This launch counted for thread {0} because thread {0} is current: your "
            "latest declaration, `{1}`, or the thread of the task that opened this turn. Declare the thread you mean "
            "first.".format(n, call))


def launch_problems(data):
    """Every launch requirement this main-session Agent/Workflow call misses, as one
    refusal (generic type, no model, no thread declared), or None."""
    problems = []
    why = check(data)
    if why:
        problems.append(why)
    if not threaded(data) or not isinstance(data.get("tool_input"), dict):
        return " ".join(problems) + " " + LAUNCH_RULES if problems else None
    why = no_model(data)
    if why:
        problems.append(why)
    if problems:
        try:
            record = threads.load(data["session_id"])
            if threads.turn_thread(record, transcript_state(data)[0]) is None:
                problems.append(NO_THREAD)
        except Exception:
            pass
        return " ".join(problems) + " " + LAUNCH_RULES
    return None


def no_model(data):
    """The refusal of a main-session Agent call that leaves `model` unset, or None."""
    if data.get("tool_name") != "Agent":
        return None
    model = data["tool_input"].get("model")
    return None if isinstance(model, str) and model.strip() else MODEL_REASON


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
    "plaude has no record of agent {0}, so it cannot tell a message to a running agent from a "
    "resume of an ended one, which would put another agent on thread {1}, where {2} is live or "
    "has run. If {0} is one of a Workflow's own agents, let that Workflow finish, or stop it "
    "(TaskStop) and resume it (resumeFromRunId); else continue {2} or run the work as one "
    "Workflow.")


def check_resume(data):
    """The refusal of a main-session SendMessage that would resume an ended agent onto a
    thread where another agent is live or has run, or None. An agent id plaude never
    recorded (a Workflow's own agent, say) is refused too while the declared thread is
    another's, for its own reason (UNKNOWN_AGENT)."""
    if not threaded(data) or not isinstance(data.get("tool_input"), dict):
        return None
    session = data["session_id"]
    if not os.path.exists(threads.state_path(session)):
        return None
    turn, done_tools = transcript_state(data)
    with threads.locked(session, LOCK_WAIT):
        record = threads.load(session)
        to = data["tool_input"].get("to")
        agent = threads.find_agent(record, to)
        if agent is None:
            n = threads.turn_thread(record, turn)
            last = threads.worker(record, n) if n else None
            if not (last and last["id"] and isinstance(to, str)
                    and AGENT_ID.fullmatch(to.strip()) and to.strip() != last["id"]):
                return None
            return UNKNOWN_AGENT.format(to.strip(), n, last["name"]) + " " + LAUNCH_RULES
        else:
            n, taken = threads.reserve_resume(record, agent, threads.turn_thread(record, turn),
                                              data.get("tool_use_id"), done_tools=done_tools)
        if n and not taken:
            threads.save(session, record)
        if not taken:
            return None
        return "Resuming {} would put another agent on thread {}. {} {}".format(
            to, n, busy(record, n, taken), LAUNCH_RULES)


# PreToolUse waits this long at most for the session record's lock, well inside the hook's
# 10 s timeout (hooks/hooktable.py): Claude Code treats a killed hook as no answer and would
# run the launch unrecorded, so a lock held longer refuses the launch instead (BUSY_REASON).
LOCK_WAIT = 3.0
BUSY_REASON = ("plaude's thread record for this session stayed locked for {:g} s (another "
               "plaude hook is holding it), so this {} could not be recorded on its thread "
               "and is refused: the band must list every running agent. Try the same call "
               "again; if it keeps happening, tell the user.")


def pre(data):
    try:
        return pre_checked(data)
    except threads.LockBusy:
        what = "message" if data.get("tool_name") == "SendMessage" else "launch"
        return BUSY_REASON.format(LOCK_WAIT, what), None


def pre_checked(data):
    if data.get("tool_name") == "SendMessage":
        return check_resume(data), None
    why = launch_problems(data)
    if why or not threaded(data) or not isinstance(data.get("tool_input"), dict):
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
    data = json.load(sys.stdin)
    if isinstance(data, dict) and data.get("tool_name") == "TaskStop":
        post_stop(data)
        return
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


def failed(data, error):
    """The deny answer for a main-session Agent or Workflow launch the hook failed on, or
    None: a launch the hook could not record on its thread never runs (the band would
    miss it)."""
    if (not isinstance(data, dict) or data.get("tool_name") not in TOOLS
            or data.get("hook_event_name") in ("PostToolUse", "PostToolUseFailure")
            or data.get("agent_id") or not data.get("session_id")):
        return None
    why = ("plaude's agent-naming hook failed ({}: {}), so this launch could not be "
           "recorded on its thread and is refused. Run `plaude-thread N \"<label>\"` and "
           "launch again; if it keeps failing, tell the user.".format(
               type(error).__name__, str(error)[:200]))
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "deny",
                                   "permissionDecisionReason": why}}


if __name__ == "__main__":
    payload = None
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw)
        sys.stdin = io.StringIO(raw)
        main()
    except Exception as error:
        answer = failed(payload, error)
        if answer:
            print(json.dumps(answer))
    sys.exit(0)

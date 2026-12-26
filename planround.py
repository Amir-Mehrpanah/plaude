"""The round: the `round:` key and `plans round lint`.

The `round:` key: what a round of many nodes needs from the tree. A `round:`
block list item is `<verb> <argument>`. Verbs: `after <id>` and `landed <id>`
(dependencies), `lock <name>`, `stage <stage> <role>` (binds a stage to a role
from `roles:`), `land <command>` and `after_land <command>`. Nothing here names
a role or a command: they come only from the items. `validate` reports the
drift `plans check` prints; see the README's Rounds.

    plans round lint <js>      lint a Workflow round script; exit 0 clean, 1 findings,
                               2 unreadable
    plans round lint --hook    PreToolUse:Workflow: lint the script the call names
    plans round table <parent>... [--json] [--round-id ID]
                               the task table of the parents' runnable children

Every lint finding is a HEURISTIC over code, never an authority: it prints
`heuristic <name>: <file>:<line> <why>`. The pass is not a JavaScript parser. It
blanks comments, tracks string, template and (by a previous-character guess) regex
literals, and counts braces and parens; a script it cannot see through the same way
may be mis-read in either direction. Each heuristic below states what it assumes.
"""

import datetime
import json
import os
import re
import sys

import planrules
import planroles
import plantree
import planwatch


DEPENDENCY_VERBS = ("after", "landed")
COMMAND_VERBS = ("land", "after_land")
VERBS = DEPENDENCY_VERBS + ("lock", "stage") + COMMAND_VERBS
STAGES = ("implement", "verify")
LOCK_NAME = re.compile(r"^[a-z][a-z0-9-]*$")


def parse_item(value):
    """`(verb, args)`: the first word and the rest of the item with its
    whitespace normalised at the ends. `args` is `""` when there is none."""
    verb, _space, args = value.strip().partition(" ")
    return verb, args.strip()


def cycles(edges):
    """Each dependency cycle once, as a list of ids that starts and ends with the
    same id, found depth-first in sorted id order. `edges` is `{id: [id]}`."""
    found, done, path = [], set(), []

    def visit(node):
        if node in path:
            found.append(path[path.index(node):] + [node])
            return
        if node in done:
            return
        path.append(node)
        for target in edges.get(node, []):
            visit(target)
        path.pop()
        done.add(node)

    for node in sorted(edges):
        visit(node)
    return found


def validate(plans):
    """Drift lines for every malformed `round:` item, in plan-id order and, within
    a plan, declaration order; then the cross-node ones. Stable wording: the
    tests assert it."""
    out, edges = [], {}
    stages, slots, role_maps = {}, {}, {}
    for plan in sorted(plans.values(), key=lambda p: p["plan"]):
        name, project = plan["file"], plan.get("project") or ""
        cwd = planroles.cwd_of(plan)
        for value in plan.get("round", []):
            verb, args = parse_item(value)
            if verb not in VERBS:
                out.append("  unknown round verb: {} -> {}".format(name, verb))
            elif not args:
                out.append("  round item without argument: {} -> {}".format(name, verb))
            elif verb in DEPENDENCY_VERBS:
                if args == plan["plan"]:
                    out.append("  round dependency on itself: {}".format(name))
                elif args not in plans:
                    out.append("  round dependency on unknown plan: {} -> {}".format(
                        name, args))
                else:
                    edges.setdefault(plan["plan"], []).append(args)
            elif verb == "lock":
                if not LOCK_NAME.match(args):
                    out.append("  bad round lock name: {} -> {}".format(name, args))
            elif verb == "stage":
                stage, _space, role = args.partition(" ")
                role = role.strip()
                if stage not in STAGES:
                    out.append("  unknown round stage: {} -> {}".format(name, stage))
                elif not role:
                    out.append("  round item without argument: {} -> {}".format(
                        name, verb))
                else:
                    if project not in role_maps:
                        role_maps[project] = planroles.roles(plans, project)
                    if role not in role_maps[project]:
                        out.append("  round stage on unknown role: {} -> {} {}".format(
                            name, stage, role))
                    files = stages.setdefault((project, stage), [])
                    if name not in files:
                        files.append(name)
            else:
                word = planrules.first_word(args)
                if not word or not planrules.resolves(word, cwd):
                    out.append("  round command not found: {} -> {}".format(name, word))
                files = slots.setdefault((project, verb), [])
                if name not in files:
                    files.append(name)
    for target in cycles(edges):
        out.append("  round dependency cycle: " + " -> ".join(target))
    for (_project, stage), files in sorted(stages.items()):
        if len(files) > 1:
            out.append("  round stage bound twice: {} ({}, {})".format(
                stage, files[0], files[1]))
    for (_project, verb), files in sorted(slots.items()):
        if len(files) > 1:
            out.append("  round {} declared twice: ({}, {})".format(
                verb, files[0], files[1]))
    return out


# ---------------------------------------------------------------------------
# Lexing (heuristic: regex-vs-division is guessed from the previous character).

_REGEX_PREV = set("(,=:[!&|?{};+-*%<>~^")
_REGEX_KEYWORDS = ("return", "typeof", "case", "in", "of", "delete", "void", "throw")


def scan(src):
    """`(nc, code, literals)` for JavaScript source `src`.

    `nc` is `src` with comments blanked; `code` is `nc` with string, template-text
    and regex contents blanked too (quotes kept, newlines kept, offsets unchanged);
    `literals` is a list of `(start, end, quote, has_interpolation)` for strings and
    templates, `end` exclusive."""
    n = len(src)
    nc = list(src)
    code = list(src)
    literals = []

    def blank(arr, a, b):
        for k in range(a, b):
            if arr[k] != "\n":
                arr[k] = " "

    i = 0
    stack = []   # open template expressions: [template_start, brace_depth, interp]
    last = ""    # last significant code character
    word = ""    # last identifier-ish word, for the regex guess
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            j = src.find("\n", i)
            j = n if j < 0 else j
            blank(nc, i, j)
            blank(code, i, j)
            i = j
        elif ch == "/" and nxt == "*":
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            blank(nc, i, j)
            blank(code, i, j)
            i = j
        elif ch in "'\"":
            j = i + 1
            while j < n and src[j] != ch and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            j = min(j + 1, n)
            literals.append((i, j, ch, False))
            blank(code, i + 1, j - 1)
            last, word, i = ch, "", j
        elif ch == "`" or (ch == "}" and stack and stack[-1][1] == 0):
            if ch == "`":
                start, interp = i, False
            else:
                start, _, interp = stack.pop()
            j = i + 1
            opened = False
            while j < n and src[j] != "`":
                if src[j] == "\\":
                    j += 2
                elif src[j] == "$" and src[j + 1:j + 2] == "{":
                    opened = True
                    break
                else:
                    j += 1
            j = min(j, n)
            blank(code, i + 1, j)
            if opened:
                stack.append([start, 0, True])
                i, last, word = j + 2, "{", ""
            else:
                literals.append((start, min(j + 1, n), "`", interp))
                i, last, word = min(j + 1, n), "`", ""
        elif ch == "{":
            if stack:
                stack[-1][1] += 1
            last, word = ch, ""
            i += 1
        elif ch == "}":
            if stack:
                stack[-1][1] -= 1
            last, word = ch, ""
            i += 1
        elif ch == "/" and (last == "" or last in _REGEX_PREV or word in _REGEX_KEYWORDS):
            j = i + 1
            in_class = False
            while j < n and src[j] != "\n":
                c = src[j]
                if c == "\\":
                    j += 2
                    continue
                if c == "[":
                    in_class = True
                elif c == "]":
                    in_class = False
                elif c == "/" and not in_class:
                    break
                j += 1
            j = min(j + 1, n)
            blank(code, i + 1, j - 1)
            last, word, i = "/", "", j
        elif ch.isspace():
            i += 1
        else:
            if ch.isalnum() or ch in "_$":
                m = re.compile(r"[A-Za-z0-9_$]+").match(src, i)
                word = m.group(0)
                i = m.end()
                last = "a"
            else:
                word = ""
                last = ch
                i += 1
    return "".join(nc), "".join(code), literals



def line_of(src, offset):
    return src.count("\n", 0, offset) + 1


def match_close(code, i, open_ch, close_ch):
    """Index of the `close_ch` matching the `open_ch` at `code[i]`, or -1."""
    depth = 0
    for j in range(i, len(code)):
        if code[j] == open_ch:
            depth += 1
        elif code[j] == close_ch:
            depth -= 1
            if depth == 0:
                return j
    return -1


# ---------------------------------------------------------------------------
# The six heuristics. Each takes (src, nc, code, literals) and returns
# [(name, offset, why)].

_AGENT_CALL = re.compile(r"(?<![A-Za-z0-9_$.])agent\s*\(")
_BASH_C = re.compile(r"""bash\s+-c\s+'[^']*?(\$[A-Za-z_][A-Za-z0-9_]*)""")


def h_bash_c_single_quote(src, nc, code, literals):
    """A `$name` inside a single-quoted `bash -c '...'` within a string literal.
    Assumes the literal's raw text shows the quoting; a `\\'` is read as a quote."""
    out = []
    for start, end, quote, _ in literals:
        raw = src[start + 1:end - 1].replace("\\'", "'")
        found = _BASH_C.search(raw)
        if found:
            out.append((start + 1 + found.start(1), found.group(1)))
    return [("bash-c-single-quote", off,
             "{} inside a single-quoted bash -c '...': the inner shell sees it "
             "unexpanded (heuristic: raw text of the string literal)".format(name))
            for off, name in out]


def h_nondeterminism(src, nc, code, literals):
    """`Date.now(`, `Math.random(` or an argless `new Date()` in code (not strings)."""
    out = []
    for pattern, label in ((r"\bDate\s*\.\s*now\s*\(", "Date.now()"),
                           (r"\bMath\s*\.\s*random\s*\(", "Math.random()"),
                           (r"\bnew\s+Date\s*\(\s*\)", "new Date()")):
        for found in re.finditer(pattern, code):
            out.append(("nondeterminism", found.start(),
                        "{} differs between a run and its resume (heuristic: "
                        "textual match outside strings and comments)".format(label)))
    return out


def h_meta_not_literal(src, nc, code, literals):
    """The `export const meta =` value is not a pure object literal: the value does
    not start with `{`, or holds a call, a spread, a template interpolation, or an
    identifier that is neither an object key (followed by `:`) nor true/false/null."""
    found = re.search(r"\bexport\s+const\s+meta\s*=\s*", code)
    if not found:
        return []
    why = None
    at = found.end()
    if code[at:at + 1] != "{":
        return [("meta-not-literal", at, "the meta value is not an object literal "
                 "(heuristic: it must start with `{`)")]
    close = match_close(code, at, "{", "}")
    close = len(code) if close < 0 else close
    body = code[at:close + 1]
    for lit in literals:
        if at <= lit[0] < close and lit[3]:
            return [("meta-not-literal", lit[0], "a template interpolation inside meta "
                     "(heuristic: meta must be a pure literal)")]
    if "..." in body:
        why = ("a spread", body.index("..."))
    elif "(" in body:
        why = ("a call or parenthesis", body.index("("))
    else:
        for ident in re.finditer(r"[A-Za-z_$][A-Za-z0-9_$]*", body):
            if ident.group(0) in ("true", "false", "null"):
                continue
            if re.match(r"\s*:", body[ident.end():]):
                continue
            why = ("the identifier " + ident.group(0), ident.start())
            break
    if why:
        return [("meta-not-literal", at + why[1], "meta holds {} (heuristic: meta "
                 "must be a pure object literal, readable without running the "
                 "script)".format(why[0]))]
    return []


def h_literal_model(src, nc, code, literals):
    """A `model:` property whose value is a plain string literal (a template with an
    interpolation is not one)."""
    out = []
    by_start = {lit[0]: lit for lit in literals}
    for found in re.finditer(r"\bmodel\s*:\s*(['\"`])", code):
        lit = by_start.get(found.end(1) - 1)
        if lit is None or lit[3]:
            continue
        out.append(("literal-model", found.start(),
                    "model: is a string literal; take it from the role map "
                    "(heuristic: textual `model:` followed by a string)"))
    return out


def agent_calls(code):
    """`(start, end)` of every `agent(...)` call, `end` exclusive, in `code`."""
    spans = []
    for found in _AGENT_CALL.finditer(code):
        head = code[max(0, found.start() - 12):found.start()]
        if re.search(r"function\s*\*?\s*$", head):
            continue
        close = match_close(code, found.end() - 1, "(", ")")
        spans.append((found.start(), len(code) if close < 0 else close + 1))
    return spans


def h_agent_without_type(src, nc, code, literals):
    """An `agent(` call whose text names no `agentType`. Assumes the options are
    written inline: a call passing an options variable or a spread is also flagged
    unless the call text itself says `agentType`."""
    out = []
    for start, end in agent_calls(code):
        if not re.search(r"\bagentType\b", code[start:end]):
            out.append(("agent-without-type", start,
                        "agent() call without agentType, so hooks see "
                        "workflow-subagent and `scope --strict` refuses its edits "
                        "(heuristic: no `agentType` token inside the call)"))
    return out


def h_gate_agent(src, nc, code, literals):
    """An `agent(` call that is a gate-only agent -- its text has a string with
    `plans gate` and a schema whose `required` is exactly ['gate'], in a loop or
    not. No gate-only agent is legitimate: the orchestrator reads the gate in shell."""
    out = []
    for start, end in agent_calls(code):
        text = nc[start:end]
        if "plans gate" not in text:
            continue
        if not re.search(r"""required\s*:\s*\[\s*(['"])gate\1\s*\]""", text):
            continue
        out.append(("gate-agent", start,
                    "a gate-only agent() is an agent whose job is a shell "
                    "command; the orchestrator reads the gate in shell and passes "
                    "it in args (heuristic: `plans gate` text and required ['gate'])"))
    return out


HEURISTICS = (h_bash_c_single_quote, h_nondeterminism, h_meta_not_literal,
              h_literal_model, h_agent_without_type, h_gate_agent)


def lint_source(src, name="<script>"):
    """Finding lines for JavaScript text `src`, in line order."""
    nc, code, literals = scan(src)
    found = []
    for heuristic in HEURISTICS:
        found.extend(heuristic(src, nc, code, literals))
    found.sort(key=lambda f: (f[1], f[0]))
    return ["heuristic {}: {}:{} {}".format(label, name, line_of(src, off), why)
            for label, off, why in found]


def lint(path):
    """`plans round lint`'s findings for the file at `path`; raises OSError when it
    cannot be read."""
    with open(path, encoding="utf-8", errors="replace") as handle:
        src = handle.read()
    return lint_source(src, path)


# ---------------------------------------------------------------------------
# The hook.

def resolve_script(raw):
    """`(path, why)` for a PreToolUse:Workflow stdin: the script file the call names,
    or `(None, why)` when the lint cannot or need not run."""
    try:
        data = json.loads(raw or "null")
    except ValueError:
        return None, "stdin is not JSON"
    tool_input = data.get("tool_input") if isinstance(data, dict) else None
    if not isinstance(tool_input, dict):
        return None, "no tool_input"
    run = tool_input.get("resumeFromRunId")
    if isinstance(run, str) and run:
        return None, "a resume of {} runs a script already linted".format(run)
    name = tool_input.get("name")
    if not isinstance(name, str) or not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*$", name) \
            or ".." in name:
        return None, "the call names no workflow script"
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else os.getcwd()
    for base in (os.path.join(cwd, ".claude", "workflows"),
                 os.path.join(os.path.expanduser("~"), ".claude", "workflows")):
        path = os.path.join(base, name + ".js")
        if os.path.isfile(path):
            return path, ""
    return None, "no .claude/workflows/{}.js under {} or ~".format(name, cwd)


def hook(raw):
    """`(exit code, stdout, stderr)` for `plans round lint --hook`."""
    path, why = resolve_script(raw)
    if path is None:
        return 0, "round lint: GO ({})\n".format(why), ""
    try:
        findings = lint(path)
    except OSError as exc:
        return 0, "round lint: GO (cannot read {}: {})\n".format(path, exc.strerror), ""
    if not findings:
        return 0, "round lint: GO ({} is clean of the six known heuristics)\n".format(path), ""
    return 2, "", ("round lint: NO-GO, {} finding(s); every one is a heuristic over code, "
                   "not proof -- fix the script or the lint\n".format(len(findings))
                   + "\n".join(findings) + "\n")


# ---------------------------------------------------------------------------
# The task table: `plans round table`.

RUNNABLE = ("backlog", "live", "redo")
DEFAULT_LAND = "plaude-land"
DEFAULT_AFTER_LAND = "plaude-ff"
TESTS_EVENT = "git:pre-push"


def runnable(plans, parent):
    """`(tasks, held, drafts)`: the direct children of `parent` (an id), as plan
    dicts. A task has status `backlog`, `live` or `redo`, `live` first (an
    interrupted earlier run), then by `order:` and id. A child of those statuses
    carrying `last_attempt: fail` is `held`, not a task; a `draft` child is in
    `drafts` and is not a task. `done`, `trial` and `stale` children are in none
    of the three. This is the step loop's runnable rule in code."""
    tasks, held, drafts = [], [], []
    for plan in plantree.children_of(plans).get(parent, []):
        status = plan.get("status")
        if status == "draft":
            drafts.append(plan)
        elif status in RUNNABLE:
            (held if plan.get("last_attempt") == "fail" else tasks).append(plan)
    tasks.sort(key=lambda p: p.get("status") != "live")
    return tasks, held, drafts


def has_tests(plans, cwd):
    """D4's signal: whether an active plan with the same `cwd:` declares a
    `check:` on `git:pre-push`, chosen by `plans gate`'s own selection. A task
    with no `cwd:` has none."""
    if not cwd:
        return False
    for plan, _here in planrules.selected(plans, cwd):
        for value in plan.get("check", []):
            if planrules.parse_check(value)[0] == TESTS_EVENT:
                return True
    return False


def first_args(plans, project, verb):
    """The argument of the first `verb` item (plan-id order) on any node of
    `project`, or None."""
    for plan in sorted(plans.values(), key=lambda p: p["plan"]):
        if (plan.get("project") or "") != project:
            continue
        for value in plan.get("round", []):
            found, args = parse_item(value)
            if found == verb and args:
                return args
    return None


def stage_roles(plans, project):
    """`{stage: role name}` from the first `stage` item for each stage (plan-id
    order) on any node of the project, whatever its status."""
    out = {}
    for plan in sorted(plans.values(), key=lambda p: p["plan"]):
        if (plan.get("project") or "") != project:
            continue
        for value in plan.get("round", []):
            verb, args = parse_item(value)
            if verb != "stage":
                continue
            stage, _space, role = args.partition(" ")
            if stage in STAGES and role.strip() and stage not in out:
                out[stage] = role.strip()
    return out


def own_items(plan, verb):
    """The distinct arguments of `plan`'s `verb` items, in declaration order."""
    out = []
    for value in plan.get("round", []):
        found, args = parse_item(value)
        if found == verb and args and args not in out:
            out.append(args)
    return out


UNCOMMITTED = re.compile(r"^- UNCOMMITTED: .*\(reported, (/.*)\)$", re.M)


def uncommitted_in(plan):
    """The worktree that holds `plan`'s work, when its last Outcome says the work is
    uncommitted (`plaude.land.mode none`; the workflows write that line), else None."""
    with open(plan["path"], encoding="utf-8", errors="replace") as handle:
        _before, found, outcome = handle.read().rpartition("\n## Outcome ")
    line = UNCOMMITTED.search(outcome) if found else None
    return line.group(1) if line else None


def split_waiting(rows, trials):
    """`(rows that can run, waiting)`. A task waits when it needs a plan in `trials`
    (`{id: worktree}`) landed, or depends on a task that waits: one entry
    `{id, on, worktree}` per plan the user has to commit first."""
    needs = {row["id"]: {t for t in row["landed"] if t in trials} for row in rows}
    changed = True
    while changed:
        changed = False
        for row in rows:
            mine = needs[row["id"]]
            more = set().union(*(needs.get(t, ()) for t in row["after"] + row["landed"]))
            if not more <= mine:
                mine |= more
                changed = True
    return ([row for row in rows if not needs[row["id"]]],
            [{"id": row["id"], "on": on, "worktree": trials[on]}
             for row in rows for on in sorted(needs[row["id"]])])


def table(plans, parents, round_id=None):
    """`(table, refusals)` for the named parents. `table` is None when anything
    is refused; every refusal is one line."""
    refusals = []
    projects = []
    for parent in parents:
        if parent not in plans:
            refusals.append("round table: unknown parent: {}".format(parent))
        else:
            project = plans[parent].get("project") or ""
            if project not in projects:
                projects.append(project)
    if refusals:
        return None, refusals
    if len(projects) > 1:
        return None, ["round table: parents span projects: {}".format(
            ", ".join(repr(p) for p in projects))]
    project = projects[0]

    tasks, held, drafts, seen = [], [], [], set()
    for parent in parents:
        if parent in seen:
            continue
        seen.add(parent)
        got = runnable(plans, parent)
        for mine, theirs in zip((tasks, held, drafts), got):
            mine.extend(theirs)
    ids = [plan["plan"] for plan in tasks]

    roles = planroles.roles(plans, project)
    bound = stage_roles(plans, project)
    stages = {}
    # A tree that declares no roles and binds no stage has no round to run: stages is null (the
    # round script refuses a null stages), and the table still serves the step loop's reading.
    unroled = not roles and not bound
    needs_verify = any(has_tests(plans, planroles.cwd_of(plan)) for plan in tasks)
    for stage in ([] if unroled else STAGES):
        role = bound.get(stage)
        if role is None:
            if stage == "verify" and not needs_verify:
                continue
            refusals.append("round table: stage unbound: {}".format(stage))
        elif role not in roles:
            refusals.append("round table: stage {} on unknown role: {}".format(stage, role))
        elif not roles[role]["agent"]:
            refusals.append("round table: stage {} role {} has no agent=".format(stage, role))
        else:
            stages[stage] = {"role": role, "agentType": roles[role]["agent"],
                             "model": roles[role]["model"],
                             "effort": roles[role]["effort"]}

    land = first_args(plans, project, "land") or DEFAULT_LAND
    after_land = first_args(plans, project, "after_land") or DEFAULT_AFTER_LAND
    rows, edges, trials = [], {}, {}
    for plan in tasks:
        name = plan["plan"]
        cwd = planroles.cwd_of(plan)
        after, landed = own_items(plan, "after"), own_items(plan, "landed")
        for target in after + landed:
            if target in ids or (target in plans and plans[target].get("status") == "done"):
                continue
            if target in plans and plans[target].get("status") == "trial":
                worktree = uncommitted_in(plans[target])
                if worktree:
                    trials[target] = worktree
                    continue
            refusals.append("round table: {} depends on {}, which is neither in the "
                            "table nor done".format(name, target))
        edges[name] = [t for t in after + landed if t in ids and t != name]
        tests = has_tests(plans, cwd)
        rows.append({"id": name, "cwd": cwd, "after": after, "landed": landed,
                     "locks": own_items(plan, "lock"), "tests": tests})
        worktree = uncommitted_in(plan)
        if worktree and os.path.isdir(worktree):
            rows[-1]["worktree"] = worktree
    for loop in cycles(edges):
        refusals.append("round table: dependency cycle: " + " -> ".join(loop))
    if refusals:
        return None, refusals
    rows, waiting = split_waiting(rows, trials)
    body = {"project": project, "parents": list(parents), "tasks": rows,
            "held": [p["plan"] for p in held], "drafts": [p["plan"] for p in drafts],
            "stages": None if unroled else stages, "events": declared_events(plans),
            "land": land, "afterLand": after_land,
            "roundId": round_id or default_round_id(project),
            "baseAgents": len(rows) + sum(1 for row in rows if row["tests"])}
    if waiting:
        body["waiting"] = waiting
    return body, []


def declared_events(plans):
    """The event kinds `plans event` accepts in this tree: its `watch:` declarations
    (`wake` / `quiet`), read by the same function `plans event` checks against, minus
    the built-ins only the watch may write. A brief names `plans event <KIND>` only for these."""
    builtin = dict(planwatch.BUILTIN)
    return sorted(kind for kind in planwatch.kinds(plans) if kind not in builtin)


def default_round_id(project):
    """`<project>-<UTC yyyymmddThhmmssZ>`."""
    return "{}-{}".format(project, datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ"))


def render(body):
    """The text form: a header stating the base agent count, one line per task."""
    lines = ["round table {}: {} task(s), base {} agents (N+T: one implementer per task, "
             "one verifier per task with tests; a judged retry costs 1 + its tests)".format(
                 body["roundId"], len(body["tasks"]), body["baseAgents"])]
    for row in body["tasks"]:
        lines.append("  {}  tests={}  after={}  landed={}  locks={}".format(
            row["id"], "yes" if row["tests"] else "no", ",".join(row["after"]) or "-",
            ",".join(row["landed"]) or "-", ",".join(row["locks"]) or "-"))
    for stage in STAGES:
        info = (body["stages"] or {}).get(stage)
        if info is None:
            continue
        lines.append("  stage {}: role {} agent={} model={} effort={}".format(
            stage, info["role"], info["agentType"], info["model"] or "-",
            info["effort"] or "-"))
    lines.append("  land: {}  after_land: {}".format(body["land"], body["afterLand"]))
    if body["held"]:
        lines.append("  held (last_attempt: fail): " + ", ".join(body["held"]))
    if body["drafts"]:
        lines.append("  drafts (not written yet): " + ", ".join(body["drafts"]))
    for item in body.get("waiting", []):
        lines.append("  waiting: {} needs {} landed; commit and land {} first".format(
            item["id"], item["on"], item["worktree"]))
    return "\n".join(lines)


def table_main(argv):
    usage = ("usage: plans round table <parent>... [--json] [--round-id ID] "
             "[--plans-dir DIR]\n")
    parents, as_json, round_id, plans_dir = [], False, None, None
    i = 0
    while i < len(argv):
        word = argv[i]
        if word == "--json":
            as_json = True
        elif word in ("--round-id", "--plans-dir"):
            if i + 1 >= len(argv):
                sys.stderr.write(usage)
                return 2
            i += 1
            if word == "--plans-dir":
                plans_dir = argv[i]
            elif re.match(r"^\S+$", argv[i]) and not argv[i].startswith("-"):
                round_id = argv[i]
            else:
                sys.stderr.write("round table: --round-id must be one word, "
                                 "got {!r}\n".format(argv[i]))
                return 2
        elif word.startswith("-"):
            sys.stderr.write(usage)
            return 2
        else:
            parents.append(word)
        i += 1
    if not parents:
        sys.stderr.write(usage)
        return 2
    plans_dir = plantree.fenced_or_exit(plans_dir)
    if not os.path.isdir(plans_dir):
        sys.stderr.write("no plans directory: {}\n".format(plans_dir))
        return 2
    body, refusals = table(plantree.load(plans_dir)[0], parents, round_id)
    if body is None:
        for line in refusals:
            sys.stderr.write(line + "\n")
        return 2
    print(json.dumps(body, sort_keys=True) if as_json else render(body))
    return 0


def main(argv):
    usage = ("usage: plans round lint <js> | plans round lint --hook | "
             "plans round table <parent>... [--json] [--round-id ID]\n")
    if argv and argv[0] == "table":
        return table_main(argv[1:])
    if len(argv) < 2 or argv[0] != "lint":
        sys.stderr.write(usage)
        return 2
    if argv[1] == "--hook" and len(argv) == 2:
        code, out, err = hook(sys.stdin.buffer.read().decode("utf-8", "replace"))
        sys.stdout.write(out)
        sys.stderr.write(err)
        return code
    if len(argv) != 2 or argv[1].startswith("-"):
        sys.stderr.write(usage)
        return 2
    try:
        findings = lint(argv[1])
    except OSError as exc:
        sys.stderr.write("round lint: cannot read {}: {}\n".format(argv[1], exc.strerror))
        return 2
    for line in findings:
        print(line)
    return 1 if findings else 0

"""The `roles:` key: a typed map of the kinds of agent a project runs.

A `roles:` block list item is `<name> key=value ...`, with the keys `model effort
agent edit gate prompt`, each at most once and every one optional. An item may sit
on any plan of the project and counts at every status. Nothing here names a role:
names, models, scopes and templates come only from the items. Values for `model`
and `effort` are syntax-checked, not looked up; `agent` is looked up.

`plans roles [--json]` prints the resolved map (see `show`).
"""

import json
import os
import re
import sys

import plantree

NAME = re.compile(r"^[a-z][a-z0-9-]*$")
FIELDS = ("model", "effort", "agent", "edit", "gate", "prompt")
# Read from Claude Code's docs, not measured: a new built-in type is a one-line edit.
# The generic built-in type is left out on purpose: hooks/agent-named.py refuses it,
# so a role naming it is drift (`agent unknown`).
BUILTIN_AGENTS = ("Explore", "Plan")
# `worktree` is not a token: a workflow agent's worktree name cannot be derived
# from its agent_id (measured), so `cwd` -- the stdin cwd, its own worktree -- is
# what it would have meant.
SYMBOLIC = ("none", "plans", "cwd")


def parse_item(value):
    """`(name, {key: value}, [problems])`. A problem is `(kind, tail)`: the drift
    line's wording and its part after the file name, with `{role}` standing for
    the role name. A bad name stops the parse of that item."""
    words = value.split()
    name = words[0] if words else ""
    if not NAME.match(name):
        return name, {}, [("bad role name", name)]
    fields, problems = {}, []
    for word in words[1:]:
        key, _equals, val = word.partition("=")
        if key not in FIELDS:
            problems.append(("unknown role field", "{role} " + key))
        elif not val:
            problems.append(("role field without value", "{role} " + key))
        elif key in fields:
            problems.append(("repeated role field", "{role} " + key))
        else:
            fields[key] = val
            if key == "gate" and val not in ("yes", "no"):
                problems.append(("bad role gate", "{role} " + val))
            if key == "edit" and not edit_ok(val):
                problems.append(("bad role edit scope", "{role} " + val))
    return name, fields, problems


def edit_ok(value):
    parts = value.split(",")
    if any(not part or part == "worktree" for part in parts):
        return False
    return "none" not in parts or len(parts) == 1


def is_glob(part):
    return part not in SYMBOLIC


def cwd_of(plan):
    import plantree
    return plantree.plan_cwd(plan)


def absolute(path, cwd):
    """`path` with `~` expanded, made absolute against `cwd` when relative; None
    when it is relative and there is no `cwd`."""
    path = os.path.expanduser(path)
    if os.path.isabs(path):
        return path
    return os.path.join(cwd, path) if cwd else None


def agent_known(name, cwd):
    if name in BUILTIN_AGENTS:
        return True
    # plaude's own agents/ (planner, implementer, verifier, auditor, ...): install.sh
    # links every one of them into the config dir.
    if os.path.isfile(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "agents", name + ".md")):
        return True
    homes = [plantree.claude_dir()]
    if cwd:
        homes.append(os.path.join(cwd, ".claude"))
    return any(os.path.isfile(os.path.join(home, "agents", name + ".md"))
               for home in homes)


def items(plan):
    return [parse_item(value) for value in plan.get("roles", [])]


def validate(plans):
    """Drift lines for every malformed `roles:` item, in plan-id order and, within
    a plan, declaration order; then a role declared twice in one project. Stable
    wording: the tests assert it."""
    out = []
    declared = {}
    for plan in sorted(plans.values(), key=lambda p: p["plan"]):
        name, cwd = plan["file"], cwd_of(plan)
        for role, fields, problems in items(plan):
            for kind, tail in problems:
                out.append("  {}: {} -> {}".format(kind, name, tail.format(role=role)))
            if problems:
                continue
            files = declared.setdefault((plan.get("project") or "", role), [])
            if name not in files:
                files.append(name)
            if "edit" in fields:
                for part in fields["edit"].split(","):
                    if is_glob(part) and absolute(part, cwd) is None:
                        out.append("  role edit glob needs a cwd: {} -> {}".format(name, role))
                        break
            if "prompt" in fields:
                path = absolute(fields["prompt"], cwd)
                if path is None:
                    out.append("  role prompt needs a cwd: {} -> {}".format(name, role))
                elif not os.path.isfile(path):
                    out.append("  role prompt not found: {} -> {} {}".format(
                        name, role, fields["prompt"]))
            if "agent" in fields and not agent_known(fields["agent"], cwd):
                out.append("  unknown role agent type: {} -> {} {}".format(
                    name, role, fields["agent"]))
    for (_project, role), files in sorted(declared.items()):
        if len(files) > 1:
            out.append("  role declared twice: {} ({}, {})".format(role, files[0], files[1]))
    return out


def roles(plans, project):
    """`{name: role}` for `project`: every well-formed item, the first declaration
    (plan-id order) winning. Malformed items are skipped; `validate` reports them.
    A role holds model, effort, agent (None when absent), edit (list, or None when
    absent), gate (bool, default True), prompt (absolute path or None), plan (the
    declaring id) and cwd (the declaring plan's, expanded)."""
    out = {}
    for plan in sorted(plans.values(), key=lambda p: p["plan"]):
        if (plan.get("project") or "") != (project or ""):
            continue
        cwd = cwd_of(plan)
        for name, fields, problems in items(plan):
            if problems or name in out:
                continue
            edit = None
            if "edit" in fields:
                edit = [(absolute(part, cwd) or part) if is_glob(part) else part
                        for part in fields["edit"].split(",")]
            out[name] = {
                "model": fields.get("model"), "effort": fields.get("effort"),
                "agent": fields.get("agent"), "edit": edit,
                "gate": fields.get("gate", "yes") == "yes",
                "prompt": absolute(fields["prompt"], cwd) if "prompt" in fields else None,
                "plan": plan["plan"], "cwd": cwd,
            }
    return out


def scope_for(map_, agent_type):
    """`(scope, [role names])` for an agent type: the roles whose `agent` is the
    type, and the union of their edit scopes. The scope is None when no role
    matches or none of the matching ones declares `edit=` (nothing to enforce); a
    list otherwise, in which `none` contributes nothing -- so `edit=none` alone is
    the empty list, a role that may write nowhere. A thread's own copy of a type
    (`♫♫-implementer`, or `⠃-implementer` in braille, hooks/threadagents.py) is read
    as the type it copies."""
    bare = re.sub("^[\u266a\u266b\u2801-\u28ff]+-", "", agent_type or "")
    names = sorted(n for n, role in map_.items()
                   if agent_type and role["agent"] in (agent_type, bare))
    scoped = [map_[n]["edit"] for n in names if map_[n]["edit"] is not None]
    if not scoped:
        return None, names
    scope = []
    for edit in scoped:
        for part in edit:
            if part != "none" and part not in scope:
                scope.append(part)
    return scope, names


def enforced(map_, name):
    """What an edit-scope check can do for this role. A workflow agent spawned
    with `agentType` reports it (measured), so a role with an agent type is
    enforceable there too; only an agent spawned without one reports
    `workflow-subagent`, which `plans probe scope` answers itself. So
    `no (workflow agents)` is no longer a word of this column."""
    role = map_[name]
    if not role["agent"]:
        return "no (no agent type)"
    if role["edit"] is None:
        return "no (no edit scope)"
    others = [n for n in scope_for(map_, role["agent"])[1]
              if n != name and map_[n]["edit"] is not None]
    if others:
        return "union with " + ", ".join(others)
    return "yes"


def dash(value):
    return "-" if value is None else str(value)


def round_report(round_id, as_json):
    """`plans roles --round <id>`: the agents and tokens per role of one round, read
    through `planpane` (journals of every session, the run file, the transcripts)
    and never reconciled -- each figure names its source. Exit 1 when no workflow run
    carries the round."""
    import planpane
    runs = planpane.runs_for_round(round_id)
    if not runs:
        sys.stderr.write("plans roles: no workflow run carries round {}\n".format(round_id))
        return 1
    table, _source = planpane.round_table(runs, round_id)
    fold = planpane.round_fold(table, planpane.round_agents(runs))
    result = planpane.run_result(runs[0]) or {}
    by_role = result.get("agentsByRole")
    by_role = by_role if isinstance(by_role, dict) else {}
    number = planpane.is_number
    figures = {}
    for key in ("agents", "maxAgents"):
        figures[key] = result[key] if number(result.get(key)) else None
    roles_ = {}
    for name in sorted(set(fold["byRole"]) | set(by_role)):
        slot = fold["byRole"].get(name)
        given = by_role.get(name)
        roles_[name] = {
            "agents": slot["agents"] if slot else None,
            "agentsByRole": given if number(given) else None,
            "tokens": slot["tokens"] if slot else None,
            "fileTokens": slot["fileTokens"] if slot and slot["fileAgents"] else None,
            "fileAgents": slot["fileAgents"] if slot else None}
    if as_json:
        print(json.dumps({"round": round_id, "runs": [r.run_id for r in runs],
                          "started": fold["started"], "agents": figures["agents"],
                          "maxAgents": figures["maxAgents"],
                          "role_source": fold["role_source"], "roles": roles_},
                         sort_keys=True))
        return 0
    print("round {} -- runs {}, agents {} (journal), {} (run file: agents), cap {} "
          "(run file: maxAgents)".format(round_id, len(runs), fold["started"],
                                         dash(figures["agents"]),
                                         dash(figures["maxAgents"])))
    for name, row in roles_.items():
        print("role {} -- agents {} (journal) {} (run file: agentsByRole)  "
              "tok {} (transcript, last turn)  tok {} (run file, {} of {} agents){}".format(
                  name, dash(row["agents"]), dash(row["agentsByRole"]),
                  dash(row["tokens"]), dash(row["fileTokens"]), dash(row["fileAgents"]),
                  dash(row["agents"]),
                  "" if fold["role_source"] else "  [by stage: table not yet on disk]"))
    return 0


def show(plans, project, as_json, round_id=None):
    """`plans roles`: the resolved map of one project. Exit 2 when the project is
    unresolved, else 0. With `round_id`, the round's per-role report instead, which
    resolves no project (a round id is matched across every project's sessions)."""
    if round_id:
        return round_report(round_id, as_json)
    import planwatch
    project = planwatch.project_of(plans, project)
    if not project:
        plantree.refuse("plans roles: no single project here; pass --project")
    map_ = roles(plans, project)
    if as_json:
        body = {}
        for name, role in map_.items():
            body[name] = dict(role, enforced=enforced(map_, name))
        print(json.dumps({"project": project, "roles": body}, sort_keys=True))
        return 0
    for name in sorted(map_):
        role = map_[name]
        edit = ",".join(role["edit"]) if role["edit"] is not None else None
        cells = (("model", role["model"]), ("effort", role["effort"]),
                 ("agent", role["agent"]), ("edit", edit),
                 ("gate", "yes" if role["gate"] else "no"), ("prompt", role["prompt"]))
        print("  ".join([name]
                        + ["{}={}".format(k, v if v is not None else "-") for k, v in cells]
                        + ["enforced: " + enforced(map_, name)]))
    return 0

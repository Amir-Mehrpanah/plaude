"""The `round:` key: what a round of many nodes needs from the tree.

A `round:` block list item is `<verb> <argument>`. Verbs: `after <id>` and
`landed <id>` (dependencies), `lock <name>`, `stage <stage> <role>` (binds a
stage to a role from `roles:`), `land <command>` and `after_land <command>`.
Nothing here names a role or a command: they come only from the items.
`validate` reports the drift `plans check` prints; see the README's Rounds.
"""

import re

import planrules
import planroles
import plantree

DEPENDENCY_VERBS = ("after", "landed")
COMMAND_VERBS = ("land", "after_land")
VERBS = DEPENDENCY_VERBS + ("lock", "stage") + COMMAND_VERBS
STAGES = ("open", "implement", "verify", "record", "wait")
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

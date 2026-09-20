#!/usr/bin/env python3
"""Render the hierarchical plan tree held in ~/.claude/plans/.

The tree is *derived*, never hand-maintained: each plan file declares only its
own `parent` and `status` in frontmatter, so a root is simply a plan with no
parent and several roots can coexist. Nothing has to be kept in sync by hand,
which is the whole point -- a hand-written index silently rots.

Frontmatter (between `---` fences, at the top of the file):

    plan:         id, conventionally the filename stem   (required)
    project:      groups roots into separate trees       (required)
    parent:       another plan's id; omit for a root
    progress_for: marks this file as a plan's progress report, not a node
    status:       live | trial | done | stale | draft | backlog | redo
    order:        sort key among siblings (default 0); on a root it orders the
                  roots of its project and positions the project too, which sorts
                  by the lowest `order:` among its roots
    title:        human-readable name (defaults to `plan`)
    note:         short qualifier shown beside the status
    continues:    this plan carries on a sibling that ran out of session, rather
                  than decomposing it -- so depth only ever means real structure
    cwd:          directory `plans tui` starts a session for this plan in
"""

import argparse
import os
import sys


def claude_dir():
    """Claude Code's configuration directory: `CLAUDE_CONFIG_DIR` when it is set,
    `~/.claude` when it is not.

    Every path this tool keeps hangs off this one call rather than off its own
    `~/.claude/...` literal, so a machine that moves the configuration directory
    moves the whole tool with it instead of being split in half -- plans read
    from one place, the state that indexes them written to another."""
    return os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")


PLANS_DIR = os.path.join(claude_dir(), "plans")


def default_plans_dir():
    """What a bare `plans` reads: `PLANS_DIR` from the environment when it names a
    directory, the whole plans directory when it does not.

    This is how a *session* is fenced to one project. The SessionStart hook scopes
    what a session is handed, but an agent spawned inside it runs `plans` for
    itself, and a bare `plans` used to print every project -- 97 lines against 29,
    of which two thirds are another project's plans the agent will never touch.
    A directory's own `.claude/settings.json` sets the variable, so the fence is a
    static marker in the directory rather than a rule this tool derives from the
    working directory, which is the same shape the SessionStart hook already uses
    and the reason cwd-based selection stayed declined.

    A fence, not a wall: an agent asked outright to look at another project passes
    `--plans-dir` and gets the whole tree back. Deliberately *not* `plantui`'s
    default -- the instance argument, `-n` and `key_runner`'s "is this the default
    tree?" test all compare against `PLANS_DIR` itself, and a default that moved
    with the environment would bake a tree into a tmux binding that outlives the
    process that set it."""
    named = os.environ.get("PLANS_DIR")
    if not named:
        return PLANS_DIR
    return os.path.expanduser(os.path.expandvars(named))

STATUS_STYLE = {
    "live": ("●", "1;32"),   # filled circle, bright green
    "trial": ("◐", "38;5;208"),  # half-filled circle, 256-colour orange -- raw ANSI,
                                  # not curses, so it is never gated by a pane's
                                  # conservative TERM the way `plantui.py`'s is; the
                                  # agent believes it is done, a person has not
                                  # confirmed it yet
    "done": ("✓", "2"),      # check, dim
    "stale": ("✗", "31"),    # cross, red
    "draft": ("○", "33"),    # hollow circle, yellow
    "backlog": ("◇", "36"),  # hollow diamond, cyan -- written, but no session yet
    "redo": ("↻", "1;34"),   # cycle arrow, bright blue
}
UNKNOWN_STYLE = ("?", "35")
KEYS = ("plan", "project", "parent", "progress_for", "status", "order", "title", "note",
        "continues", "cwd")


def parse_frontmatter(path):
    """The subset of YAML we need: `key: value` lines between two `---` fences."""
    fields = {}
    with open(path, encoding="utf-8", errors="replace") as handle:
        first = handle.readline()
        if first.strip() != "---":
            return None
        for line in handle:
            if line.strip() == "---":
                return fields
            key, separator, value = line.partition(":")
            if separator and key.strip() in KEYS:
                fields[key.strip()] = value.strip()
    return None


def project_dir(plans_dir, project):
    """Where this project's plan files belong in this tree.

    A tree is either the plans directory, holding a directory per project, or one
    of those directories opened on its own. So this is the subdirectory named for
    the project when there is one, and the tree itself when there is not -- which
    also covers a tree whose files are still flat."""
    if project:
        named = os.path.join(plans_dir, project)
        if os.path.isdir(named):
            return named
    return plans_dir


def plan_files(plans_dir):
    """Every plan file in a tree: the directory's own, then one level down.

    A tree is either the plans directory -- every project at once, which is what
    a bare `plaude` means -- or one project's directory inside it. Loading the
    parent therefore has to reach into the children, and loading a child reaches
    only its own files: the same walk from a different starting point, which is
    why an instance needs no loader of its own.

    Exactly one level. A dot-directory is a tree's own furniture -- `.trash`,
    `.plaude` -- and anything deeper is not addressable as a tree, so neither is
    offered as plans.

    `file` stays the bare filename rather than the path relative to the tree: it
    is what a trashed copy is named after and what a plan's reports are keyed by,
    and neither wants a directory in it. `path` is what says where the file is."""
    for name in sorted(os.listdir(plans_dir)):
        path = os.path.join(plans_dir, name)
        if name.endswith(".md"):
            yield path, name
        elif not name.startswith(".") and os.path.isdir(path):
            for inner in sorted(os.listdir(path)):
                if inner.endswith(".md"):
                    yield os.path.join(path, inner), inner


def load(plans_dir):
    plans, progress, unmarked = {}, {}, []
    for path, name in plan_files(plans_dir):
        fields = parse_frontmatter(path)
        if fields is None or "plan" not in fields:
            unmarked.append(name)
            continue
        fields["path"] = path
        fields["file"] = name
        if "progress_for" in fields:
            progress.setdefault(fields["progress_for"], []).append(fields)
        else:
            shadowed = plans.get(fields["plan"])
            if shadowed is not None:
                # Several directories can now feed one tree, and the plan id is
                # the handle everything else addresses a plan by -- so a repeated
                # id does not merely draw a row twice, it hides one file behind
                # another. `check` is where that gets said out loud.
                fields["shadows"] = shadowed["path"]
            plans[fields["plan"]] = fields
    return plans, progress, unmarked


def children_of(plans):
    children = {}
    for plan in plans.values():
        children.setdefault(plan.get("parent") or None, []).append(plan)
    for siblings in children.values():
        siblings.sort(key=lambda p: (int(p.get("order") or 0), p["plan"]))
    return children


def roots_of(plans):
    """A plan with no parent -- or one whose parent is missing, since an orphan is
    exactly what you most need to see; `check` calls that one an unknown parent.

    A project sorts by its first root, so a root's `order:` positions the whole
    project and a project's roots always stay contiguous."""
    roots = [p for p in plans.values() if not p.get("parent") or p["parent"] not in plans]
    first = {}
    for plan in roots:
        project, order = plan.get("project") or "", int(plan.get("order") or 0)
        first[project] = min(order, first.get(project, order))
    roots.sort(key=lambda p: (first[p.get("project") or ""], p.get("project") or "",
                              int(p.get("order") or 0), p["plan"]))
    return roots


def set_field(path, key, value):
    """Rewrites one frontmatter key in place, adding it if the file lacks it."""
    with open(path, encoding="utf-8") as handle:
        lines = handle.readlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("no frontmatter: " + path)
    replacement = "{}: {}\n".format(key, value)
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            lines.insert(i, replacement)
            break
        head, separator, _ = lines[i].partition(":")
        if separator and head.strip() == key:
            lines[i] = replacement
            break
    else:
        raise ValueError("unterminated frontmatter: " + path)
    with open(path, "w", encoding="utf-8") as handle:
        handle.writelines(lines)


def paint(text, code, color):
    return "\033[{}m{}\033[0m".format(code, text) if color else text


def connector(plan, is_last, depth):
    """The rail drawn to the left of a plan's glyph: a tee for a middle child, an
    elbow for the last one, and `↳─` for a plan that carries on its sibling rather
    than decomposing it.

    A root that continues another root gets `↳` and a space -- no dash, because a
    dash draws a rail toward a sibling that is not beside it. `roots_of` keeps the
    two roots adjacent in the root list, but the first one's whole subtree renders
    between them, and a root's children hang off no rail this could join. What the
    two columns say instead is that the block below is inset under the block above
    rather than starting flush with it. A root that continues nothing still gets
    nothing.

    `plantui` draws the same tree and calls this rather than keeping its own copy:
    the two views disagreeing about the tree's shape is a bug this project has
    already fixed once, in `roots_of`."""
    if depth == 0:
        return "↳ " if plan.get("continues") else ""
    if plan.get("continues"):
        return "↳─ "
    return "└─ " if is_last else "├─ "


def child_prefix(prefix, plan, is_last, depth):
    """What `plan`'s children hang their own connectors off: the rail runs on past
    a middle child and stops at the last one. A root's children start flush,
    because the root's own glyph is at column 0.

    Takes the plan, not just its position, because a continuation root's glyph is
    not at column 0 -- `connector` moved it right by two, and its children have to
    move with it or the subtree hangs off nothing. The whole continuation block
    shifts together."""
    if depth == 0:
        return prefix + ("  " if plan.get("continues") else "")
    return prefix + ("   " if is_last else "│  ")


def render(plan, children, progress, prefix, is_last, out, color, depth):
    glyph, code = STATUS_STYLE.get(plan.get("status", ""), UNKNOWN_STYLE)
    label = plan.get("title") or plan["plan"]
    status = plan.get("status", "?")
    if plan.get("note"):
        status += " · " + plan["note"]
    reports = progress.get(plan["plan"], [])
    if reports:
        status += " · +{} progress".format(len(reports))
    line = "{}{}{} {}".format(
        prefix, connector(plan, is_last, depth), paint(glyph, code, color), label)
    out.append("{}  {}".format(line.ljust(58), paint(status, code, color)))
    kids = children.get(plan["plan"], [])
    kid_prefix = child_prefix(prefix, plan, is_last, depth)
    for i, kid in enumerate(kids):
        render(kid, children, progress, kid_prefix, i == len(kids) - 1, out, color, depth + 1)


def prune(plans, keep):
    """Keeps every plan whose subtree contains a kept node, so ancestors stay visible."""
    children = children_of(plans)
    kept = set()

    def visit(plan):
        # Materialized on purpose: `any(...)` over a generator short-circuits and
        # would leave every sibling after the first survivor unvisited.
        survives = any([visit(kid) for kid in children.get(plan["plan"], [])])
        survives = survives or keep(plan)
        if survives:
            kept.add(plan["plan"])
        return survives

    for root in roots_of(plans):
        visit(root)
    return {name: plan for name, plan in plans.items() if name in kept}


def check(plans, progress, unmarked, out):
    ids = set(plans)
    for plan in sorted(plans.values(), key=lambda p: p["plan"]):
        parent = plan.get("parent")
        if parent and parent not in ids:
            out.append("  unknown parent: {} -> {}".format(plan["file"], parent))
        if "shadows" in plan:
            out.append("  duplicate plan id: {} hides {}".format(
                plan["path"], plan["shadows"]))
        if plan.get("status") not in STATUS_STYLE:
            out.append("  unknown status: {} -> {!r}".format(plan["file"], plan.get("status")))
        # A continuation carries on the same goal, so it must sit beside what it
        # continues; a deeper one would be depth standing in for elapsed sessions.
        carries = plan.get("continues")
        if carries and carries not in ids:
            out.append("  unknown continues: {} -> {}".format(plan["file"], carries))
        elif carries and plans[carries].get("parent") != parent:
            out.append("  continuation is not a sibling: {} -> {}".format(plan["file"], carries))
    for target, reports in sorted(progress.items()):
        if target not in ids:
            for report in reports:
                out.append("  orphan progress report: {} -> {}".format(report["file"], target))
    for name in unmarked:
        out.append("  no frontmatter: {}".format(name))
    # A cycle leaves its members unreachable from any root.
    children = children_of(plans)
    seen = set()
    stack = list(roots_of(plans))
    while stack:
        plan = stack.pop()
        if plan["plan"] in seen:
            continue
        seen.add(plan["plan"])
        stack.extend(children.get(plan["plan"], []))
    for name in sorted(ids - seen):
        out.append("  unreachable (parent cycle?): {}".format(plans[name]["file"]))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", nargs="?", default="tree",
                        choices=("tree", "path", "check", "tui", "doctor"))
    parser.add_argument("target", nargs="?", help="plan id, for `path`")
    parser.add_argument("--project", help="show only this project's roots")
    parser.add_argument("--live", action="store_true",
                        help="only unfinished nodes (live, redo) and their ancestors")
    parser.add_argument("--stale", action="store_true", help="only stale nodes and their ancestors")
    parser.add_argument("--plans-dir", default=default_plans_dir())
    parser.add_argument("--color", choices=("auto", "always", "never"), default="auto")
    args = parser.parse_args()

    color = args.color == "always" or (args.color == "auto" and sys.stdout.isatty())

    # Before the directory guard on purpose: a missing plans directory is one of
    # the things `doctor` is asked to report, and a command that diagnoses an
    # install must not be the one command an incomplete install cannot run.
    if args.command == "doctor":
        import plandoctor
        return plandoctor.report(args.plans_dir, color)

    if not os.path.isdir(args.plans_dir):
        sys.exit("no plans directory: {}".format(args.plans_dir))

    if args.command == "tui":
        import plantui
        return plantui.run(args.plans_dir, args.project)

    plans, progress, unmarked = load(args.plans_dir)

    if args.command == "path":
        if not args.target:
            sys.exit("usage: plans path <plan-id>")
        plan = plans.get(args.target)
        if plan is None:
            sys.exit("no such plan: {}".format(args.target))
        print(plan["path"])
        return

    if args.command == "check":
        problems = check(plans, progress, unmarked, [])
        print("\n".join(problems) if problems else "plan tree is consistent")
        return

    # Drift is always evaluated against the unfiltered set: a progress report whose
    # plan was merely filtered out is not an orphan.
    problems = check(plans, progress, unmarked, [])
    if args.project:
        plans = {n: p for n, p in plans.items() if p.get("project") == args.project}
    if args.live:
        # `redo` is unfinished work like `live` is -- a plan that was thought done and
        # was not. `trial` is the same case before it is known which way it goes: the
        # agent believes it is done, a person has not tried it yet. Leaving either out
        # would hide it from the session banner, which is the one place the status
        # most needs to show.
        plans = prune(plans, lambda p: p.get("status") in ("live", "redo", "trial"))
    if args.stale:
        plans = prune(plans, lambda p: p.get("status") == "stale")

    children = children_of(plans)
    roots = roots_of(plans)
    if not roots:
        print("no plans match")
        return
    out = []
    project = None
    for i, root in enumerate(roots):
        # A project may hold several roots; the header names the project, not the root.
        if root.get("project") != project:
            project = root.get("project")
            out.append(paint(project or "(no project)", "1;36", color))
        render(root, children, progress, "", True, out, color, 0)
        # The blank is the gap between one root's block and whatever follows -- but
        # a continuation carries on the block above it, and joining those two is the
        # point of the `↳`. The gap before a new project header is untouched: the
        # first root of the next project continues nothing here. The TUI has no such
        # gap to close, which is what brings the two views to the same reading.
        nxt = roots[i + 1] if i + 1 < len(roots) else None
        if not (nxt and nxt.get("continues") == root["plan"]):
            out.append("")
    print("\n".join(out).rstrip())
    if problems:
        print(paint("\ndrift:", "31", color))
        print("\n".join(problems))


if __name__ == "__main__":
    # `doctor` answers with an exit status, which is how a script asks "is this
    # machine ready" without reading the report; every other command returns None.
    sys.exit(main())

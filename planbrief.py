"""`plans brief`: what a session in a plaude project needs to know, at its start.

Run from the SessionStart hook `install.sh` puts in the user settings, so every
session started in a project's directory -- by `claude` in a terminal or from the
TUI -- begins as that project's orchestrator and knows how plaude works there: the
tree and its planner, worktrees, landing, workflows, shell vs agents, when to ask.
The text is `templates/orchestrator-brief.md`, filled with what is true of this
project now (its tree, roles, landing config, lock and sharing), then the live tree
unless the project's own SessionStart hook already prints it.

Every session, in a project or not, also gets the orchestrator role and the relay:
the bodies of the installed orchestrator and relay skills (`~/.claude/skills`, or
`$CLAUDE_CONFIG_DIR/skills`; a user's own copy there wins over this checkout's) and
the relay's `orchestrator agents=subagents step=fix` rules. This is the one
SessionStart mechanism: it pairs with hooks/orchestrator-no-edits.py, which keeps
file edits out of the main session everywhere, so the role is loaded everywhere.
Missing skills print nothing for that part.

While notifications are not muted (no <config dir>/plaude-muted), every session also
gets templates/thread-sounds.md, the micro skill that has the session declare its
threads with `plaude-thread` and queue its own pending tasks on them (`--task`,
`--close`; `--done` closes them all): a thread's done sound plays when its queue of
agents and own tasks goes empty, and that ring also hands the thread's work to the plan
autosync, hooks/autosync.py; `--wait` when it needs the user (needs-you at once;
never a sync). Inside the autosync planner run itself (PLAUDE_AUTOSYNC_CHILD=1) the
hook prints nothing: that session is the planner, not an orchestrator, so it gets no
role, no relay and no thread-sound rule (plaude-thread is a no-op there).

Which project: the session's `PLANS_DIR` (a project fence) when set; else the
project whose root's `cwd:` contains the session's directory (the deepest such
root). A directory no root claims gets no project briefing, only the role.
"""
import argparse
import json
import os
import subprocess
import sys

import plantree

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates",
                        "orchestrator-brief.md")
THREADS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates",
                       "thread-sounds.md")


def real(path):
    return os.path.realpath(os.path.expanduser(os.path.expandvars(path)))


def under(path, directory):
    return path == directory or path.startswith(directory.rstrip(os.sep) + os.sep)


def find_project(cwd, fence=None):
    """`(tree, project, root)` for the session, or None."""
    plans_root = os.path.join(plantree.claude_dir(), "plans")
    if fence:
        tree = real(fence)
        trees = [tree] if os.path.isdir(tree) else []
    else:
        trees = [os.path.join(plans_root, name) for name in sorted(os.listdir(plans_root))
                 if not name.startswith(".")
                 and os.path.isdir(os.path.join(plans_root, name))] \
            if os.path.isdir(plans_root) else []
    best = None
    here = real(cwd)
    for tree in trees:
        try:
            plans = plantree.load(tree)[0]
        except (OSError, ValueError):
            continue
        roots = [p for p in plans.values()
                 if not p.get("parent") and "progress_for" not in p]
        for root in roots:
            where = resolve_cwd(root, tree)
            if where and under(here, where):
                # the deepest directory wins; among equals an unfinished root, then order
                rank = (len(where), root.get("status") not in ("done", "stale"),
                        -int(root.get("order") or 0))
                if best is None or rank > best[0]:
                    best = (rank, tree, root.get("project") or os.path.basename(tree), root)
        if fence and best is None and roots:
            # fenced, but in no root's directory: the tree's first root speaks for it
            first = min(roots, key=lambda p: (int(p.get("order") or 0), p["plan"]))
            best = ((0,), tree, first.get("project") or os.path.basename(tree), first)
    return best[1:] if best else None


def resolve_cwd(plan, tree):
    """A node's `cwd:` as a real path on this machine, or None."""
    return plantree.plan_cwd(plan) or None


def roles_text(root):
    roles = root.get("roles") or []
    if not roles:
        return ("The project declares no roles map: implement with the named `implementer` "
                "agent, verify with the named `verifier` agent, investigate with the "
                "named `auditor` agent, and keep the tree with the planner.")
    return ("Use the roles the root declares (`roles:`), each line `name model= agent= "
            "edit=`: " + "; ".join("`{}`".format(r) for r in roles) + ".")


def land_text(root, tree):
    where = resolve_cwd(root, tree)
    if not where or not os.path.isdir(where):
        return ""
    try:
        test = subprocess.run(["git", "-C", where, "config", "plaude.land.test"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              universal_newlines=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if test:
        return "Here `plaude-land` runs `{}` before it pushes.".format(test)
    return ("This repo has no `plaude.land.test` yet, so `plaude-land` refuses: run "
            "`plans init` in it (the user answers its questions) before agents land.")


def lock_text(tree):
    import planlock
    if planlock.guarded(tree):
        return (" The tree is locked on disk: a write from anyone but the planner fails "
                "with a permission error -- that is the design, not a fault to work around.")
    return ""


def shared_text(tree):
    import plansync
    if not plansync.shared(tree):
        return ""
    return ("\n- The tree is shared with the team through git: every change is committed "
            "and pushed for you, and teammates' changes are pulled in. A node with "
            "`claim: <name>` is being worked on by that person -- tell the user before "
            "starting it. Never commit or push the tree by hand. A node's `cwd:` names "
            "a repo from the root's `repos:`; `plans repo` shows where each is here.")


def own_hook_prints_tree(cwd):
    for name in ("settings.json", "settings.local.json"):
        try:
            with open(os.path.join(cwd, ".claude", name), encoding="utf-8") as handle:
                hooks = json.load(handle).get("hooks", {}).get("SessionStart", [])
        except (OSError, ValueError, AttributeError):
            continue
        for group in hooks:
            for entry in group.get("hooks", []):
                if "plans" in (entry.get("command") or "") and "brief" not in entry.get(
                        "command", ""):
                    return True
    return False


def tree_listing(tree, project, cwd):
    if own_hook_prints_tree(cwd):
        return ""
    plans, progress, unmarked = plantree.load(tree)
    out = subprocess.run([sys.executable, os.path.join(os.path.dirname(
        os.path.abspath(__file__)), "plantree.py"), "--plans-dir", tree, "--live",
        "--project", project, "--color", "never"], stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True,
        timeout=20).stdout.rstrip()
    return "## Live plan tree for {} (`plans` shows all of it)\n{}".format(project, out)


def brief(cwd, fence=None):
    found = find_project(cwd, fence)
    if not found:
        return ""
    tree, project, root = found
    with open(TEMPLATE, encoding="utf-8") as handle:
        text = handle.read()
    values = {"project": project, "tree": tree, "roles": roles_text(root),
              "land": land_text(root, tree), "lock": lock_text(tree),
              "shared": shared_text(tree), "tree_listing": tree_listing(tree, project, cwd)}
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text.rstrip() + "\n"


def front_matter_dropped(text):
    lines = text.splitlines(True)
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return "".join(lines[i + 1:])
    return text


def role():
    """The orchestrator role and the relay, as the installed skills give them; empty
    when either skill is missing."""
    skills = os.path.join(plantree.claude_dir(), "skills")
    parts = []
    for name in ("orchestrator", "relay"):
        try:
            with open(os.path.join(skills, name, "SKILL.md"), encoding="utf-8") as handle:
                parts.append(front_matter_dropped(handle.read()).strip() + "\n")
        except OSError:
            return ""
    relay = os.path.join(skills, "relay", "scripts", "relay.py")
    try:
        rules = subprocess.run([sys.executable, relay, "resolve", "orchestrator",
                                "agents=subagents", "step=fix"], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               universal_newlines=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        rules = ""
    return ("The orchestrator role and the relay are loaded (SessionStart hook). Their "
            "skill files follow; get step rules through the relay as they say.\n\n"
            + "\n".join(parts) + "\n" + rules).rstrip() + "\n"


def threads():
    """The thread-sounds micro skill, only while notifications are not muted (no
    <config dir>/plaude-muted); muted, the Stop hook plays nothing anyway."""
    if os.path.exists(os.path.join(plantree.claude_dir(), "plaude-muted")):
        return ""
    with open(THREADS, encoding="utf-8") as handle:
        return handle.read().strip() + "\n"


def main(argv):
    parser = argparse.ArgumentParser(prog="plans brief",
                                     description="The orchestrator briefing for a session "
                                                 "in a plaude project.")
    parser.add_argument("--hook", action="store_true",
                        help="read the SessionStart hook's JSON on stdin, print the hook's "
                             "JSON answer")
    parser.add_argument("--cwd", default=None)
    parser.add_argument("--plans-dir", default=None)
    parser.add_argument("--project", default=None)
    args = parser.parse_args(argv)
    cwd = args.cwd
    if args.hook and os.environ.get("PLAUDE_AUTOSYNC_CHILD", "").strip() not in ("", "0"):
        # the plan autosync's headless planner (hooks/autosync.py) is the planner, not an
        # orchestrator: no role, no relay, no thread-sound rule
        return 0
    if args.hook:
        try:
            event = json.load(sys.stdin)
        except ValueError:
            event = {}
        cwd = cwd or event.get("cwd")
    cwd = cwd or os.getcwd()
    fence = plantree.fenced_or_exit(args.plans_dir, args.project, default=None)
    texts = []
    for part in (lambda: brief(cwd, fence), role, threads):
        try:
            texts.append(part())
        except Exception as problem:  # a session start must never fail on the briefing
            sys.stderr.write("plans brief: {}\n".format(problem))
            texts.append("")
    project, loaded, sounds = (texts + ["", "", ""])[:3]
    text = "\n".join(t for t in (project, loaded, sounds) if t)
    if not text:
        return 0
    if args.hook:
        said = []
        if project:
            said.append("plaude briefing")
        if loaded:
            said.append("orchestrator role and relay ("
                        + loaded.strip().splitlines()[-1].strip("= ") + ")")
        if sounds:
            said.append("thread sounds")
        json.dump({"systemMessage": "Loaded the " + " and the ".join(said),
                   "hookSpecificOutput": {"hookEventName": "SessionStart",
                                          "additionalContext": text}}, sys.stdout)
    else:
        sys.stdout.write(text)
    return 0

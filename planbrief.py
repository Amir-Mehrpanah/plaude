"""`plans brief`: what a session in a plaude project needs to know, at its start.

Run from the SessionStart hook `install.sh` puts in the user settings, so every
session started in a project's directory -- by `claude` in a terminal or from the
TUI -- begins as that project's orchestrator and knows how plaude works there: the
tree and its planner, worktrees, landing, workflows, shell vs agents, when to ask.
The text is `templates/orchestrator-brief.md`, filled with what is true of this
project now (its tree, roles, landing config, lock and sharing), then the live tree
unless the project's own SessionStart hook already prints it.

Every session, in a project or not, also gets the orchestrator role: the relay's
`orchestrator agents=subagents` rules, resolved from the installed relay skill
(`~/.claude/skills`, or `$CLAUDE_CONFIG_DIR/skills`; a user's own copy there wins over
this checkout's). The orchestrator and relay skill bodies, the `step=fix` rules,
templates/thread-sounds.md and the workflow scripts are not inlined: references()
names each with when to read it. This is the one SessionStart mechanism: it
pairs with hooks/orchestrator-no-edits.py, which keeps file edits and web use out of the main
session everywhere, so the role is loaded everywhere. Missing skills print nothing for
that part.

Muted or not (mute changes only the band's glyphs and silences sounds and pop-ups),
every session gets templates/launch-rules.md first: declare the thread with
`plaude-thread` before a launch, one agent per thread, a named role and a deliberate
`model`, and `--task` / `--close` / `--done` / `--wait` for its own queue.
Inside the autosync planner run itself (threads.autosync_child(): PLAUDE_AUTOSYNC_CHILD=1
in an unattended session) the hook prints nothing: that session is the planner, not an
orchestrator, so it gets no role, no relay and no launch rules (plaude-thread is a no-op
there). An attended session that inherited the variable gets the briefing.

A session fenced by PLANS_DIR also gets FENCE_RULE, right after the launch rules. When the
fence cannot be resolved, the hook still gives everything but the project's part, and
reports the error on stderr, in the context and in the message the user sees.

Size: Claude Code inlines a hook's additionalContext only up to INLINE_LIMIT (10,000)
characters; past it the model sees a ~2 KB preview and a file path, and in practice never
opens the file. So the briefing is built to BUDGET, in priority order: the launch rules
(templates/launch-rules.md: threads, one agent per thread, role and model) first, then the
project's rules, its live tree (cut to TREE_MAX), the standing orchestrator rules (relay
`orchestrator agents=subagents`) and a list of reference files with when to read each.
Long reference material (the orchestrator and relay skills, the fix step, the thread-sound
details, workflow code) is named there, not inlined, and never by this checkout's path: a
long one would take the live tree's room. Should the assembly still exceed BUDGET (fit()),
the full text is saved to a file and the injected text starts with a warning line naming
it, then keeps the parts that fit; tests/test_planbrief_role.py holds a typical project
under BUDGET.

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

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "hooks"))
import rules  # noqa: E402

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates",
                        "orchestrator-brief.md")
THREADS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates",
                       "thread-sounds.md")
LAUNCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates",
                      "launch-rules.md")
# Claude Code (2.1.x) replaces hook context longer than this with a file path and a 2 KB
# preview ("Output too large (16.6KB) ... Preview (first 2KB)"); the smallest SessionStart
# briefing it persisted here was 11.4 KB, consistent with its documented 10,000-character cap.
INLINE_LIMIT = 10000
BUDGET = 9000  # what the briefing aims for: a margin under INLINE_LIMIT
TREE_MAX = 1500  # the live tree's share; `plans` prints the rest
FENCE_RULE = ("**Plans fence**: read and write this project's plan tree only; no "
              "recursive search over a directory that holds every project's plans, nor through "
              "a link that leaves the tree; keep `PLANS_DIR`; only the user runs "
              "`plaude --allow` and `--disallow`. Use `git -C`, not `cd`.\n")
WEB_RULE = "**Web.** You run no WebSearch or WebFetch: a `researcher` does.\n"
LAND_STEPS = ("The agent commits in its worktree, runs `plaude-land </dev/null` there (rebase, the "
              "repo's test command, push; parks on backup/<branch> if red), then "
              "`plaude-ff </dev/null`, then removes its worktree. ")
LAND_NONE = ("`plaude.land.mode` is `none`: agents never commit or push; they run "
             "`plaude-land </dev/null` in the worktree, keep it and report its `UNCOMMITTED "
             "<path>`. A git rule in the project's CLAUDE.md wins.")
GENERIC = ("general-purpose", "claude")  # the types hooks/agent-named.py refuses
TIME_RULE = ("- **10 minutes.** Every agent and every workflow step must finish within 10 "
             "minutes: split longer work; a step that runs out "
             "returns what is left, for a fresh agent.\n")


def real(path):
    return os.path.realpath(os.path.expanduser(os.path.expandvars(path)))


def short(path):
    """`path` with the home directory as `~`: a long home must not cost the live tree its room."""
    home = os.path.expanduser("~")
    return os.path.join("~", os.path.relpath(path, home)) if under(path, home) else path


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
    import planroles
    generic = [name for name, fields, _problems in map(planroles.parse_item, roles)
               if fields.get("agent") in GENERIC]
    return ("Use the roles the root declares (`roles:`): " + "; ".join("`{}`".format(r) for r in roles) + "."
            + (" A launch with a generic agent is refused: have the planner give {} a named "
               "one.".format(", ".join("`{}`".format(n) for n in generic)) if generic else ""))


def land_config(where, key):
    return subprocess.run(["git", "-C", where, "config", "plaude.land." + key],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          universal_newlines=True, timeout=5).stdout.strip()


def land_text(root, tree):
    """How work lands in the project's repo: LAND_NONE, or LAND_STEPS and its test command."""
    where = resolve_cwd(root, tree)
    if not where or not os.path.isdir(where):
        return LAND_STEPS
    try:
        if land_config(where, "mode") == "none":
            return LAND_NONE
        test = land_config(where, "test")
    except (OSError, subprocess.TimeoutExpired):
        return LAND_STEPS
    if test:
        return LAND_STEPS + "Here `plaude-land` runs `{}` before it pushes.".format(test)
    return (LAND_STEPS + "This repo has no `plaude.land.test` yet, so `plaude-land` refuses until "
            "`plans init` ran in it (the user answers its questions).")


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


def tree_listing(tree, project, cwd, limit=TREE_MAX):
    if own_hook_prints_tree(cwd) or limit < 300:
        return ""
    plans, progress, unmarked = plantree.load(tree)
    out = subprocess.run([sys.executable, os.path.join(os.path.dirname(
        os.path.abspath(__file__)), "plantree.py"), "--plans-dir", tree, "--live",
        "--project", project, "--color", "never"], stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True,
        timeout=20).stdout.rstrip()
    return "## Live plan tree for {} (`plans` shows all of it)\n{}".format(
        project, cut_lines(out, limit - 60 - len(project)))


def cut_lines(text, limit):
    """`text` cut at a line end to at most `limit` characters, with a closing line saying
    how many lines were left out."""
    if len(text) <= limit:
        return text
    lines, kept, size = text.splitlines(), [], 0
    for line in lines:
        if size + len(line) + 1 > limit - 60:
            break
        kept.append(line)
        size += len(line) + 1
    return "\n".join(kept + ["... {} more lines: run `plans`".format(len(lines) - len(kept))])


def brief(cwd, fence=None, tree_room=None):
    """The project's briefing; with its live tree it stays within `tree_room` characters
    (None: the tree alone gets TREE_MAX)."""
    found = find_project(cwd, fence)
    if not found:
        return ""
    tree, project, root = found
    with open(TEMPLATE, encoding="utf-8") as handle:
        text = handle.read()
    values = {"project": project, "tree": short(tree), "roles": roles_text(root),
              "land": land_text(root, tree), "lock": lock_text(tree),
              "shared": shared_text(tree), "tree_listing": ""}
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    text = text.rstrip() + "\n" + TIME_RULE
    if tree_room is None:
        tree_room = TREE_MAX + len(text) + 2
    listing = tree_listing(tree, project, cwd, min(TREE_MAX, tree_room - len(text) - 2))
    return text + ("\n" + listing.rstrip() + "\n" if listing else "")


def skills_dir():
    return os.path.join(plantree.claude_dir(), "skills")


def has_role():
    skills = skills_dir()
    return all(os.path.isfile(os.path.join(skills, name, "SKILL.md"))
               for name in ("orchestrator", "relay"))


def role():
    """The orchestrator role's standing rules (relay `orchestrator agents=subagents`);
    empty when the orchestrator or relay skill is missing. The skills themselves and the
    step rules are named by path in references(), not inlined."""
    if not has_role():
        return ""
    relay = os.path.join(skills_dir(), "relay", "scripts", "relay.py")
    try:
        rules = subprocess.run([sys.executable, relay, "resolve", "orchestrator",
                                "agents=subagents"], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               universal_newlines=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        rules = ""
    return ("## The orchestrator role and the relay are loaded (SessionStart hook)\n"
            "Its standing rules, from the relay:\n\n" + rules).rstrip() + "\n"


def references():
    """Where the long reference material lives, one line each saying when to read it."""
    lines = ["## Read when needed (not inlined: open the file at that point)"]
    if has_role():
        skills = short(skills_dir())
        relay = os.path.join(skills, "relay", "scripts", "relay.py")
        lines += [
            "- Before briefing a fix for an error an agent, workflow or tool made: "
            "`python3 {} resolve orchestrator agents=subagents step=fix` (the cause, the "
            "lowest layer, sibling paths, a test through each).".format(relay),
            "- Before coordinating role agents on a unit of work (writer, critics): "
            "{}/orchestrator/SKILL.md; before changing a routed skill or choosing a relay "
            "descriptor, relay/SKILL.md there.".format(skills)]
    lines += [
        "- `plans brief --sounds`: how the band, done rings and the Stop send-back treat "
        "threads.",
        "- Before starting or writing a Workflow: the header comments of plaude-step-loop.js "
        "and plaude-round.js (`workflows/` beside `skills/`). A script that picks roles at run "
        "time copies the `const plaudeType = ` line of plaude-step-loop.js. A custom Workflow's "
        "briefs say that a relayed user message is not addressed to the agent."]
    return "\n".join(lines) + "\n"


def threads():
    """The launch rules (threads, one agent per thread, role and model), WEB_RULE and
    rules.MEMORY_RULE, muted or not:
    mute silences sounds and pop-ups only, every launch still belongs to a declared
    thread (hooks/agent-named.py). The thread-sounds micro skill is named in
    references()."""
    with open(LAUNCH, encoding="utf-8") as handle:
        return handle.read().strip() + "\n" + WEB_RULE + rules.MEMORY_RULE


def fence_rule():
    """FENCE_RULE in a session fenced by PLANS_DIR, else empty."""
    return FENCE_RULE if plantree.fence() is not None else ""


def in_autosync_run():
    """threads.autosync_child(), the test plaude-thread uses too. False, with a line on
    stderr, when hooks/threads.py fails: that must not cost a session its briefing."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "hooks"))
    try:
        import threads as record  # this module has a threads() of its own
        return record.autosync_child()
    except Exception as problem:
        sys.stderr.write("plans brief: hooks/threads.py: {}\n".format(
            " ".join(str(problem).split())))
        return False


def fit(parts, budget=BUDGET, save=None):
    """The briefing from `parts` (text, highest priority first). Within `budget` it is
    their join. Over it, the full text goes to `save(text)` (returns its path) and the
    result is a warning line naming that file, then the parts that still fit, in order."""
    text = "\n".join(p for p in parts if p)
    if len(text) <= budget:
        return text
    path = save(text) if save else None
    head = ("WARNING: the plaude briefing is {} characters, over its {} budget (Claude Code "
            "inlines hook context only up to {}); parts are left out. {}\n".format(
                len(text), budget, INLINE_LIMIT,
                "Read the full text now: {}".format(path) if path else
                "Run `plans brief` for the full text."))
    out = head
    for part in parts:
        if part and len(out) + len(part) + 1 <= budget:
            out += "\n" + part
    return out


def save_full(text):
    folder = os.path.join(plantree.claude_dir(), "plaude-briefing")
    try:
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "last-briefing.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path
    except OSError:
        return None


def main(argv):
    parser = argparse.ArgumentParser(prog="plans brief",
                                     description="The orchestrator briefing for a session "
                                                 "in a plaude project.")
    parser.add_argument("--hook", action="store_true",
                        help="read the SessionStart hook's JSON on stdin, print the hook's "
                             "JSON answer")
    parser.add_argument("--sounds", action="store_true",
                        help="print how the band and the sounds treat threads")
    parser.add_argument("--cwd", default=None)
    parser.add_argument("--plans-dir", default=None)
    parser.add_argument("--project", default=None)
    args = parser.parse_args(argv)
    if args.sounds:
        with open(THREADS, encoding="utf-8") as handle:
            sys.stdout.write(handle.read())
        return 0
    cwd = args.cwd
    if args.hook and in_autosync_run():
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
    texts = {"error": ""}

    def build(key, part):
        try:
            texts[key] = part()
        except Exception as problem:  # a session start must never fail on the briefing
            sys.stderr.write("plans brief: {}\n".format(problem))
            texts[key] = ""

    # before the fence is resolved: a fence error must not cost a session its launch rules
    for key, part in (("sounds", threads), ("wall", fence_rule), ("loaded", role),
                      ("refs", references)):
        build(key, part)
    if args.hook:
        try:
            fence = plantree.resolve_plans_dir(args.plans_dir, args.project, default=None)
        except Exception as problem:
            sys.stderr.write("plans: {}\n".format(problem))
            texts["error"] = "Plans fence error, so no project briefing: {}\n".format(problem)
    else:
        fence = plantree.fenced_or_exit(args.plans_dir, args.project, default=None)
    if texts["error"]:
        texts["project"] = ""
    else:
        # last: its live tree takes the room the other parts leave
        build("project", lambda: brief(cwd, fence, BUDGET - 8 - sum(
            len(t) for t in texts.values())))
    sounds, wall, error, project, loaded, refs = (
        texts[k] for k in ("sounds", "wall", "error", "project", "loaded", "refs"))
    if not (sounds or project or loaded):
        return 0
    text = fit([sounds, wall, error, project, loaded, refs], save=save_full if args.hook else None)
    if args.hook:
        said = []
        if project:
            said.append("plaude briefing")
        if loaded:
            said.append("orchestrator role and relay ("
                        + loaded.strip().splitlines()[-1].strip("= ") + ")")
        if text.startswith("WARNING"):  # fit() cut it: the warning names the full text
            said.append("(over budget: parts left out)")
        if sounds:
            said.append("thread sounds")
        json.dump({"systemMessage": "Loaded the " + " and the ".join(said)
                   + (". " + error.strip() if error else ""),
                   "hookSpecificOutput": {"hookEventName": "SessionStart",
                                          "additionalContext": text}}, sys.stdout)
    else:
        sys.stdout.write(text)
    return 0

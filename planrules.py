"""Rules a plan carries as code: the `check:` and `prose_only:` frontmatter keys.

A rule written as prose in a plan body is a rule an agent has to read and then
remember, and the incidents that started this module are what happens when it
does not. So a rule exists for the tooling only in typed form, and nothing here
reads a plan's body, title or note -- no keyword, no pattern, no "looks like a
rule". What is not declared is not a rule.

    check:        `<event> <command...>` -- enforced by running the command
    prose_only:   `<why it cannot be coded> -- <the rule>`

`plantree.parse_frontmatter` collects both as lists of strings; this module gives
them meaning: the event vocabulary, the validation `plans check` reports as
drift, `gate`, which `plans gate <event>` runs to answer GO or NO-GO, and
`route`, which `plans route` runs to wire each declared event into the Claude Code
settings file or git hook that fires the gate.

A separate module, not more of `plantree`, for the reason `plandoctor` is one:
`plantree.check` imports it only when some loaded plan carries a rule key, so a
tree that declares none pays nothing and reads exactly as it did before rules
existed.
"""

import collections
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys

# The events a `check:` can name: Claude Code's own hook names, plus two of ours.
# `PreToolUse` and `PostToolUse` take the tool after a colon, as Claude Code's
# hook matcher does (`PreToolUse:Bash`); the rest stand alone. `git:pre-push`
# runs from the repository's hook, and `manual` only when someone asks for it.
# A fixed vocabulary on purpose: a new event is one more entry here, never a
# branch somewhere else.
TOOL_EVENTS = ("PreToolUse", "PostToolUse")
BARE_EVENTS = ("Stop", "SubagentStop", "git:pre-push", "manual")
EVENTS = tuple(name + ":<Tool>" for name in TOOL_EVENTS) + BARE_EVENTS

PROSE_SEPARATOR = " -- "


def known_event(event):
    """Whether `event` is in the vocabulary. `<Tool>` must be non-empty; it is
    free of whitespace by construction, since the event is the item's first
    whitespace-separated word."""
    if event in BARE_EVENTS:
        return True
    name, separator, tool = event.partition(":")
    return bool(separator) and name in TOOL_EVENTS and bool(tool)


def parse_check(value):
    """`(event, command)` from one `check:` item: the first whitespace-separated
    word and the rest, verbatim. Either may come back empty; saying whether that
    is acceptable is `validate`'s job, not the parser's."""
    parts = value.split(None, 1)
    event = parts[0] if parts else ""
    command = parts[1] if len(parts) > 1 else ""
    return event, command


def parse_prose_only(value):
    """`(reason, rule)` from one `prose_only:` item, split on the first ` -- `.
    Without the separator both come back empty, which `validate` reports."""
    reason, separator, rule = value.partition(PROSE_SEPARATOR)
    if not separator:
        return "", ""
    return reason.strip(), rule.strip()


def first_word(command):
    """The executable a command starts with, read the way a shell would. A
    command whose quoting does not even parse falls back to its first
    whitespace-separated word, so the report still names something."""
    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    return words[0] if words else ""


def resolves(word, cwd):
    """Whether `word` names something that can be executed: a path when it holds
    a `/` -- against the plan's `cwd` when relative -- and otherwise a name on
    `PATH`, the way `/bin/sh` will look for it. A relative path with no `cwd` to
    resolve against cannot be checked; the missing `cwd:` is reported on its
    own, so this does not report it twice."""
    if "/" in word:
        if not os.path.isabs(word):
            if not cwd:
                return True
            word = os.path.join(cwd, word)
        return os.path.isfile(word) and os.access(word, os.X_OK)
    return shutil.which(word) is not None


def validate(plans):
    """Drift lines for every malformed rule in the tree, in plan-id order and,
    within a plan, in declaration order. Stable wording: the tests assert it.

    A `check:` runs in its plan's own `cwd:` -- not an ancestor's, which is a rule
    plantui does not follow either -- so a plan that declares one without a
    `cwd:` is drift. Only typed fields are read."""
    out = []
    for plan in sorted(plans.values(), key=lambda p: p["plan"]):
        name = plan["file"]
        for key in plan.get("inline_rule_keys", []):
            out.append("  rule key needs a block list: {} -> {}".format(name, key))
        checks = plan.get("check", [])
        import plantree
        cwd = plantree.plan_cwd(plan)
        if checks and not plan.get("cwd"):
            out.append("  check without cwd: {}".format(name))
        for value in checks:
            event, command = parse_check(value)
            if not known_event(event):
                out.append("  unknown check event: {} -> {}".format(name, event))
            if not command:
                out.append("  check without command: {} -> {}".format(name, event))
                continue
            word = first_word(command)
            if plan.get("cwd") and not cwd:
                continue  # a repo not checked out here: planrepos reports it
            if not word or not resolves(word, cwd):
                out.append("  check command not found: {} -> {}".format(name, word))
        for value in plan.get("prose_only", []):
            reason, rule = parse_prose_only(value)
            if not reason or not rule:
                out.append("  malformed prose_only: {} -> {}".format(name, value))
    return out


# A plan's rules apply while it is being worked on or tried: not before (`draft`,
# `backlog`) and not after (`done`, `stale`).
ACTIVE = ("live", "trial", "redo")

# How much of a failing check's output a NO-GO carries: enough to say why, short
# enough that the reason is not buried when several checks fail at once.
OUTPUT_LINES = 5


def tree_order(plans):
    """Every plan in the order `plans` prints them: roots, then depth-first by
    `order:`. A plan the walk cannot reach -- one caught in a parent cycle, which
    `plans` does not draw either -- follows in plan-id order rather than being
    left out, so its rules still run."""
    import plantree
    children = plantree.children_of(plans)
    out, seen = [], set()

    def visit(plan):
        if plan["plan"] in seen:
            return
        seen.add(plan["plan"])
        out.append(plan)
        for kid in children.get(plan["plan"], []):
            visit(kid)

    for root in plantree.roots_of(plans):
        visit(root)
    out += sorted((p for p in plans.values() if p["plan"] not in seen),
                  key=lambda p: p["plan"])
    return out


def plan_dir(plan):
    """The plan's own `cwd:`, expanded; empty when it declares none."""
    import plantree
    return plantree.plan_cwd(plan)


def run_check(command, cwd, timeout, stdin_bytes, env=None):
    """`(ok, lines, own)`: whether `command` passed, what to say when it did not,
    and whether `lines[0]` is a line the gate wrote itself (timeout, no cwd,
    OSError) rather than the check's own first output line.

    `/bin/sh -c` in `cwd`, with `stdin_bytes` as its stdin and stdout and stderr
    merged. Its own session, so a timeout kills the whole process group: killing
    only the shell would leave a child such as `sleep` holding the output pipe
    open, and reading that pipe to its end would then wait out the child after
    all. Anything that keeps the check from answering -- a missing directory, a
    missing executable (the shell's 127), a timeout -- is a failure."""
    if not cwd:
        return False, ["no cwd: to run in"], True
    try:
        proc = subprocess.Popen(command, shell=True, cwd=cwd, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                start_new_session=True, env=env)
    except OSError as exc:
        return False, [str(exc)], True
    try:
        output, _ = proc.communicate(stdin_bytes, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        output, _ = proc.communicate()
        return False, ["timed out after {:g}s".format(timeout)] + first_lines(output), True
    if proc.returncode != 0:
        return False, first_lines(output), False
    return True, [], False


def first_lines(output):
    """The first `OUTPUT_LINES` non-empty lines of a check's output, as text."""
    text = output.decode("utf-8", errors="replace")
    return [line.rstrip() for line in text.splitlines() if line.strip()][:OUTPUT_LINES]


def selected(plans, cwd):
    """`(plan, its cwd)` for every plan whose checks take part in a gate, in tree
    order: active ones and, with `cwd`, only those whose own `cwd:` is that
    directory (compared by realpath). `gate` and `plans round table` share it."""
    want = os.path.realpath(os.path.expanduser(cwd)) if cwd else None
    for plan in tree_order(plans):
        if plan.get("status") not in ACTIVE:
            continue
        here = plan_dir(plan)
        if want is not None and (not here or os.path.realpath(here) != want):
            continue
        yield plan, here


def gate(plans, event, cwd, timeout, stdin_bytes, plans_dir=None):
    """Run every active plan's `check:` for `event` and return the exit code.

    `event` matches a check's event exactly -- `PreToolUse:Bash` is not
    `PreToolUse:Agent`, and nothing is a pattern. With `cwd`, only plans whose own
    `cwd:` is that directory (compared by realpath) take part, which is how a
    project's hook asks about its own rules alone. Checks run in tree order, then
    declaration order within a plan, each handed the same `stdin_bytes`, and every
    one runs even after a failure, so one report names every failure.

    `GO <plan> <command>` goes to stdout; `NO-GO <plan> <command>`, followed by
    up to `OUTPUT_LINES` lines of why, goes to stderr, which is what Claude Code
    shows on a blocking exit. The last line is the verdict in one: `GATES GO` on
    stdout when nothing failed (also when nothing matched), `GATES NO-GO: <r1>; <r2>` on
    stderr otherwise, each reason a failing check's first output line (or
    `<command>: <line>` when the gate wrote that line itself, bare `<command>`
    when the check was silent). 2 when anything was NO-GO, else 0 -- including
    when nothing matched, which prints `GATES GO` alone: a reader takes the verdict
    from the last line and the exit code, never from silence. On a hook that line is
    harmless stdout on exit 0.

    With `plans_dir`, each check's environment is the gate's own plus
    `PLANS_DIR=<that tree>`, so a probe reads the tree the gate read."""
    env = None
    if plans_dir:
        env = dict(os.environ, PLANS_DIR=os.path.abspath(plans_dir))
    reasons = []
    for plan, here in selected(plans, cwd):
        for value in plan.get("check", []):
            check_event, command = parse_check(value)
            if check_event != event:
                continue
            ok, lines, own = run_check(command, here, timeout, stdin_bytes, env)
            if ok:
                sys.stdout.write("GO {} {}\n".format(plan["plan"], command))
                sys.stdout.flush()
            else:
                if lines and not own:
                    reasons.append(lines[0])
                elif lines:
                    reasons.append("{}: {}".format(command, lines[0]))
                else:
                    reasons.append(command)
                sys.stderr.write("NO-GO {} {}\n".format(plan["plan"], command))
                for line in lines:
                    sys.stderr.write("  " + line + "\n")
                sys.stderr.flush()
    if reasons:
        sys.stderr.write("GATES NO-GO: {}\n".format("; ".join(reasons)))
        sys.stderr.flush()
        return 2
    sys.stdout.write("GATES GO\n")
    sys.stdout.flush()
    return 0


# `plans route`: where each event is wired, so that the hook which fires it runs
# `plans gate`. A table rather than a branch per event: a git event names the
# hook file it lives in, `manual` lives nowhere -- it runs when someone asks --
# and every other event is a Claude Code hook named by the part before the colon,
# with the tool after it as the hook's matcher.
GIT_HOOKS = {"git:pre-push": "pre-push"}
NOT_ROUTED = ("manual",)

# What a route writes calls `plans` through `$HOME`, not through this machine's
# home directory spelt out, so the same settings file reads right on any host the
# project is checked out on.
PLANS_COMMAND = '"$HOME"/.local/bin/plans'
# How route recognises its own entries, as install.sh recognises its hook by the
# script's name: a settings entry whose command holds this, and a git hook file
# carrying the marker line.
OWN_COMMAND = "plans gate"
OWN_MARKER = "# written by plans route -- do not edit, rerun plans route"
BACKUP_SUFFIX = ".before-plans-route"
# Above the gate's own per-check timeout, so Claude Code does not kill the gate
# before it can name the check that hung.
HOOK_TIMEOUT = 60
# The gate's per-check timeout when `--timeout` is not given. A Claude Code hook
# has its own outer limit (HOOK_TIMEOUT), so the gate answers inside it; a hook
# of the VCS has none, and its checks -- a test suite -- may run much longer.
CHECK_TIMEOUT = 20
GIT_CHECK_TIMEOUT = 300


def default_timeout(event):
    """The per-check timeout `plans gate <event>` applies without `--timeout`."""
    return GIT_CHECK_TIMEOUT if event in GIT_HOOKS else CHECK_TIMEOUT


def destination(event):
    """Where `event` is wired: `("git", <hook file>, None)`, `("settings",
    <hook name>, <matcher or None>)`, or None for an event with nowhere to go --
    `manual`, or one outside the vocabulary, which `validate` reports instead."""
    if not known_event(event) or event in NOT_ROUTED:
        return None
    if event in GIT_HOOKS:
        return "git", GIT_HOOKS[event], None
    name, _, tool = event.partition(":")
    return "settings", name, tool or None


def shell_path(path):
    """`path` as a shell word, spelt `"$HOME"/...` when it lies under the home
    directory -- by either the name `HOME` gives or the one it resolves to."""
    home = os.path.expanduser("~")
    for base in (home, os.path.realpath(home)):
        base = base.rstrip("/")
        if base and path.startswith(base + "/"):
            return '"$HOME"/' + shlex.quote(path[len(base) + 1:])
        if base and path == base:
            return '"$HOME"'
    return shlex.quote(path)


def gate_command(event, tree, cwd):
    """The command a hook runs: the gate for `event`, naming its tree and its
    directory explicitly, so neither the hook's environment (`PLANS_DIR`) nor the
    directory Claude Code happens to run it from can change what it checks."""
    return "{} gate {} --plans-dir {} --cwd {}".format(
        PLANS_COMMAND, shlex.quote(event), shell_path(tree), shell_path(cwd))


def gate_event(command):
    """The event a route-written command gates -- the word after `gate` -- or
    None when the command does not read that way."""
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    if "gate" not in words:
        return None
    rest = words[words.index("gate") + 1:]
    return rest[0] if rest else None


def own_group(group):
    """Whether a settings hook group is route's: every command in it is a
    `plans gate`. A group that mixes in anything else is someone else's, and
    route neither counts it nor touches it."""
    hooks = group.get("hooks") if isinstance(group, dict) else None
    if not isinstance(hooks, list) or not hooks:
        return False
    return all(isinstance(entry, dict) and OWN_COMMAND in str(entry.get("command") or "")
               for entry in hooks)


def wanted_group(event, tree, cwd):
    """The one group route writes for a Claude Code event."""
    _, _, matcher = destination(event)
    group = collections.OrderedDict()
    if matcher:
        group["matcher"] = matcher
    group["hooks"] = [collections.OrderedDict((
        ("type", "command"), ("command", gate_command(event, tree, cwd)),
        ("timeout", HOOK_TIMEOUT)))]
    return group


def git_script(event, tree, cwd):
    """The git hook route writes: the marker, then the gate with git's stdin and
    arguments."""
    return "#!/bin/sh\n{}\nexec {} \"$@\"\n".format(OWN_MARKER, gate_command(event, tree, cwd))


def settings_path(cwd):
    return os.path.join(cwd, ".claude", "settings.json")


def load_settings(path):
    """`(settings, error)`: the file as an `OrderedDict`, or None and why not. A
    file that parses to something Claude Code would not read as settings -- not an
    object, `hooks` not an object, a hook list not a list -- is as unsafe to edit
    as one that does not parse, so it is refused the same way."""
    try:
        with open(path, encoding="utf-8") as handle:
            settings = json.load(handle, object_pairs_hook=collections.OrderedDict)
    except (IOError, OSError) as exc:
        return None, str(exc)
    except ValueError as exc:
        return None, "not valid JSON: {}".format(exc)
    hooks = settings.get("hooks", {}) if isinstance(settings, dict) else None
    if not isinstance(hooks, dict) or not all(isinstance(v, list) for v in hooks.values()):
        return None, "not the shape of a settings file"
    return settings, None


def git_hooks_dir(cwd):
    """The directory git runs `cwd`'s hooks from, as git itself answers it -- which
    is what follows a worktree to its common directory -- or None outside a
    repository. The GIT_* variables are stripped: a pre-push hook's own GIT_DIR
    would otherwise resolve `cwd` to the repository that is pushing, and route
    would then rewrite or delete that repository's hook."""
    import planprobes
    code, out, _ = planprobes.clean_git_run(["rev-parse", "--git-path", "hooks"], cwd)
    if code != 0:
        return None
    return os.path.join(cwd, out.strip())


def own_hook_file(path):
    """`(exists, ours, text)` for a git hook file."""
    if not os.path.lexists(path):
        return False, False, ""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except (IOError, OSError):
        return True, False, ""
    return True, OWN_MARKER in text.splitlines(), text


def is_routed(cwd, event):
    """Whether `event` already fires a `plans gate` for `cwd`: an own settings
    group under its hook name with its matcher and its event, or an own git hook
    file. Which tree the entry names does not matter here -- only whether the
    event reaches a gate at all; making it name this tree is `route`'s job."""
    kind, name, matcher = destination(event)
    if kind == "git":
        hooks = git_hooks_dir(cwd)
        return hooks is not None and own_hook_file(os.path.join(hooks, name))[1]
    settings, error = load_settings(settings_path(cwd))
    if error:
        return False
    return any(own_group(group) and group.get("matcher") == matcher
               and gate_event(group["hooks"][0]["command"]) == event
               for group in settings.get("hooks", {}).get(name, []))


def unrouted(plans):
    """Drift lines for each active plan's checks whose event no hook fires yet.
    Read-only. `manual` needs no route, and a check with an unknown event or no
    `cwd:` is `validate`'s to report, not this."""
    out = []
    for plan in sorted(plans.values(), key=lambda p: p["plan"]):
        here = plan_dir(plan)
        if plan.get("status") not in ACTIVE or not here:
            continue
        seen = []
        for value in plan.get("check", []):
            event = parse_check(value)[0]
            if destination(event) is None or event in seen:
                continue
            seen.append(event)
            if not is_routed(os.path.realpath(here), event):
                out.append("  unrouted check: {} -> {} (run plans route)".format(
                    plan["file"], event))
    return out


def say(verb, what):
    print("  {:<14} {}".format(verb, what))


def keep_copy(path):
    """The one-time `.before-plans-route` copy of a file about to change: the
    state before route first touched it, so never overwritten afterwards."""
    if os.path.exists(path) and not os.path.exists(path + BACKUP_SUFFIX):
        shutil.copy2(path, path + BACKUP_SUFFIX)
        say("kept a copy", path + BACKUP_SUFFIX)


def write_file(path, text, mode=None):
    """`text` into `path` through a temp file and a rename, so a reader never
    sees half a file. The file keeps its mode unless `mode` is given."""
    temp = path + ".plans-route.tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        handle.write(text)
    if mode is not None:
        os.chmod(temp, mode)
    elif os.path.exists(path):
        shutil.copymode(path, temp)
    os.replace(temp, path)


def route_settings(cwd, events, tree):
    """Reconcile route's own groups in `cwd`'s settings file to `events`; True
    unless the file had to be refused. Every other key, group and their order
    are left exactly as they were."""
    path = settings_path(cwd)
    if os.path.exists(path):
        settings, error = load_settings(path)
        if error:
            if events:
                sys.stderr.write("{}: {}, left alone\n".format(path, error))
                return False
            # Nothing is declared here, so the most route could do is remove a
            # stale entry -- which runs no checks and blocks nothing -- and it
            # cannot see one in a file it cannot read.
            return True
    elif events:
        settings = collections.OrderedDict()
    else:
        return True

    # What route created, it may take away again: a hook list that removing its
    # groups leaves empty goes too, unless it was there before route first
    # changed this file -- which is what the one-time copy holds. No copy means
    # route has never changed a file that existed, so whatever it finds was its.
    before_hooks = None
    if os.path.exists(path + BACKUP_SUFFIX):
        before, _ = load_settings(path + BACKUP_SUFFIX)
        # A copy that no longer reads is no evidence either way; assume it all
        # was there and take nothing away but route's own groups.
        before_hooks = (before if before is not None else settings).get("hooks")

    hooks = settings.get("hooks")
    names = list(hooks) if hooks else []
    for event in events:
        name = destination(event)[1]
        if name not in names:
            names.append(name)

    changed = False
    for name in names:
        groups = hooks.get(name, []) if hooks else []
        wanted = [event for event in events if destination(event)[1] == name]
        placed, kept = [], []
        for group in groups:
            if not own_group(group):
                kept.append(group)
                continue
            event = gate_event(group["hooks"][0]["command"])
            what = "{} in {}".format(event or name, path)
            if event in wanted and event not in placed:
                placed.append(event)
                want = wanted_group(event, tree, cwd)
                if group == want:
                    say("already", what)
                else:
                    say("removed", what)
                    say("added", what)
                    changed = True
                kept.append(want)
            else:
                say("removed", what)
                changed = True
        for event in wanted:
            if event not in placed:
                say("added", "{} in {}".format(event, path))
                kept.append(wanted_group(event, tree, cwd))
                changed = True
        if kept == groups:
            continue
        if hooks is None:
            hooks = settings["hooks"] = collections.OrderedDict()
        if kept or (before_hooks is not None and name in before_hooks):
            hooks[name] = kept
        else:
            hooks.pop(name, None)
    if hooks is not None and not hooks and before_hooks is None:
        del settings["hooks"]

    if not changed:
        return True
    keep_copy(path)
    if not os.path.isdir(os.path.dirname(path)):
        os.makedirs(os.path.dirname(path))
    write_file(path, json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
    return True


def route_git(cwd, event, declared, tree):
    """Reconcile route's git hook for `event` in `cwd`'s repository; True unless
    something had to be refused. A hook file route did not write is never
    changed."""
    name = destination(event)[1]
    hooks = git_hooks_dir(cwd)
    if hooks is None:
        if declared:
            sys.stderr.write("not a git repository, {} not routed: {}\n".format(event, cwd))
        return not declared
    path = os.path.join(hooks, name)
    exists, ours, text = own_hook_file(path)
    if exists and not ours:
        if declared:
            sys.stderr.write("{} exists and is not ours: {}\n".format(name, path))
        return not declared
    what = "{} in {}".format(event, path)
    if not declared:
        if exists:
            say("removed", what)
            keep_copy(path)
            os.remove(path)
        return True
    want = git_script(event, tree, cwd)
    if exists and text == want and os.access(path, os.X_OK):
        say("already", what)
        return True
    if exists:
        say("removed", what)
    say("added", what)
    keep_copy(path)
    if not os.path.isdir(hooks):
        os.makedirs(hooks)
    write_file(path, want, mode=0o755)
    return True


def route(plans, plans_dir):
    """Wire every declared event into the hook that fires it, and return the
    exit code: 0, or 1 when something was refused.

    Plans of every status count -- a `done` plan's routed event runs nothing
    through the gate, and routing it keeps routes from coming and going as
    statuses change. Every plan's `cwd:` is visited, not only those declaring a
    check, because a directory whose last check was taken away is exactly where
    route's own entries must be removed. A tree that declares nothing therefore
    writes nothing: there is nothing to add, and nothing of route's to take away."""
    tree = os.path.realpath(os.path.expanduser(plans_dir))
    dirs = {}
    for plan in tree_order(plans):
        here = plan_dir(plan)
        if not here:
            continue
        events = dirs.setdefault(os.path.realpath(here), [])
        for value in plan.get("check", []):
            event = parse_check(value)[0]
            if destination(event) is not None and event not in events:
                events.append(event)
    ok = True
    for cwd in sorted(dirs):
        events = dirs[cwd]
        if not os.path.isdir(cwd):
            if events:
                sys.stderr.write("no such directory, not routed: {}\n".format(cwd))
                ok = False
            continue
        ok = route_settings(
            cwd, [e for e in events if destination(e)[0] == "settings"], tree) and ok
        for event in sorted(GIT_HOOKS):
            ok = route_git(cwd, event, event in events, tree) and ok
    sys.stdout.flush()
    return 0 if ok else 1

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
drift, and `gate`, which `plans gate <event>` runs to answer GO or NO-GO.

A separate module, not more of `plantree`, for the reason `plandoctor` is one:
`plantree.check` imports it only when some loaded plan carries a rule key, so a
tree that declares none pays nothing and reads exactly as it did before rules
existed.
"""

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
        cwd = os.path.expanduser(plan["cwd"]) if plan.get("cwd") else ""
        if checks and not cwd:
            out.append("  check without cwd: {}".format(name))
        for value in checks:
            event, command = parse_check(value)
            if not known_event(event):
                out.append("  unknown check event: {} -> {}".format(name, event))
            if not command:
                out.append("  check without command: {} -> {}".format(name, event))
                continue
            word = first_word(command)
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
    return os.path.expanduser(plan["cwd"]) if plan.get("cwd") else ""


def run_check(command, cwd, timeout, stdin_bytes):
    """`(ok, lines)`: whether `command` passed, and what to say when it did not.

    `/bin/sh -c` in `cwd`, with `stdin_bytes` as its stdin and stdout and stderr
    merged. Its own session, so a timeout kills the whole process group: killing
    only the shell would leave a child such as `sleep` holding the output pipe
    open, and reading that pipe to its end would then wait out the child after
    all. Anything that keeps the check from answering -- a missing directory, a
    missing executable (the shell's 127), a timeout -- is a failure."""
    if not cwd:
        return False, ["no cwd: to run in"]
    try:
        proc = subprocess.Popen(command, shell=True, cwd=cwd, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                start_new_session=True)
    except OSError as exc:
        return False, [str(exc)]
    try:
        output, _ = proc.communicate(stdin_bytes, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        output, _ = proc.communicate()
        return False, ["timed out after {:g}s".format(timeout)] + first_lines(output)
    if proc.returncode != 0:
        return False, first_lines(output)
    return True, []


def first_lines(output):
    """The first `OUTPUT_LINES` non-empty lines of a check's output, as text."""
    text = output.decode("utf-8", errors="replace")
    return [line.rstrip() for line in text.splitlines() if line.strip()][:OUTPUT_LINES]


def gate(plans, event, cwd, timeout, stdin_bytes):
    """Run every active plan's `check:` for `event` and return the exit code.

    `event` matches a check's event exactly -- `PreToolUse:Bash` is not
    `PreToolUse:Agent`, and nothing is a pattern. With `cwd`, only plans whose own
    `cwd:` is that directory (compared by realpath) take part, which is how a
    project's hook asks about its own rules alone. Checks run in tree order, then
    declaration order within a plan, each handed the same `stdin_bytes`, and every
    one runs even after a failure, so one report names every failure.

    `GO <plan> <command>` goes to stdout; `NO-GO <plan> <command>`, followed by
    up to `OUTPUT_LINES` lines of why, goes to stderr, which is what Claude Code
    shows on a blocking exit. 2 when anything was NO-GO, else 0 -- including when
    nothing matched, which is what keeps a tree without rules exactly as it was."""
    want = os.path.realpath(os.path.expanduser(cwd)) if cwd else None
    failed = False
    for plan in tree_order(plans):
        if plan.get("status") not in ACTIVE:
            continue
        here = plan_dir(plan)
        if want is not None and (not here or os.path.realpath(here) != want):
            continue
        for value in plan.get("check", []):
            check_event, command = parse_check(value)
            if check_event != event:
                continue
            ok, lines = run_check(command, here, timeout, stdin_bytes)
            if ok:
                sys.stdout.write("GO {} {}\n".format(plan["plan"], command))
                sys.stdout.flush()
            else:
                failed = True
                sys.stderr.write("NO-GO {} {}\n".format(plan["plan"], command))
                for line in lines:
                    sys.stderr.write("  " + line + "\n")
                sys.stderr.flush()
    return 2 if failed else 0

"""Rules a plan carries as code: the `check:` and `prose_only:` frontmatter keys.

A rule written as prose in a plan body is a rule an agent has to read and then
remember, and the incidents that started this module are what happens when it
does not. So a rule exists for the tooling only in typed form, and nothing here
reads a plan's body, title or note -- no keyword, no pattern, no "looks like a
rule". What is not declared is not a rule.

    check:        `<event> <command...>` -- enforced by running the command
    prose_only:   `<why it cannot be coded> -- <the rule>`

`plantree.parse_frontmatter` collects both as lists of strings; this module gives
them meaning. For now that is the event vocabulary and the validation `plans
check` reports as drift.

A separate module, not more of `plantree`, for the reason `plandoctor` is one:
`plantree.check` imports it only when some loaded plan carries a rule key, so a
tree that declares none pays nothing and reads exactly as it did before rules
existed.
"""

import os
import shlex
import shutil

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

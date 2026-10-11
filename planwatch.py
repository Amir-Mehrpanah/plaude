"""The project event watch: the `watch:` list key and the kind table it declares.

This first piece holds only what the later commands (`plans event`, `plans
wait`, `plans watch`) all read: parsing and validating `watch:` items, resolving
which event kinds wake a waiter, and where a project's events file lives. It
reads typed fields only -- never prose.

A `watch:` item's first word is its verb:

    wake <KIND>     a kind that wakes `plans wait`
    quiet <KIND>    a kind that is recorded but does not wake
    gate <event>    the watch samples `plans gate <event>` and emits GATE_CHANGE

The key may sit on any node of the project and counts at every status.
"""

import fcntl
import os
import re
import time

import plantree

VERBS = ("wake", "quiet", "gate")
KIND = re.compile(r"^[A-Z][A-Z0-9_]*$")

# The kinds plaude observes itself, with whether each wakes by default. A
# `wake` / `quiet` item on one only changes its filter.
BUILTIN = (
    ("GATE_CHANGE", True),
    ("MAIN_MOVED", True),
    ("WATCH_START", False),
    ("WATCH_STOP", False),
)

STATE_DIR = ".plaude"
EVENTS_FILE = "events"


def parse_item(value):
    """`(verb, arg)` from one `watch:` item: its first whitespace-separated word
    and the rest, verbatim. Either may come back empty; `validate` reports it."""
    parts = value.split(None, 1)
    verb = parts[0] if parts else ""
    arg = parts[1].strip() if len(parts) > 1 else ""
    return verb, arg


def items(plan):
    """`(verb, arg)` for each of a plan's `watch:` items, in declaration order."""
    return [parse_item(value) for value in plan.get("watch", [])]


def declared_checks(plans):
    """The events some plan in the tree declares a `check:` for, at any status."""
    import planrules
    events = set()
    for plan in plans.values():
        for value in plan.get("check", []):
            events.add(planrules.parse_check(value)[0])
    return events


def validate(plans):
    """Drift lines for every malformed `watch:` item, in plan-id order and,
    within a plan, in declaration order; then the tree-wide ones. Stable
    wording: the tests assert it."""
    import planrules
    out = []
    checked = declared_checks(plans)
    asked = set()
    sides = {}
    for plan in sorted(plans.values(), key=lambda p: p["plan"]):
        name = plan["file"]
        for verb, arg in items(plan):
            if verb not in VERBS:
                out.append("  unknown watch verb: {} -> {}".format(name, verb))
            elif not arg:
                out.append("  watch item without argument: {} -> {}".format(name, verb))
            elif verb == "gate":
                if not planrules.known_event(arg):
                    out.append("  unknown watch gate event: {} -> {}".format(name, arg))
                elif arg not in checked and arg not in asked:
                    out.append("  watch gate event has no check: {}".format(arg))
                    asked.add(arg)
            elif not KIND.match(arg):
                out.append("  bad event kind: {} -> {}".format(name, arg))
            else:
                files = sides.setdefault(arg, {}).setdefault(verb, [])
                if name not in files:
                    files.append(name)
    for kind in sorted(sides):
        if "wake" in sides[kind] and "quiet" in sides[kind]:
            out.append("  watch kind both wake and quiet: {} ({}, {})".format(
                kind, sides[kind]["wake"][0], sides[kind]["quiet"][0]))
    return out


def kinds(plans):
    """`{KIND: wakes}`: the built-ins merged with the tree's `wake` / `quiet`
    declarations. Malformed items are skipped (`validate` reports them). A kind
    declared both ways wakes, so a conflict errs toward being heard."""
    table = dict(BUILTIN)
    declared = {}
    for plan in sorted(plans.values(), key=lambda p: p["plan"]):
        for verb, arg in items(plan):
            if verb in ("wake", "quiet") and KIND.match(arg):
                declared[arg] = declared.get(arg, False) or verb == "wake"
    table.update(declared)
    return table


def gate_events(plans):
    """The events of every well-formed `gate <event>` item, in tree order and
    deduplicated."""
    import planrules
    out = []
    for plan in planrules.tree_order(plans):
        for verb, arg in items(plan):
            if verb == "gate" and planrules.known_event(arg) and arg not in out:
                out.append(arg)
    return out


def project_of(plans, named):
    """The project a command acts on: `named` (`--project`) when given, else the
    one project every loaded plan shares, else None -- callers refuse."""
    if named:
        return named
    found = {plan.get("project") or "" for plan in plans.values()}
    if len(found) == 1 and "" not in found:
        return found.pop()
    return None


def state_dir(plans_dir, project):
    """`<project dir>/.plaude`, next to `band.json`."""
    return os.path.join(plantree.project_dir(plans_dir, project), STATE_DIR)


def events_path(plans_dir, project):
    return os.path.join(state_dir(plans_dir, project), EVENTS_FILE)


# ---------------------------------------------------------------------------
# The events file: `plans event` writes it, `plans wait` reads it.

POLL = 0.5
WAIT_TIMEOUT = 540.0


def format_line(when, kind, detail):
    """One event line, without its newline: `<UTC ISO time> KIND detail`. The
    only place the format is written; `line_kind` is its only reader."""
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", when)
    return "{} {} {}".format(stamp, kind, detail).rstrip(" ")


def line_kind(line):
    """The KIND of an event line: its second space-separated field."""
    fields = line.split(" ", 2)
    return fields[1] if len(fields) > 1 else ""


def count_lines(data):
    """Newline-terminated lines in `data`; a half-written tail is not one."""
    return data.count(b"\n")


def refusal(plans, project, kind):
    """Why `plans event` must refuse this KIND in this project, or None."""
    if project is None:
        return "cannot tell which project: pass --project"
    if not KIND.match(kind or ""):
        return "bad event kind: {!r}".format(kind)
    if kind in dict(BUILTIN):
        return "{} is a built-in kind that only the watch may write".format(kind)
    if kind not in kinds(plans):
        return "undeclared event kind: {} (declare `wake {}` or `quiet {}` in a watch: key)".format(
            kind, kind, kind)
    return None


def append(path, line):
    """Append `line` and a newline to the events file, returning its line
    number. One `os.write` on an O_APPEND fd under an exclusive flock, so
    concurrent writers give whole lines and each learns its own number."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        with open(path, "rb") as handle:
            before = count_lines(handle.read())
        os.write(fd, (line + "\n").encode("utf-8"))
        return before + 1
    finally:
        os.close(fd)


def event(plans, plans_dir, project, kind, detail):
    """`plans event`: write one line, print its number; exit code."""
    project = project_of(plans, project)
    why = refusal(plans, project, kind)
    if why is None and "\n" in detail:
        why = "event detail must be one line"
    if why:
        plantree.refuse(why)
    number = append(events_path(plans_dir, project),
                    format_line(time.gmtime(), kind, detail))
    print(number)
    return 0


def read_lines(path):
    """The file's complete lines, as text; a missing file is none."""
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except FileNotFoundError:
        return []
    return data[:data.rfind(b"\n") + 1].decode("utf-8", "replace").splitlines()


def wait(plans, plans_dir, project, after, timeout):
    """`plans wait --after N`: the first line past N whose KIND wakes. Prints
    `<lineno> <line>` and returns 0; on timeout prints `TIMEOUT <last line
    scanned>` and returns 1. Refuses (2) an N past the end of the file."""
    project = project_of(plans, project)
    if project is None:
        plantree.refuse("cannot tell which project: pass --project")
    if after < 0:
        plantree.refuse("--after must be an integer >= 0")
    path = events_path(plans_dir, project)
    table = kinds(plans)
    lines = read_lines(path)
    if after > len(lines):
        plantree.refuse("--after {} is past the end of the events file ({} lines)".format(
            after, len(lines)))
    deadline = time.monotonic() + timeout
    scanned = after
    while True:
        for number in range(scanned + 1, len(lines) + 1):
            line = lines[number - 1]
            if table.get(line_kind(line), False):
                print("{} {}".format(number, line))
                return 0
        scanned = max(scanned, len(lines))
        left = deadline - time.monotonic()
        if left <= 0:
            print("TIMEOUT {}".format(scanned))
            return 1
        time.sleep(min(POLL, left))
        lines = read_lines(path)

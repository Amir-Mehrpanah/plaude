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


def wait(plans, plans_dir, project, after, timeout, start_watch=True):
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
    if start_watch:
        ensure(plans_dir, project)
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


# ---------------------------------------------------------------------------
# The watch: one per project, held by a lock, stopped by an idle lifetime.

LOCK_FILE = "watch.lock"
KEEPALIVE_FILE = "watch.keepalive"
STATE_FILE = "watch.json"
LOG_FILE = "watch.log"
INTERVAL = 15.0
LIFETIME = 3600.0
GATE_TIMEOUT = 20.0  # per check, as `plans gate` defaults
SLICE = 0.1


def state_path(plans_dir, project, name):
    return os.path.join(state_dir(plans_dir, project), name)


def touch(path):
    """Create `path` if missing and set its mtime to now."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "ab"):
        pass
    os.utime(path, None)


def try_lock(path):
    """The lock file's fd with LOCK_EX held, or None when another process holds
    it. The caller owns (and closes) the fd; closing it releases the lock."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (IOError, OSError):
        os.close(fd)
        return None
    return fd


def lock_held(path):
    """Whether some process holds the watch lock right now."""
    fd = try_lock(path)
    if fd is None:
        return True
    os.close(fd)
    return False


def lock_pid(path, patience=5.0):
    """The pid written inside the lock file, waiting briefly for a watch that
    has taken the lock but not yet written it; None if none appears."""
    deadline = time.monotonic() + patience
    while True:
        try:
            with open(path) as handle:
                text = handle.read().strip()
        except IOError:
            text = ""
        if text.isdigit():
            return int(text)
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.02)


def status_line(plans_dir, project):
    pid = lock_pid(state_path(plans_dir, project, LOCK_FILE))
    path = events_path(plans_dir, project)
    try:
        with open(path, "rb") as handle:
            count = count_lines(handle.read())
    except IOError:
        count = 0
    return "watch {} {} line {}".format(pid if pid is not None else "?", path, count)


def ensure(plans_dir, project, interval=None, lifetime=None, timeout=None):
    """`plans watch --ensure`: touch the keepalive, start a watch unless the lock
    is held, and return the status line. Two concurrent calls may both spawn; the
    loser of the `--run` lock exits at once. Waits up to 5 s until the child holds
    the lock or has exited, so a `--stop` after this call finds the watch."""
    import subprocess
    import sys
    touch(state_path(plans_dir, project, KEEPALIVE_FILE))
    lock = state_path(plans_dir, project, LOCK_FILE)
    if not lock_held(lock):
        command = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                "plantree.py"),
                   "--plans-dir", plans_dir, "--project", project, "watch", "--run"]
        if interval is not None:
            command += ["--interval", str(interval)]
        if lifetime is not None:
            command += ["--lifetime", str(lifetime)]
        if timeout is not None:
            command += ["--timeout", str(timeout)]
        with open(state_path(plans_dir, project, LOG_FILE), "ab") as log:
            # detached, it outlives its starter: no session-only variable goes with it
            child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                     start_new_session=True, close_fds=True,
                                     env=plantree.detached_env())
        deadline = time.monotonic() + 5.0
        while (child.poll() is None and lock_pid(lock, patience=0) != child.pid
               and time.monotonic() < deadline):
            time.sleep(0.02)
    return status_line(plans_dir, project)


def stop(plans_dir, project):
    """`plans watch --stop`: SIGTERM the pid the lock names and wait up to 5 s
    for the lock to free."""
    import signal
    lock = state_path(plans_dir, project, LOCK_FILE)
    if not lock_held(lock):
        return "no watch is running"
    pid = lock_pid(lock)
    if pid is None:
        return "watch holds the lock but wrote no pid"
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass
    deadline = time.monotonic() + 5.0
    while lock_held(lock):
        if time.monotonic() >= deadline:
            return "watch {} did not stop within 5 s".format(pid)
        time.sleep(0.02)
    return "stopped watch {}".format(pid)


def read_state(path):
    import json
    try:
        with open(path) as handle:
            data = json.load(handle)
    except (IOError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_state(path, data):
    """Temp file then rename, so a reader never sees half a file."""
    import json
    tmp = path + ".tmp"
    with open(tmp, "w") as handle:
        json.dump(data, handle, sort_keys=True)
    os.replace(tmp, path)


def git(cwd, *args):
    """Stripped stdout of `git -C cwd args`, or None after logging a failure."""
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    try:
        result = subprocess.run(["git", "-C", cwd] + list(args), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                universal_newlines=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as error:
        sys.stderr.write("git {} in {}: {}\n".format(" ".join(args), cwd, error))
        return None
    if result.returncode != 0:
        sys.stderr.write("git {} in {}: {}\n".format(
            " ".join(args), cwd, result.stderr.strip()))
        return None
    return result.stdout.strip()


def active_cwds(plans):
    """The distinct `cwd:` directories of the project's active plans."""
    import planrules
    out = []
    for plan in planrules.tree_order(plans):
        if plan.get("status") in planrules.ACTIVE and plan.get("cwd"):
            import plantree
            cwd = plantree.plan_cwd(plan)
            if not cwd:
                continue
            if cwd not in out:
                out.append(cwd)
    return out


def sample_main(plans, events, state, baseline_only=False):
    """Append one MAIN_MOVED per git toplevel whose checked-out HEAD differs from
    the baseline in `state`, and update it. A first sighting only baselines.
    With `baseline_only` nothing is reported and only first sightings are
    recorded: `run` takes it before WATCH_START, so a commit after that line is
    never a first sighting. Returns whether `state` changed."""
    seen = state.setdefault("main", {})
    changed = False
    tops = []
    for cwd in active_cwds(plans):
        top = git(cwd, "rev-parse", "--show-toplevel")
        if top and top not in tops:
            tops.append(top)
    for top in tops:
        head = git(top, "rev-parse", "HEAD")
        if head is None:
            continue
        old = seen.get(top)
        if old == head or (baseline_only and old is not None):
            continue
        if old is not None:
            subject = git(top, "log", "-1", "--format=%s", head) or ""
            detail = "{} {} -> {} {}".format(top, old[:7], head[:7], subject).rstrip(" ")
            append(events, format_line(time.gmtime(), "MAIN_MOVED", detail.replace("\n", " ")))
        seen[top] = head
        changed = True
    return changed


def gate_verdict(plans_dir, event, timeout):
    """`(verdict, reasons)` for one `plans gate <event>` run as a subprocess with
    empty stdin: exit 0 is GO, anything else NO-GO. The reasons are the
    `GATES NO-GO: ...` line's text, else the first `NO-GO` stderr line, else
    `gate exited <code>`."""
    import subprocess
    import sys
    command = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                            "plantree.py"),
               "gate", event, "--plans-dir", plans_dir, "--timeout", str(timeout)]
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, universal_newlines=True,
                                errors="replace", timeout=max(60.0, 10 * timeout))
    except subprocess.TimeoutExpired:
        return "NO-GO", "plans gate {} did not answer".format(event)
    except OSError as error:
        return "NO-GO", "plans gate {} did not run: {}".format(event, error)
    if result.returncode == 0:
        return "GO", ""
    lines = [line.strip() for line in result.stderr.splitlines()]
    for line in lines:
        if line.startswith("GATES NO-GO:"):
            return "NO-GO", line[len("GATES NO-GO:"):].strip()
    for line in lines:
        if line.startswith("NO-GO"):
            return "NO-GO", line
    return "NO-GO", "gate exited {}".format(result.returncode)


def sample_gates(plans, plans_dir, events, state, timeout, announced):
    """Append `GATE_CHANGE <event> GO|NO-GO <reasons>` for each declared gate event
    whose verdict differs from the one in `state`, and update it. An event not yet
    in `announced` (this watch's first sample of it) is emitted regardless, so a
    waiter learns the current state. Returns whether `state` changed."""
    seen = state.setdefault("gates", {})
    changed = False
    for event in gate_events(plans):
        verdict, reasons = gate_verdict(plans_dir, event, timeout)
        first = event not in announced
        announced.add(event)
        if seen.get(event) == verdict and not first:
            continue
        detail = "{} {}".format(event, verdict)
        if reasons:
            detail += " " + " ".join(reasons.split())
        append(events, format_line(time.gmtime(), "GATE_CHANGE", detail))
        if seen.get(event) != verdict:
            seen[event] = verdict
            changed = True
    return changed


def run(plans_dir, project, interval, lifetime, timeout=GATE_TIMEOUT):
    """`plans watch --run`: take the lock or exit 0; sample every `interval`
    seconds; stop when the keepalive is `lifetime` old or on SIGTERM."""
    import signal
    import sys
    lock = try_lock(state_path(plans_dir, project, LOCK_FILE))
    if lock is None:
        return 0
    pid = os.getpid()
    os.ftruncate(lock, 0)
    os.write(lock, "{}\n".format(pid).encode())
    events = events_path(plans_dir, project)
    keepalive = state_path(plans_dir, project, KEEPALIVE_FILE)
    state_file = state_path(plans_dir, project, STATE_FILE)
    if not os.path.exists(keepalive):
        touch(keepalive)
    stopping = []
    announced = set()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stopping.append("SIGTERM"))

    def idle():
        try:
            return os.path.getmtime(keepalive) + lifetime <= time.time()
        except OSError:
            return True

    why = None
    # Baseline BEFORE announcing the start: a waiter takes the WATCH_START line as
    # its --after, and a commit between that line and a first sample that only
    # baselined would be lost. Gates need none: a gate's first sample is always
    # emitted. A restart keeps its stored baseline, so a move while stopped is
    # still reported by the first loop sample.
    try:
        state = read_state(state_file)
        if sample_main(plantree.load(plans_dir)[0], events, state, baseline_only=True):
            write_state(state_file, state)
    except Exception as error:
        sys.stderr.write("watch baseline failed: {!r}\n".format(error))
        sys.stderr.flush()
    append(events, format_line(time.gmtime(), "WATCH_START", str(pid)))
    if stopping:  # during the baseline: no sample first
        why = stopping[0]
    try:
        while why is None:
            try:
                plans = plantree.load(plans_dir)[0]
                state = read_state(state_file)
                moved = sample_main(plans, events, state)
                moved = sample_gates(plans, plans_dir, events, state, timeout,
                                     announced) or moved
                if moved:
                    write_state(state_file, state)
            except Exception as error:  # a bad sample is logged, never fatal
                sys.stderr.write("watch sample failed: {!r}\n".format(error))
                sys.stderr.flush()
            deadline = time.monotonic() + interval
            while why is None:
                if stopping:
                    why = stopping[0]
                elif idle():
                    why = "idle"
                elif time.monotonic() >= deadline:
                    break
                else:
                    time.sleep(min(SLICE, max(deadline - time.monotonic(), 0)))
    finally:
        append(events, format_line(time.gmtime(), "WATCH_STOP",
                                   "{} {}".format(pid, why or "error")))
        os.close(lock)
    return 0


def watch(plans, plans_dir, project, mode, interval, lifetime, timeout=None):
    """`plans watch --ensure | --run | --stop`; exit code."""
    project = project_of(plans, project)
    if project is None:
        plantree.refuse("cannot tell which project: pass --project")
    if mode == "ensure":
        print(ensure(plans_dir, project, interval, lifetime, timeout))
        return 0
    if mode == "stop":
        print(stop(plans_dir, project))
        return 0
    return run(plans_dir, project,
               INTERVAL if interval is None else interval,
               LIFETIME if lifetime is None else lifetime,
               GATE_TIMEOUT if timeout is None else timeout)

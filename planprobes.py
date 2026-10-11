"""Gate probes for `plans gate` checks: `plans probe <name> [args]`.

Output contract: line 1 on stdout is a reason that reads on its own; exit 0 is
GO and any other code is NO-GO. The reason is printed on GO too.

    plans probe quota --max PCT [--max-age SECS] --if-unknown go|no-go
    plans probe hold --for SECS [--no-go-after SECS] -- <command...>

stdlib-only, and it must not import `plantui` (curses)."""

import argparse
import glob
import json
import hashlib
import os
import shlex
import subprocess
import sys
import time

import plantree


def read_stdin_session():
    """The hook's `session_id`, or None: empty, non-JSON or id-less stdin is fine."""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return None
        data = json.loads(sys.stdin.read() or "null")
    except (ValueError, OSError):
        return None
    sid = data.get("session_id") if isinstance(data, dict) else None
    return sid if isinstance(sid, str) and sid else None


def seven_day_used(path):
    """`rate_limits.seven_day.used_percentage` of one statusline file, or None
    when the file is unreadable, malformed or lacks the field."""
    try:
        with open(path) as fh:
            used = json.load(fh)["rate_limits"]["seven_day"]["used_percentage"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if isinstance(used, bool) or not isinstance(used, (int, float)):
        return None
    return used


def read_quota(sid, max_age, now=None):
    """(used %, None) from the session's own fresh file, else the freshest fresh
    file with a reading; (None, age of the freshest file or None) when unknown."""
    now = time.time() if now is None else now
    directory = os.path.join(plantree.claude_dir(), "statusline")
    files = []
    for path in glob.glob(os.path.join(directory, "*.json")):
        try:
            files.append((now - os.stat(path).st_mtime, path))
        except OSError:
            continue
    files.sort()
    own = os.path.join(directory, "%s.json" % sid) if sid else None
    ordered = [f for f in files if f[1] == own] + [f for f in files if f[1] != own]
    for age, path in ordered:
        if age >= max_age:
            continue
        used = seven_day_used(path)
        if used is not None:
            return used, None
    return None, (files[0][0] if files else None)


def quota(argv):
    parser = argparse.ArgumentParser(prog="plans probe quota")
    parser.add_argument("--max", type=float, required=True, dest="max_pct",
                        help="highest 7d used %% that is still GO")
    parser.add_argument("--max-age", type=float, default=300,
                        help="seconds a reading may be old (default 300)")
    parser.add_argument("--if-unknown", required=True, choices=("go", "no-go"),
                        help="verdict when no reading is fresh")
    args = parser.parse_args(argv)
    used, age = read_quota(read_stdin_session(), args.max_age)
    if used is None:
        if age is None:
            print("7d quota unknown (no readings)")
        else:
            print("7d quota unknown (freshest reading %ds old)" % age)
        return 0 if args.if_unknown == "go" else 1
    print("7d quota %g%% (need <=%g)" % (used, args.max_pct))
    return 0 if used <= args.max_pct else 1


# Default window for GO -> NO-GO, as a multiple of --for: 1 means the same
# window both ways. Open with the user; change only this.
NO_GO_AFTER_DEFAULT_FACTOR = 1


def now_time():
    """Time for hold; PLANS_PROBE_NOW (epoch seconds) overrides it for tests."""
    override = os.environ.get("PLANS_PROBE_NOW")
    try:
        return float(override) if override else time.time()
    except ValueError:
        return time.time()


def hold_state_path(command):
    key = "%s\0%s" % (os.path.realpath(os.getcwd()), command)
    name = hashlib.sha1(key.encode("utf-8")).hexdigest() + ".json"
    return os.path.join(plantree.claude_dir(), "gates", name)


def load_hold_state(path):
    """The saved state, or None when absent or corrupt (treated as no state)."""
    try:
        with open(path) as fh:
            state = json.load(fh)
        since = state["opposite_since"]
        if state["held"] not in ("GO", "NO-GO"):
            return None
        if since is not None and (isinstance(since, bool)
                                  or not isinstance(since, (int, float))):
            return None
        return state
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_hold_state(path, state):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = "%s.%d.tmp" % (path, os.getpid())
        with open(tmp, "w") as fh:
            json.dump(state, fh)
        os.replace(tmp, path)
    except OSError:
        pass


def hold_step(state, reading, now, window_go, window_no_go):
    """(held verdict, opposite_since, elapsed) after one reading ("GO" or
    "NO-GO"). The first reading takes effect at once; an agreeing reading clears
    a pending flip; an opposite one flips only once its unbroken run is as old
    as the window for the direction it flips to."""
    if state is None:
        return reading, None, 0
    held = state["held"]
    if reading == held:
        return held, None, 0
    since = state["opposite_since"]
    if since is None or since > now:
        since = now
    elapsed = now - since
    window = window_go if reading == "GO" else window_no_go
    if elapsed >= window:
        return reading, None, 0
    return held, since, elapsed


def hold(argv):
    if "--" not in argv:
        sys.stderr.write("usage: plans probe hold --for SECS [--no-go-after SECS]"
                         " -- <command...>\n")
        return 2
    cut = argv.index("--")
    parser = argparse.ArgumentParser(prog="plans probe hold")
    parser.add_argument("--for", type=float, required=True, dest="window",
                        help="seconds an opposite verdict must persist to flip")
    parser.add_argument("--no-go-after", type=float, default=None,
                        help="the window for GO -> NO-GO (default: --for);"
                        " 0 flips at once")
    args = parser.parse_args(argv[:cut])
    words = argv[cut + 1:]
    if not words:
        sys.stderr.write("plans probe hold: no command after --\n")
        return 2
    command = words[0] if len(words) == 1 else " ".join(shlex.quote(w) for w in words)
    window_no_go = (args.window * NO_GO_AFTER_DEFAULT_FACTOR
                    if args.no_go_after is None else args.no_go_after)
    stdin = b""
    try:
        if sys.stdin is not None and not sys.stdin.isatty():
            stdin = sys.stdin.buffer.read()
    except (OSError, ValueError):
        pass
    proc = subprocess.Popen(["/bin/sh", "-c", command], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE)
    out, _ = proc.communicate(stdin)
    lines = out.decode("utf-8", "replace").splitlines()
    line = lines[0] if lines else ""
    reading = "GO" if proc.returncode == 0 else "NO-GO"
    now = now_time()
    path = hold_state_path(command)
    held, since, elapsed = hold_step(load_hold_state(path), reading, now,
                                     args.window, window_no_go)
    save_hold_state(path, {"held": held, "opposite_since": since,
                           "last": {"verdict": reading, "line": line, "at": now}})
    if held != reading:
        window = args.window if reading == "GO" else window_no_go
        line += "%s(held %s, %s for %ds of %gs)" % (
            " " if line else "", held, reading, elapsed, window)
    if line:
        print(line)
    return 0 if held == "GO" else 1


PROBES = {"quota": quota, "hold": hold}


def main(argv):
    if not argv or argv[0] not in PROBES:
        sys.stderr.write("usage: plans probe {%s} [args]\n" % ",".join(sorted(PROBES)))
        return 2
    return PROBES[argv[0]](argv[1:])

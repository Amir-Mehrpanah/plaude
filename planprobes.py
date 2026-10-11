"""Gate probes for `plans gate` checks: `plans probe <name> [args]`.

Output contract: line 1 on stdout is a reason that reads on its own; exit 0 is
GO and any other code is NO-GO. The reason is printed on GO too.

    plans probe quota --max PCT [--max-age SECS] --if-unknown go|no-go

stdlib-only, and it must not import `plantui` (curses)."""

import argparse
import glob
import json
import os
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


PROBES = {"quota": quota}


def main(argv):
    if not argv or argv[0] not in PROBES:
        sys.stderr.write("usage: plans probe {%s} [args]\n" % ",".join(sorted(PROBES)))
        return 2
    return PROBES[argv[0]](argv[1:])

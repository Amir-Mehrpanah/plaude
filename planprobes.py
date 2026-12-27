"""Gate probes for `plans gate` checks: `plans probe <name> [args]`.

Output contract: line 1 on stdout is a reason that reads on its own; exit 0 is
GO and any other code is NO-GO. The reason is printed on GO too.

    plans probe quota --max PCT [--max-age SECS] [--if-unknown go|no-go]
    plans probe hold --for SECS [--no-go-after SECS] -- <command...>
    plans probe exempt [--agent-type NAME ...] [--resume] -- <command...>
    plans probe scope        (hook JSON on stdin, the tree in PLANS_DIR)
    plans probe spawn        (PreToolUse:Agent JSON on stdin, the tree in PLANS_DIR)
    plans probe exempt --roles   also exempts types whose every role says gate=no

stdlib-only, and it must not import `plantui` (curses)."""

import argparse
import fnmatch
import glob
import json
import hashlib
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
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


REFRESH_TIMEOUT = 10  # seconds; PLANS_PROBE_REFRESH_TIMEOUT overrides it (the tests)


def refresh_timeout():
    """REFRESH_TIMEOUT, or the positive number of seconds PLANS_PROBE_REFRESH_TIMEOUT names."""
    try:
        value = float(os.environ.get("PLANS_PROBE_REFRESH_TIMEOUT", ""))
    except ValueError:
        return REFRESH_TIMEOUT
    return value if value > 0 else REFRESH_TIMEOUT
REFRESH_CMD = ["claude", "-p", ".", "--model", "haiku", "--tools", "",
               "--system-prompt", "x", "--setting-sources", "",
               "--disable-slash-commands", "--output-format", "stream-json",
               "--verbose", "--max-turns", "1"]


def cache_path():
    return os.path.join(plantree.claude_dir(), "gates", "quota-refresh.json")


def read_cache(max_age, now):
    """The cached refresh's used %, or None when absent, corrupt or too old."""
    try:
        with open(cache_path()) as fh:
            data = json.load(fh)
        used, at = data["used_percentage"], data["at"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    for v in (used, at):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
    return used if 0 <= now - at < max_age else None


def write_cache(used, now):
    """Atomic; an unwritable cache means carry on unsaved."""
    path = cache_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = "%s.%d.tmp" % (path, os.getpid())
        with open(tmp, "w") as fh:
            json.dump({"used_percentage": used, "at": now}, fh)
        os.replace(tmp, path)
    except OSError:
        pass


def refresh():
    """(used %, None) from one trimmed `claude -p` call, else (None, why).
    Runs in a fresh temp cwd outside any project, killed after `refresh_timeout()`."""
    timeout = refresh_timeout()
    cwd = tempfile.mkdtemp()
    try:
        with open(os.devnull) as devnull:
            try:
                proc = subprocess.Popen(REFRESH_CMD, stdin=devnull, cwd=cwd,
                                        stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL,
                                        start_new_session=True)
            except OSError as exc:
                return None, "refresh could not run: %s" % exc.strerror
            try:
                out, _ = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    pass
                proc.communicate()
                return None, "refresh timed out after %gs" % timeout
    finally:
        shutil.rmtree(cwd, ignore_errors=True)
    if proc.returncode != 0:
        return None, "refresh exited %d" % proc.returncode
    util = None
    for raw in out.decode("utf-8", "replace").splitlines():
        try:
            event = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "result" and event.get("is_error"):
            return None, "refresh returned an error (logged out?)"
        if event.get("type") == "rate_limit_event" and util is None:
            try:
                util = event["rate_limit_info"]["unifiedWindows"]["seven_day"]["utilization"]
            except (KeyError, TypeError):
                util = None
    if util is None:
        return None, "refresh carried no 7d reading"
    if isinstance(util, bool) or not isinstance(util, (int, float)):
        return None, "refresh 7d value unparsable"
    return util * 100, None


def read_quota(sid, max_age, now=None):
    """(used %, source, None) or (None, None, why). Source is None for a
    statusline file, "cache" or "refreshed". Order: own fresh statusline file,
    freshest fresh statusline file, fresh cache, then a refresh."""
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
            return used, None, None
    used = read_cache(max_age, now)
    if used is not None:
        return used, "cache", None
    used, why = refresh()
    if used is None:
        return None, None, why
    write_cache(used, now)
    return used, "refreshed", None


def quota(argv):
    parser = argparse.ArgumentParser(prog="plans probe quota")
    parser.add_argument("--max", type=float, required=True, dest="max_pct",
                        help="highest 7d used %% that is still GO")
    parser.add_argument("--max-age", type=float, default=3600,
                        help="seconds a reading may be old (default 3600)")
    parser.add_argument("--if-unknown", default="no-go", choices=("go", "no-go"),
                        help="verdict when no reading is fresh and the refresh"
                        " failed (default no-go)")
    args = parser.parse_args(argv)
    used, source, why = read_quota(read_stdin_session(), args.max_age)
    if used is None:
        print("7d quota unknown (%s)" % why)
        return 0 if args.if_unknown == "go" else 1
    print("7d quota %g%% (need <=%g%s)" % (used, args.max_pct,
                                           ", " + source if source else ""))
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


def role_map():
    """(roles map, None), or (None, why) when PLANS_DIR is unset or not a
    directory or no single project can be told."""
    named = os.environ.get("PLANS_DIR")
    if not named:
        return None, "PLANS_DIR is not set"
    plans_dir = os.path.expanduser(os.path.expandvars(named))
    if not os.path.isdir(plans_dir):
        return None, "no plans directory: %s" % plans_dir
    import planroles
    plans = plantree.load(plans_dir)[0]
    project = scope_project(plans)
    if not project:
        return None, "no single project here"
    return planroles.roles(plans, project), None


def ungated_types():
    """Agent types for which every role naming the type says gate=no. An
    unreadable tree adds none: a spawn stays gated, the safe direction."""
    map_, _ = role_map()
    by_type = {}
    for role in (map_ or {}).values():
        if role["agent"]:
            by_type.setdefault(role["agent"], []).append(role["gate"])
    return sorted(t for t, gates in by_type.items() if not any(gates))


def exempt_reason(raw, agent_types, resume):
    """Why the hook JSON in `raw` is exempt, or None. Only a JSON object with a
    dict `tool_input` can be: empty or non-JSON stdin is an ordinary spawn. The
    spawned type is `tool_input.subagent_type` (never the top-level `agent_type`,
    which names the caller); a resume is a non-empty string `resumeFromRunId`."""
    try:
        data = json.loads(raw.decode("utf-8", "replace") or "null")
    except ValueError:
        return None
    tool_input = data.get("tool_input") if isinstance(data, dict) else None
    if not isinstance(tool_input, dict):
        return None
    kind = tool_input.get("subagent_type")
    if isinstance(kind, str) and kind in agent_types:
        return "agent type %s" % kind
    run = tool_input.get("resumeFromRunId")
    if resume and isinstance(run, str) and run:
        return "workflow resume of %s" % run
    return None


def exempt(argv):
    if "--" not in argv:
        sys.stderr.write("usage: plans probe exempt [--agent-type NAME ...]"
                         " [--resume] -- <command...>\n")
        return 2
    cut = argv.index("--")
    parser = argparse.ArgumentParser(prog="plans probe exempt")
    parser.add_argument("--agent-type", action="append", default=[],
                        dest="agent_types", metavar="NAME",
                        help="spawned agent type that is exempt (repeatable)")
    parser.add_argument("--resume", action="store_true",
                        help="a Workflow resume is exempt")
    parser.add_argument("--roles", action="store_true",
                        help="also exempt every agent type whose every role"
                        " says gate=no (tree from PLANS_DIR)")
    args = parser.parse_args(argv[:cut])
    if args.roles:
        args.agent_types = args.agent_types + ungated_types()
    words = argv[cut + 1:]
    if not words:
        sys.stderr.write("plans probe exempt: no command after --\n")
        return 2
    command = words[0] if len(words) == 1 else " ".join(shlex.quote(w) for w in words)
    stdin = b""
    try:
        if sys.stdin is not None and not sys.stdin.isatty():
            stdin = sys.stdin.buffer.read()
    except (OSError, ValueError):
        pass
    why = exempt_reason(stdin, args.agent_types, args.resume)
    if why:
        print("exempt: %s" % why)
        return 0
    proc = subprocess.Popen(["/bin/sh", "-c", command], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE)
    out, _ = proc.communicate(stdin)
    lines = out.decode("utf-8", "replace").splitlines()
    if lines:
        print(lines[0])
    return proc.returncode


SCOPED_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
WORKFLOW_TYPE = "workflow-subagent"


def scope_project(plans):
    """The project a scope check acts on: the one the tree holds, else the one
    whose plans declare the check's own cwd (the gate runs a check in its plan's
    `cwd:`), else None."""
    import planwatch
    project = planwatch.project_of(plans, None)
    if project:
        return project
    here = os.path.realpath(os.getcwd())
    import plantree
    found = {plan.get("project") or "" for plan in plans.values()
             if plan.get("cwd") and plantree.plan_cwd(plan) == here}
    return found.pop() if len(found) == 1 and "" not in found else None


def inside(path, directory):
    return path == directory or path.startswith(directory.rstrip(os.sep) + os.sep)


def in_scope(path, scope, cwd, plans_dir):
    """Whether the realpath `path` lies in any element of `scope`: `plans` is the
    project's plan directory, `cwd` the call's own stdin cwd, anything else a glob
    (`fnmatch` on the realpath)."""
    for part in scope:
        if part == "plans":
            if inside(path, os.path.realpath(plans_dir)):
                return True
        elif part == "cwd":
            if cwd and inside(path, cwd):
                return True
        elif fnmatch.fnmatchcase(path, part):
            return True
    return False


def scope(argv):
    """`plans probe scope`: may the role of the agent making this Edit / Write /
    MultiEdit / NotebookEdit call write to its path? Not scoped (the main session,
    another tool, no path), an unknown type and a workflow agent without an
    `agentType` are GO. Declared, so it fails closed: an unreadable tree, a missing
    `PLANS_DIR` or an unresolved project is NO-GO. With `--strict`, the last two
    are NO-GO as well (a file-tool call whose role cannot be identified)."""
    ap = argparse.ArgumentParser(prog="plans probe scope")
    ap.add_argument("--strict", action="store_true",
                    help="refuse a workflow agent without agentType and a type no role names")
    strict = ap.parse_args(argv).strict
    try:
        raw = b"" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.buffer.read()
        data = json.loads(raw.decode("utf-8", "replace") or "null")
    except (ValueError, OSError):
        data = None
    data = data if isinstance(data, dict) else {}
    tool_input = data.get("tool_input")
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    path = tool_input.get("notebook_path" if data.get("tool_name") == "NotebookEdit"
                          else "file_path")
    kind = data.get("agent_type")
    if (data.get("tool_name") not in SCOPED_TOOLS or not isinstance(path, str)
            or not path or not isinstance(kind, str) or not kind):
        print("scope: not a scoped call")
        return 0
    if kind == WORKFLOW_TYPE:
        if strict:
            print("scope: workflow agent spawned without agentType -- its role cannot "
                  "be identified, so set agentType on every agent()")
            return 1
        print("scope: workflow agent, role not identifiable")
        return 0
    named = os.environ.get("PLANS_DIR")
    if not named:
        print("scope: PLANS_DIR is not set")
        return 1
    plans_dir = os.path.expanduser(os.path.expandvars(named))
    if not os.path.isdir(plans_dir):
        print("scope: no plans directory: %s" % plans_dir)
        return 1
    import planroles
    plans = plantree.load(plans_dir)[0]
    project = scope_project(plans)
    if not project:
        print("scope: no single project here")
        return 1
    allowed, names = planroles.scope_for(planroles.roles(plans, project), kind)
    if not names:
        if strict:
            print("scope: %s has no role in this project -- add one to roles: or "
                  "spawn a role's agent type" % kind)
            return 1
        print("scope: %s has no role" % kind)
        return 0
    who = ",".join(names)
    if allowed is None:
        print("scope: %s has no edit scope" % who)
        return 0
    cwd = data.get("cwd")
    cwd = os.path.realpath(cwd) if isinstance(cwd, str) and cwd else None
    if not os.path.isabs(path):
        path = os.path.join(cwd or os.getcwd(), path)
    path = os.path.realpath(path)
    if in_scope(path, allowed, cwd, plantree.project_dir(plans_dir, project)):
        print("scope: %s may edit %s" % (who, path))
        return 0
    print("role %s may not edit %s (edit=%s)" % (who, path, ",".join(allowed) or "none"))
    return 1


def spawn(argv):
    """`plans probe spawn`: does this PreToolUse:Agent spawn ask for its role's
    model? Not a spawn, a type no role names, roles naming no model or disagreeing
    on one, and a spawn naming no model (it inherits the session's) are GO; a
    named model other than the role's is NO-GO. The agent file's own `model:` is
    not consulted. Declared, so an unreadable tree is NO-GO."""
    argparse.ArgumentParser(prog="plans probe spawn").parse_args(argv)
    try:
        raw = b"" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.buffer.read()
        data = json.loads(raw.decode("utf-8", "replace") or "null")
    except (ValueError, OSError):
        data = None
    tool_input = data.get("tool_input") if isinstance(data, dict) else None
    kind = tool_input.get("subagent_type") if isinstance(tool_input, dict) else None
    if not isinstance(kind, str) or not kind:
        print("spawn: not a typed spawn")
        return 0
    map_, why = role_map()
    if map_ is None:
        print("spawn: %s" % why)
        return 1
    named = sorted(n for n, r in map_.items() if r["agent"] == kind)
    if not named:
        print("spawn: %s has no role" % kind)
        return 0
    models = {map_[n]["model"] for n in named if map_[n]["model"]}
    if not models:
        print("spawn: %s names no model" % ",".join(named))
        return 0
    who = ",".join(n for n in named if map_[n]["model"])
    if len(models) > 1:
        print("spawn: roles %s disagree on a model" % who)
        return 0
    want = models.pop()
    asked = tool_input.get("model")
    if asked is None:
        print("spawn: %s inherits the session model" % who)
        return 0
    if asked == want:
        print("spawn: %s on %s" % (who, want))
        return 0
    print("role %s runs on %s, spawn asks %s" % (who, want, asked))
    return 1


def clean_git_run(args, cwd):
    """Run git with the GIT_* variables stripped, so a hook's own GIT_DIR never
    redirects the probe to another repository. Returns (code, stdout, stderr)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        proc = subprocess.Popen(["git"] + args, cwd=cwd, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                universal_newlines=True)
        out, err = proc.communicate()
    except OSError as exc:
        return 127, "", str(exc)
    return proc.returncode, out, err


def ignored(argv):
    """`plans probe ignored PATH...`: is every PATH git-ignored? A heuristic: it
    asks `git check-ignore`, so it covers git and tools that read .gitignore and
    nothing else. Reads no stdin. Not a git repo is GO. A relative PATH is taken
    from the toplevel. A path that does not exist yet is also tried as a directory
    (PATH/x), so `.claude/worktrees/` patterns answer before the directory exists."""
    parser = argparse.ArgumentParser(prog="plans probe ignored")
    parser.add_argument("paths", nargs="+", metavar="PATH")
    args = parser.parse_args(argv)
    code, out, err = clean_git_run(["rev-parse", "--show-toplevel"], os.getcwd())
    top = out.strip()
    if code != 0 or not top:
        print("ignored: not a git repo")
        return 0
    for path in args.paths:
        tries = [path]
        if not os.path.exists(os.path.join(top, path)):
            tries.append(path.rstrip("/") + "/x")
        verdict = 1
        for name in tries:
            code, out, err = clean_git_run(["check-ignore", "-q", "--", name], top)
            if code == 0:
                verdict = 0
                break
            if code != 1:
                print("ignored: git check-ignore failed for %s (exit %d: %s)"
                      % (path, code, err.strip() or "no message"))
                return 1
        if verdict:
            print("%s is not git-ignored in %s -- add it to .gitignore "
                  "(heuristic: covers git and tools that read .gitignore)"
                  % (path, top))
            return 1
    print("ignored: %s git-ignored" % " ".join(args.paths))
    return 0


PROBES = {"quota": quota, "hold": hold, "exempt": exempt, "scope": scope,
          "spawn": spawn, "ignored": ignored}


def main(argv):
    if not argv or argv[0] not in PROBES:
        sys.stderr.write(("no such probe: %s\n" % argv[0] if argv else "")
                         + "usage: plans probe <name> [args]\n")
        return 2
    return PROBES[argv[0]](argv[1:])

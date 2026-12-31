#!/usr/bin/env python3
"""`plans doctor` -- every external thing plaude needs, measured rather than assumed.

This is how "does it run correctly there" gets answered on a machine nobody has
tried yet. Each line says what was *found*, not just a verdict, because a bare
`ok`/`fail` column sends someone hunting: `tmux 2.7` and `no #{m:} -- <Left> will
not come back to the tree` are the same verdict and different afternoons.

Only a `FAIL` -- something plaude genuinely cannot run without -- sets the exit
status. A `warn` names what is lost and keeps going, because most of what this
checks degrades rather than breaks: no `git` costs the status line's branch, a
`$TERM` without `kUP5` costs Ctrl+arrows and leaves `K`/`J` doing the same job,
an unwritable state directory costs folds and the log and nothing else.

A separate module, not more of `plantree`, because `plans tree` runs on every
session start through the SessionStart hook and this file imports `subprocess`
and forks tmux. `plantree` imports it only when `doctor` is the command, so the
hot path weighs what it always did.
"""

import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

import plantree

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "hooks"))
import tmuxpath

OK, WARN, FAIL = "ok", "warn", "FAIL"
STYLE = {OK: "32", WARN: "33", FAIL: "1;31"}
FLOOR = (3, 10)

# Deliberately not a real session id: it is written into the status line's own
# directory, where plaude reads one file per live session, and a plausible id
# would be a ghost session in the tree until someone worked out where it came
# from. Removed again at the end of the check that writes it.
PROBE_SESSION = "plans-doctor-probe"


def capture(argv, stdin=None, timeout=15, env=None):
    """`(exit code, stdout, stderr)`, or `(None, "", reason)` when the command could
    not be run at all -- which is a different finding from a command that ran and
    said no, and the checks below tell them apart."""
    try:
        done = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, input=stdin, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, "", str(exc)
    return done.returncode, done.stdout or "", done.stderr or ""


def load_plantui():
    """`plantui`, or None. Imported lazily and allowed to fail: the status-line
    contract and `key_path_python` live there, but importing it needs `curses`, and
    the interpreter running `plans` is deliberately not required to have it."""
    try:
        import plantui
        return plantui
    except Exception:
        return None


def check_python():
    version = ".".join(str(part) for part in sys.version_info[:3])
    where = sys.executable or "?"
    if sys.version_info[:2] < FLOOR:
        return [(FAIL, "python", "{} at {} -- below the {}.{} floor".format(
            version, where, FLOOR[0], FLOOR[1]))]
    return [(OK, "python", "{} at {}".format(version, where))]


def check_entry_points():
    """Both names on `$PATH`, and whether `plaude` actually starts.

    `plaude --help` is the whole interpreter probe end to end -- the shim's
    candidate walk, the 3.10 floor and the `import curses` requirement -- so this
    asks the shim rather than reimplementing its policy here and letting the two
    drift, which is the failure the shim itself exists to prevent."""
    found = []
    for name in ("plans", "plaude"):
        path = shutil.which(name)
        if path is None:
            found.append((WARN, name, "not on $PATH -- the installer states where it puts it"))
            continue
        target = os.path.realpath(path)
        where = path if target == path else "{} -> {}".format(path, target)
        if name == "plans":
            found.append((OK, name, where))
            continue
        code, _, err = capture([path, "--help"])
        if code == 0:
            found.append((OK, name, "starts; " + where))
        else:
            first = (err.strip().splitlines() or ["no output"])[0]
            found.append((FAIL, name, "{} does not start -- {}".format(where, first)))
    return found


def check_curses():
    try:
        import curses  # noqa: F401
    except Exception as exc:
        return [(WARN, "curses", "not importable here ({}) -- `plans` is fine, `plaude` "
                                 "is not: run install.sh to choose another".format(exc))]
    return [(OK, "curses", "importable under this interpreter")]


RERUN = "run install.sh again"
WRAPPER = "~/.local/bin/plaude-python"
# The interpreter and the script in a hook command install.sh wrote (hooks/hooktable.py).
HOOK_RE = re.compile(r"(?<!\S)([^\s\-]\S*) ([~/$]\S*/(?:hooks/[\w-]+|plantree)\.py)(?=[\s;]|$)")

# Run by the hooks' interpreter: imports each script given, and every module beside the
# hooks, under a name that is not __main__, so none does its work. Prints "file: error" for
# each that fails, then parses timestamps as transcripts write them (3.10 refuses a raw Z).
IMPORT_HOOKS = """
import glob, importlib.util, os, sys
sys.dont_write_bytecode = True
sys.path[:] = [p for p in sys.path if p]
out, sys.stdout = sys.stdout, sys.stderr
scripts = set(sys.argv[1:])
for folder in {os.path.dirname(s) for s in scripts if os.path.basename(os.path.dirname(s)) == "hooks"}:
    sys.path.insert(0, folder)
    scripts.update(glob.glob(os.path.join(folder, "*.py")))
for n, path in enumerate(sorted(scripts)):
    try:
        spec = importlib.util.spec_from_file_location("plaude_doctor_%d" % n, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if os.path.basename(path) == "threads.py":
            for stamp in ("2026-01-02T03:04:05Z", "2026-01-02T03:04:05.5Z",
                          "2026-01-02T03:04:05.123456789Z", "2026-01-02T04:04:05+01:00"):
                if int(module.epoch(stamp) or 0) != 1767323045:
                    raise ValueError("cannot parse the timestamp " + stamp)
    except BaseException as exc:
        said = (str(exc).splitlines() or [""])[0]
        out.write("%s: %s: %s\\n" % (os.path.basename(path), type(exc).__name__, said))
out.write("done %d\\n" % len(scripts))
"""


def installed_hooks():
    """{interpreter: [script, ...]} as settings.json's hook commands name them."""
    found = {}
    try:
        with open(os.path.join(plantree.claude_dir(), "settings.json"),
                  encoding="utf-8") as handle:
            events = json.load(handle).get("hooks") or {}
        commands = [item.get("command") or "" for groups in events.values()
                    for group in groups for item in group.get("hooks") or ()]
    except (OSError, ValueError, AttributeError, TypeError):
        return found
    for command in commands:
        for names in HOOK_RE.findall(command):
            python, script = (os.path.expanduser(os.path.expandvars(name)) for name in names)
            base = os.path.dirname(script)
            if os.path.basename(base) == "hooks":
                base = os.path.dirname(base)
            # plaude's checkout has plantree.py; where the checkout is gone, only the wrapper tells
            if not (os.path.isfile(os.path.join(base, "plantree.py")) if os.path.isdir(base)
                    else python == os.path.expanduser(WRAPPER)):
                continue  # someone else's hook
            scripts = found.setdefault(python, [])
            if script not in scripts:
                scripts.append(script)
    return found


def probe_python(name, python, scripts=()):
    """One finding: the interpreter behind `python` and its version, or what to do. `scripts`
    are the hooks whose settings.json entries name it, unless it is the wrapper."""
    if shutil.which(python) is None:
        return (FAIL, name, "{} is missing -- {}".format(python, RERUN))
    code, out, err = capture([python, "-c", "import sys; print(sys.executable); "
                                            "print('%d.%d.%d' % sys.version_info[:3])"], stdin="")
    said = out.splitlines()
    if code != 0 or len(said) < 2:
        why = (err.strip().splitlines() or [python + " fails"])[-1]
        return (FAIL, name, why if "install.sh" in why else "{} -- {}".format(why, RERUN))
    where, version = said[-2:]
    detail = "{} -> {}, {}".format(python, where, version)
    if tuple(int(part) for part in version.split(".")[:2]) < FLOOR:
        todo = RERUN
        if scripts:
            detail = "{}{}: {}".format(os.path.basename(scripts[0]), " (and {} more)".format(
                len(scripts) - 1) if len(scripts) > 1 else "", detail)
            todo = "run install.sh, or remove that entry from settings.json if it stays"
        return (FAIL, name, "{} -- below the {}.{} floor: {}".format(detail, *FLOOR, todo))
    return (OK, name, detail)


def probe_hooks(python, scripts):
    for folder in map(os.path.dirname, scripts):
        if not os.path.isdir(folder):
            # install.sh keeps an entry that names plaude's script, whatever its folder
            return (FAIL, "hooks", "{} is gone -- remove its hooks from settings.json, then {}"
                    .format(folder, RERUN))
    code, out, err = capture([python, "-c", IMPORT_HOOKS] + scripts, stdin="", timeout=60)
    said = out.splitlines()
    if code != 0 or not said or not said[-1].startswith("done "):
        said = [(err.strip().splitlines() or ["no output"])[-1], ""]
    if len(said) > 1:
        more = len(said) - 2
        return (FAIL, "hooks", "{}{} -- update plaude (git pull), then {}".format(
            said[0], " (and {} more)".format(more) if more else "", RERUN))
    return (OK, "hooks", "all {} modules import, timestamps parse".format(said[-1].split()[1]))


def check_binding_python(ui):
    """The interpreter the tmux bindings and the installed hooks name, normally one: the
    wrapper install.sh wrote. A hook whose Python is gone or too old says nothing, so its
    modules are imported here with it."""
    hooks = installed_hooks()
    chosen = ui.key_path_python() if ui else None
    wrapper = os.path.expanduser(WRAPPER)
    found, pythons = [], list(hooks)
    if ui is None:
        found.append((WARN, "binding python", "unknown -- plantui would not import"))
    elif chosen != sys.executable:
        pythons = [chosen] + [python for python in pythons if python != chosen]
    elif wrapper not in hooks:
        found.append((WARN, "binding python", chosen + " -- no plaude-python: run install.sh"))
    for python in pythons:
        finding = (probe_python("binding python", python) if python == wrapper
                   else probe_python("hook python", python, hooks.get(python, ())))
        found.append(finding)
        if finding[0] == OK and python in hooks:
            found.append(probe_hooks(python, hooks[python]))
    if not hooks:
        found.append((WARN, "hooks", "none of plaude's in settings.json -- run install.sh"))
    return found


def check_tmux():
    """tmux, and the four features that a genuinely old one lacks.

    Probed on a throwaway server rather than inferred from the version string: a
    version number says what was shipped, not what this build does, and every one
    of these four is load-bearing enough that guessing it is how `<Left>` silently
    stops coming back to the tree."""
    path = tmuxpath.found()
    if path is None:
        return [(FAIL, "tmux", "{} is missing -- {}".format(tmuxpath.binary(), RERUN)
                 if tmuxpath.gone() else "not on $PATH -- plaude has no sessions without it")]
    code, out, _ = capture([path, "-V"])
    version = out.strip() or "unknown version"
    found = [(OK, "tmux", "{} at {}".format(version, path))]
    found += check_servers(path, version.split(" ", 1)[-1])

    socket = "plans-doctor-{}".format(os.getpid())
    base = [path, "-L", socket]
    # Two names sharing a prefix, because that is what `EXACT` exists for: the
    # question is not whether a target resolves but whether it resolves to the
    # wrong session.
    code, _, err = capture(base + ["new-session", "-d", "-s", "plansdoc-two"])
    if code != 0:
        found.append((FAIL, "tmux -L", "cannot start a server on its own socket: {}".format(
            (err.strip().splitlines() or ["no output"])[0])))
        return found
    found.append((OK, "tmux -L", "a server per tree works on this build"))
    # Asked while the server is alive, because `kill-server` leaves the socket file
    # behind and only the server knows where it put it -- `$TMUX_TMPDIR` moves the
    # directory. A doctor that litters one dead socket per run is a doctor nobody
    # runs twice.
    _, socket_path, _ = capture(base + ["display-message", "-p", "#{socket_path}"])
    socket_path = socket_path.strip()
    try:
        # `=plansdoc-two:` and not `=plansdoc-two`: a bare `=name` is not a pane
        # target on 2.7 and answers "can't find pane", which reads exactly like an
        # unsupported format and is how this check first reported a false failure
        # against a tmux that was fine. The trailing colon makes it a window target.
        # Both halves of what `plantui` writes are exercised together -- the `m:`
        # modifier and the `#{session_name}` it matches against -- because that
        # pair, not the modifier alone, is what `if-shell -F` evaluates per press.
        code, out, err = capture(base + ["display-message", "-p", "-t", "=plansdoc-two:",
                                         "#{m:plansdoc-*,#{session_name}}"])
        if code == 0 and out.strip() == "1":
            found.append((OK, "tmux #{m:}", "format match works against #{session_name}"))
        else:
            said = out.strip() or err.strip() or "nothing"
            found.append((FAIL, "tmux #{m:}", "unsupported (said {!r}) -- <Left> and <Esc> "
                                              "will not step back to the tree".format(said)))

        exact, _, _ = capture(base + ["has-session", "-t", "=plansdoc"])
        prefix, _, _ = capture(base + ["has-session", "-t", "plansdoc"])
        if exact != 0 and prefix == 0:
            found.append((OK, "tmux = targets", "exact match refuses the prefix"))
        elif exact == 0:
            found.append((FAIL, "tmux = targets", "`=name` still matched a longer session -- "
                                                  "keys would reach the wrong session"))
        else:
            found.append((WARN, "tmux = targets", "inconclusive: no session matched either way"))

        found.append(probe_pane_died(base))
    finally:
        capture(base + ["kill-server"])
        if socket_path:
            try:
                os.remove(socket_path)
            except OSError:
                pass
    return found


def check_servers(path, version):
    """Each running plaude server whose tmux is not the chosen one's version."""
    folder = os.path.join(os.environ.get("TMUX_TMPDIR") or "/tmp", "tmux-{}".format(os.getuid()))
    try:
        names = sorted(name for name in os.listdir(folder) if name.startswith("plaude"))
    except OSError:
        return []
    found = []
    for name in names:
        code, out, err = capture([path, "-S", os.path.join(folder, name), "display-message", "-p",
                                  "#{version}"], timeout=5)
        out = out.strip()
        if code != 0 and ("no server running" in err or "refused" in err or "No such file" in err):
            continue
        if not out:
            out = "a version this tmux cannot talk to"
        if out != version:
            found.append((WARN, "tmux server", "{} runs {} until it exits; the chosen one is {}"
                          .format(name, out, version)))
    return found


def probe_pane_died(base):
    """Whether a dying pane actually *runs* its `pane-died` hook.

    Asking whether `set-hook` succeeded measures the wrong thing: tmux 2.7 accepts
    `set-hook no-such-hook` with exit 0 and stores it, so this check was green on a
    build that validates nothing, while the call plaude really makes was failing on
    3.4 for an unrelated reason -- the target. Exit status could not tell those
    apart. Firing can.

    `remain-on-exit` is armed too because it is half of the mechanism and not a
    detail: without it tmux destroys the session around the dead pane and
    `pane-died` never comes at all. The pair is what `install_session_end_hook`
    writes, so the pair is what is probed, through the same `=name:` target.

    The session runs `read`, so it dies when this function says so rather than on a
    timer, and the hook writes into a directory this owns and removes.

    The hook waits for the SIGCHLD of the pane's process, and tmux 3.4 can lose that
    signal: closing the pane's terminal runs libutempter's helper, which resets SIGCHLD
    to its default while it runs. The next child of the server to exit makes tmux reap
    both, so once the pane is listed as dead one is run. It cannot run a hook that this
    tmux never would; plaude's own sessions have `plantui.close_dead_panes` for the loss.
    """
    name = "plansdochook"
    target = "=" + name + ":"
    tmp = tempfile.mkdtemp(prefix="plans-doctor-")
    fired = os.path.join(tmp, "fired")
    try:
        code, _, err = capture(base + ["new-session", "-d", "-s", name,
                                       'sh -c "read x; exit 7"'])
        if code != 0:
            return (WARN, "tmux pane-died", "could not be probed: {}".format(
                (err.strip().splitlines() or ["no output"])[0]))
        capture(base + ["set-window-option", "-t", target, "remain-on-exit", "on"])
        code, _, err = capture(base + ["set-hook", "-t", target, "pane-died",
                                       "run-shell 'echo fired > {}'".format(fired)])
        if code != 0:
            return (WARN, "tmux pane-died", "refused ({}) -- a session that ends will "
                                            "not send its clients back to the tree".format(
                                                (err.strip().splitlines() or ["no output"])[0]))
        capture(base + ["send-keys", "-t", target, "Enter"])
        deadline = time.time() + 5
        reaped = False
        while time.time() < deadline:
            if os.path.exists(fired):
                return (OK, "tmux pane-died", "armed, and a dying pane ran it")
            if not reaped:
                _, dead, _ = capture(base + ["display-message", "-p", "-t", target,
                                             "#{pane_dead}"])
                if dead.strip() == "1":
                    capture(base + ["run-shell", "true"])
                    reaped = True
            time.sleep(0.1)
        return (WARN, "tmux pane-died", "accepted but never ran on a dying pane -- a "
                                        "session that ends will not send its clients "
                                        "back to the tree")
    finally:
        capture(base + ["kill-session", "-t", "=" + name])
        shutil.rmtree(tmp, ignore_errors=True)


SCREEN_SECONDS = 20
SCREEN_TITLE = "plans doctor screen probe"


def check_screen():
    """Open plaude as a user does, in a terminal of its own: a tmux pane that attaches to
    the server plaude starts. Every server lives in a private $TMUX_TMPDIR and the tree is a
    temporary one, so what is ended here is only what was started here."""
    tmux = tmuxpath.found()
    if tmux is None:
        return [(WARN, "screen", "skipped -- no tmux")]
    plaude = shutil.which("plaude")
    if plaude is None:
        return [(WARN, "screen", "skipped -- no plaude on $PATH")]
    # /tmp: a socket path has room for about 100 characters
    tmp = tempfile.mkdtemp(prefix="plans-doctor-", dir="/tmp")
    sockets = os.path.join(tmp, "tmux-{}".format(os.getuid()))
    env = {key: value for key, value in os.environ.items()
           if key not in ("TMUX", "TMUX_PANE", "PLANS_DIR")}
    env["TMUX_TMPDIR"] = tmp
    terminal = [tmux, "-S", os.path.join(tmp, "terminal"), "-f", "/dev/null"]
    try:
        tree = os.path.join(tmp, "tree")
        os.mkdir(tree)
        with open(os.path.join(tree, "00-probe.md"), "w", encoding="utf-8") as handle:
            handle.write("---\nplan: 00-probe\nproject: probe\nstatus: live\ncwd: /\ntitle: {}\n---\n"
                         .format(SCREEN_TITLE))
        # `read` keeps the pane, and so the last words, after plaude ends
        line = "{} --plans-dir {}; echo plaude ended; read x".format(
            shlex.quote(plaude), shlex.quote(tree))
        code, _, err = capture(terminal + ["new-session", "-d", "-x", "120", "-y", "40", line],
                               env=env)
        if code != 0:
            return [(FAIL, "screen", "not checked, tmux does not start: {} -- fix tmux, then run "
                                     "plans doctor again".format(
                                         (err.strip().splitlines() or ["no output"])[0][:200]))]
        deadline, seen = time.time() + SCREEN_SECONDS, []
        while time.time() < deadline:
            _, out, _ = capture(terminal + ["capture-pane", "-p"], env=env)
            seen = [text.strip() for text in out.splitlines() if text.strip()]
            if any(SCREEN_TITLE in text for text in seen):
                return [(OK, "screen", "plaude opens")]
            if "plaude ended" in seen:
                # the probe's own log is removed with its tree
                said = [text for text in seen[:seen.index("plaude ended")]
                        if not text.startswith("error log:")] or ["no output"]
                return [(FAIL, "screen", "plaude does not open: {} -- run plaude, then plaude --log".format(
                    " / ".join(said)[:200]))]
            time.sleep(0.2)
        return [(FAIL, "screen", "no plaude screen in {} s: {} -- run plaude, then plaude --log".format(
            SCREEN_SECONDS, " / ".join(seen)[:200] or "blank"))]
    finally:
        capture(terminal + ["kill-server"], env=env)
        for name in os.listdir(sockets) if os.path.isdir(sockets) else ():
            capture([tmux, "-S", os.path.join(sockets, name), "kill-server"], env=env)
        # a plaude still ending may write its log into the tree
        for _ in range(20):
            shutil.rmtree(tmp, ignore_errors=True)
            if not os.path.exists(tmp):
                break
            time.sleep(0.1)


def check_commands():
    found = []
    for name, verdict, why in (
            ("claude", FAIL, "plaude's sessions are claude sessions"),
            ("jq", WARN, "the status line and the SessionStart hook both pipe through it"),
            ("git", WARN, "only the status line's branch segment")):
        path = shutil.which(name)
        if path is None:
            found.append((verdict, name, "not on $PATH -- " + why))
        else:
            found.append((OK, name, path))
    return found


def check_term():
    """Never a failure. `TERM=screen` is what tmux hands every pane here and it
    carries no `kUP5`, which is exactly why `<`/`>` and `K`/`J` exist: the letter
    bindings are the guarantee and the arrows are the bonus. Reported because a new
    machine's terminal is a new draw and this says which draw it got."""
    term = os.environ.get("TERM") or "(unset)"
    try:
        import curses
        curses.setupterm(term=os.environ.get("TERM"), fd=sys.__stdout__.fileno())
        has = [name for name in ("kUP5", "kDN5") if curses.tigetstr(name)]
    except Exception as exc:
        return [(WARN, "terminfo", "$TERM={} -- could not read terminfo ({})".format(term, exc))]
    if len(has) == 2:
        return [(OK, "terminfo", "$TERM={} carries kUP5/kDN5, so Ctrl+arrows arrive named".format(term))]
    return [(OK, "terminfo", "$TERM={} has no {} -- Ctrl+arrows arrive raw behind <Esc>; "
                             "K/J and </> are unaffected".format(
                                 term, "/".join(n for n in ("kUP5", "kDN5") if n not in has)))]


def statusline_command():
    """The script `settings.json` points `statusLine` at, resolved to a path.

    The setting is a shell command (`bash ~/.claude/statusline-command.sh`), not a
    path, so the last word that looks like a file is taken and expanded."""
    try:
        with open(os.path.join(plantree.claude_dir(), "settings.json"),
                  encoding="utf-8") as handle:
            settings = json.load(handle)
    except (OSError, ValueError) as exc:
        return None, "settings.json unreadable ({})".format(exc)
    line = settings.get("statusLine") or {}
    command = line.get("command") if isinstance(line, dict) else None
    if not command:
        return None, "no statusLine in settings.json -- plaude falls back to scraping panes"
    for word in reversed(command.split()):
        candidate = os.path.expanduser(os.path.expandvars(word))
        if os.path.isfile(candidate):
            return candidate, command
    return None, "statusLine names no readable file: {}".format(command)


def check_statusline(ui):
    """Run the real script on a synthetic payload and hold its output against the
    regexes that parse it, rather than trusting that a file exists.

    Two separate things are being checked and they fail apart: the *line* is the
    fallback `STATUS_LINE_RE` scrapes off a pane, and the *file* is what
    `statusline_facts` prefers. A script that prints a good line but drops its JSON
    somewhere plaude does not look leaves every session's numbers a guess."""
    script, detail = statusline_command()
    if script is None:
        return [(WARN, "statusLine", detail)]

    payload = json.dumps({
        "session_id": PROBE_SESSION,
        "model": {"display_name": "Doctor"},
        "workspace": {"current_dir": os.path.expanduser("~/.claude/tools")},
        "context_window": {"remaining_percentage": 42},
        "rate_limits": {"five_hour": {"used_percentage": 7},
                        "seven_day": {"used_percentage": 13}},
    })
    where = plantree.claude_dir()
    mine = os.path.join(where, "statusline", PROBE_SESSION + ".json")
    elsewhere = os.path.expanduser(os.path.join("~/.claude", "statusline",
                                                PROBE_SESSION + ".json"))
    for stale in (mine, elsewhere):
        try:
            os.remove(stale)
        except OSError:
            pass

    code, out, err = capture(["bash", script], stdin=payload)
    found = []
    try:
        if code != 0:
            first = (err.strip().splitlines() or ["no output"])[0]
            # `capture` answers None when the command could not be started at all,
            # and "exited None" is not a sentence anyone can act on.
            said = "could not be run" if code is None else "exited {}".format(code)
            return [(WARN, "statusLine", "{} {} -- {}".format(script, said, first))]

        if ui is None:
            found.append((WARN, "statusLine", "ran, but plantui would not import, so the "
                                              "regexes it is parsed by could not be applied"))
        else:
            plain = ui.SGR_RE.sub("", out)
            parsed = []
            if ui.STATUS_LINE_RE.match(plain):
                parsed.append("model")
            for name, pattern, want in (("context", ui.CONTEXT_RE, "42"),
                                        ("5h", ui.FIVE_HOUR_RE, "7"),
                                        ("7d", ui.SEVEN_DAY_RE, "13")):
                hit = pattern.search(plain)
                if hit and hit.group(1) == want:
                    parsed.append(name)
            missed = [n for n in ("model", "context", "5h", "7d") if n not in parsed]
            if missed:
                found.append((WARN, "statusLine", "line does not parse: {} missing from {!r}".format(
                    ", ".join(missed), plain.strip()[:60])))
            else:
                found.append((OK, "statusLine", "{} renders a line all four regexes read".format(
                    script)))

        if os.path.isfile(mine):
            found.append((OK, "statusline files", "written where plaude reads them ({})".format(
                os.path.dirname(mine))))
        elif os.path.isfile(elsewhere):
            # The script says `$HOME/.claude` in so many words while plaude reads
            # `claude_dir()`. Identical until `CLAUDE_CONFIG_DIR` is set, and a
            # split tool the moment it is -- exactly the failure the resolver was
            # added to end, surviving in the one file that is not python.
            found.append((FAIL, "statusline files", "written to {} but plaude reads {} -- "
                                                    "the script hardcodes $HOME/.claude".format(
                                                        os.path.dirname(elsewhere),
                                                        os.path.dirname(mine))))
        else:
            found.append((WARN, "statusline files", "no file appeared; plaude falls back to "
                                                    "scraping the pane for every session"))
    finally:
        for stale in (mine, elsewhere):
            try:
                os.remove(stale)
            except OSError:
                pass
    return found


def check_planner():
    """Not optional, and it fails quietly: every seed string tells the session to
    use the planner agent, and with the file absent they name an agent that is not
    there and the session plans without it."""
    path = os.path.join(plantree.claude_dir(), "agents", "planner.md")
    if not os.path.isfile(path):
        return [(FAIL, "planner agent", "{} is missing -- every seed names an agent that "
                                        "does not exist".format(path))]
    size = os.path.getsize(path)
    if size == 0:
        return [(FAIL, "planner agent", path + " is empty")]
    return [(OK, "planner agent", "{} ({} bytes)".format(path, size))]


def check_web():
    """Web search and fetch go through an agent: the hook's matcher in settings.json names
    both tools, and the researcher its refusal points to is installed."""
    path = os.path.join(plantree.claude_dir(), "agents", "researcher.md")
    if not os.path.isfile(path):
        return [(WARN, "web", "{} is missing -- {}".format(path, RERUN))]
    try:
        with open(os.path.join(plantree.claude_dir(), "settings.json"),
                  encoding="utf-8") as handle:
            groups = json.load(handle)["hooks"]["PreToolUse"]
        matchers = [group.get("matcher") or "" for group in groups
                    if any("orchestrator-no-edits.py" in (item.get("command") or "")
                           for item in group.get("hooks") or ())]
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        matchers = []
    held = {tool for matcher in matchers for tool in matcher.split("|")}
    if not matchers or not ("" in held or "*" in held or {"WebSearch", "WebFetch"} <= held):
        return [(WARN, "web", "no hook keeps WebSearch and WebFetch with agents -- " + RERUN)]
    return [(OK, "web", "WebSearch and WebFetch go through agents ({})".format(path))]


def writable(path):
    """Whether a directory can actually be written, asked by writing -- `os.access`
    answers from the permission bits, which is a different question on a read-only
    mount or under a quota."""
    probe = os.path.join(path, ".plans-doctor-write-probe")
    try:
        with open(probe, "w") as handle:
            handle.write("")
        os.remove(probe)
        return True
    except OSError:
        return False


def check_dirs(plans_dir):
    found, first = [], ""
    if os.path.abspath(plans_dir) == os.path.abspath(plantree.PLANS_DIR):
        there = os.path.lexists(plans_dir)
        # A project is a folder: Claude Code's plan mode leaves loose .md files here.
        if not there or not glob.glob(os.path.join(glob.escape(plans_dir), "*", "")):
            first = " -- no project yet, start one with: plaude -n NAME"
        if not there:
            return [(OK, "plans dir", plans_dir + first)]
    if not os.path.isdir(plans_dir):
        found.append((FAIL, "plans dir", plans_dir + " does not exist"))
        return found
    if writable(plans_dir):
        found.append((OK, "plans dir", plans_dir + first))
    else:
        found.append((FAIL, "plans dir", plans_dir + " is not writable -- no plan can be written"))

    ui = load_plantui()
    name = ui.STATE_DIR if ui else ".plaude"
    state = os.path.join(plans_dir, name)
    try:
        os.makedirs(state, exist_ok=True)
    except OSError:
        pass
    if os.path.isdir(state) and writable(state):
        found.append((OK, "state dir", state))
    else:
        found.append((WARN, "state dir", "{} is not writable -- plaude runs without folds, "
                                         "queue or log".format(state)))
    return found


def report(plans_dir, color):
    ui = load_plantui()
    findings = []
    findings += check_python()
    findings += check_curses()
    findings += check_entry_points()
    findings += check_binding_python(ui)
    findings += check_tmux()
    findings += check_screen()
    findings += check_commands()
    findings += check_term()
    findings += check_statusline(ui)
    findings += check_planner()
    findings += check_web()
    findings += check_dirs(plans_dir)

    out = ["plans doctor -- {}".format(plans_dir), ""]
    for verdict, name, detail in findings:
        out.append("{}  {}  {}".format(
            plantree.paint(verdict.ljust(4), STYLE[verdict], color), name.ljust(16), detail))

    fails = [f for f in findings if f[0] == FAIL]
    warns = [f for f in findings if f[0] == WARN]
    out.append("")
    if not fails and not warns:
        out.append("everything plaude needs is here.")
    else:
        out.append("{} failure{}, {} warning{}.".format(
            len(fails), "" if len(fails) == 1 else "s",
            len(warns), "" if len(warns) == 1 else "s"))
    print("\n".join(out))
    return 1 if fails else 0

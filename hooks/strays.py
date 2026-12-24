"""SessionStart / PreToolUse / PostToolUse / SubagentStop / Stop / UserPromptSubmit hook: stop
what agents leave running.

Claude Code runs every Bash call as its own process session (sid = the shell's pid), which
its children keep after the shell dies and they are reparented. SessionStart adds a line to
CLAUDE_ENV_FILE, run by every such shell before its command, that files the shell's `stat`
and command line. PreToolUse and PostToolUse file each call: owner, command, times. A sid is
an agent's only if its shell ran exactly the command of that agent's call, during it, the
call returned (a denied one never does), and no other owner's call with that command is open
or recent, nor are there more such shells than calls. A user's `!` command files itself the
same way, with the same argv and environment: only that count tells it from an agent's call of
the same text. Anything ambiguous is unowned for good (the shell's file is marked `.no`). An
owned sid stays owned, so late forks are covered. While owned processes exist, one reaper (`reap`)
sleeps until the next reaches LIMIT seconds of age. SubagentStop stops all of that agent's.

Never stopped: another user's process, claude and its ancestors, anything outside claude's
own cgroup scope or owned sids, and (with their children) claude, tmux, planwatch.py,
sound and notification players, the Chrome native host, or a process of another session.
No /proc or no scope: nothing is done. Always exits 0; fails open.
"""
import collections
import fcntl
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time

LIMIT = 600
POLL = 30  # longest reaper sleep
GRACE = 1.0
RECENT = 60  # an ended call of another owner still makes its command ambiguous
LOG_MAX_BYTES = 100000
SPARED = {"claude", "tmux", "tmux:", "aplay", "paplay", "pw-play", "canberra-gtk-play", "ffplay",
          "notify-send"}
SPARED_SCRIPTS = {"planwatch.py", "threadsound.py", "strays.py"}
# all that claude puts after the eval'd command in a Bash call's shell script
TAIL = re.compile(r"'(?: \\?< /dev/null)? && pwd -P >\| \S+\s*\Z")

# start: seconds after boot (with pid, the identity of a process)
Proc = collections.namedtuple("Proc", "pid ppid sid start uid cgroup argv session")


def read_proc(pid):
    """The process `pid`, or None (gone, a zombie, unreadable)."""
    base = "/proc/{}/".format(pid)
    try:
        with open(base + "stat", "rb") as handle:
            fields = handle.read().rsplit(b")", 1)[1].split()
        if fields[0] in (b"Z", b"X"):
            return None
        with open(base + "cmdline", "rb") as handle:
            argv = handle.read().decode("utf-8", "replace").rstrip("\0").split("\0")
        with open(base + "cgroup") as handle:
            cgroup = handle.read().strip()
        uid = os.stat(base).st_uid
    except (OSError, IndexError):
        return None
    session = None
    try:
        with open(base + "environ", "rb") as handle:
            found = re.search(rb"(?:^|\0)CLAUDE_CODE_SESSION_ID=([^\0]*)", handle.read())
        session = found.group(1).decode("utf-8", "replace") if found else None
    except OSError:
        pass
    return Proc(int(pid), int(fields[1]), int(fields[3]),
                int(fields[19]) / os.sysconf("SC_CLK_TCK"), uid, cgroup, argv, session)


def process_table():
    try:
        names = os.listdir("/proc")
    except OSError:
        return {}
    procs = (read_proc(name) for name in names if name.isdigit())
    return {p.pid: p for p in procs if p}


def uptime():
    with open("/proc/uptime") as handle:
        return float(handle.read().split()[0])


def chain(table, pid):
    """`pid` and its ancestors."""
    seen = []
    while pid in table and pid not in seen:
        seen.append(pid)
        pid = table[pid].ppid
    return seen


def spared(proc):
    words = [os.path.basename(word) for word in proc.argv]
    first = (words[0].split() or [""])[0] if words else ""
    return (first in SPARED or "/claude/versions/" in (proc.argv or [""])[0]
            or bool(SPARED_SCRIPTS.intersection(words)) or "--chrome-native-host" in proc.argv)


def eligible(table, claude, session):
    """Processes that may be stopped at all, whoever started them."""
    me = table.get(claude)
    if not me or not me.cgroup.endswith(".scope"):
        return []
    keep = set(chain(table, claude))
    return [p for p in table.values()
            if p.uid == me.uid and p.cgroup == me.cgroup and p.pid not in keep
            and p.sid != me.sid and p.session in (None, session)
            and not any(spared(table[a]) for a in chain(table, p.pid) if a not in keep)]


def members(table, record, claude, session):
    """The processes of one recorded Bash call; none if its sid was reused."""
    leader = table.get(record["sid"])
    if leader and leader.start != record["start"]:
        return []
    return [p for p in eligible(table, claude, session)
            if p.sid == record["sid"] and p.start >= record["start"]]


def stop(procs, why, read=read_proc, kill=os.kill, grace=GRACE):
    """TERM, then KILL; each signal only while the pid is still the same process."""
    def send(proc, signum):
        now = read(proc.pid)
        if not now or now.start != proc.start:
            return False
        try:
            kill(proc.pid, signum)
        except OSError:
            return False
        return True
    sent = [p for p in procs if send(p, signal.SIGTERM)]
    if sent:
        time.sleep(grace)
        for proc in sent:
            send(proc, signal.SIGKILL)
        log(sent, why)
    return sent


def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def log(procs, why):
    try:
        path = os.path.join(config_dir(), "plaude-logs", "strays.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) > LOG_MAX_BYTES:
            os.replace(path, path + ".1")
        with open(path, "a", encoding="utf-8") as handle:
            for proc in procs:
                handle.write(json.dumps({
                    "time": int(time.time()), "pid": proc.pid, "why": why,
                    "age": int(uptime() - proc.start),
                    "command": " ".join(proc.argv)[:160]}) + "\n")
    except (OSError, ValueError):
        pass


def safe(name):
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(name))[:100]


def state_dir(session):
    return os.path.join(os.environ.get("TMPDIR") or "/tmp",
                        "plaude-strays-{}".format(os.getuid()), safe(session))


def records(session):
    out = []
    try:
        for name in os.listdir(state_dir(session)):
            path = os.path.join(state_dir(session), name)
            try:
                with open(path, encoding="utf-8") as handle:
                    out.append(dict(json.load(handle), path=path))
            except (OSError, ValueError):
                pass
    except OSError:
        pass
    return out


def forget(record):
    try:
        os.remove(record["path"])
    except OSError:
        pass


def sweep(table, session, claude, now, ended=None, **how):
    """Stop claimed processes whose agents have all ended, or that are LIMIT old."""
    if claude not in table:
        return []
    stopped = []
    for record in records(session):
        if ended in record["agents"]:
            record["agents"].remove(ended)
            save(session, record)
        found = members(table, record, claude, session)
        over = not record["agents"]
        doomed = [p for p in found if over or now - p.start >= LIMIT]
        stopped += stop(doomed, "agent ended" if over else "over age", **how)
        leader = table.get(record["sid"])
        if not any(p.sid == record["sid"] for p in table.values()) or (
                leader and leader.start != record["start"]):
            forget(record)
    return stopped


def save(session, record):
    os.makedirs(state_dir(session), exist_ok=True)
    path = os.path.join(state_dir(session), "{}.json".format(record["sid"]))
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({k: record[k] for k in ("agents", "sid", "start")}, handle)


def window_path(session, call):
    return os.path.join(state_dir(session) + "-calls", safe(call))


def write_window(session, call, window):
    path = window_path(session, call)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(window, handle)
    os.replace(path + ".tmp", path)


def windows(session):
    """The filed Bash calls by id."""
    folder = state_dir(session) + "-calls"
    out = {}
    try:
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            try:
                with open(path, encoding="utf-8") as handle:
                    out[name] = json.load(handle)
            except (OSError, ValueError):
                pass
    except OSError:
        pass
    return out


def open_window(session, call, owner, command, now):
    write_window(session, call, {"owner": owner, "start": now, "end": None, "command": command})


def shell_dir(session):
    return state_dir(session) + "-shells"


def env_line(session):
    """What every Bash call's shell runs first: silent, and it cannot fail the call."""
    return ("{{ command cat /proc/$$/stat /proc/$$/cmdline >| {}/$$; }} 2>/dev/null || :\n"
            .format(shlex.quote(shell_dir(session))))


def install(session, env_file):
    os.makedirs(shell_dir(session), mode=0o700, exist_ok=True)
    line = env_line(session)
    try:
        with open(env_file, encoding="utf-8") as handle:
            if line in handle.read():
                return
    except OSError:
        pass
    with open(env_file, "a", encoding="utf-8") as handle:
        handle.write(line)


def shells(session):
    """The Bash call shells that filed themselves."""
    out = []
    try:
        names = os.listdir(shell_dir(session))
    except OSError:
        return out
    for name in names:
        path = os.path.join(shell_dir(session), name)
        try:
            with open(path, "rb") as handle:
                stat, cmdline = handle.read().decode("utf-8", "replace").split("\n", 1)
            fields = stat.rsplit(")", 1)[1].split()
            sid, start = int(fields[3]), int(fields[19]) / os.sysconf("SC_CLK_TCK")
            if sid == int(name.split(".")[0]) == int(stat.split()[0]):
                out.append({"sid": sid, "start": start, "path": path, "no": name.endswith(".no"),
                            "argv": cmdline.rstrip("\0").split("\0")})
        except (OSError, ValueError, IndexError):
            pass
    return out


def evaled(argv):
    """The command, still quoted, that claude's Bash call shell `argv` evals; None for others."""
    for word in argv:
        _, found, rest = word.partition("&& eval '")
        tail = found and TAIL.search(rest)
        if tail:
            return rest[:tail.start()]
    return None


def quoted(command):
    """`command` as evaled() may show it."""
    return {command.replace("'", quote) for quote in ("'\"'\"'", "'\\''")}


def runs(argv, command):
    """Is `argv` claude's shell for exactly `command`?

    The whole eval argument must be the command: a longer one that merely contains it is
    someone else's call.
    """
    return evaled(argv) in quoted(command)


def owner_of(shell, same, alike):
    """The agent that provably started `shell`; "" if none ever can be shown to have, None
    while its call is still open.

    `same` are the calls of its command, `alike` the shells that ran that command.
    """
    def during(started, window):
        return (window["start"] - 0.05 <= started
                and (window["end"] is None or started <= window["end"] + 0.05))
    covering = [w for w in same if w["owner"] != "main" and during(shell["start"], w)]
    owners = {w["owner"] for w in covering}
    if len(owners) != 1:
        return ""
    owner, since = owners.pop(), min(w["start"] for w in covering)
    if any(w["owner"] != owner and (w["end"] is None or w["end"] >= since - RECENT)
           for w in same):
        return ""
    alike = [s for s in alike if any(during(s["start"], w) for w in covering)]
    if len(alike) > len(covering):
        return ""
    returned = [w for w in covering if w["end"] is not None]
    mine = any(during(shell["start"], w) for w in returned)
    return owner if mine and len(alike) <= len(returned) else None


def disown(shell):
    """Never to be claimed, whatever is forgotten later; it still counts as a shell."""
    try:
        os.replace(shell["path"], "{}.{}.no".format(shell["path"], int(shell["start"] * 100)))
        shell["path"] = "{}.{}.no".format(shell["path"], int(shell["start"] * 100))
    except OSError:
        pass


def claim(table, session, now, filed):
    """Record the sids that are provably an agent's and still hold processes.

    `filed` is shells() as read before `table` was taken.
    """
    calls = windows(session)
    known = {r["sid"] for r in records(session)}
    alive = {p.sid for p in table.values()}
    # both by quoted command, each parsed once: this runs on every Bash call
    by_call, by_shell = collections.defaultdict(list), collections.defaultdict(list)
    for window in calls.values():
        for form in quoted(window["command"]):
            by_call[form].append(window)
    for shell in filed:
        shell["eval"] = evaled(shell["argv"])
        by_shell[shell["eval"]].append(shell)
    gone = []
    for shell in filed:
        sid, leader = shell["sid"], table.get(shell["sid"])
        reused = leader is not None and leader.start != shell["start"]
        if sid not in alive or reused:
            gone.append(shell)  # nothing of it is left to claim
        elif not shell.get("no") and sid not in known:
            command = shell["eval"]
            owner = owner_of(shell, by_call.get(command, []), by_shell[command])
            if owner == "":
                disown(shell)
            elif owner:
                save(session, {"sid": sid, "start": shell["start"], "agents": [owner]})
    # calls are dropped only here, after every shell was judged against them
    for call, window in list(calls.items()):
        if now - (window["end"] or window["start"]) > 2 * LIMIT:
            forget({"path": window_path(session, call)})
            del calls[call]
    # a dead shell is evidence for as long as a call of its command is filed
    filed_forms = {form for w in calls.values() for form in quoted(w["command"])}
    for shell in gone:
        if shell["eval"] not in filed_forms:
            forget(shell)


def reap(session, claude):
    """Enforce LIMIT on claimed processes while there are any; one per session."""
    os.makedirs(state_dir(session), exist_ok=True)
    with open(state_dir(session) + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # raises if one is running
        me = read_proc(claude)
        while me and records(session):
            table = process_table()
            table.setdefault(claude, me)  # the limit holds after claude is gone
            sweep(table, session, claude, uptime())
            due = [p.start + LIMIT - uptime() for r in records(session)
                   for p in members(table, r, claude, session)]
            if not due:
                break
            time.sleep(min(max(min(due), 1), POLL))


def start_reaper(session, claude):
    child = subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "reap", session, str(claude)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True)
    child.returncode = 0  # not waited for


def claude_pid(table):
    named = os.environ.get("CLAUDE_PID", "")
    for pid in chain(table, os.getpid())[1:]:
        if str(pid) == named or os.path.basename((table[pid].argv or [""])[0]) == "claude":
            return pid
    return None


def unsure(table, session, claude, now):
    """Old orphans in the pane's scope that no record claims: named, never stopped."""
    known = {r["sid"] for r in records(session)}
    return [p for p in eligible(table, claude, session)
            if p.sid not in known and now - p.start >= LIMIT
            and p.ppid in table and "systemd" in os.path.basename(table[p.ppid].argv[0])]


def main():
    data = json.load(sys.stdin)
    session, agent = data.get("session_id"), data.get("agent_id")
    event = data.get("hook_event_name")
    if not session or not os.path.isdir("/proc/self"):
        return
    if event == "SessionStart":
        if os.environ.get("CLAUDE_ENV_FILE"):
            install(session, os.environ["CLAUDE_ENV_FILE"])
        return
    tool_input = data.get("tool_input") or {}
    command, call = tool_input.get("command"), data.get("tool_use_id")
    bash = data.get("tool_name") == "Bash" and command and call
    if event == "PreToolUse":
        if bash:
            open_window(session, call, agent or "main", command, uptime())
        if not records(session):
            return
    elif event in ("PostToolUse", "PostToolUseFailure") and not bash:
        return
    filed = shells(session)  # before the table, so that a newer shell is not taken for dead
    table = process_table()
    claude = claude_pid(table)
    if not claude:
        return
    now = uptime()
    if event in ("PostToolUse", "PostToolUseFailure"):
        mine = windows(session).get(safe(call))
        if mine:
            write_window(session, call, dict(mine, end=now))
    claim(table, session, now, filed)
    sweep(table, session, claude, now, ended=agent if event == "SubagentStop" else None)
    if records(session):
        start_reaper(session, claude)
    if event == "UserPromptSubmit" and not agent:
        left = unsure(table, session, claude, uptime())[:5]
        if left:
            text = "Old orphan processes in this pane, owner unknown, left running: " + "; ".join(
                "pid {} `{}`".format(p.pid, " ".join(p.argv)[:80]) for p in left)
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": event, "additionalContext": text}}))


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["reap"]:
            reap(sys.argv[2], int(sys.argv[3]))
        else:
            main()
    except Exception:  # fail open
        pass

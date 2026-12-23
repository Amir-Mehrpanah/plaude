"""PreToolUse / PostToolUse / SubagentStop / Stop / UserPromptSubmit hook: stop what agents
leave running.

Claude Code runs every Bash call as its own process session (sid = the shell's pid), which
its children keep after the shell dies and they are reparented. Each call's time window is
filed with the sids that existed when it opened. An orphan whose dead session leader is new
to a window it started in, when all such windows are agents' calls, is claimed for those
agents. No watcher: a background call's shell, still alive after the call, is found by its
command. While claimed processes exist, one reaper (`reap`) sleeps until the next reaches
LIMIT seconds of age, and ends when none are left. SubagentStop stops all of that agent's.

Never stopped: another user's process, claude and its ancestors, anything outside claude's
own cgroup scope or claimed sids, and (with their children) claude, tmux, planwatch.py,
sound and notification players, the Chrome native host, or a process of another session.
No /proc or no scope: nothing is done. Always exits 0; fails open.
"""
import collections
import fcntl
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time

LIMIT = 600
POLL = 30  # longest reaper sleep
GRACE = 1.0
LOG_MAX_BYTES = 100000
SPARED = {"claude", "tmux", "tmux:", "aplay", "paplay", "pw-play", "canberra-gtk-play", "ffplay",
          "notify-send"}
SPARED_SCRIPTS = {"planwatch.py", "threadsound.py", "strays.py"}
# all that claude puts after the eval'd command in a Bash call's shell script
SHELL_TAIL = r"(?: \\?< /dev/null)? && pwd -P >\| \S+"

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


def sids():
    """The process sessions alive now (only `stat` is read)."""
    out = set()
    for name in os.listdir("/proc"):
        if name.isdigit():
            try:
                with open("/proc/{}/stat".format(name), "rb") as handle:
                    out.add(int(handle.read().rsplit(b")", 1)[1].split()[3]))
            except (OSError, IndexError):
                pass
    return sorted(out)


def window_path(session, call):
    return os.path.join(state_dir(session) + "-calls", safe(call))


def write_window(session, call, window):
    path = window_path(session, call)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(window, handle)
    os.replace(path + ".tmp", path)


def windows(session, now):
    """The filed Bash calls by id; ones too old to matter are removed."""
    folder = state_dir(session) + "-calls"
    out = {}
    try:
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            try:
                with open(path, encoding="utf-8") as handle:
                    window = json.load(handle)
                if now - (window["end"] or window["start"]) > 2 * LIMIT:
                    os.remove(path)
                else:
                    out[name] = window
            except (OSError, ValueError):
                pass
    except OSError:
        pass
    return out


def open_window(session, call, owner, command, now):
    write_window(session, call, {"owner": owner, "start": now, "end": None,
                                 "old": sids(), "digest": digest(command)})


def digest(command):
    return hashlib.sha1(command.encode("utf-8", "replace")).hexdigest()


def claim(table, session, claude, now):
    """Record the orphans that only agents' calls can have started."""
    calls = list(windows(session, now).values())
    known = {r["sid"] for r in records(session)}
    found = {}
    for p in eligible(table, claude, session):
        if p.sid in known or p.sid in table or claude in chain(table, p.pid):
            continue
        owners = {w["owner"] for w in calls
                  if w["start"] <= p.start <= (w["end"] or now) and p.sid not in w["old"]}
        if owners and "main" not in owners:
            agents, start = found.get(p.sid, (set(), p.start))
            found[p.sid] = (agents | owners, min(start, p.start))
    for sid, (agents, start) in found.items():
        save(session, {"sid": sid, "start": start, "agents": sorted(agents)})


def claim_background(table, session, claude, call, command, now):
    """An agent's background call: its shell lives on, and is found by its command."""
    calls = windows(session, now)
    mine = calls.get(safe(call))
    if not mine or mine["owner"] == "main" or any(
            w["digest"] == mine["digest"] and w["owner"] != mine["owner"] for w in calls.values()):
        return
    shell = find_shell(table, claude, command, mine["start"] - 0.05)
    if shell:
        save(session, {"sid": shell.pid, "start": shell.start, "agents": [mine["owner"]]})


def find_shell(table, claude, command, since=0.0):
    """claude's one child running exactly `command`, started after `since`; else None.

    The whole eval argument must be the command: a longer one that merely contains it is
    someone else's call.
    """
    forms = "|".join(re.escape(command.replace("'", quote)) for quote in ("'\"'\"'", "'\\''"))
    script = re.compile(r"&& eval '(?:{})'{}\s*\Z".format(forms, SHELL_TAIL))
    found = [p for p in table.values()
             if p.ppid == claude and p.sid == p.pid and p.start >= since
             and any(script.search(word) for word in p.argv)]
    return found[0] if len(found) == 1 else None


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
    table = process_table()
    claude = claude_pid(table)
    if not claude:
        return
    now = uptime()
    if event in ("PostToolUse", "PostToolUseFailure"):
        mine = windows(session, now).get(safe(call))
        if mine:
            write_window(session, call, dict(mine, end=now))
        if tool_input.get("run_in_background"):
            claim_background(table, session, claude, call, command, now)
    claim(table, session, claude, now)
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

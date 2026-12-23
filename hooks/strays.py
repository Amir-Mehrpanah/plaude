"""PreToolUse / SubagentStop / Stop / UserPromptSubmit hook: stop what agents leave running.

Claude Code runs every Bash call as its own process session (sid = the shell's pid), which
its children keep after the shell dies and they are reparented. At PreToolUse of an
agent's Bash call a watcher (this script, `watch`) finds that shell among claude's
children by its command text and records the sid: the only thing that makes a process a
target. The watcher lives while the session has processes and stops each one that reaches
LIMIT seconds of age (it ends itself). SubagentStop stops all of that agent's; the other
events sweep for over-age ones a lost watcher left.

Never stopped: another user's process, claude and its ancestors, anything outside claude's
own cgroup scope or recorded sids, and (with their children) claude, tmux, planwatch.py,
sound and notification players, the Chrome native host, or a process of another session.
No /proc or no scope: nothing is done. Always exits 0; fails open.
"""
import collections
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time

LIMIT = 600
FIND_SECONDS = 60
GRACE = 1.0
LOG_MAX_BYTES = 100000
SPARED = {"claude", "tmux", "tmux:", "aplay", "paplay", "pw-play", "canberra-gtk-play", "ffplay",
          "notify-send"}
SPARED_SCRIPTS = {"planwatch.py", "threadsound.py"}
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
    """Stop the `ended` agent's processes, and any recorded one that is LIMIT old."""
    if claude not in table:
        return []
    stopped = []
    for record in records(session):
        found = members(table, record, claude, session)
        over = ended is not None and record["agent"] == ended
        doomed = [p for p in found if over or now - p.start >= LIMIT]
        stopped += stop(doomed, "agent ended" if over else "over age", **how)
        leader = table.get(record["sid"])
        if not any(p.sid == record["sid"] for p in table.values()) or (
                leader and leader.start != record["start"]):
            forget(record)
    return stopped


def call_mark(session, command, owner):
    digest = hashlib.sha1(command.encode("utf-8", "replace")).hexdigest()
    return os.path.join(state_dir(session) + "-calls", "{}.{}".format(digest, safe(owner)))


def announce(session, command, owner):
    """Note that `owner` (an agent, or "main") is about to run `command`."""
    path = call_mark(session, command, owner)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w"):
        pass


def contested(session, command, owner):
    """Whether someone else announced the same command lately: its shell could be theirs."""
    mine = call_mark(session, command, owner)
    stem = os.path.basename(mine).split(".")[0] + "."
    folder = os.path.dirname(mine)
    try:
        return any(name.startswith(stem) and name != os.path.basename(mine)
                   and time.time() - os.path.getmtime(os.path.join(folder, name)) < 2 * LIMIT
                   for name in os.listdir(folder))
    except OSError:
        return True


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


def watch(session, agent, claude, command, since):
    began = time.monotonic()
    shell = None
    while shell is None:
        waited = time.monotonic() - began
        if waited > FIND_SECONDS:
            return
        time.sleep(0.05 if waited < 2 else 0.5)
        shell = find_shell(process_table(), claude, command, since)
    if contested(session, command, agent):
        return
    os.makedirs(state_dir(session), exist_ok=True)
    path = os.path.join(state_dir(session), "{}.json".format(shell.pid))
    record = {"agent": agent, "sid": shell.pid, "start": shell.start}
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(record, handle)
    while os.path.exists(path):
        time.sleep(5)
        table = process_table()
        if claude not in table or not any(p.sid == shell.pid for p in table.values()):
            break
        found = members(table, record, claude, session)
        stop([p for p in found if uptime() - p.start >= LIMIT], "over age")
        if time.monotonic() - began > 2 * LIMIT:
            break
    forget(dict(record, path=path))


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
    if event == "PreToolUse":
        command = (data.get("tool_input") or {}).get("command")
        if data.get("tool_name") == "Bash" and command:
            announce(session, command, agent or "main")
            claude = claude_pid(process_table()) if agent else None
            if claude:
                since = uptime() - 0.05
                child = subprocess.Popen(
                    [sys.executable, os.path.abspath(__file__), "watch"], stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                child.stdin.write(json.dumps([session, agent, claude, command, since]).encode())
                child.stdin.close()
                return
        if not records(session):
            return
    table = process_table()
    claude = claude_pid(table)
    if not claude:
        return
    sweep(table, session, claude, uptime(), ended=agent if event == "SubagentStop" else None)
    if event == "UserPromptSubmit" and not agent:
        left = unsure(table, session, claude, uptime())[:5]
        if left:
            text = "Old orphan processes in this pane, owner unknown, left running: " + "; ".join(
                "pid {} `{}`".format(p.pid, " ".join(p.argv)[:80]) for p in left)
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": event, "additionalContext": text}}))


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["watch"]:
            watch(*json.load(sys.stdin))
        else:
            main()
    except Exception:  # fail open
        pass

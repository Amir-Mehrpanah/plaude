"""Thread (topic) state for plaude's per-thread notifications. No audio here: the sound
of a thread is hooks/threadsound.py's job; hooks/notify.py joins the two.

One chat can run several threads (topics), numbered 1..9. The main session declares a
thread (`plaude-thread <N> [label]`) before launching background work for it, and says
explicitly when the thread's whole work is complete (`plaude-thread <N> --done`) or when
it waits on the user (`--wait`). This module keeps that record and answers, from hook
payloads, which threads are complete (completed()) and which have stalled (idle()).

Record: <config dir>/plaude-threads/<session id>.json, keyed by the hook payload's
`session_id` (the CLAUDE_CODE_SESSION_ID of the session's Bash commands). Fields:
  threads   {"N": {"label", "last", "free", "rang", "state", "opened", "reason", "work",
            "closed"}}: label,
            last activity and last ring (epoch, for the band's linger) per number. A
            thread is live until its done sound has played; then it is marked free and
            its number may be given to a new topic (the old label stays only so that
            `plaude-thread <same label>` gets the same number back while it is free).
            `state` (live threads only): "open" (declared, being worked on), "wait"
            (parked on the user, `--wait`) or "done" (`--done`: rings once nothing of it
            runs). `opened`: when the topic started (a short Stop does not ring a thread
            opened and done within it). `reason` (waiting only): what the user is asked
            for (`--wait <reason>`). `work`: the task ids attributed to the topic since it
            opened, kept after they end (its plan autosync report, history()). `closed`
            (done only): when the Stop of the turn that marked it done ran (close()); that
            turn's last message is the thread's closing message.
  current, at   the declaration the next Stop consumes and its time; it counts only if
            made after the turn's last user prompt.
  decls     the turn's declarations as [n, at] pairs, oldest first (consumed with
            `current`).
  tasks     {task id: N or 0}: each background task (the `id` of a hook payload's
            background_tasks entry; for an agent also SubagentStop's `agent_id`) under
            the thread it was launched for: the latest declaration made before the
            launch in the same turn, else the turn's final declaration, else 0
            (unattributed). Recorded at the Stop of the launching turn; a launch that
            already ended by then is recorded and finished at that same Stop, so its
            thread rings there.
  done      ids already finished: never recorded, nor sounded, again.
  sounded   {"N": epoch}: when N's done sound last played; a Stop whose turn started
            before that and declares N stays silent (the completion already rang).
  blocked   when the Stop hook last sent the turn back for a declaration.

Finished: a thread is complete only when marked done and nothing of it runs
(completed()); a task ending (finish()) never completes a thread by itself, however many
agents run one after another for it. Ids: free ones
are reused lowest first (assign()); past 9 live threads the least recently active
live one is reused.

Report or new topic (is_report()): the turn that reports a finished thread declares it
again. When n has rung since the declaring turn's last user prompt and nothing runs for
it, that declaration is a report: it neither revives n (it stays free, out of the cue)
nor rings it again, whatever its label. A new topic on n is a declaration in a later
user turn (its ring predates the prompt), a label-only declaration with another label,
or a launch attributed to n; it revives n, and its own done sound plays.

The cue shows active threads (active()): work attributed to the thread still runs, or
the thread is open, waiting (marked WAIT_MARK) or done-but-not-rung (from its declaration
until its done sound, including the gaps between its agents), or it was declared in the
current turn and has not rung. A record from before thread states (no `state`) shows only
running work. `live` (not free) only decides numbering. One that rang (only an explicit
`--done` rings) stays for the band's linger time, marked (blinking), then leaves
(lingering(): `rang` in its entry). The cue fits its width by marching, never by cutting
(band(), marquee()).

    python3 threads.py cue [--session ID] [--width N] [--project NAME] [--label-width N]
                                            the status cue, e.g. [\u266adocs, \u266btests]
    python3 threads.py band [same] [--linger SECONDS] [--style STYLE]
                                            the tmux band: the format, then 1 while it
                                            moves (lingers or marches), else 0
"""
import contextlib
import datetime
import json
import os
import re
import sys
import time

try:
    import fcntl
except ImportError:  # not on POSIX: no cross-process lock, best effort
    fcntl = None

MAX_THREADS = 9
MAX_TASKS = 200
MAX_DECLS = 20
MAX_DONE = 200
MAX_WORK = 50        # task ids a thread's `work` keeps
LABEL_MAX = 40       # a stored label
CUE_WIDTH = 60       # the cue's width (cells) when the caller gives none
CUE_FRESH_SECONDS = 12 * 3600  # the tmux cue ignores records older than this
NOTE1, NOTE2, MUTED_ID = "\u266a", "\u266b", "-"  # the cue's ids: one, two; muted
MARKER = "[plaude thread sound]"
OPEN, WAIT, DONE = "open", "wait", "done"  # a live thread's state (see the module doc)
STATES = (OPEN, WAIT, DONE)
WAIT_MARK = "?"  # the cue's marker after a waiting thread's id: [\u266b?docs]


def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def muted():
    return os.path.exists(os.path.join(config_dir(), "plaude-muted"))


# --- the transcript: turn start and background launches --------------------------------

# User entries the harness writes, not the user: background-task notifications, system
# reminders, local slash-command output, `!` shell output, interrupt notes and Stop-hook
# feedback (our own block reason). Matched at the start of the entry's text.
HARNESS_PREFIXES = ("<task-notification>", "<system-reminder>", "<local-command-stdout>",
                    "<local-command-stderr>", "<local-command-caveat>", "<bash-stdout>",
                    "<bash-stderr>", "[Request interrupted by user", "Stop hook feedback")


def entry_text(content):
    """The text of a user entry's content: the string, or its text parts joined."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text") or "" for p in content
                         if isinstance(p, dict) and p.get("type") == "text")
    return ""


def tail_lines(path, limit=4000000):
    """The transcript's last `limit` bytes as lines."""
    with open(path, "rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        handle.seek(max(0, size - limit))
        return handle.read().decode("utf-8", "replace").splitlines()


def is_prompt(entry):
    """True for a user prompt: not a tool result, meta, sidechain or harness entry."""
    if entry.get("type") != "user" or entry.get("isSidechain") or entry.get("isMeta"):
        return False
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list):
        if any(isinstance(p, dict) and p.get("type") == "tool_result" for p in content):
            return False
    text = entry_text(content).lstrip()
    return not (MARKER in text or text.startswith(HARNESS_PREFIXES))


# Fallbacks for a tool_result whose entry lacks toolUseResult: the texts Claude Code
# writes when it launches a background agent or moves a shell to the background.
LAUNCH_TEXTS = (re.compile(r"Async agent launched[\s\S]*?agentId: ([A-Za-z0-9_-]+)"),
                re.compile(r"running in background with ID: ([A-Za-z0-9_-]+)"),
                re.compile(r"moved to the background \(ID: ([A-Za-z0-9_-]+)\)"))


def launched_ids(entry):
    """Background task ids a transcript entry reports launching: an async Agent's
    toolUseResult.agentId, a background shell's toolUseResult.backgroundTaskId (both are
    the `id` hook payloads' background_tasks entries carry), else the launch text."""
    if entry.get("type") != "user" or entry.get("isSidechain"):
        return []
    result = entry.get("toolUseResult")
    if isinstance(result, dict):
        ids = []
        if result.get("isAsync") or result.get("status") == "async_launched":
            ids.append(result.get("agentId"))
        ids.append(result.get("backgroundTaskId"))
        ids = [i for i in ids if isinstance(i, str) and i]
        if ids:
            return ids
    content = (entry.get("message") or {}).get("content")
    if not isinstance(content, list):
        return []
    out = []
    for part in content:
        if not (isinstance(part, dict) and part.get("type") == "tool_result"):
            continue
        text = entry_text(part.get("content"))
        for pattern in LAUNCH_TEXTS:
            out.extend(pattern.findall(text))
    return out


def epoch(stamp):
    """Epoch seconds of a transcript ISO timestamp, else None."""
    if not isinstance(stamp, str) or not stamp:
        return None
    try:
        return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def scan_turn(path):
    """(start, launches): epoch seconds of the last user prompt in the transcript (None
    when none is found or it has no timestamp) and the background launches after it (from
    the whole read tail when no prompt is found), as (id, epoch or None) pairs, oldest
    first, each id once at its first launch."""
    found = []
    for line in reversed(tail_lines(path)):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        if is_prompt(entry):
            start = epoch(entry.get("timestamp"))
            break
        when = epoch(entry.get("timestamp"))
        found.extend((i, when) for i in reversed(launched_ids(entry)))
    else:
        start = None
    seen, launches = set(), []
    for i, when in reversed(found):
        if i not in seen:
            seen.add(i)
            launches.append((i, when))
    return start, launches


def turn_start(path):
    """Epoch seconds of the last user prompt in the transcript, or None."""
    return scan_turn(path)[0]


# --- the record ------------------------------------------------------------------------

def records_dir():
    return os.path.join(config_dir(), "plaude-threads")


def state_path(session_id):
    safe = "".join(c for c in str(session_id) if c.isalnum() or c in "-_.") or "unknown"
    return os.path.join(records_dir(), safe + ".json")


@contextlib.contextmanager
def locked(session_id):
    """Hold the session record's lock: hooks of one session (a Stop and several
    SubagentStops) may run at once, and each loads, changes and saves the record."""
    handle = None
    if fcntl is not None and session_id:
        try:
            os.makedirs(records_dir(), exist_ok=True)
            handle = open(state_path(session_id) + ".lock", "a")
            fcntl.flock(handle, fcntl.LOCK_EX)
        except OSError:
            handle = None
    try:
        yield
    finally:
        if handle is not None:
            handle.close()


def load(session_id):
    try:
        with open(state_path(session_id), encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return sanitize(data)
    except (OSError, ValueError):
        pass
    return sanitize({})


def _number(value):
    """value as a float when it is a real number (not bool), else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _thread_no(value):
    """value as a thread number 1..9 (int or digit string), else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, int) and 1 <= value <= MAX_THREADS:
        return value
    return None


def clamp(n):
    return _thread_no(n) or 1


def sanitize(data):
    """A record with every field well typed: a wrongly typed field degrades to absent
    (no declaration, no thread), never to an exception that would silence the Stop."""
    threads = data.get("threads")
    clean = {}
    if isinstance(threads, dict):
        for key, info in threads.items():
            n = _thread_no(key)
            if n is None or not isinstance(info, dict):
                continue
            label = info.get("label")
            entry = {"last": _number(info.get("last")) or 0.0}
            if isinstance(label, str):
                entry["label"] = label
            if info.get("free") is True:
                entry["free"] = True
            if _number(info.get("rang")) is not None:
                entry["rang"] = _number(info.get("rang"))
            if info.get("state") in STATES:
                entry["state"] = info["state"]
            if isinstance(info.get("reason"), str):
                entry["reason"] = info["reason"]
            if _number(info.get("opened")) is not None:
                entry["opened"] = _number(info.get("opened"))
            if _number(info.get("closed")) is not None:
                entry["closed"] = _number(info.get("closed"))
            if isinstance(info.get("work"), list):
                entry["work"] = [i for i in info["work"] if isinstance(i, str) and i][-MAX_WORK:]
            clean[str(n)] = entry
    data["threads"] = clean
    current, at = _thread_no(data.get("current")), _number(data.get("at"))
    if current is None or at is None:
        data.pop("current", None)
        data.pop("at", None)
    else:
        data["current"], data["at"] = current, at
    if _number(data.get("blocked")) is None:
        data.pop("blocked", None)
    decls = data.get("decls")
    data["decls"] = []
    if isinstance(decls, list):
        for item in decls:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                n, at = _thread_no(item[0]), _number(item[1])
                if n is not None and at is not None:
                    data["decls"].append([n, at])
    tasks = data.get("tasks")
    data["tasks"] = {}
    if isinstance(tasks, dict):
        for key, value in tasks.items():
            if isinstance(key, str) and key and (value == 0 or _thread_no(value)):
                data["tasks"][key] = 0 if value == 0 else _thread_no(value)
    done = data.get("done")
    data["done"] = [i for i in done if isinstance(i, str) and i] if isinstance(done, list) else []
    sounded = data.get("sounded")
    data["sounded"] = {}
    if isinstance(sounded, dict):
        for key, value in sounded.items():
            if _thread_no(key) and _number(value) is not None:
                data["sounded"][str(_thread_no(key))] = _number(value)
    return data


def save(session_id, data):
    path = state_path(session_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp{}".format(os.getpid())
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    os.replace(tmp, path)


# --- numbering -------------------------------------------------------------------------

def live(data):
    """The live thread numbers (declared, done sound not yet played), ascending."""
    threads = data.get("threads") or {}
    return sorted(int(k) for k, info in threads.items() if not info.get("free"))


def active(data):
    """The thread numbers the cue shows, ascending: a tracked background task attributed
    to the thread still runs (`tasks`); or the thread is not free (has not rung) and was
    declared in the current turn (`decls`/`current`, cleared by each Stop) or holds a
    state (open, done or waiting: `state`, kept across turns until it rings). Numbering
    alone (no free flag and no state, as older records keep for every thread ever
    declared) is not activity."""
    threads = data.get("threads") or {}
    running = {n for n in (data.get("tasks") or {}).values() if _thread_no(n)}
    declared = {_thread_no(item[0]) for item in data.get("decls") or []
                if isinstance(item, (list, tuple)) and item}
    declared.add(_thread_no(data.get("current")))
    declared.discard(None)
    declared.update(int(k) for k, info in threads.items() if info.get("state") in STATES)
    shown = set(running)
    shown.update(n for n in declared if not (threads.get(str(n)) or {}).get("free"))
    return sorted(shown)


def idle(data):
    """The open threads with nothing running, ascending: declared (state open), not
    rung, no tracked task attributed to them, and neither marked done nor waiting. The
    Stop hook sends a turn back while any is idle: such a thread would stall silently."""
    running = set((data.get("tasks") or {}).values())
    return sorted(int(k) for k, info in (data.get("threads") or {}).items()
                  if info.get("state") == OPEN and not info.get("free")
                  and int(k) not in running)


def completed(data):
    """The threads whose work is complete, ascending: THE decision of "thread finished".
    A thread is complete when the orchestrator marked it done (`plaude-thread N --done`)
    and no tracked task of it still runs, and it has not rung yet. An agent's end alone
    never completes a thread. hooks/notify.py rings exactly these (ring())."""
    running = set((data.get("tasks") or {}).values())
    return sorted(int(k) for k, info in (data.get("threads") or {}).items()
                  if info.get("state") == DONE and not info.get("free")
                  and int(k) not in running)


def assign(data, label):
    """The number for `label`: the live thread with that label; else the free number
    that last carried it; else the lowest free number; else (9 live threads) the least
    recently active live one."""
    threads = data["threads"]
    wanted = label.strip().lower()
    for free in (False, True):
        for key, info in threads.items():
            if bool(info.get("free")) == free and (info.get("label") or "").strip().lower() == wanted:
                return int(key)
    taken = set(live(data))
    for n in range(1, MAX_THREADS + 1):
        if n not in taken:
            return n
    return int(min(threads, key=lambda k: (threads[k].get("last", 0), int(k))))


def is_report(data, n, label="", since=None, by_label=False):
    """True when declaring thread n is a report on finished work, not a new topic: n
    has rung (`free`, with a `sounded` time) at or after `since` (the declaring turn's
    last user prompt; None: unknown, any recorded ring counts) and nothing runs for it.
    A label-only declaration (`by_label`) whose label differs from n's names a new topic:
    it got n only because n is the lowest free number."""
    info = (data.get("threads") or {}).get(str(n)) or {}
    if not info.get("free"):
        return False
    rang = (data.get("sounded") or {}).get(str(n))
    if rang is None or (since is not None and rang < since):
        return False
    if n in (data.get("tasks") or {}).values():
        return False
    if by_label and label and label.lower() != (info.get("label") or "").strip().lower():
        return False
    return True


def declare(session_id, n=None, label="", now=None, since=None, mark=None, reason="",
            changed=None):
    """Declare thread n (or the label's thread) for the current turn; returns n.
    `since` is the turn's last user prompt (epoch), when known. `mark`: None (the
    thread is open: work for it is about to start or goes on), DONE (its work is
    complete: it rings once nothing of it runs) or WAIT (parked: it waits on the user,
    for `reason`). `changed`, a list, gets True appended when this WAIT is new (the thread
    was not already waiting for the same reason): the caller then plays needs-you.

    A new topic on n (n live, or free and not a report): n is live, a label replaces
    the old one, and a free n forgets its last ring, so its own done sound plays. A
    report (is_report: n rang since the prompt, nothing runs for it): only the
    declaration is recorded, so the Stop is not sent back and stays silent; n stays
    free and keeps its label and ring time. A launch the turn attributes to n revives
    n either way (attribute())."""
    label = " ".join(label.split())[:LABEL_MAX]
    with locked(session_id):
        data = load(session_id)
        by_label = n is None
        if by_label:
            n = assign(data, label)
        n = clamp(n)
        at = time.time() if now is None else now
        if not is_report(data, n, label, since, by_label):
            info = data["threads"].get(str(n), {})
            if info.pop("free", False) or str(n) not in data["threads"]:
                data["sounded"].pop(str(n), None)  # a new topic on a freed number
                info.pop("rang", None)
                info.pop("work", None)
                info["opened"] = at
            info.pop("closed", None)  # declared again: the turn closing it is a later one
            if label:
                info["label"] = label
            info["last"] = at
            reason = " ".join((reason or "").split())[:200]
            fresh = not (info.get("state") == WAIT and info.get("reason", "") == reason)
            info["state"] = mark if mark in (DONE, WAIT) else OPEN
            info.setdefault("opened", at)
            if mark == WAIT:
                info["reason"] = reason
                if fresh and changed is not None:
                    changed.append(True)
            else:
                info.pop("reason", None)
            data["threads"][str(n)] = info
        data["current"] = n
        data["at"] = at
        decls = data.setdefault("decls", [])
        decls.append([n, at])
        del decls[:-MAX_DECLS]
        save(session_id, data)
    return n


def find_transcript(session_id):
    """The session's transcript, <config dir>/projects/*/<session id>.jsonl (the most
    recently changed if several), else None."""
    import glob
    safe = "".join(c for c in str(session_id) if c.isalnum() or c in "-_.")
    if not safe:
        return None
    paths = glob.glob(os.path.join(glob.escape(config_dir()), "projects", "*", safe + ".jsonl"))
    try:
        return max(paths, key=os.path.getmtime) if paths else None
    except OSError:
        return None


def prompt_start(session_id):
    """Epoch of the session's last user prompt (from its transcript), else None."""
    try:
        path = find_transcript(session_id)
        return turn_start(path) if path else None
    except Exception:
        return None


def declared(data, since=None):
    """The thread declared in `data` since epoch `since` (the turn's start), else None.
    `since` None (turn start unknown): any unconsumed declaration counts."""
    n, at = _thread_no(data.get("current")), _number(data.get("at"))
    if n is None or at is None:
        return None
    if since is not None and at < since:
        return None
    return n


def thread_at(data, when, since=None, final=None):
    """The thread a launch at epoch `when` belongs to: the latest declaration (`decls`)
    made at or before `when` and not before `since` (the turn's start), else `final`
    (the turn's final declaration). `when` None (no timestamp): `final`."""
    if when is None:
        return final
    best = None
    for n, at in data.get("decls") or []:
        if at <= when and (since is None or at >= since):
            if best is None or at >= best[1]:
                best = (n, at)
    return best[0] if best else final


def listing(data):
    """`plaude-thread list` lines: live numbers and labels, most recently active first."""
    threads = data.get("threads") or {}
    keys = [str(n) for n in live(data)]
    return ["{}  {}".format(k, threads[k].get("label", ""))
            for k in sorted(keys, key=lambda k: -threads[k].get("last", 0))]


def block_reason(data, stalled=()):
    """The Stop hook's block reason: the whole rule, so a session that never saw the
    SessionStart micro skill still learns it, the idle threads (`stalled`) by name, and
    the live numbering."""
    lines = listing(data)
    known = ("Live threads (`plaude-thread list`, most recent first):\n" + "\n".join(lines)
             if lines else "No live threads in this session.")
    names = data.get("threads") or {}
    idle_text = ""
    if stalled:
        idle_text = ("Nothing runs for thread(s) {} and none is marked done or waiting. For "
                     "each: launch its next step, or run `plaude-thread <N> --done` if its "
                     "work is complete, or `plaude-thread <N> --wait` if it waits on the "
                     "user.\n").format(", ".join(
                         "{} ({})".format(n, (names.get(str(n)) or {}).get("label") or "-")
                         for n in stalled))
    return (MARKER + " " + idle_text + "Every turn declares its thread (topic) with the "
            "Bash tool: `plaude-thread <N> <short label>` before launching that thread's "
            "background work (work belongs to the thread declared before its launch), and "
            "as the turn's last call `plaude-thread <N> --done` once the thread's whole work "
            "is complete (its done sound plays N times, then the number is free), or "
            "`plaude-thread <N> --wait \"<what you need>\"` when it waits on the user (plays the "
            "needs-you sound at once). An "
            "agent finishing never rings done: a thread with nothing running that is neither "
            "done nor waiting sends the turn back. Then end the turn with no further reply. "
            "`plaude-thread <label>` alone picks the label's live number, else the lowest "
            "free one.\n" + known)


# --- background tasks ------------------------------------------------------------------

def attribute(data, launches, n, since=None):
    """Record each launch not seen before under the thread it was launched for.
    `launches` holds (id, epoch or None) pairs (a bare id has no time); each goes to
    thread_at(): the latest declaration made before it in the turn (since `since`), else
    the turn's final declaration n, else 0 (unattributed). Returns the newly seen ids.
    An id keeps the thread it was first recorded under; a finished id (`done`) is never
    recorded again. A thread given work is live again."""
    tasks = data.setdefault("tasks", {})
    done = set(data.get("done") or ())
    new = []
    for item in launches:
        i, when = (item, None) if isinstance(item, str) else item
        if i in tasks or i in done:
            continue
        k = _thread_no(thread_at(data, when, since, n)) or 0
        tasks[i] = k
        if k:
            info = data["threads"].setdefault(str(k), {"last": time.time()})
            if info.pop("free", None):
                info["opened"] = time.time()  # a new topic on a freed number
                info.pop("work", None)
            info.setdefault("opened", time.time())
            work = info.setdefault("work", [])
            work.append(i)
            del work[:-MAX_WORK]
            if info.get("state") != DONE:
                info["state"] = OPEN  # it works now: no longer parked on the user
                info.pop("reason", None)
        new.append(i)
    while len(tasks) > MAX_TASKS:
        tasks.pop(next(iter(tasks)))
    return new


def finish(data, running=None, ended=()):
    """End the tracked tasks that are over: ids in `ended`, and, when `running` (the
    payload's running ids) is known, every tracked id not in it. They move to `done`.
    Returns the threads that just lost their last task, ascending. That alone never
    finishes a thread: the SubagentStop hook rings only those of them already marked
    done (completed()); the Stop hook and prune() ignore the result."""
    tasks = data.get("tasks") or {}
    ended = set(ended)
    gone = [i for i in tasks if i in ended or (running is not None and i not in running)]
    touched = {tasks[i] for i in gone if tasks[i]}
    for i in gone:
        del tasks[i]
    done = data.setdefault("done", [])
    done.extend(i for i in gone if i not in done)
    del done[:-MAX_DONE]
    remaining = set(tasks.values())
    return sorted(n for n in touched if n not in remaining)


def prune(data, keep):
    """Drop recorded task ids not in `keep`; True when something was dropped."""
    before = len(data.get("tasks") or {})
    finish(data, set(keep))
    return len(data.get("tasks") or {}) != before


def own_running(running, new=()):
    """True when a running task id was launched by this very turn (is in `new`): an
    undeclared turn's own work still runs. Earlier turns' tasks and unknown ids are
    not the turn's own."""
    return any(i in new for i in running)


def played(data, n, now=None):
    """Thread n's done sound has played: free its number, remember when."""
    n = _thread_no(n)
    if n is None:
        return
    now = time.time() if now is None else now
    info = data["threads"].setdefault(str(n), {"last": now})
    info["free"] = True
    info["rang"] = now  # the band keeps it, marked, for its linger time (lingering())
    for key in ("state", "reason", "work", "closed"):
        info.pop(key, None)
    data["sounded"][str(n)] = now


def close(data, now=None):
    """The turn ends (a Stop that does not send it back): every live thread marked done
    and not yet closed is closed now (`closed`), so its closing message is this turn's
    last one even when it rings later, at its last agent's end. Returns the closed
    numbers, ascending."""
    now = time.time() if now is None else now
    out = []
    for key, info in (data.get("threads") or {}).items():
        if info.get("state") == DONE and not info.get("free") and "closed" not in info:
            info["closed"] = now
            out.append(int(key))
    return sorted(out)


def history(data, n):
    """(work, closed) of thread n: the task ids attributed to it since it opened (ended
    ones included, oldest first) and when its closing turn ended (None: not yet closed).
    Read before played(), which clears both."""
    info = (data.get("threads") or {}).get(str(n)) or {}
    return list(info.get("work") or []), _number(info.get("closed"))


def consume(data, since=None):
    """End the turn: drop its declarations and block mark, and done-sound times older
    than its start."""
    for key in ("current", "at", "blocked"):
        data.pop(key, None)
    data["decls"] = []
    if since is not None:
        data["sounded"] = {k: v for k, v in data["sounded"].items() if v >= since}


# --- the cue ---------------------------------------------------------------------------

def slug(label, limit=None):
    """label lower-cased, non-alphanumerics as single '-', at most `limit` chars (None:
    no limit; the tmux band passes its @plaude_label_width)."""
    text = re.sub(r"[^0-9a-z]+", "-", (label or "").lower()).strip("-")
    if limit is not None:
        text = text[:max(1, int(limit))]
    return text.rstrip("-")


def lingering(data, seconds, now=None):
    """The thread numbers that rang less than `seconds` ago and are not active again,
    ascending: the band keeps a finished thread, marked, that long after its sound."""
    try:
        seconds = float(seconds or 0)
    except (TypeError, ValueError):
        seconds = 0.0
    if seconds <= 0:
        return []
    now = time.time() if now is None else now
    shown = set(active(data))
    out = []
    for key, info in (data.get("threads") or {}).items():
        rang = _number(info.get("rang"))
        if info.get("free") and rang is not None and 0 <= now - rang < seconds:
            if int(key) not in shown:
                out.append(int(key))
    return sorted(out)


def band(data, is_muted=False, width=None, project=None, label_width=None, linger=0,
         style=None, now=None):
    """(text, moving): the cue and whether it changes with time alone.

    The entries are the active threads (active()) and those still lingering after
    their ring (lingering(), `linger` seconds), by number, each id drawn by glyph()
    and joined to its topic slugged to `label_width` characters (None: whole):
    [♪docs, ♫cleaning-tests]; [♪] with none. A thread waiting on the user (`--wait`)
    carries WAIT_MARK after its id: [♫?cleaning-tests]. Muted, every id is "-": [-docs], [-].
    With `project` (the tmux band) the name leads: [demo: ♪docs], [demo] with none,
    [demo: -] muted with none.

    `style` (a tmux style, e.g. "blink"; the band passes @plaude_linger_style) wraps
    each lingering entry as #[style]...#[default], and the text becomes a tmux format
    ('#' doubled); None gives plain text. The text never exceeds `width` cells (default
    CUE_WIDTH): longer, it marches (marquee()) by one cell per second of `now`. `moving`
    is True while an entry lingers or the text marches: the band must be redrawn on a
    timer, not only on the next event."""
    data = data or {}
    now = time.time() if now is None else now
    threads = data.get("threads") or {}
    width = max(1, int(CUE_WIDTH if width is None else width))
    shown = set(active(data))
    after = set(lingering(data, linger, now)) - shown
    entries = [(glyph(n, is_muted)
                + (WAIT_MARK if (threads.get(str(n)) or {}).get("state") == WAIT else "")
                + slug((threads.get(str(n)) or {}).get("label", ""), label_width), n in after)
               for n in sorted(shown | after)]
    if project:
        head = "[" + project
        if entries:
            head += ": "
        elif is_muted:
            head += ": " + MUTED_ID
    else:
        head = "[" if entries else "[" + glyph(1, is_muted)
    cells = [(c, False) for c in head]
    for i, (text, marked) in enumerate(entries):
        if i:
            cells.extend((c, False) for c in ", ")
        cells.extend((c, marked) for c in text)
    cells.append(("]", False))
    moving = bool(after)
    if len(cells) > width:
        cells = marquee(cells, width, int(now))
        moving = True
    return render_cells(cells, style), moving


MARQUEE_GAP = 3  # blank cells between the end of the marching text and its start again


def marquee(cells, width, step):
    """The `width` cells of `cells` (followed by MARQUEE_GAP blanks, round and round)
    seen at `step`: one cell further left per step, back to the start every
    len(cells) + MARQUEE_GAP steps. Cells keep their marks, so a style never breaks."""
    loop = list(cells) + [(" ", False)] * MARQUEE_GAP
    start = step % len(loop)
    return [loop[(start + i) % len(loop)] for i in range(width)]


def render_cells(cells, style):
    """The text of (char, marked) cells: plain without `style`; else a tmux format, '#'
    doubled and each run of marked cells as #[style]...#[default]."""
    style = re.sub(r"[\]\s]", "", style or "") if style is not None else None
    if style is None:
        return "".join(c for c, _ in cells)
    out, open_ = [], False
    for c, marked in cells:
        if style and marked != open_:
            out.append("#[" + style + "]" if marked else "#[default]")
            open_ = marked
        out.append("##" if c == "#" else c)
    if open_:
        out.append("#[default]")
    return "".join(out)


def cue(data, is_muted=False, width=None, project=None, label_width=None, linger=0,
        style=None, now=None):
    """The cue text alone (band())."""
    return band(data, is_muted, width, project, label_width, linger, style, now)[0]


def glyph(n, is_muted=False):
    """Thread id n as the cue draws it: as many ♫ (2 each) as fit, plus ♪ for an odd n
    (1 ♪, 2 ♫, 3 ♫♪, 4 ♫♫, 5 ♫♫♪); "-" while muted. Monochrome, single-width."""
    if is_muted:
        return MUTED_ID
    return NOTE2 * (n // 2) + NOTE1 * (n % 2)


def latest_record(max_age=CUE_FRESH_SECONDS):
    """The most recently changed session record not older than max_age, else {}."""
    try:
        names = [n for n in os.listdir(records_dir()) if n.endswith(".json")]
    except OSError:
        return {}
    best, mtime = None, 0
    for name in names:
        try:
            m = os.path.getmtime(os.path.join(records_dir(), name))
        except OSError:
            continue
        if m > mtime:
            best, mtime = name, m
    if best is None or time.time() - mtime > max_age:
        return {}
    return load(best[:-len(".json")])


def session_band(session_id=None, width=None, project=None, label_width=None, linger=0,
                 style=None):
    """band() for a session (None: the most recently active one)."""
    try:
        data = load(session_id) if session_id else latest_record()
    except Exception:
        data = {}
    return band(data, muted(), width, project, label_width, linger, style)


def session_cue(session_id=None, width=None, project=None, label_width=None):
    """The plain cue for a session (None: the most recently active one), at most `width`
    cells, led by `project` when given."""
    return session_band(session_id, width, project, label_width)[0]


USAGE = ("usage: threads.py cue [--session ID] [--width N] [--project NAME] [--label-width N]\n"
         "       threads.py band [same] [--linger SECONDS] [--style STYLE]\n")


def _int(text):
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def main(argv):
    if argv and argv[0] in ("cue", "band"):
        opts, rest = {}, argv[1:]
        names = ("--session", "--width", "--project", "--label-width", "--linger", "--style")
        while len(rest) >= 2 and rest[0] in names:
            opts[rest[0]] = rest[1]
            rest = rest[2:]
        if not rest:
            args = (opts.get("--session") or None, _int(opts.get("--width")),
                    opts.get("--project") or None, _int(opts.get("--label-width")))
            if argv[0] == "cue":
                print(session_cue(*args))
            else:  # the tmux band: the format on line 1, "1" on line 2 while it moves
                text, moving = session_band(*args, linger=_int(opts.get("--linger")) or 0,
                                            style=opts.get("--style", "blink"))
                print(text)
                print("1" if moving else "0")
            return 0
    sys.stderr.write(USAGE)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

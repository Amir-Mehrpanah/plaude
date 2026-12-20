"""Thread (topic) state for plaude's per-thread notifications. No audio here: the sound
of a thread is hooks/threadsound.py's job; hooks/notify.py joins the two.

One chat can run several threads (topics), numbered 1..9. The main session declares
which thread a turn finished (`plaude-thread <N> [label]`), and, before launching
background work, which thread that work is for. This module keeps that record and
answers, from hook payloads, which threads have just finished.

Record: <config dir>/plaude-threads/<session id>.json, keyed by the hook payload's
`session_id` (the CLAUDE_CODE_SESSION_ID of the session's Bash commands). Fields:
  threads   {"N": {"label", "last", "free"}}: label and last activity per number. A
            thread is live until its done sound has played; then it is marked free and
            its number may be given to a new topic (the old label stays only so that
            `plaude-thread <same label>` gets the same number back while it is free).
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

Finished: a thread finishes when its last tracked task ends (finish()). Ids: free ones
are reused lowest first (assign()); past 9 live threads the least recently active
live one is reused.

Report or new topic (is_report()): the turn that reports a finished thread declares it
again. When n has rung since the declaring turn's last user prompt and nothing runs for
it, that declaration is a report: it neither revives n (it stays free, out of the cue)
nor rings it again, whatever its label. A new topic on n is a declaration in a later
user turn (its ring predates the prompt), a label-only declaration with another label,
or a launch attributed to n; it revives n, and its own done sound plays.

The cue shows only active threads (active()): work attributed to the thread still runs,
or the thread was declared in the current turn (since the last Stop) and has not rung.
A thread that rang, or whose turn ended with nothing running for it, leaves the cue at
once; `live` (not free) only decides numbering. The cue fits a width (fit_cue()).

    python3 threads.py cue [--session ID] [--width N] [--project NAME]
                                            the status cue, e.g. [\u266adocs, \u266btests]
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
LABEL_MAX = 40       # a stored label
CUE_LABEL_MAX = 16   # a label in the cue
CUE_LABEL_MIN = 10   # labels are shortened down to this before entries are dropped
CUE_WIDTH = 60       # the cue's width (cells) when the caller gives none
CUE_FRESH_SECONDS = 12 * 3600  # the tmux cue ignores records older than this
NOTE1, NOTE2, MUTED_ID = "\u266a", "\u266b", "-"  # the cue's ids: one, two; muted
MARKER = "[plaude thread sound]"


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
    to the thread still runs (`tasks`), or the thread was declared in the current turn
    (`decls`/`current`, cleared by each Stop) and is not free (has not rung). Numbering
    alone (no free flag, as older records keep for every thread ever declared) is not
    activity: a thread whose turn ended with nothing running is not shown."""
    threads = data.get("threads") or {}
    running = {n for n in (data.get("tasks") or {}).values() if _thread_no(n)}
    declared = {_thread_no(item[0]) for item in data.get("decls") or []
                if isinstance(item, (list, tuple)) and item}
    declared.add(_thread_no(data.get("current")))
    declared.discard(None)
    shown = set(running)
    shown.update(n for n in declared if not (threads.get(str(n)) or {}).get("free"))
    return sorted(shown)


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


def declare(session_id, n=None, label="", now=None, since=None):
    """Record that the current turn finished thread n (or the label's thread); returns n.
    `since` is the turn's last user prompt (epoch), when known.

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
            if info.pop("free", False):
                data["sounded"].pop(str(n), None)  # a new topic on a freed number
            if label:
                info["label"] = label
            info["last"] = at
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


def latest(data):
    """The session's most recently active thread number, else None."""
    threads = data.get("threads") or {}
    if not threads:
        return None
    return clamp(max(threads, key=lambda k: (threads[k].get("last", 0), int(k))))


def listing(data):
    """`plaude-thread list` lines: live numbers and labels, most recently active first."""
    threads = data.get("threads") or {}
    keys = [str(n) for n in live(data)]
    return ["{}  {}".format(k, threads[k].get("label", ""))
            for k in sorted(keys, key=lambda k: -threads[k].get("last", 0))]


def block_reason(data):
    """The Stop hook's block reason: the whole rule, so a session that never saw the
    SessionStart micro skill still learns it, plus the live numbering."""
    lines = listing(data)
    known = ("Live threads (`plaude-thread list`, most recent first):\n" + "\n".join(lines)
             if lines else "No live threads in this session.")
    return (MARKER + " Before this turn ends, declare which conversation thread (topic) it "
            "finished: run `plaude-thread <N> <short label>` with the Bash tool, then end the "
            "turn with no further reply. A number is freed once its done sound plays; "
            "`plaude-thread <label>` alone picks the label's live number, else the lowest "
            "free one. The done sound plays N times. Background work belongs to the thread "
            "declared before it was launched: in a turn that launches work, run "
            "`plaude-thread <M>` for that work's thread before launching it, and declare the "
            "thread this turn finished last. Its sound plays when its last task finishes.\n"
            + known)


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
            data["threads"].setdefault(str(k), {"last": time.time()}).pop("free", None)
        new.append(i)
    while len(tasks) > MAX_TASKS:
        tasks.pop(next(iter(tasks)))
    return new


def finish(data, running=None, ended=()):
    """End the tracked tasks that are over: ids in `ended`, and, when `running` (the
    payload's running ids) is known, every tracked id not in it. They move to `done`. Returns
    the threads that just lost their last task, ascending: each finished now."""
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


def own_running(data, running, n, new=()):
    """True when a running task id belongs to the turn's own thread: recorded under
    the turn's final declaration n; for an undeclared turn (n None), launched by this
    very turn (in `new`). Tasks of other threads (including ones this turn launched for
    another thread), unattributed ones and unknown ids are not the turn's own."""
    tasks = data.get("tasks") or {}
    n = _thread_no(n)
    if n is None:
        return any(i in new for i in running)
    return any(tasks.get(i) == n for i in running)


def played(data, n, now=None):
    """Thread n's done sound has played: free its number, remember when."""
    n = _thread_no(n)
    if n is None:
        return
    now = time.time() if now is None else now
    data["threads"].setdefault(str(n), {"last": now})["free"] = True
    data["sounded"][str(n)] = now


def sounded_since(data, n, since):
    """True when n's done sound played at or after `since` (None: at any time)."""
    at = (data.get("sounded") or {}).get(str(_thread_no(n)))
    return at is not None and (since is None or at >= since)


def consume(data, since=None):
    """End the turn: drop its declarations and block mark, and done-sound times older
    than its start."""
    for key in ("current", "at", "blocked"):
        data.pop(key, None)
    data["decls"] = []
    if since is not None:
        data["sounded"] = {k: v for k, v in data["sounded"].items() if v >= since}


def take(session_id, since=None, fallback=False):
    """The thread for the turn that just ended, consumed: the declaration made since
    `since`; else, with `fallback`, the session's most recent thread; else 1."""
    if not session_id or not os.path.exists(state_path(session_id)):
        return 1
    with locked(session_id):
        data = load(session_id)
        n = declared(data, since)
        if n is None and fallback:
            n = latest(data)
        consume(data)
        try:
            save(session_id, data)
        except OSError:
            pass
    return n or 1


# --- the cue ---------------------------------------------------------------------------

def slug(label, limit=CUE_LABEL_MAX):
    """label lower-cased, non-alphanumerics as single '-', at most `limit` chars."""
    text = re.sub(r"[^0-9a-z]+", "-", (label or "").lower()).strip("-")
    return text[:limit].rstrip("-")


def cue(data, is_muted=False, width=None, project=None):
    """The map of active threads (active()), each id drawn by glyph() and joined to its
    slugged topic: [♪docs, ♫cleaning-tests]; [♪] with no active thread. Muted, every id
    is "-": [-docs, -cleaning-tests], [-]. With `project` (the tmux band: the server's
    plaude project) the name leads: [demo: ♪docs, ♫cleaning-tests], [demo] with no active
    thread; muted [demo: -docs], [demo: -] with none. At most `width` cells (default
    CUE_WIDTH), see fit_cue()."""
    data = data or {}
    threads = data.get("threads") or {}
    entries = [(glyph(n, is_muted), (threads.get(str(n)) or {}).get("label", ""))
               for n in active(data)]
    width = CUE_WIDTH if width is None else width
    if project:
        if not entries:
            text = "[" + project + (": " + MUTED_ID if is_muted else "") + "]"
            return text if len(text) <= max(1, int(width)) else text[:max(1, int(width))]
        return fit_cue(entries, width, project + ": ")
    if not entries:
        text = "[" + glyph(1, is_muted) + "]"
        return text[:max(1, int(width))]
    return fit_cue(entries, width)


def fit_cue(entries, width, lead=""):
    """[lead id+label, ...] from (glyph, label) pairs in at most `width` cells (each
    character one cell, as tmux counts the note glyphs). Labels are shortened first,
    from CUE_LABEL_MAX down to CUE_LABEL_MIN; then the first entries are kept with a
    "+N" count of the rest; at the last resort the text is cut. Never wider."""
    width = max(1, int(width))

    def render(limit, keep):
        items = [g + slug(label, limit) for g, label in entries[:keep]]
        if keep < len(entries):
            items.append("+{}".format(len(entries) - keep))
        return "[" + lead + ", ".join(items) + "]"

    for limit in range(CUE_LABEL_MAX, CUE_LABEL_MIN - 1, -1):
        text = render(limit, len(entries))
        if len(text) <= width:
            return text
    for keep in range(len(entries) - 1, -1, -1):
        text = render(CUE_LABEL_MIN, keep)
        if len(text) <= width:
            return text
    return text[:width]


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


def session_cue(session_id=None, width=None, project=None):
    """The cue for a session (None: the most recently active one), at most `width` cells,
    led by `project` when given."""
    try:
        data = load(session_id) if session_id else latest_record()
    except Exception:
        data = {}
    return cue(data, muted(), width, project)


def main(argv):
    if argv and argv[0] == "cue":
        session, width, project, rest = None, None, None, argv[1:]
        while len(rest) >= 2 and rest[0] in ("--session", "--width", "--project"):
            if rest[0] == "--session":
                session = rest[1]
            elif rest[0] == "--project":
                project = rest[1] or None
            else:
                try:
                    width = int(rest[1])
                except ValueError:
                    width = None
            rest = rest[2:]
        if not rest:
            print(session_cue(session, width, project))
            return 0
    sys.stderr.write("usage: threads.py cue [--session ID] [--width N] [--project NAME]\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

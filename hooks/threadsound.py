"""Per-thread notification sounds: thread N plays the Stop sound N times, in groups.

One chat can run several threads (topics), numbered 1..9. The main session declares,
before each turn ends, which thread the turn finished (`plaude-thread <N> [label]`);
the Stop hook (hooks/notify.py) then plays pattern N. No declaration plays pattern 1,
the plain sound.

Pattern: N copies of the one sound, in groups of at most 3 (GROUPS below). Inside a
group each copy starts STEP ms after the previous one, so the copies overlap; the
first copy of the next group starts GAP ms after the last copy of the group before.
Timings (milliseconds, onset to onset), tunable through the environment:
  PLAUDE_THREAD_STEP_MS  default 130   within a group
  PLAUDE_THREAD_GAP_MS   default 450   between groups
The copies are mixed into one WAV per N (one playback, gapless and timing-exact),
cached under $XDG_CACHE_HOME/plaude/thread-sounds (default ~/.cache/...). The cache
file name carries a hash of the source sound (path, size, mtime) and the timings, so a
changed sound or timing renders afresh. The mix is scaled so its peak never exceeds the
source's peak: no clipping, and as loud as one copy.

The source is the sound plaude already plays: freedesktop `complete.oga` (Ogg Vorbis,
decoded to 16-bit WAV by ffmpeg, else gst-launch-1.0), Glass.aiff on macOS (afconvert).
PLAUDE_THREAD_SOUND_FILE names another source; a .wav one needs no decoder. Without a
decoder the pattern cannot be rendered and pattern 1 (the plain sound) plays.

Thread records: <config dir>/plaude-threads/<session id>.json, keyed by the Stop
payload's `session_id`, which is the CLAUDE_CODE_SESSION_ID Claude Code puts in the
environment of the session's Bash commands. `current` is the declaration the next Stop
consumes, `at` its time (it counts only if made after the turn's last user prompt);
`decls` lists the turn's declarations as [n, at] pairs, oldest first (a turn may declare
several times; the Stop consumes them with `current`); `threads` maps each number to its
label and last activity, for `list` and for the reuse rule: a new label past 9 threads
takes the least recently active number.
`tasks` maps each background task id (the `id` of a Stop payload's background_tasks
entry) to the thread it was launched for: the latest declaration made before the launch
in the same turn, else the turn's final declaration, else 0 (unattributed); notify.py
fills it from the transcript and stays silent while the declared thread's own task runs.

    python3 threadsound.py render DIR   write thread-1.wav .. thread-9.wav to DIR
"""
import array
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import wave

MAX_THREADS = 9
DEFAULT_STEP_MS = 130
DEFAULT_GAP_MS = 450
FORMAT_VERSION = "1"
SOUND_DIR = "/usr/share/sounds/freedesktop/stereo"
MAC_SOUND = "/System/Library/Sounds/Glass.aiff"

GROUPS = {1: (1,), 2: (2,), 3: (3,), 4: (2, 2), 5: (2, 3), 6: (3, 3),
          7: (3, 2, 2), 8: (3, 3, 2), 9: (3, 3, 3)}


def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def muted():
    return os.path.exists(os.path.join(config_dir(), "plaude-muted"))


def clamp(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return 1
    return n if 1 <= n <= MAX_THREADS else 1


def _ms(name, default):
    try:
        value = int(float(os.environ.get(name, default)))
    except ValueError:
        return default
    return max(0, value)


def timings():
    """(step_ms, gap_ms) from the environment."""
    return _ms("PLAUDE_THREAD_STEP_MS", DEFAULT_STEP_MS), _ms("PLAUDE_THREAD_GAP_MS", DEFAULT_GAP_MS)


def onsets(n, step_ms=None, gap_ms=None):
    """Start times in ms of every copy in pattern n."""
    if step_ms is None or gap_ms is None:
        env_step, env_gap = timings()
        step_ms = env_step if step_ms is None else step_ms
        gap_ms = env_gap if gap_ms is None else gap_ms
    out, t = [], 0
    for g, size in enumerate(GROUPS[clamp(n)]):
        if g:
            t += gap_ms
        for i in range(size):
            if i:
                t += step_ms
            out.append(t)
    return out


# --- the source sound ---------------------------------------------------------------

def source_path():
    override = os.environ.get("PLAUDE_THREAD_SOUND_FILE")
    if override:
        return override
    if sys.platform == "darwin":
        return MAC_SOUND
    return os.path.join(SOUND_DIR, "complete.oga")


def decode(src, dest):
    """Write src as a 16-bit PCM WAV at dest; True on success."""
    if src.lower().endswith(".wav"):
        shutil.copyfile(src, dest)
        return True
    commands = []
    if shutil.which("ffmpeg"):
        commands.append(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", src,
                         "-acodec", "pcm_s16le", "-f", "wav", dest])
    if shutil.which("gst-launch-1.0"):
        commands.append(["gst-launch-1.0", "-q", "filesrc", "location=" + src, "!", "decodebin",
                         "!", "audioconvert", "!", "audio/x-raw,format=S16LE", "!", "wavenc",
                         "!", "filesink", "location=" + dest])
    if shutil.which("afconvert"):
        commands.append(["afconvert", "-f", "WAVE", "-d", "LEI16", src, dest])
    for cmd in commands:
        try:
            done = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=8)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if done.returncode == 0 and os.path.getsize(dest) > 44:
            return True
    return False


def read_wav(path):
    """(channels, rate, samples as array('h')) of a 16-bit PCM WAV."""
    with wave.open(path, "rb") as handle:
        if handle.getsampwidth() != 2:
            raise ValueError("not 16-bit PCM: " + path)
        channels, rate = handle.getnchannels(), handle.getframerate()
        data = array.array("h")
        data.frombytes(handle.readframes(handle.getnframes()))
    if sys.byteorder == "big":
        data.byteswap()
    return channels, rate, data


def write_wav(path, channels, rate, samples):
    data = array.array("h", samples)
    if sys.byteorder == "big":
        data.byteswap()
    with wave.open(path, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(data.tobytes())


def mix(samples, channels, rate, starts_ms):
    """The copies of `samples` started at `starts_ms`, summed, scaled so the peak never
    exceeds the source's peak (so never past the 16-bit range)."""
    frames = len(samples) // channels
    offsets = [int(round(ms * rate / 1000.0)) * channels for ms in starts_ms]
    total = (max(offsets) if offsets else 0) + frames * channels
    acc = [0] * total
    src = list(samples)
    n = len(src)
    for off in offsets:
        acc[off:off + n] = [a + b for a, b in zip(acc[off:off + n], src)]
    peak = max((abs(v) for v in acc), default=0)
    limit = min(32767, max((abs(v) for v in src), default=0)) or 32767
    if peak > limit:
        scale = limit / float(peak)
        acc = [int(v * scale) for v in acc]
    return [max(-32768, min(32767, v)) for v in acc]


# --- the cache ------------------------------------------------------------------------

def cache_dir():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, "plaude", "thread-sounds")


def cache_key(src, step_ms, gap_ms):
    st = os.stat(src)
    raw = "|".join([FORMAT_VERSION, os.path.realpath(src), str(st.st_size),
                    str(st.st_mtime_ns), str(step_ms), str(gap_ms)])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def render(n, directory=None, src=None, step_ms=None, gap_ms=None, name=None):
    """Path of the WAV for pattern n, rendered if not cached; None when it cannot be."""
    n = clamp(n)
    src = src or source_path()
    env_step, env_gap = timings()
    step_ms = env_step if step_ms is None else step_ms
    gap_ms = env_gap if gap_ms is None else gap_ms
    directory = directory or cache_dir()
    try:
        key = cache_key(src, step_ms, gap_ms)
    except OSError:
        return None
    path = os.path.join(directory, name or "thread-{}-{}.wav".format(n, key))
    if name is None and os.path.exists(path):
        return path
    os.makedirs(directory, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="plaude-thread-")
    try:
        decoded = os.path.join(tmp, "src.wav")
        if not decode(src, decoded):
            return None
        channels, rate, samples = read_wav(decoded)
        out = mix(samples, channels, rate, onsets(n, step_ms, gap_ms))
        part = path + ".part{}".format(os.getpid())
        write_wav(part, channels, rate, out)
        os.replace(part, path)  # atomic: a concurrent Stop never plays half a file
    except (OSError, ValueError, wave.Error, EOFError):
        return None
    finally:
        shutil.rmtree(tmp, True)
    if name is None:  # drop this N's renders for other sources or timings
        prefix = "thread-{}-".format(n)
        for old in os.listdir(directory):
            if old.startswith(prefix) and old.endswith(".wav") and old != os.path.basename(path):
                try:
                    os.remove(os.path.join(directory, old))
                except OSError:
                    pass
    return path


# --- thread records -------------------------------------------------------------------

def state_path(session_id):
    safe = "".join(c for c in str(session_id) if c.isalnum() or c in "-_.") or "unknown"
    return os.path.join(config_dir(), "plaude-threads", safe + ".json")


def load(session_id):
    try:
        with open(state_path(session_id), encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return sanitize(data)
    except (OSError, ValueError):
        pass
    return {"threads": {}}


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
    return data


def save(session_id, data):
    path = state_path(session_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp{}".format(os.getpid())
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    os.replace(tmp, path)


def assign(data, label):
    """The number for `label`: its existing number, else the first free 1..9, else the
    least recently active thread's number."""
    threads = data["threads"]
    wanted = label.strip().lower()
    for key, info in threads.items():
        if (info.get("label") or "").strip().lower() == wanted:
            return int(key)
    for n in range(1, MAX_THREADS + 1):
        if str(n) not in threads:
            return n
    return int(min(threads, key=lambda k: (threads[k].get("last", 0), int(k))))


def declare(session_id, n=None, label="", now=None):
    """Record that the current turn finished thread n (or the label's thread); returns n."""
    data = load(session_id)
    if n is None:
        n = assign(data, label)
    n = clamp(n)
    info = data["threads"].get(str(n), {})
    if label:
        info["label"] = label
    info["last"] = time.time() if now is None else now
    data["threads"][str(n)] = info
    data["current"] = n
    data["at"] = info["last"]
    decls = data.setdefault("decls", [])
    decls.append([n, info["last"]])
    del decls[:-MAX_DECLS]
    save(session_id, data)
    return n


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
    """`plaude-thread list` lines: number and label, most recently active first."""
    threads = data.get("threads") or {}
    return ["{}  {}".format(k, threads[k].get("label", ""))
            for k in sorted(threads, key=lambda k: -threads[k].get("last", 0))]


MARKER = "[plaude thread sound]"


def block_reason(data):
    """The Stop hook's block reason: the whole rule, so a session that never saw the
    SessionStart micro skill still learns it, plus the numbering so far."""
    lines = listing(data)
    known = ("Threads so far (`plaude-thread list`, most recent first):\n" + "\n".join(lines)
             if lines else "No threads declared yet in this session.")
    return (MARKER + " Before this turn ends, declare which conversation thread (topic) it "
            "finished: run `plaude-thread <N> <short label>` with the Bash tool, then end the "
            "turn with no further reply. Number threads 1-9 in order of first appearance "
            "and keep each number; past 9, a new thread takes the number of the least "
            "recently active one (`plaude-thread <label>` alone picks it). The Stop sound "
            "plays N times. Background work belongs to the thread declared before it was "
            "launched: in a turn that launches work, run `plaude-thread <M>` for that work's "
            "thread before launching it, and declare the thread this turn finished last. "
            "The Stop stays silent only while work of the finished thread still runs.\n"
            + known)


MAX_TASKS = 200
MAX_DECLS = 20


def attribute(data, launches, n, since=None):
    """Record each launch not seen before under the thread it was launched for.
    `launches` holds (id, epoch or None) pairs (a bare id has no time); each goes to
    thread_at(): the latest declaration made before it in the turn (since `since`), else
    the turn's final declaration n, else 0 (unattributed). Returns the newly seen ids.
    An id keeps the thread it was first recorded under, so a later turn whose window
    spans the launch never re-attributes it."""
    tasks = data.setdefault("tasks", {})
    new = []
    for item in launches:
        i, when = (item, None) if isinstance(item, str) else item
        if i in tasks:
            continue
        tasks[i] = _thread_no(thread_at(data, when, since, n)) or 0
        new.append(i)
    while len(tasks) > MAX_TASKS:
        tasks.pop(next(iter(tasks)))
    return new


def prune(data, keep):
    """Drop recorded task ids not in `keep` (the payload's running tasks, plus ids just
    seen): finished work never silences again. True when something was dropped."""
    tasks = data.get("tasks") or {}
    gone = [i for i in tasks if i not in keep]
    for i in gone:
        del tasks[i]
    return bool(gone)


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


def mark_blocked(session_id, data, now=None):
    """Record that the Stop hook blocked this turn for a declaration."""
    data["blocked"] = time.time() if now is None else now
    save(session_id, data)


def take(session_id, since=None, fallback=False):
    """The thread for the turn that just ended, consumed: the declaration made since
    `since`; else, with `fallback`, the session's most recent thread; else 1."""
    if not session_id or not os.path.exists(state_path(session_id)):
        return 1
    data = load(session_id)
    n = declared(data, since)
    if n is None and fallback:
        n = latest(data)
    consumed = [data.pop(key, None) for key in ("current", "blocked")]
    consumed.append(data.pop("decls", None) or None)
    if any(v is not None for v in consumed):
        try:
            save(session_id, data)
        except OSError:
            pass
    return n or 1


def main(argv):
    if len(argv) == 2 and argv[0] == "render":
        for n in range(1, MAX_THREADS + 1):
            path = render(n, directory=argv[1], name="thread-{}.wav".format(n))
            if not path:
                sys.stderr.write("cannot render (no decoder for {})\n".format(source_path()))
                return 1
            with wave.open(path, "rb") as handle:
                secs = handle.getnframes() / float(handle.getframerate())
            print("{}  {:.3f} s  onsets {}".format(path, secs, onsets(n)))
        return 0
    sys.stderr.write("usage: threadsound.py render DIR\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

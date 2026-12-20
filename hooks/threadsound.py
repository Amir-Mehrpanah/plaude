"""Per-thread notification sounds (audio only): pattern N plays the done sound N times.

Which thread finished is hooks/threads.py's business; hooks/notify.py asks it and hands
the numbers to play() here. Pattern 1 is the plain sound.

Pattern: N copies of the one sound, grouped as the thread's glyph reads (note():
as many ♫ as fit, then ♪ for an odd N): pairs first, then the single copy last, so
3 = 2+1 (♫♪), 5 = 2+2+1 (♫♫♪), 6 = 2+2+2 (♫♫♫); groups() below. Inside a
group each copy starts STEP ms after the previous one, so the copies overlap; the
first copy of the next group starts GAP ms after the last copy of the group before.
Timings (milliseconds, onset to onset), tunable through the environment:
  PLAUDE_THREAD_STEP_MS  default 130   within a group
  PLAUDE_THREAD_GAP_MS   default 450   between groups
The copies are mixed into one WAV per N (one playback, gapless and timing-exact),
cached under $XDG_CACHE_HOME/plaude/thread-sounds (default ~/.cache/...). The cache
file name carries a hash of the source sound (path, size, mtime) and the timings, so a
changed sound or timing renders afresh; FORMAT_VERSION, also in the hash, changes
with the grouping so renders of an older pattern are never reused. The mix is scaled
so its peak never exceeds the source's peak: no clipping, and as loud as one copy.

The source is the sound plaude already plays: freedesktop `complete.oga` (Ogg Vorbis,
decoded to 16-bit WAV by ffmpeg, else gst-launch-1.0), Glass.aiff on macOS (afconvert).
PLAUDE_THREAD_SOUND_FILE names another source; a .wav one needs no decoder. Without a
decoder the pattern cannot be rendered and pattern 1 (the plain sound) plays.

Every sound plays from a file, never a theme sound id: sound_file() resolves it for
the plain sound and the patterns alike (the source above for `complete`, the freedesktop
<id>.oga for any other id, e.g. dialog-warning), so thread 1 is the same bell as the
copies in pattern N. A theme id (a canberra event id) would follow the desktop sound
theme (Yaru's two-note complete.oga on Ubuntu) and sound unlike the patterns.

Playing: play() runs every sound through one detached queue process
(`threadsound.py queue`), which holds a lock while it plays its sounds one after the
other, so sounds from hooks that fire together (two threads finishing at once) play in
sequence, QUEUE_GAP_SECONDS apart, never on top of each other. Player chain, all by
file: canberra-gtk-play -f (the desktop volume), pw-play, paplay, afplay on macOS, else
silent. PLAUDE_NOTIFY_SOUND=0 plays nothing.

    python3 threadsound.py render DIR   write thread-1.wav .. thread-9.wav to DIR
    python3 threadsound.py queue JSON   play a JSON list of player commands in turn
"""
import array
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave

MAX_THREADS = 9
DEFAULT_STEP_MS = 130
DEFAULT_GAP_MS = 450
FORMAT_VERSION = "2"  # 2: glyph order, pairs then the single copy
SOUND_DIR = "/usr/share/sounds/freedesktop/stereo"
MAC_SOUND = "/System/Library/Sounds/Glass.aiff"


# --- the thread's glyph -------------------------------------------------------------------

NOTE1, NOTE2 = "\u266a", "\u266b"  # ♪ one, ♫ two: the sound's single copy and pair
# Muted, the notes would promise a sound that never plays: each id is drawn as braille
# dots instead, as many dots as the thread's number (BRAILLE[k] has k dots; 9 = ⣿⠁).
BRAILLE = ("", "\u2801", "\u2803", "\u2807", "\u2847",
           "\u28c7", "\u28e7", "\u28f7", "\u28ff")  # 1 ⠁ 2 ⠃ 3 ⠇ 4 ⡇ 5 ⣇ 6 ⣧ 7 ⣷ 8 ⣿


def is_muted():
    """Whether plaude's sound is muted: <config dir>/plaude-muted exists (bin/plaude-mute)."""
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return os.path.exists(os.path.join(config, "plaude-muted"))


def note(n):
    """Thread n as notes, whatever the mute state: as many ♫ (2 each) as fit, plus ♪ for
    an odd n (1 ♪, 2 ♫, 3 ♫♪, 4 ♫♫, 5 ♫♫♪)."""
    n = max(1, int(n))
    return NOTE2 * (n // 2) + NOTE1 * (n % 2)


def dots(n):
    """Thread n as braille: n dots, a full cell ⣿ per 8, then the rest (9 = ⣿⠁)."""
    n = max(1, int(n))
    return BRAILLE[8] * (n // 8) + BRAILLE[n % 8]


def glyph(n, muted=None):
    """Thread n as every display draws it: notes (note()), or braille dots (dots())
    while muted. `muted` None reads the mute flag (is_muted()). Monochrome, single-width.
    Agent names use it too (threads.agent_name()): an agent named while muted is ⠇-role."""
    if muted is None:
        muted = is_muted()
    return dots(n) if muted else note(n)


# Any glyph character, notes or braille, for a pattern's character class.
GLYPH_CHARS = "\u266a\u266b\u2801-\u28ff"
GLYPH_RE = re.compile("^(?:[\u266a\u266b]+|[\u2801-\u28ff]+)$")


def number(text):
    """The thread number a glyph draws (note() or dots()), or None: ♫ counts 2 and ♪ 1;
    each braille cell counts its dots (⣿⠁ = 9). Notes and braille never mix."""
    if not isinstance(text, str) or not GLYPH_RE.match(text):
        return None
    if text[0] in (NOTE1, NOTE2):
        return 2 * text.count(NOTE2) + text.count(NOTE1)
    return sum(bin(ord(c) - 0x2800).count("1") for c in text)


def groups(n):
    """Pattern n's groups, the glyph read aloud: a pair per ♫, then 1 for the odd ♪
    (1 = (1,), 3 = (2, 1), 4 = (2, 2), 7 = (2, 2, 2, 1)). Same rule as note()."""
    return (2,) * (n // 2) + (1,) * (n % 2)


GROUPS = {n: groups(n) for n in range(1, MAX_THREADS + 1)}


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

def sound_file(sound="complete"):
    """The file sound id `sound` plays from, for the plain sound and the patterns alike:
    for `complete` PLAUDE_THREAD_SOUND_FILE when it names a file, else Glass.aiff on
    macOS, else the freedesktop complete.oga; for any other id the freedesktop
    <id>.oga (Glass.aiff on macOS). A path, never a theme id."""
    if sound == "complete":
        override = os.environ.get("PLAUDE_THREAD_SOUND_FILE")
        if override and os.path.isfile(override):
            return override
    if sys.platform == "darwin":
        return MAC_SOUND
    return os.path.join(SOUND_DIR, sound + ".oga")


def source_path():
    """The source the patterns are rendered from (the done sound's file)."""
    return sound_file("complete")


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


# --- the sandbox guard ------------------------------------------------------------------

SANDBOX_OPT_IN = "PLAUDE_NOTIFY_SANDBOX_OK"
SYSTEM_PREFIXES = ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/snap", "/opt", "/nix",
                   "/var/lib/flatpak", "/home/linuxbrew", "/System", "/Library",
                   "/Applications")


def _real(path):
    return os.path.realpath(os.path.expanduser(path))


def _inside(path, root):
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def real_home():
    """The account's home from the password database (not $HOME); None when unknown."""
    try:
        import pwd
        return _real(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError, OSError):
        return None


def temp_roots():
    roots = {_real(tempfile.gettempdir())}
    for path in ("/tmp", "/var/tmp", "/dev/shm", os.environ.get("TMPDIR") or ""):
        if path and os.path.isdir(path):
            roots.add(_real(path))
    return roots


def sandboxed():
    """Why this process runs in a sandbox (a test or an agent's trial run of the hooks),
    else None. Sandboxed: $HOME is not the account's home; CLAUDE_CONFIG_DIR is set and
    is not a ~/.claude* (or ~/.config/claude*) directory of the real home; or the config
    dir or $XDG_STATE_HOME lies under a temp dir. A sandbox never reaches the real
    desktop: no pop-up, no sound (desktop_ok())."""
    home = real_home()
    if home is not None and _real("~") != home:
        return "HOME is not the account's home"
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    roots = temp_roots()
    if config:
        path = _real(config)
        if home is None or not any(
                os.path.dirname(path) == base and os.path.basename(path).startswith(prefix)
                for base, prefix in ((home, ".claude"),
                                     (os.path.join(home, ".config"), "claude"))):
            return "CLAUDE_CONFIG_DIR outside the real ~/.claude"
        if any(_inside(path, root) for root in roots):
            return "config dir under a temp dir"
    state = os.environ.get("XDG_STATE_HOME")
    if state and any(_inside(_real(state), root) for root in roots):
        return "XDG_STATE_HOME under a temp dir"
    return None


def opted_in():
    return os.environ.get(SANDBOX_OPT_IN, "").strip() == "1"


def is_stub(path):
    """A test stand-in, not a real program: outside the system prefixes, and outside
    the real home unless under a temp dir (resolved through symlinks)."""
    path = _real(path)
    if any(_inside(path, prefix) for prefix in SYSTEM_PREFIXES):
        return False
    if any(_inside(path, root) for root in temp_roots()):
        return True
    home = real_home()
    return home is None or not _inside(path, home)


def desktop_ok(program):
    """Whether `program` (notify-send, osascript, a sound player) may be run: always
    outside a sandbox; inside one only with PLAUDE_NOTIFY_SANDBOX_OK=1 and only when the
    `program` on PATH is a stub (is_stub()), so a sandbox can never reach the desktop."""
    path = shutil.which(program)
    if not path:
        return False
    if sandboxed() is None:
        return True
    return opted_in() and is_stub(path)


# --- playing ----------------------------------------------------------------------------

def player_cmd(sound, n=1):
    """The command that plays `sound` (a sound id, resolved by sound_file()) as pattern
    n: the pattern rendered from that file for n > 1, else (or with no render) the file
    itself. Always by file path; the file is the command's last argument. Chain:
    canberra-gtk-play -f, pw-play, paplay, afplay on macOS. None when no player exists,
    or when the first one found may not run here (a sandbox: desktop_ok())."""
    src = sound_file(sound)
    pattern = None
    if clamp(n) > 1:
        try:
            pattern = render(n, src=src)
        except Exception:
            pattern = None
    path = pattern or src
    for cmd in (["canberra-gtk-play", "-f", path], ["pw-play", path], ["paplay", path]):
        if shutil.which(cmd[0]):
            return cmd if desktop_ok(cmd[0]) else None
    if sys.platform == "darwin" and shutil.which("afplay"):
        return ["afplay", path] if desktop_ok("afplay") else None
    return None


def sound_on():
    return os.environ.get("PLAUDE_NOTIFY_SOUND", "1").strip() != "0"


def play(sounds):
    """Play [(sound id, n), ...] one after another, never overlapping any other plaude
    sound: one detached queue process (`threadsound.py queue`) takes a lock and runs
    them in turn, so two threads finishing at once ring twice, in sequence. Never
    waits, never raises. PLAUDE_NOTIFY_SOUND=0 plays nothing. Returns the player
    commands queued (each one's last argument is the file), [] when none."""
    if not sound_on():
        return []
    cmds = [c for c in (player_cmd(s, n) for s, n in sounds) if c]
    if not cmds:
        return []
    try:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "queue", json.dumps(cmds)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return []
    return cmds


QUEUE_GAP_SECONDS = 0.35


def run_queue(cmds):
    """Run player commands in turn under the play lock (the `queue` subcommand)."""
    handle = None
    try:
        import fcntl
        os.makedirs(cache_dir(), exist_ok=True)
        handle = open(os.path.join(cache_dir(), "play.lock"), "a")
        fcntl.flock(handle, fcntl.LOCK_EX)
    except (ImportError, OSError):
        handle = None
    try:
        for i, cmd in enumerate(cmds):
            if i:
                time.sleep(QUEUE_GAP_SECONDS)
            if not cmd or not desktop_ok(cmd[0]):  # checked again: never a sandbox's
                continue
            try:
                subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=30)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if handle is not None:
            time.sleep(QUEUE_GAP_SECONDS)  # a gap before the next queue's first sound
    finally:
        if handle is not None:
            handle.close()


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
    if len(argv) == 2 and argv[0] == "queue":
        try:
            cmds = json.loads(argv[1])
        except ValueError:
            return 2
        run_queue([c for c in cmds if isinstance(c, list) and c
                   and all(isinstance(a, str) for a in c)])
        return 0
    sys.stderr.write("usage: threadsound.py render DIR | queue JSON\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

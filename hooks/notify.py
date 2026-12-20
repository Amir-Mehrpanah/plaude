#!/usr/bin/env python3
"""Stop / Notification hook: a desktop notification when Claude is done or needs you.

Stop: "<project> . done" (skipped when the turn took less than PLAUDE_NOTIFY_MIN_SECONDS,
default 20, measured from the last real user message in the transcript; 0 notifies
every time; an unreadable transcript notifies). Notification: a critical
"<project> . needs you" carrying the message.
Muted while the file <config dir>/plaude-muted exists (`plaude-mute` toggles it;
CLAUDE_CONFIG_DIR honoured, default ~/.claude).
notify-send, else osascript on macOS, else nothing. Always exits 0, silently.

Only the user's main session notifies, and it notifies per thread: "done" means the
thread the turn declared (see Thread sounds below) has no work of its own in flight.
Work for other threads never silences it.
  * A payload carrying `agent_id` comes from a subagent (Claude Code's hook schema:
    "Present only when the hook fires from within a subagent ... Use this field (not
    agent_type) to distinguish subagent calls from main-thread calls"). Stop from a
    subagent is skipped. In-process subagents fire SubagentStop, which this hook is
    not registered for.
  * Background work is attributed to threads by code. Each Stop scans the turn (the
    transcript after the last user prompt) for launches: the user entry that carries a
    tool result has `toolUseResult.agentId` (with isAsync / status "async_launched") for
    an Agent run with run_in_background, `toolUseResult.backgroundTaskId` for a shell
    run in (or moved to) the background; the tool_result text is the fallback. These
    ids are the `id` of the payload's `background_tasks` entries (type "subagent" /
    "shell", status "running" / "completed" ...). A still running id not seen before is
    recorded in the session's thread record per launch: under the latest `plaude-thread`
    declaration made in the turn before the launch's transcript timestamp, else under the
    turn's final declaration, else as unattributed (0). So a turn that launches work for
    thread 5 and finishes thread 3 runs `plaude-thread 5` before the launch and
    `plaude-thread 3` last. An id keeps the thread it was first recorded under. Ids no
    longer running are dropped; finished ids are not recorded again.
  * Stop is skipped, with no block, while a running task belongs to the turn's own
    thread, its final declaration; an undeclared turn that just spawned work is waiting
    on it too. Work this turn launched for another thread does not silence it. The
    declarations are consumed. The Stop of a later turn that declares that thread, once its task has
    finished, notifies. Running tasks of other threads, unattributed ones (launched by
    an undeclared turn, or before this version) and entries without an id never
    silence a Stop: a spurious ping is cheaper than the silence this rule exists to end.
    A payload without `background_tasks` (an older CLI) notifies as before.
  * Notification is skipped for notification_type "idle_prompt" (the 60 s idle
    reminder, which also fires while agents run) and "auth_success". Permission
    prompts, elicitation dialogs and untyped notifications always notify, a
    subagent's permission prompt included: it waits on the user too.

Sound: Stop plays "complete", Notification plays "dialog-warning" (freedesktop sound
theme). Player chain: canberra-gtk-play -i <id> (follows the desktop theme and volume),
pw-play <file>, paplay <file>, afplay Glass.aiff on macOS, else silent. The player is
started detached and never waited for. notify-send also gets -h string:sound-name:<id>;
GNOME Shell ignores it, so the explicit player stays the primary source of sound (a
daemon that honoured the hint would double it; none of the common ones do).
PLAUDE_NOTIFY_SOUND=0 disables only the sound; the mute flag silences both.

Thread sounds: a main-session Stop consumes the thread the turn declared
(`plaude-thread <N>`, recorded under the payload's session_id) and plays pattern N,
the sound N times in groups of up to 3, rendered to one WAV by threadsound.py and
played with canberra-gtk-play -f, pw-play, paplay or afplay. No way to render plays
the plain sound as above.
Enforced: a Stop that would notify with sound on, from a session with an id, whose
turn has no declaration made after the turn's last user prompt (the transcript), is
blocked once ({"decision": "block"}); the reason carries the whole rule and the
`plaude-thread list` numbering, so no SessionStart context is needed. The Stop that
follows (stop_hook_active) never blocks: it plays the thread declared now, else the
session's most recent thread, else the plain sound. Subagents, turns whose own thread
still has work running (checked before the block), short turns, mute, PLAUDE_NOTIFY_SOUND=0 and unattended sessions (headless
`claude -p` / SDK: CLAUDE_CODE_SESSION_ATTENDED=0 or CLAUDE_CODE_ENTRYPOINT sdk-*,
where a block would replace the final output) are never blocked. The turn start skips
harness-injected user entries (task notifications, system reminders, command output).
A wrongly typed thread record reads as no declaration and still notifies.
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import threadsound  # noqa: E402

DOT = "\u00b7"


def flag_path():
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return os.path.join(home, "plaude-muted")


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
    return not (threadsound.MARKER in text or text.startswith(HARNESS_PREFIXES))


# Fallbacks for a tool_result whose entry lacks toolUseResult: the texts Claude Code
# writes when it launches a background agent or moves a shell to the background.
LAUNCH_TEXTS = (re.compile(r"Async agent launched[\s\S]*?agentId: ([A-Za-z0-9_-]+)"),
                re.compile(r"running in background with ID: ([A-Za-z0-9_-]+)"),
                re.compile(r"moved to the background \(ID: ([A-Za-z0-9_-]+)\)"))


def launched_ids(entry):
    """Background task ids a transcript entry reports launching: an async Agent's
    toolUseResult.agentId, a background shell's toolUseResult.backgroundTaskId (both are
    the `id` the Stop payload's background_tasks entries carry), else the launch text."""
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
    """Epoch seconds of the last user prompt in the transcript, or None. Tool results,
    meta entries and harness-injected entries (HARNESS_PREFIXES) are not prompts."""
    return scan_turn(path)[0]


def turn_seconds(path):
    """Seconds since the last user prompt in the transcript, or None."""
    start = turn_start(path)
    return None if start is None else time.time() - start


SOUND_DIR = "/usr/share/sounds/freedesktop/stereo"


def play(sound, thread=1):
    """Start a sound player detached; never waits, never raises. thread > 1 plays the
    rendered pattern file for that thread (threadsound.py); 1, or no render, the plain
    sound."""
    if os.environ.get("PLAUDE_NOTIFY_SOUND", "1").strip() == "0":
        return
    pattern = None
    if thread > 1:
        try:
            pattern = threadsound.render(thread)
        except Exception:
            pattern = None
    path = pattern or os.path.join(SOUND_DIR, sound + ".oga")
    first = ["canberra-gtk-play", "-f", pattern] if pattern else ["canberra-gtk-play", "-i", sound]
    for cmd in (first, ["pw-play", path], ["paplay", path]):
        if shutil.which(cmd[0]):
            break
    else:
        if sys.platform == "darwin" and shutil.which("afplay"):
            cmd = ["afplay", pattern or "/System/Library/Sounds/Glass.aiff"]
        else:
            return
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def send(title, body, critical, sound, thread=1):
    play(sound, thread)
    if shutil.which("notify-send"):
        cmd = (["notify-send"] + (["-u", "critical"] if critical else [])
               + ["-h", "string:sound-name:" + sound, "-a", "Claude Code", title, body])
    elif sys.platform == "darwin" and shutil.which("osascript"):
        esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
        cmd = ["osascript", "-e", 'display notification "{}" with title "{}"'.format(esc(body), esc(title))]
    else:
        return
    subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=10)


QUIET_NOTIFICATIONS = ("idle_prompt", "auth_success")


def running_tasks(data):
    """(ids, anonymous): ids of the Stop payload's background tasks still running, and
    how many running entries carry no id."""
    tasks = data.get("background_tasks")
    ids, anonymous = [], 0
    if not isinstance(tasks, list):
        return ids, anonymous
    for task in tasks:
        if isinstance(task, dict) and task.get("status") == "running":
            if isinstance(task.get("id"), str) and task["id"]:
                ids.append(task["id"])
            else:
                anonymous += 1
    return ids, anonymous


def unattended():
    """True for a headless session (`claude -p`, the SDK): no one to hear the sound, and a
    block would replace the session's final output with the reply to it."""
    return (os.environ.get("CLAUDE_CODE_SESSION_ATTENDED", "").strip() == "0"
            or os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").strip().startswith("sdk"))


def main():
    if os.path.exists(flag_path()):
        return
    data = json.load(sys.stdin)
    project = os.path.basename((data.get("cwd") or os.getcwd()).rstrip("/")) or "claude"
    event = data.get("hook_event_name")
    if event == "Stop":
        if data.get("agent_id"):
            return
        session = data.get("session_id")
        start, launched = None, []
        if data.get("transcript_path"):
            try:
                start, launched = scan_turn(data["transcript_path"])
            except Exception:
                start, launched = None, []
        try:
            minimum = float(os.environ.get("PLAUDE_NOTIFY_MIN_SECONDS", "20"))
        except ValueError:
            minimum = 20.0
        try:
            record = threadsound.load(session) if session else {"threads": {}}
        except Exception:
            record = {"threads": {}}
        reentered = bool(data.get("stop_hook_active"))
        # Attribute each of this turn's background launches to the thread declared before
        # it (else the turn's final declaration), then stay silent while the final
        # declared thread's own work runs: this turn is a wait, not its end.
        try:
            thread_now = threadsound.declared(record, start)
        except Exception:
            thread_now = None
        running, _ = running_tasks(data)
        listed = isinstance(data.get("background_tasks"), list)
        if listed:  # finished work needs no record: it can silence nothing
            live = set(running)
            launched = [item for item in launched if item[0] in live]
        try:
            new = threadsound.attribute(record, launched, thread_now, start)
            pruned = listed and threadsound.prune(record, running)
            if session and (new or pruned):
                threadsound.save(session, record)
        except Exception:
            new = [item[0] for item in launched]
        if threadsound.own_running(record, running, thread_now, new):
            try:
                threadsound.take(session)
            except Exception:
                pass
            return
        # Re-entered after our own block: the turn was long enough when we blocked.
        if not (reentered and record.get("blocked")):
            if minimum > 0 and start is not None and time.time() - start < minimum:
                try:
                    threadsound.take(session)
                except Exception:
                    pass
                return
        sound = os.environ.get("PLAUDE_NOTIFY_SOUND", "1").strip() != "0"
        try:
            undeclared = threadsound.declared(record, start) is None
        except Exception:
            undeclared = True
        if (sound and session and not reentered and not unattended() and undeclared):
            # Enforced, not asked: the turn goes back to the session once, with the rule.
            try:
                threadsound.mark_blocked(session, record)
            except OSError:
                pass
            sys.stdout.write(json.dumps({"decision": "block",
                                         "reason": threadsound.block_reason(record)}))
            return
        try:
            thread = threadsound.take(session, start, fallback=reentered)
        except Exception:
            thread = 1  # a broken record still notifies, with the plain sound
        send("{} {} done".format(project, DOT), "Waiting for you", False, "complete", thread)
    elif event == "Notification":
        if data.get("notification_type") in QUIET_NOTIFICATIONS:
            return
        send("{} {} needs you".format(project, DOT), data.get("message") or "", True, "dialog-warning")


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        pass
    sys.exit(0)

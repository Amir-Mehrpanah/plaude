#!/usr/bin/env python3
"""Stop / SubagentStop / Notification hook: desktop notifications, one per finished thread.

Thread state (numbering, declarations, task attribution, finished detection) is
hooks/threads.py; audio (patterns, players, the play queue) is hooks/threadsound.py.
This hook reads the payload, asks the one, and hands the result to the other.

Stop: "<project> . done" for the thread the turn declared (`plaude-thread <N>`), with
pattern N (the sound N times, grouped in threes). Skipped when the turn took less than
PLAUDE_NOTIFY_MIN_SECONDS (default 20, from the last real user prompt in the
transcript; 0 notifies every time; an unreadable transcript notifies). Notification: a
critical "<project> . needs you" carrying the message, except notification_type
"idle_prompt" (the 60 s idle reminder) and "auth_success".
Muted while <config dir>/plaude-muted exists (`plaude-mute` toggles it; CLAUDE_CONFIG_DIR
honoured, default ~/.claude): no sound, pop-up or block, but Stop and SubagentStop still
update the record (tasks end, finished threads are marked rung and freed), so a thread
that finished while muted never rings late after unmuting. PLAUDE_NOTIFY_SOUND=0: pop-ups only.
notify-send, else osascript on macOS, else no pop-up. Always exits 0, silently.
The pop-up carries no sound hint: GNOME Shell plays a notify-send `sound-name` hint from
the desktop sound theme when the banner shows, which would ring a second sound on top of
plaude's own player (threadsound.py, the only sound source).

Event log: one JSON line per hook call appended to <config dir>/plaude-logs/notify.jsonl
(time, event, session, muted, threads rung, the sound files queued, or "silent" with the
reason). Past LOG_MAX_BYTES the file is moved to notify.jsonl.1 (one old file kept).

Only the user's main session notifies. A payload with `agent_id` comes from a subagent
("Present only when the hook fires from within a subagent"): its Stop is skipped.

A thread rings when its work actually finishes, not when the orchestrator's turn ends:
  * Launches are attributed at the Stop of the turn that made them: the transcript
    after the last user prompt holds each background launch (an async Agent's
    `toolUseResult.agentId`, a background shell's `backgroundTaskId`; the tool_result
    text is the fallback), the same ids as the payload's `background_tasks` entries. A
    launch is recorded under the latest `plaude-thread`
    declaration made before it in the turn, else the turn's final declaration, else 0
    (unattributed, never rings). A launch already over at that Stop (an agent that
    ended inside its launching turn) is finished there: its thread rings at that Stop,
    once, alongside the turn's own thread.
  * A background agent's end: SubagentStop, whose payload carries the agent's
    `agent_id` (= toolUseResult.agentId: the subagent transcript is
    subagents/agent-<agent_id>.jsonl) and the parent session's `background_tasks`. This
    is the earliest signal Claude Code gives (2.1.352 hook events; none exists for a
    shell). The agent counts as ended even if still listed as running.
  * A background shell's end: no hook event fires for it. The next main-session hook
    whose payload lists background_tasks without it sees it ended: a SubagentStop of
    any agent, else the Stop of the turn its <task-notification> wakes.
  * When a thread's last tracked task ends, its pattern plays and it gets a pop-up
    "<project> . thread N done" (finish() in threads.py). Several threads finishing at
    once ring several times, queued so they play in sequence (threadsound.play). An
    id rings once: ended ids move to `done` and are never tracked again.
  * The sound frees the number (threads.played), so it can carry a new topic. The turn
    that reports the result declares the thread again: a report (threads.is_report)
    that neither revives the number nor rings it a second time.
  * A Stop whose own thread (final declaration; for an undeclared turn, work it just
    launched) still has a task running is a wait: silent, not blocked, declarations
    consumed. Work of other threads, unattributed work and ids-less entries never
    silence a Stop. A payload without `background_tasks` (an older CLI) never ends a
    shell; agents still end on SubagentStop.
  * Completion sounds skip the PLAUDE_NOTIFY_MIN_SECONDS rule: a task almost always
    outlived the turn that launched it, so the user was already released from that
    turn; the rule still applies to the Stop's own sound.
Work done inline (no background task) rings at the Stop of the turn whose final
declaration is that thread.

Enforced: a Stop that would notify with sound on, from a session with an id, whose turn
has no declaration made after its last user prompt, is blocked once
({"decision": "block"}); the reason carries the rule and the live numbering. The Stop
that follows (stop_hook_active) never blocks: it plays the thread declared now, else
the session's most recent thread, else the plain sound. Subagents, waits, short turns,
mute, PLAUDE_NOTIFY_SOUND=0 and unattended sessions (CLAUDE_CODE_SESSION_ATTENDED=0 or
CLAUDE_CODE_ENTRYPOINT sdk-*, where a block would replace the final output) are never
blocked. A wrongly typed record reads as no declaration and still notifies.

After a change to the record the status cue is pushed to the plaude tmux servers
(`plaude-mute sync`, detached).
"""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import threads  # noqa: E402  (thread state)
import threadsound  # noqa: E402  (audio)

# The transcript readers live with the thread state; kept here under their old names.
from threads import (HARNESS_PREFIXES, entry_text, epoch, is_prompt,  # noqa: E402,F401
                     launched_ids, scan_turn, tail_lines, turn_start)

DOT = "\u00b7"
SOUND_DIR = threadsound.SOUND_DIR
MUTE_SCRIPT = os.path.join(os.path.dirname(HERE), "bin", "plaude-mute")
QUIET_NOTIFICATIONS = ("idle_prompt", "auth_success")
LOG_MAX_BYTES = 1 << 20


def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def flag_path():
    return os.path.join(config_dir(), "plaude-muted")


def log_path():
    return os.path.join(config_dir(), "plaude-logs", "notify.jsonl")


def log_event(event, session, muted, notices):
    """Append one JSON line for this hook call; past LOG_MAX_BYTES the log is rotated to
    notify.jsonl.1 first. Never raises."""
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "event": event,
             "session": session, "muted": bool(muted),
             "threads": [n for _, n in notices.sounds]}
    if notices.played:
        entry["sounds"] = [cmd[-1] for cmd in notices.played]
    else:
        entry["sounds"] = "silent"
        entry["reason"] = notices.silent_reason()
    try:
        path = log_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            if os.path.getsize(path) > LOG_MAX_BYTES:
                os.replace(path, path + ".1")
        except OSError:
            pass
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")
    except Exception:
        pass


def popup(title, body, critical, sound):
    # No `-h string:sound-name:...`: GNOME Shell plays that hint itself (from the desktop
    # theme), a second sound on top of threadsound's. The sound argument is unused here.
    if shutil.which("notify-send"):
        cmd = (["notify-send"] + (["-u", "critical"] if critical else [])
               + ["-a", "Claude Code", title, body])
    elif sys.platform == "darwin" and shutil.which("osascript"):
        esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
        cmd = ["osascript", "-e", 'display notification "{}" with title "{}"'.format(esc(body), esc(title))]
    else:
        return
    try:
        subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pass


class Notices:
    """The sounds and pop-ups one hook call owes, collected while the record is locked
    and given out after it is released (a slow notify-send never holds the lock). All
    sounds go to one play queue, so they play in sequence."""

    def __init__(self, quiet=False):
        self.sounds, self.popups, self.quiet = [], [], quiet
        self.played, self.reason = [], None  # for the event log

    def add(self, title, body, critical, sound, thread=1):
        self.sounds.append((sound, thread))
        self.popups.append((title, body, critical, sound))

    def silent_reason(self):
        if self.quiet:
            return "muted"
        if not self.sounds:
            return self.reason or "nothing to ring"
        if not threadsound.sound_on():
            return "sound off (PLAUDE_NOTIFY_SOUND=0)"
        return "no player"

    def give(self):
        if self.quiet:  # muted: the record changed, nothing is heard or shown
            return
        self.played = threadsound.play(self.sounds) or []
        for args in self.popups:
            popup(*args)


def ring(project, record, numbers, notices):
    """Done notices for the threads in `numbers`, in order; each number is then freed."""
    names = record.get("threads") or {}
    for n in numbers:
        label = (names.get(str(n)) or {}).get("label") or ""
        notices.add("{} {} thread {} done".format(project, DOT, n), label or "Waiting for you",
                    False, "complete", n)
        threads.played(record, n)


def sync_cue():
    """Push the status cue to the plaude tmux servers (`plaude-mute sync`), detached."""
    if not shutil.which("tmux") or not os.path.exists(MUTE_SCRIPT):
        return
    try:
        subprocess.Popen(["sh", MUTE_SCRIPT, "sync"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError:
        pass


def running_tasks(data):
    """(ids, anonymous): ids of the payload's background tasks still running, and how
    many running entries carry no id."""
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


def snapshot(record):
    return json.dumps(record, sort_keys=True)


def save_if_changed(session, record, before):
    if session and snapshot(record) != before:
        try:
            threads.save(session, record)
        except OSError:
            return False
        return True
    return False


def stop_turn(data, project, session, record, start, launched, notices):
    """The Stop decision on the loaded record (changed in place), its notices added to
    `notices`. Returns the block reason when the turn is sent back, else None."""
    try:
        minimum = float(os.environ.get("PLAUDE_NOTIFY_MIN_SECONDS", "20"))
    except ValueError:
        minimum = 20.0
    reentered = bool(data.get("stop_hook_active"))
    running, _ = running_tasks(data)
    listed = isinstance(data.get("background_tasks"), list)
    try:
        thread_now = threads.declared(record, start)
        # Every launch of the turn is attributed, including one already over (an agent
        # that ended before this Stop, whose SubagentStop found it untracked): finish()
        # then ends it here, so its thread rings now.
        new = threads.attribute(record, launched, thread_now, start)
        finished = threads.finish(record, set(running) if listed else None)
    except Exception:
        thread_now, new, finished = None, [item[0] for item in launched], []
    # Threads whose last task just ended ring now, each once: for a shell, or an agent
    # launched and ended within the turn, this Stop is the earliest hook that sees it.
    ring(project, record, finished, notices)
    if threads.own_running(record, running, thread_now, new):
        threads.consume(record, start)  # a wait, not the end
        notices.reason = "wait: the turn's thread still runs"
        return None
    # Re-entered after our own block: the turn was long enough when we blocked.
    if not (reentered and record.get("blocked")):
        if minimum > 0 and start is not None and time.time() - start < minimum:
            threads.consume(record, start)
            notices.reason = "short turn"
            return None
    sound = threadsound.sound_on()
    if (sound and session and not reentered and not unattended() and not notices.quiet
            and thread_now is None):
        record["blocked"] = time.time()  # enforced, not asked: back once, with the rule
        notices.reason = "blocked: no thread declared"
        return threads.block_reason(record)
    n = thread_now
    if n is None and reentered:
        n = threads.latest(record)
    if n and (n in finished or (start is not None and threads.sounded_since(record, n, start))):
        notices.reason = "already rang (a report)"  # at this Stop, or since the prompt
    else:
        notices.add("{} {} done".format(project, DOT), "Waiting for you", False, "complete",
                    n or 1)
        if n:
            threads.played(record, n)
    threads.consume(record, start)
    return None


def on_stop(data, project, quiet=False):
    """The Stop hook; returns its Notices (for the event log)."""
    if data.get("agent_id"):
        notices = Notices(quiet)
        notices.reason = "subagent"
        return notices
    session = data.get("session_id")
    start, launched = None, []
    if data.get("transcript_path"):
        try:
            start, launched = scan_turn(data["transcript_path"])
        except Exception:
            start, launched = None, []
    with threads.locked(session):
        try:
            record = threads.load(session) if session else threads.sanitize({})
        except Exception:
            record = threads.sanitize({})
        before = snapshot(record)
        notices = Notices(quiet)
        reason = stop_turn(data, project, session, record, start, launched, notices)
        changed = save_if_changed(session, record, before)
    notices.give()
    if reason is not None:
        sys.stdout.write(json.dumps({"decision": "block", "reason": reason}))
    if changed:
        sync_cue()
    return notices


def on_subagent_stop(data, project, quiet=False):
    """A background agent ended: ring every thread whose last task this was. The
    payload's background_tasks (the parent session's) also ends shells no longer
    listed. Agents the record does not track (foreground ones, Claude Code's own,
    ones a subagent launched) change nothing. Returns its Notices (for the event log)."""
    session, agent = data.get("session_id"), data.get("agent_id")
    untracked = Notices(quiet)
    untracked.reason = "untracked agent"
    if not (session and isinstance(agent, str) and agent):
        return untracked
    if not os.path.exists(threads.state_path(session)):
        return untracked
    running, _ = running_tasks(data)
    listed = isinstance(data.get("background_tasks"), list)
    with threads.locked(session):
        record = threads.load(session)
        before = snapshot(record)
        finished = threads.finish(record, (set(running) - {agent}) if listed else None,
                                  ended={agent})
        notices = Notices(quiet)
        ring(project, record, finished, notices)
        changed = save_if_changed(session, record, before)
    if not finished:
        notices.reason = "no thread finished"
    notices.give()
    if changed:
        sync_cue()
    return notices


def on_notification(data, project, quiet=False):
    notices = Notices(quiet)
    if data.get("notification_type") in QUIET_NOTIFICATIONS:
        notices.reason = "quiet notification type " + data["notification_type"]
        return notices
    notices.add("{} {} needs you".format(project, DOT), data.get("message") or "", True,
                "dialog-warning")
    notices.give()
    return notices


def main():
    # Muted: completions are still processed (tasks end, threads are marked rung and
    # freed), silently, so nothing rings late after unmuting; nothing blocks.
    muted = os.path.exists(flag_path())
    data = json.load(sys.stdin)
    project = os.path.basename((data.get("cwd") or os.getcwd()).rstrip("/")) or "claude"
    event = data.get("hook_event_name")
    notices = None
    if event == "Stop":
        notices = on_stop(data, project, muted)
    elif event == "SubagentStop":
        notices = on_subagent_stop(data, project, muted)
    elif event == "Notification":
        notices = on_notification(data, project, muted)
    if notices is not None:
        log_event(event, data.get("session_id"), muted, notices)


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        pass
    sys.exit(0)

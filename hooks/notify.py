#!/usr/bin/env python3
"""Stop / SubagentStop / Notification hook: desktop notifications, one per finished thread;
on UserPromptSubmit / SessionStart, a reminder of idle threads (additionalContext); on
SessionStart also the user's rules for all projects, the MEMORY.md in the config dir
(memorylayout.global_context()), in every session, muted, unattended or the planner run. They
come here and not in the briefing, whose size budget has no room for them; each hook's context
has a limit of its own.

Thread state (numbering, declarations, task attribution, finished detection) is
hooks/threads.py; audio (patterns, players, the play queue) is hooks/threadsound.py.
This hook reads the payload, asks the one, and hands the result to the other.

Stop: "<project> . thread N done" for each thread complete at this Stop
(threads.completed(): its queue of pending tasks went empty), with
pattern N (the sound N times, in pairs then a single, as its glyph reads). A thread
opened and finished within a turn shorter than PLAUDE_NOTIFY_MIN_SECONDS (default 20,
from the last real user prompt in the transcript; 0 notifies every time; an unreadable
transcript notifies) is freed silently. `plaude-thread N --wait <reason>` plays the needs-you notice itself, at once
(needs_you()). A session that never declared a
thread gets the plain "<project> . done" at a long turn's end. Notification: a
critical "<project> . needs you" carrying the message, except notification_type
"idle_prompt" (the 60 s idle reminder) and "auth_success".
Muted while <config dir>/plaude-muted exists (`plaude-mute` toggles it; CLAUDE_CONFIG_DIR
honoured, default ~/.claude): no sound or pop-up, and nothing else changes: the Stop
still blocks a turn that left a thread idle, the idle reminder still comes, and Stop and
SubagentStop update the record as ever (tasks end, finished threads are marked rung and
freed), so a thread that finished while muted never rings late after unmuting. PLAUDE_NOTIFY_SOUND=0: pop-ups only.
notify-send, else osascript on macOS, else no pop-up. Always exits 0, silently.
Never from a sandbox (threadsound.sandboxed(): $HOME is not the account's home, or
CLAUDE_CONFIG_DIR is not a ~/.claude* of the real home, or the config / XDG state dir is
under a temp dir): the notice is logged with reason "sandbox" and nothing is spawned.
PLAUDE_NOTIFY_SANDBOX_OK=1 lets a test observe its own stub notify-send / player, and
only a stub (threadsound.is_stub(): not a system binary); a real one is never run.
The pop-up carries no sound hint: GNOME Shell plays a notify-send `sound-name` hint from
the desktop sound theme when the banner shows, which would ring a second sound on top of
plaude's own player (threadsound.py, the only sound source).

Event log: one JSON line per hook call appended to <config dir>/plaude-logs/notify.jsonl
(time, event, session, muted, threads rung, the sound files queued, or "silent" with the
reason). Past LOG_MAX_BYTES the file is moved to notify.jsonl.1 (one old file kept).

Only the user's main session notifies. A payload with `agent_id` comes from a subagent
("Present only when the hook fires from within a subagent"): its Stop is skipped.

A thread rings once, when its queue goes from non-empty to empty: its tasks are its
running background agents, workflows and shells, and the orchestrator's own open tasks
(`plaude-thread N --task` with `--after` or `--hold`, closed by `--close`, all of them by `--done`). The
orchestrator's own task keeps a thread from ringing between its agents:
  * An agent or workflow launch joins its thread's queue at its PostToolUse
    (hooks/agent-named.py, which also names it). Other launches are attributed at the
    Stop of the turn that made them: the transcript
    after the last user prompt holds each background launch (an async Agent's
    `toolUseResult.agentId`, a background shell's `backgroundTaskId`; the tool_result
    text is the fallback), the same ids as the payload's `background_tasks` entries. A
    launch is recorded under the latest `plaude-thread` declaration made before it in
    the turn, else the turn's final declaration, else 0 (unattributed).
  * Tasks end on SubagentStop (an agent: its `agent_id`, the earliest signal Claude Code
    gives) or at the next main-session hook whose `background_tasks` no longer lists
    them (a shell: no hook fires for it). Ended ids move to `done`, never tracked again.
  * "Thread finished" is decided in one place, threads.drain() (its queue just went
    empty: state done, listed by threads.completed()), and sounded in one place, ring():
    at the SubagentStop of the agent whose end emptied it, else at the turn's Stop (an
    own task closed, or a task seen gone there), once (the sound frees the number,
    threads.played).
  * A report (threads.is_report: declaring a number that rang since the prompt) neither
    revives nor rings it again.

Enforced, for the threads a turn worked on only: a Stop with sound on, from a session
with an id, is blocked once ({"decision": "block"}) when a thread this turn touched
(threads.stuck(): declared since the turn's start, or one of its tasks ended during the
turn) is idle (threads.idle(): open, nothing of it running, no own task open, neither done
nor `--wait`: it would stall silently). The reason (threads.block_reason) names those
threads, the command that fixes it and a pointer to the rule; a blocked Stop rings nothing (the turn goes on). The Stop that follows
(stop_hook_active) never blocks. Mute does not change it (mute silences sounds and
pop-ups only). Subagents, PLAUDE_NOTIFY_SOUND=0 and unattended
sessions (CLAUDE_CODE_SESSION_ATTENDED=0 or CLAUDE_CODE_ENTRYPOINT sdk-*, where a block
would replace the final output) are never blocked. A wrongly typed record reads as no
declaration.

Not blocked: a turn that only replies or sends a message (no declaration, nothing
launched): "no thread declared" is a log reason only. Nor idle threads from earlier turns
(Claude Code labels every Stop block "Stop hook reported a problem"): the Stop logs them
(the event log's `idle`), never rung (the user hears a thread only when it is done or
waits on them), and the next UserPromptSubmit or SessionStart hands Claude their names
and the commands that close them as additionalContext (on_prompt()); a prompt typed while
a turn runs says nothing of the threads that turn works on. The same context names the
queued tasks that are due (threads.due()), at once and then every 30 minutes. The reminder does not come with sound off or in an unattended session, where nothing blocks.

After a change to the record the status cue is pushed to the plaude tmux servers
(`plaude-mute sync`, detached). A thread that rang blinks on
the band until the user's own next prompt (one waiting on the user never blinks):
UserPromptSubmit clears it (threads.seen(),
on_seen()), muted, unattended or not, but not one Claude Code submits by itself (a task
notification, an agent's hand-back, a /loop or scheduled fire, a usage-reset continuation:
from_user(), by the hook input's `source` or the prompt's opening), which can land seconds
after the ring.

Plan autosync (hooks/autosync.py): every thread that rings done (ring(), once its queue
went empty), muted or not (mute silences the sound and pop-up, not the
decision), is handed with its label and report to the planner, which records it in the
session's PLANS_DIR tree; so is work no thread number names: a tracked agent launched
under no thread when it ends, and a Stop that gives the plain turn-end notice (a session
that never declared a thread). A thread's report is built from its own record
(threads.history), never from what ended in the ringing call: every task attributed to
it since it opened (an agent's SubagentHandback, else its last message; a shell has
none), then the last message of the turn that marked it done. `--wait`, an agent's end
that empties no queue, blocks and short turns sync nothing. The outcome is the
event log's `autosync` field; a sync refused because the hooks' Python wrapper does not run is
told to the user at the next prompt or session start (on_prompt()). Inside the planner run
(threads.autosync_child(): PLAUDE_AUTOSYNC_CHILD=1 in an unattended session)
this hook only adds the rules for all projects: no record, no sound, no sync.
"""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import autosync  # noqa: E402  (the planner records finished threads)
import rules  # noqa: E402  (the briefing's rule behind the block)
import threads  # noqa: E402  (thread state)
import threadsound  # noqa: E402  (audio)
import tmuxpath  # noqa: E402

# The transcript readers live with the thread state; kept here under their old names.
from threads import (HARNESS_PREFIXES, entry_text, epoch, is_prompt,  # noqa: E402,F401
                     launched_ids, scan_turn, tail_lines, turn_start)
# Who is at the session: one test, shared with hooks/agent-named.py (threads.py).
from threads import unattended  # noqa: E402,F401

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
             "threads": list(notices.threads)}
    if notices.played:
        entry["sounds"] = [cmd[-1] for cmd in notices.played]
    else:
        entry["sounds"] = "silent"
        entry["reason"] = notices.silent_reason()
    if notices.autosync:
        entry["autosync"] = notices.autosync
    if notices.idle:
        entry["idle"] = list(notices.idle)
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
    # Never from a sandbox (threadsound.desktop_ok(): a temp HOME or config dir): a
    # test or trial run must not reach the user's desktop.
    if shutil.which("notify-send"):
        if not threadsound.desktop_ok("notify-send"):
            return
        cmd = (["notify-send"] + (["-u", "critical"] if critical else [])
               + ["-a", "Claude Code", title, body])
    elif sys.platform == "darwin" and shutil.which("osascript"):
        if not threadsound.desktop_ok("osascript"):
            return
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
        self.threads, self.played, self.reason = [], [], None  # for the event log
        self.idle = []  # idle threads left from earlier turns (Stop): logged, not blocked
        self.finished = []  # [{"thread", "label", "report": () -> text}]: for autosync
        self.autosync = None  # what autosync.request did, for the event log
        self.sandbox = False  # a sandbox: nothing reaches the desktop (event log reason)

    def add(self, title, body, critical, sound, thread=1, pattern=None):
        """Queue `sound` as pattern `pattern` (default: the thread number) and its pop-up;
        `thread` is the number the event log records."""
        self.sounds.append((sound, thread if pattern is None else pattern))
        self.threads.append(thread)
        self.popups.append((title, body, critical, sound))

    def silent_reason(self):
        if self.quiet:
            return "muted"
        if self.sandbox:
            return "sandbox"
        if not self.sounds:
            return self.reason or "nothing to ring"
        if not threadsound.sound_on():
            return "sound off (PLAUDE_NOTIFY_SOUND=0)"
        return "no player"

    def give(self):
        if self.quiet:  # muted: the record changed, nothing is heard or shown
            return
        if ((self.sounds or self.popups) and threadsound.sandboxed() is not None
                and not threadsound.opted_in()):
            self.sandbox = True  # logged with reason "sandbox"; nothing is spawned
            return
        self.played = threadsound.play(self.sounds) or []
        for args in self.popups:
            popup(*args)


def ring(project, record, numbers, notices, data=None, closing=None, known=None,
         ended=None):
    """Done notices for the threads in `numbers`, in order; each number is then freed.
    The one place a thread's finished sound is queued; `numbers` always comes from
    threads.completed() (its queue went empty). The one place, too,
    where a finished thread is handed to autosync (notices.finished, given out by
    sync_plans()), with a report built from that thread's own record
    (threads.history()), whichever hook rings it: the reports of every task attributed
    to it since it opened (agents that ended at earlier hooks included), then the
    message that closed the turn which marked it done. `data` is the payload (the
    transcripts' paths); `closing` (epoch, getter): this Stop's close time and last
    message, used for a thread this Stop closed; `known` {task id: getter}: reports the
    hook already holds (the SubagentStop's own agent); `ended` {task id: thread}: the
    tasks that ended in this call, counted in their thread's work too (a record written
    before `work` was kept)."""
    names = record.get("threads") or {}
    data = data or {}
    for n in numbers:
        label = (names.get(str(n)) or {}).get("label") or ""
        notices.add("{} {} thread {} done".format(project, DOT, n), label or "Waiting for you",
                    False, "complete", n)
        work, closed = threads.history(record, n)
        work += [i for i, k in (ended or {}).items() if k == n and i not in work]
        if closing is not None and closed == closing[0]:
            last = closing[1]
        else:
            last = (lambda closed=closed: autosync.closing_report(data, closed))
        notices.finished.append({"thread": n, "label": label, "report": lazy(
            lambda work=work, last=last: autosync.thread_report(data, work, last, known))})
        threads.played(record, n)


def names_of(record):
    return record.get("threads") or {}


def needs_you(project, n, reason, quiet=False):
    """The needs-you notice for thread n waiting on the user (`plaude-thread N --wait`):
    the critical pop-up "<project> . thread N needs you" with `reason`, and the one plaude
    sound (threadsound.sound_file(), played once: never thread N's done pattern), at once.
    "Needs you" differs from "done" in the pop-up text and the band's marker, not the
    sound. Returns the Notices."""
    notices = Notices(quiet)
    notices.add("{} {} thread {} needs you".format(project, DOT, n), reason or "", True,
                "complete", n, pattern=1)
    notices.give()
    log_event("Wait", os.environ.get("CLAUDE_CODE_SESSION_ID"), quiet, notices)
    return notices


def sync_plans(notices, data, event):
    """Hand the threads that rang to the planner (hooks/autosync.py), after the record's
    lock is released (a report, a transcript read, is taken only once a sync is due).
    Never raises."""
    try:
        notices.autosync = autosync.request(notices.finished, data, event)
    except Exception:
        notices.autosync = "skipped: error"


def sync_cue():
    """Push the status cue to the plaude tmux servers (`plaude-mute sync`), detached."""
    if not tmuxpath.found() or not os.path.exists(MUTE_SCRIPT):
        return
    try:
        subprocess.Popen(["sh", MUTE_SCRIPT, "sync"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError:
        pass


def lazy(compute):
    """`compute`, run at most once, on first call (a transcript is read only when a
    thread actually rang)."""
    cache = []

    def get():
        if not cache:
            try:
                cache.append(compute())
            except Exception:
                cache.append("")
        return cache[0]
    return get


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


def stop_turn(data, project, session, record, start, launched, notices, turn=None):
    """The Stop decision on the loaded record (changed in place), its notices added to
    `notices`. Returns the block reason when the turn is sent back, else None."""
    try:
        minimum = float(os.environ.get("PLAUDE_NOTIFY_MIN_SECONDS", "20"))
    except ValueError:
        minimum = 20.0
    reentered = bool(data.get("stop_hook_active"))
    running, _ = running_tasks(data)
    listed = isinstance(data.get("background_tasks"), list)
    owners = {}
    try:
        thread_now = threads.turn_thread(record, turn)
        # Every launch of the turn is attributed, including one already over (an agent
        # that ended before this Stop, whose SubagentStop found it untracked).
        opened = turn["opened"] if turn and turn["harness"] else None
        before = [i for i in launched if opened and i[1] is not None and i[1] < opened]
        new = threads.attribute(record, before, threads.declared(record, start), start)
        new += threads.attribute(record, [i for i in launched if i not in before], thread_now,
                                 opened or start)
        # A launch whose reply named no task id (agent-named.py kept it on its thread)
        # takes the running ids still untracked: what runs stays on the band.
        new += threads.adopt_kept(record, running if listed else None)
        owners = dict(record.get("tasks") or {})  # task id -> thread, before ending any
        threads.finish(record, set(running) if listed else None)
        threads.drop_pending(record)  # every launch of the turn has returned by now
        ended = [i for i in owners if i not in (record.get("tasks") or {})]
        # Only the idle threads this turn worked on send it back; older ones are logged
        # and named to Claude at the next prompt (on_prompt()), never rung: the user hears
        # a thread only when it is done or waits on them.
        over = [owners[i] for i in ended if owners[i]]
        stalled = threads.stuck(record, start, over)
        older = [n for n in threads.idle(record) if n not in stalled]
    except Exception:
        thread_now, new, stalled, older = None, [item[0] for item in launched], [], []
        over = []
    ended = [i for i in owners if i not in (record.get("tasks") or {})]
    report = lazy(lambda: autosync.stop_report(data))
    for i in ended:  # undeclared work: an agent tracked under no thread is synced alone
        if not owners.get(i):
            notices.finished.append({"thread": None, "label": "",
                                     "report": lazy(lambda i=i: autosync.agent_report(data, i))})
    # Re-entered after our own block: the turn was long enough when we blocked.
    short = (not (reentered and record.get("blocked")) and minimum > 0
             and start is not None and time.time() - start < minimum)
    # Logged only: a turn that declared nothing and launched nothing leaves nothing behind.
    undeclared = (thread_now is None and not short
                  and not threads.own_running(running, new))
    notices.idle = older
    if threadsound.sound_on() and session and not reentered and not unattended():
        # muted or not: mute only silences
        queued = threads.send_back(record, start, over)
        if stalled or queued:
            record["blocked"] = time.time()  # enforced, not asked: back once
            said = ["thread {} idle".format(stalled)] if stalled else []
            if queued:
                said.append("queued tasks of thread {}".format(sorted({n for n, _ in queued})))
            notices.reason = "blocked: " + ", ".join(said)
            text = threads.block_reason(record, stalled, queued)
            return rules.tied("ending", text) if stalled else rules.tied("queue", text)
    closed = time.time()
    threads.close(record, closed)  # this turn's end closes the threads it marked done
    done = threads.completed(record)
    names = record.get("threads") or {}
    quiet = [n for n in done if short and (names.get(str(n)) or {}).get("opened", 0) >= start]
    for n in quiet:
        threads.played(record, n, blink=False)  # opened and done within a short turn: watched, never rang
    ring(project, record, [n for n in done if n not in quiet], notices, data,
         closing=(closed, report), ended={i: owners.get(i) for i in ended})
    if not names and not short and not threads.own_running(running, new):
        # A session that never declared a thread (no session id, headless, sound off):
        # the plain turn-end notice, as before threads, unless its own launches still run.
        # Its turn syncs too, under no thread number.
        notices.add("{} {} done".format(project, DOT), "Waiting for you", False, "complete")
        notices.finished.append({"thread": None, "label": "", "report": report})
    if not notices.sounds:
        notices.reason = ("short turn" if short else "wait: work still runs" if running
                          else "no thread declared" if undeclared else "no thread done")
    threads.consume(record, start)
    return None


def on_stop(data, project, quiet=False):
    """The Stop hook; returns its Notices (for the event log)."""
    if data.get("agent_id"):
        notices = Notices(quiet)
        notices.reason = "subagent"
        return notices
    session = data.get("session_id")
    start, launched, turn = None, [], None
    if data.get("transcript_path"):
        try:
            start, launched = scan_turn(data["transcript_path"])
            turn = threads.read_turn(data["transcript_path"])
        except Exception:
            start, launched, turn = None, [], None
    with threads.locked(session):
        try:
            record = threads.load(session) if session else threads.sanitize({})
        except Exception:
            record = threads.sanitize({})
        before = snapshot(record)
        notices = Notices(quiet)
        reason = stop_turn(data, project, session, record, start, launched, notices, turn)
        threads.update_waits(record)  # a plan node may have finished meanwhile
        changed = save_if_changed(session, record, before)
    notices.give()
    sync_plans(notices, data, "Stop")
    if reason is not None:
        sys.stdout.write(json.dumps(rules.block(reason.rules, reason)))
    if changed:
        sync_cue()
    return notices


def on_subagent_stop(data, project, quiet=False):
    """A background agent ended: the tracked tasks now over (this agent, and, from the
    payload's background_tasks (the parent session's), shells no longer listed) end. A
    thread rings here only when this emptied its queue and the orchestrator had already
    called it done (threads.finish(), drain()): no other
    thread rings at an agent's end (one whose own last task was closed rings at its
    turn's Stop). Agents the record does not track (foreground ones, Claude Code's own,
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
    report = lazy(lambda: autosync.subagent_report(data))
    with threads.locked(session):
        record = threads.load(session)
        before = snapshot(record)
        owner = (record.get("tasks") or {}).get(agent)  # 0: tracked under no thread
        # Only a thread whose queue this emptied rings.
        finished = threads.finish(record, (set(running) - {agent}) if listed else None,
                                  ended={agent})
        notices = Notices(quiet)
        ring(project, record, finished, notices, data, known={agent: report},
             ended={agent: owner})
        if owner is not None and not owner:  # tracked, launched under no thread
            notices.finished.append({"thread": None, "label": "", "report": report})
        changed = save_if_changed(session, record, before)
    if not finished:
        notices.reason = "no thread complete"
    notices.give()
    sync_plans(notices, data, "SubagentStop")
    if changed:
        sync_cue()
    return notices


def on_notification(data, project, quiet=False):
    notices = Notices(quiet)
    if data.get("notification_type") in QUIET_NOTIFICATIONS:
        notices.reason = "quiet notification type " + data["notification_type"]
        return notices
    notices.add("{} {} needs you".format(project, DOT), data.get("message") or "", True,
                "complete")  # the one agreed sound; the pop-up text says "needs you"
    notices.give()
    return notices


def global_rules():
    """The user's rules for all projects, "" without any; never an error."""
    try:
        import memorylayout
        return memorylayout.global_context(
            os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude"))
    except Exception:
        return ""


def on_prompt(data, event, quiet=False):
    """UserPromptSubmit / SessionStart: one JSON object with the reminder for Claude
    (reminder(), after global_rules() at a session's start) and, for the user, that plan autosync is off (autosync.off_notice()),
    muted or not. Returns the Notices (event log), None when there was nothing to say."""
    try:
        text, notices = reminder(data, event, quiet)
    except Exception:  # a broken record must not cost a session its rules
        text, notices = None, None
    if event == "SessionStart":
        text = "\n".join(filter(None, (global_rules(), text)))
    off = None
    if not unattended() and not data.get("agent_id"):
        try:
            off = autosync.off_notice(data.get("session_id"), event == "SessionStart")
        except Exception:
            pass
    out = {}
    if off:
        out["systemMessage"] = off
        notices = notices or Notices(quiet)
        notices.autosync = "off: " + autosync.WRAPPER_BAD
    if text:
        out["hookSpecificOutput"] = {"hookEventName": event, "additionalContext": text}
    if out:
        sys.stdout.write(json.dumps(out))
    return notices


def reminder(data, event, quiet=False):
    """The idle threads of the session (open, empty
    queue, neither done nor waiting: threads.idle()) named in additionalContext with the
    commands that close them. Context, not a block, so Claude Code shows no hook-problem
    label. Not those a still-running turn works on (threads.in_hand()): a prompt typed, or
    a compaction, during a turn is not its end. Muted or not alike (mute silences sounds and pop-ups only). Nothing where
    nothing is enforced (sound off, unattended: no block, no nudge), nor without a record.
    The shells the running turn started are tracked first (threads.track_shells()).
    A task notification then ends the task it names (threads.end_noticed()); a thread that
    finishes rings at the turn's Stop. Then the queued tasks that are due, held or, at a
    session's start, still waiting are named too (threads.tell()), whatever the running
    turn works on. Returns (text, Notices), (None, None) when there is nothing to say."""
    session = data.get("session_id")
    if (not threadsound.sound_on() or unattended() or not session
            or data.get("agent_id")):
        return None, None
    if not os.path.exists(threads.state_path(session)):
        return None, None
    turn = None
    if data.get("transcript_path") and (event != "SessionStart" or data.get("source") == "compact"):
        try:
            turn = threads.read_turn(data["transcript_path"], data.get("prompt"))
        except Exception:
            pass
    with threads.locked(session):
        try:
            record = threads.load(session)
        except Exception:
            return None, None
        before = snapshot(record)
        if turn:
            threads.track_shells(record, turn)
        ended = event == "UserPromptSubmit" and threads.end_noticed(record, data.get("prompt"))
        named = threads.tell(record, event == "SessionStart", data.get("source") == "compact")
        save_if_changed(session, record, before)
    if ended:
        sync_cue()
    busy = threads.in_hand(record, turn)
    stalled = [n for n in threads.idle(record) if n not in busy]
    queued = threads.queue_notice(record, named)
    text = "\n".join(filter(None, (threads.nudge(record, stalled), queued)))
    if not text:
        return None, None
    notices = Notices(quiet)
    notices.idle = stalled
    said = ["thread {} idle".format(stalled)] if stalled else []
    if queued:
        said.append("queued tasks of thread {}".format(
            sorted({n for group in named for n, _ in group})))
    notices.reason = "nudge: " + ", ".join(said)
    return text, notices


def from_user(data):
    """True when a UserPromptSubmit payload is the user's own prompt. Claude Code fires
    UserPromptSubmit for the turns it starts on its own too, and they are not the user
    attending to a thread: a scheduler fire (/loop wakeup, scheduled task) carries a
    non-empty `source` (loop_wakeup, schedule_wakeup: any value counts); the rest (a
    background task's end notice, a subagent's hand-back, a usage-reset continuation, a
    /loop tick without `source`, ...) only by their text, against the one list of harness
    openings (threads.harness_text()). A payload without a prompt string counts as the
    user's."""
    if data.get("source"):
        return False
    prompt = data.get("prompt")
    if not isinstance(prompt, str):
        return True
    return not threads.harness_text(prompt)


def on_seen(data):
    """UserPromptSubmit from the user (not an agent, not a harness notice: from_user()):
    the threads that rang stop blinking and leave the band (threads.seen()); the band is
    redrawn when one did. Nothing else ends a blink: no timer, no task notification."""
    session = data.get("session_id")
    if (not session or data.get("agent_id") or not from_user(data)
            or not os.path.exists(threads.state_path(session))):
        return
    with threads.locked(session):
        record = threads.load(session)
        before = snapshot(record)
        threads.seen(record)
        changed = save_if_changed(session, record, before)
    if changed:
        sync_cue()


def main():
    if threads.autosync_child():  # the autosync planner run: never a record, sound or sync
        starts = json.load(sys.stdin).get("hook_event_name") == "SessionStart"
        text = global_rules() if starts else ""
        if text:
            sys.stdout.write(json.dumps({"hookSpecificOutput": {
                "hookEventName": "SessionStart", "additionalContext": text}}))
        return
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
    elif event in ("UserPromptSubmit", "SessionStart"):
        if event == "UserPromptSubmit":
            try:
                on_seen(data)
            except Exception:
                pass
        notices = on_prompt(data, event, muted)
    if notices is not None:
        log_event(event, data.get("session_id"), muted, notices)


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        pass
    sys.exit(0)

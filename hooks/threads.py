"""Thread (topic) state for plaude's per-thread notifications. No audio here: the sound
of a thread is hooks/threadsound.py's job; hooks/notify.py joins the two.

One chat can run several threads (topics), numbered 1..9. The main session declares a
thread (`plaude-thread <N> [label]`) before launching background work for it. Each thread
keeps a queue of pending tasks: its running background tasks (agents, workflows, shells)
and the orchestrator's own open tasks (`plaude-thread <N> --task "<text>"` with `--after`
or `--hold`, what it waits for; closed by `--close "<text>"`; `--done` closes them all). The thread is finished exactly when its
queue goes from non-empty to empty (drain()); `--wait` parks it on the user. This module
keeps that record and answers, from hook payloads, which threads are complete
(completed()) and which have stalled (idle()). It also names agents: `<glyph>-<name>`,
one agent per thread and piece of work (reserve(), worker(), used by hooks/agent-named.py).

Record: <config dir>/plaude-threads/<session id>.json, keyed by the hook payload's
`session_id` (the CLAUDE_CODE_SESSION_ID of the session's Bash commands). Fields:
  threads   {"N": {"label", "last", "free", "rang", "blink", "state", "opened", "reason",
            "work", "closed"}}: label,
            last activity and last ring (epoch) per number; `blink`: rang and not yet
            seen (the band blinks it until the user's next prompt, seen()). A
            thread is live until its done sound has played; then it is marked free and
            its number is a slot: held SLOT_HOLD_SECONDS (10 s) after the ring, when the
            same topic (`plaude-thread <same label>`, a resumed agent of it) keeps it,
            then free for any topic, lowest first (assign()). A live thread idle
            STALE_SLOT_SECONDS with nothing queued gives its slot up too (stale()).
            `state` (live threads only): "open" (declared, being worked on), "wait"
            (parked on the user, `--wait`: a drained queue does not finish it) or "done"
            (its queue drained: it rings at the next ringing hook). `opened`: when the topic started (a short Stop does not ring a thread
            opened and done within it). `reason` (waiting only): what the user is asked
            for (`--wait <reason>`). `work`: the task ids attributed to the topic since it
            opened, kept after they end (its plan autosync report, history()). `closed`
            (done only): when the Stop of the turn that marked it done ran (close()); that
            turn's last message is the thread's closing message. `queue`: the
            orchestrator's own open task texts (`--task`). `waits`: {task text: {"after",
            "state", "hold", "told"}} for the queued tasks that wait: `after` is what for,
            {"thread": N, "piece", "label"} (and "own": the task's own thread, waited for until
            nothing runs there) or {"plan": id, "path": its file}; `state` as
            update_waits() last worked it out; `hold` why the task is not started now;
            `told` when it was last named (epoch, tell()). A launch on the thread takes the oldest
            task whose wait is over (start_task()). `piece`: the id of the thread's piece
            of work, new whenever the number goes to another one (new_piece(), save()).
            `pending`: agent launches
            reserved by the PreToolUse naming hook and not yet confirmed by their
            PostToolUse ([{"name", "tool": tool_use_id, "at"}]); they hold a name but are
            not tasks (a refused or failed launch never ran). One marked `kept` (keep():
            its reply named no task id) counts as running until the turn's Stop
            (adopt_kept()).
  current, at   the declaration the next Stop consumes and its time; it counts only if
            made after the turn's last user prompt.
  decls     the turn's declarations as [n, at] pairs, oldest first (consumed with
            `current`).
  carry     [n, at] of the last declaration a Stop consumed. It serves a later turn that
            Claude Code opened itself, until the user's next message (turn_thread()).
  trail     every declaration as [n, at], oldest first, kept across turns (the last
            MAX_TRAIL): where in the main transcript each one was made, so its turns can
            be tagged to threads after the fact (hooks/threadview.py). Older records
            have none: their turns belong to no thread.
  touches   the turn's bare queue edits (`N --task`, `N --close`, no label) as [n, at] pairs:
            they count as work on n this turn (touched(), active()) but, unlike a
            declaration, never set `current` or own a later launch (consumed with it).
  tasks     {task id: N or 0}: each background task (the `id` of a hook payload's
            background_tasks entry; for an agent also SubagentStop's `agent_id`) under
            the thread it was launched for: the latest declaration made before the
            launch in the same turn, else the turn's final declaration, else 0
            (unattributed). Recorded at the Stop of the launching turn; a launch that
            already ended by then is recorded and finished at that same Stop, so its
            thread rings there.
  done      ids already finished: never recorded, nor sounded, again.
  owners    {task id: N}: the thread each task first ran for, kept after it ends, so a
            SendMessage that resumes an ended agent puts it back on that thread.
  names     {task id: agent name}: the `<glyph>-<name>` of each tracked agent (bind(); a
            resumed agent gets its name back on its thread, attribute()).
  roles     {task id: name}: each named agent's name without its glyph (one from its
            task, else its role), kept after it ends, so a resume
            restores its name and holds its thread (one agent per thread).
  workers   {"N": {"id", "name"}}: the agent or workflow that last ran on thread N for its
            current piece of work, live or ended (worker()): outside a Workflow nothing
            else may run there. Set once a launch has started an agent (bind(),
            ran()) or a resume woke one (attribute()); dropped when the thread rings
            (played()) or its slot goes to another label (declare()). `id` is "" when the
            call named none. A record without the field (written before it) gets it from
            the threads' `work` (migrated_workers()).
  braille   the ids in `roles` named while muted (⠇-verifier): a resume gives an agent
            back the name it launched with, whatever the mute state (launch_form()).
  sounded   {"N": epoch}: when N's done sound last played; a Stop whose turn started
            before that and declares N stays silent (the completion already rang).
  blocked   when the Stop hook last sent the turn back (an idle thread the turn touched).
  proc      [pid, start] of the session's Claude Code process (session_process()), as
            the last save under it saw it: the band shows only a session whose process
            still runs (session_live()).
  server    the socket path of the tmux server the session runs on (session_server()), as
            the last save saw it: each server's band shows, and a click on it changes, only
            that server's sessions (latest_session()). Older records have none: it is then
            read from the process (record_server()), and a session whose server stays
            unknown is on no server's band.
  Per thread, also `ended` (when a task of it last ended, finish(): the turn that saw it
  worked on the thread, touched()).

Finished: a thread is complete when its queue drains: the last of its tasks (a tracked
background task ending, finish(); or the orchestrator closing its last own task, close_tasks
through declare()) leaves nothing of it, and it is not waiting (drain() marks it "done";
completed() lists it; hooks/notify.py rings it once). The orchestrator holds the thread
open between agents with an own task. Ids: free ones
are reused lowest first (assign()); past 9 live threads the least recently active
one is reused, those without own tasks first.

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
running work. `live` (not free) only decides numbering. One that rang (only a queue
drained after the orchestrator's `--done` rings, drain()) stays, marked (blinking),
until the user's own next prompt in that session (lingering(): `blink` in its entry; the
UserPromptSubmit hook clears it, seen(), but not for a harness-submitted prompt such as
a task notification) or until its chat was opened (mods/thread-chat, band_seen());
then it leaves the band, with that chat while it is the one shown (`shown`). A thread
waiting on the user never blinks: it stays, marked, until answered.
The cue fits its width by marching, never by cutting (band(), marquee()). The tmux band
of a server reads the most recently changed record of a session that runs on that very
server (latest_session(), record_server(), session_live()), never one of another
project's server: a session that ended shows nothing, so with no session running there
the band is just [project].

    python3 threads.py cue [--session ID | --server SOCKET] [--width N] [--project NAME]
                           [--label-width N]
                                            the status cue, e.g. [\u266adocs, \u266btests]
    python3 threads.py band [same] [--style STYLE] [--shown "SESSION=N[,N] ..."]
                                            the tmux band (with the threads that rang
                                            and await the user's next prompt): the
                                            format, then 1 while it marches, else 0
"""
import contextlib
import datetime
import glob
import json
import os
import re
import sys
import time

try:
    import fcntl
except ImportError:  # not on POSIX: no cross-process lock, best effort
    fcntl = None

if os.path.dirname(os.path.realpath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import threadsound  # noqa: E402  (the glyph table: notes, braille while muted)

MAX_THREADS = 9
MAX_TASKS = 200
MAX_DECLS = 20
MAX_TRAIL = 400      # declarations `trail` keeps across turns
MAX_DONE = 200
MAX_WORK = 50        # task ids a thread's `work` keeps
MAX_QUEUE = 20       # own tasks, and pending launches, a thread keeps
TASK_MAX = 500       # an own task text; a longer one is refused, never cut
TASK_SHOWN = 80      # what a `ready:` line shows of it; records once stored only this
HOLD_MAX = 200       # a stored --hold reason
TOLD_SECONDS = 30 * 60  # a due or held task is named again after this long (tell())
NOTICE_MAX = 400     # queue_notice() stays under this many characters
NOTICE_TASKS = 3     # more tasks than this are only counted
LABEL_MAX = 40       # a stored label
CUE_WIDTH = 60       # the cue's width (cells) when the caller gives none
CUE_FRESH_SECONDS = 12 * 3600  # the tmux cue ignores records older than this
NOTE1, NOTE2 = threadsound.NOTE1, threadsound.NOTE2  # the cue's ids: one, two
MARKER = "[plaude thread sound]"
OPEN, WAIT, DONE = "open", "wait", "done"  # a live thread's state (see the module doc)
STATES = (OPEN, WAIT, DONE)
# The state of a queued task's wait (update_waits()).
WAITING, FINISHED, PARKED, GONE = "waiting", "finished", "parked", "gone"
WAIT_STATES = (WAITING, FINISHED, PARKED, GONE)
WAIT_MARK = " ? "  # the cue's marker after a waiting thread's id: [\u266b ? docs]
# The band draws its "?" in WAIT_FG, or in WAIT_FG_LIGHT on a background (band or
# selected thread) too light for yellow (render_cells()).
WAIT_FG, WAIT_FG_LIGHT = "colour226", "colour88"  # yellow; dark red
LIGHT_BG = "^(yellow|bright(yellow|green|cyan))$"


def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def muted():
    return threadsound.is_muted()


# --- the transcript: turn start and background launches --------------------------------

# A message another Claude session (a subagent's hand-back included) sends this one: the
# text of its user entry (origin.kind "peer", isMeta) and of the UserPromptSubmit `prompt`
# its turn fires, followed by `<agent-message from=...>`.
PEER = "Another Claude session sent a message:"

# User entries the harness writes, not the user, and the turns Claude Code starts on its
# own (UserPromptSubmit fires for them too): background-task notifications, peer and
# subagent messages, system reminders, local slash-command output, `!` shell output,
# interrupt notes, the empty-reply and output-limit nudges, Stop-hook feedback (our own
# block reason), /loop ticks and checks, the usage-limit reset continuation and the
# restart resumes. Matched at the start of the entry's text, or of a UserPromptSubmit
# hook's `prompt` (harness_text()). The hook input carries no origin.kind; its `source`
# marks scheduler fires only (notify.from_user() reads it first), so this one list tells
# the rest of the harness's turns from the user's. Texts from Claude Code's own strings
# and the session transcripts.
HARNESS_PREFIXES = ("[SYSTEM NOTIFICATION - NOT USER INPUT]",
                    "[SCHEDULED TASK - AUTOMATED FIRING OF A CONFIGURED PROMPT]",
                    "<task-notification>", PEER, "<agent-message", "<system-reminder>",
                    "<local-command-stdout>", "<local-command-stderr>",
                    "<local-command-caveat>", "<bash-stdout>", "<bash-stderr>",
                    "[Request interrupted by user", "[Your previous response ",
                    "Your response was cut off because it exceeded the output token limit",
                    "Stop hook feedback",
                    "# Autonomous loop tick", "# Autonomous loop check",
                    "Your claude.ai usage limit has reset.",
                    "Your claude.ai usage is available again",
                    "You can continue now. Continue the task you were working on",
                    "Claude Code restarted in the middle of your last turn.",
                    "Continue from where you left off. This session moved to a new runner",
                    "Continue from where you left off. Note: this session was "
                    "automatically restarted")
# Harness openings with a varying part: "[2 prior /loop wakeups found nothing actionable".
HARNESS_PATTERNS = (re.compile(r"\[\d+ prior /loop wakeups? found nothing actionable"),)


def harness_text(text):
    """True when `text` (a user entry's text or a submitted prompt) opens with harness
    text, not the user's (HARNESS_PREFIXES, HARNESS_PATTERNS); leading space ignored."""
    text = (text or "").lstrip()
    return text.startswith(HARNESS_PREFIXES) or any(p.match(text) for p in HARNESS_PATTERNS)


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
    if entry.get("isCompactSummary"):  # the summary Claude Code writes when it compacts
        return False
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list):
        if any(isinstance(p, dict) and p.get("type") == "tool_result" for p in content):
            return False
    text = entry_text(content)
    return not (MARKER in text or harness_text(text))


# Fallbacks for a tool_result whose entry lacks toolUseResult: the texts Claude Code
# writes when it launches a background agent or moves a shell to the background.
LAUNCH_TEXTS = (re.compile(r"Async agent launched[\s\S]*?agentId: ([A-Za-z0-9_-]+)"),
                re.compile(r"running in background with ID: ([A-Za-z0-9_-]+)"),
                re.compile(r"Workflow launched in background\. Task ID: ([A-Za-z0-9_-]+)"),
                re.compile(r"moved to the background \(ID: ([A-Za-z0-9_-]+)\)"))


def launched_ids(entry):
    """Background task ids a transcript entry reports launching: an async Agent's
    toolUseResult.agentId, a background Workflow's toolUseResult.taskId, a background
    shell's toolUseResult.backgroundTaskId (the `id` hook payloads' background_tasks
    entries carry), else the launch text."""
    if entry.get("type") != "user" or entry.get("isSidechain"):
        return []
    result = entry.get("toolUseResult")
    if isinstance(result, dict):
        ids = []
        if result.get("isAsync") or result.get("status") == "async_launched":
            ids.append(result.get("agentId"))
            ids.append(result.get("taskId"))  # a background Workflow (local_workflow)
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


def response_ids(response):
    """Background task ids a PostToolUse `tool_response` of an Agent or Workflow call
    reports launching (as launched_ids() reads the transcript), [] for a call that ran in
    the foreground."""
    ids = launched_ids({"type": "user", "toolUseResult": response}) if isinstance(response, dict) else []
    if ids:
        return ids
    text = response if isinstance(response, str) else json.dumps(response)
    out = []
    for pattern in LAUNCH_TEXTS:
        out.extend(pattern.findall(text))
    return out


def returned_tools(path, limit=1000000):
    """tool_use_ids that have a tool_result in the transcript's last `limit` bytes."""
    out = set()
    for line in tail_lines(path, limit):
        if '"tool_result"' not in line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        content = ((entry if isinstance(entry, dict) else {}).get("message") or {}).get("content")
        if isinstance(content, list):
            out.update(p["tool_use_id"] for p in content if isinstance(p, dict)
                       and p.get("type") == "tool_result" and isinstance(p.get("tool_use_id"), str))
    return out


def iso_stamp(stamp):
    """An ISO timestamp as Python 3.10's fromisoformat takes it: a trailing Z as +00:00,
    a fraction of any length as 6 digits (padded, or cut to microseconds)."""
    if stamp.endswith("Z"):
        stamp = stamp[:-1] + "+00:00"
    return re.sub(r"\.([0-9]+)", lambda m: "." + m.group(1)[:6].ljust(6, "0"), stamp, count=1)


def epoch(stamp):
    """Epoch seconds of a transcript ISO timestamp, else None."""
    if not isinstance(stamp, str) or not stamp:
        return None
    try:
        return datetime.datetime.fromisoformat(iso_stamp(stamp)).timestamp()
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
        found.extend(reversed(resumes(entry, when)))
    else:
        start = None
    seen, launches = set(), []
    for item in reversed(found):
        key = item[0] if len(item) == 2 else item
        if key not in seen:
            seen.add(key)
            launches.append(item)
    return start, launches


def resumes(entry, when=None):
    """[(agent id, epoch, tool_use_id)] for a SendMessage result in the transcript that
    resumed an ended agent (toolUseResult.resumedAgentId): it runs again."""
    if entry.get("type") != "user" or entry.get("isSidechain"):
        return []
    result = entry.get("toolUseResult")
    agent = result.get("resumedAgentId") if isinstance(result, dict) else None
    if not (isinstance(agent, str) and agent):
        return []
    content = (entry.get("message") or {}).get("content")
    tools = [p.get("tool_use_id") for p in content if isinstance(p, dict)
             and p.get("type") == "tool_result"] if isinstance(content, list) else []
    tool = next((t for t in tools if isinstance(t, str) and t), "")
    return [(agent, when, tool or "{}@{}".format(agent, when))]


def turn_start(path):
    """Epoch seconds of the last user prompt in the transcript, or None."""
    return scan_turn(path)[0]


# Harness entries that open a turn of their own; every other one (Stop-hook feedback, a
# reminder, command output, a nudge) belongs to the turn before it.
OPENERS = ("[SYSTEM NOTIFICATION", "[SCHEDULED TASK", "<task-notification>", PEER,
           "<agent-message", "# Autonomous loop")
NOTICE = re.compile(r"<task-notification>\s*<task-id>([\w-]+)</task-id>")
NOTICE_OVER = re.compile(r"<status>(?:completed|failed|killed|stopped|cancelled|canceled)</status>")
SENDER = re.compile(r"<agent-message from=\"([^\"]+)\"")
LOCAL_COMMAND = ("<command-name>", "<bash-input>")  # typed by the user, run without a turn


def read_turn(path, submitted=None):
    """The turn the transcript ends in, as a dict:
      prompt    epoch of the last user prompt (scan_turn()'s start), or None
      harness   True when Claude Code opened the turn itself (a task's notice, an agent's
                hand-back, a /loop or scheduled fire), False when the user did
      opened    epoch of the entry that opened it
      tasks     the task ids its notices and hand-backs name, `over` those reported ended
                (and not started again since)
      shells    (id, epoch) of the background shells it started that nothing in it reports
                ended or stopped, oldest first
      typed     whether the user typed a message during the turn
      said      epoch of the user's last text, one typed during a turn included (at the
                time Claude got it)
      running   whether the turn still goes on: no final reply, API error or interruption
                after its last step
    `submitted`: a UserPromptSubmit's prompt; its own entry, when already written last,
    is not part of the turn it follows."""
    turn = {"prompt": None, "harness": False, "opened": None, "tasks": set(), "over": set(),
            "shells": [], "typed": False, "said": None, "running": None}
    again, waiting, opening, newest = set(), None, False, True
    halted = set()  # ids a TaskStop stopped

    def notice(text):
        found = (SENDER if text.startswith((PEER, "<agent-message")) else NOTICE).search(text)
        if found:
            turn["tasks"].add(found.group(1))
            if NOTICE_OVER.search(text) and found.group(1) not in again:
                turn["over"].add(found.group(1))

    for line in reversed(tail_lines(path)):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get("isSidechain"):
            continue
        kind, when = entry.get("type"), epoch(entry.get("timestamp"))
        extra = entry.get("attachment")
        if kind == "attachment" and isinstance(extra, dict) and extra.get("type") == "queued_command":
            text = entry_text(extra.get("prompt")).lstrip()
            if extra.get("humanTurn") or not harness_text(text):
                turn["typed"] = turn["typed"] or not turn["harness"]
                waiting = max(waiting or 0, when or 0)  # Claude got it after the entry before it
            elif not turn["harness"]:
                notice(text)
            continue
        if kind not in ("user", "assistant"):
            continue
        if waiting is not None:
            turn["said"] = max(turn["said"] or 0, waiting, when or 0)
            waiting = None
        message = entry.get("message") or {}
        if kind == "assistant":
            newest = opening = False
            if turn["running"] is None:
                turn["running"] = (message.get("stop_reason") in (None, "tool_use", "pause_turn")
                                   and not entry.get("isApiErrorMessage"))
            continue
        content = message.get("content")
        text = entry_text(content).strip()
        result = isinstance(content, list) and any(
            isinstance(p, dict) and p.get("type") == "tool_result" for p in content)
        if newest and not result and submitted and text == submitted.strip():
            newest = False
            continue
        prompt = is_prompt(entry)
        if turn["running"] is None and not entry.get("isCompactSummary"):
            if text.startswith("[Request interrupted by user"):
                turn["running"] = False
            elif result or (prompt and not text.startswith(LOCAL_COMMAND)) or text.startswith(
                    OPENERS + ("Stop hook feedback",)):
                turn["running"] = True
        newest = newest and not (result or prompt)
        if prompt:
            turn["prompt"] = when
            if not turn["harness"]:
                turn["opened"] = when
            turn["said"] = max(turn["said"] or 0, when or 0) or None
            return turn
        if result:
            opening = False
            if not turn["harness"]:
                again.update(launched_ids(entry))
                again.update(item[0] for item in resumes(entry))
                reply = entry.get("toolUseResult")
                reply = reply if isinstance(reply, dict) else {}
                shell, stop = reply.get("backgroundTaskId"), reply.get("task_id")
                if isinstance(stop, str) and "stopped" in str(reply.get("message")):
                    halted.add(stop)
                if isinstance(shell, str) and shell and shell not in turn["over"] | halted:
                    turn["shells"].insert(0, (shell, when))
        elif text.startswith(OPENERS) or any(p.match(text) for p in HARNESS_PATTERNS):
            if not turn["harness"]:
                turn["harness"], turn["opened"], opening = True, when, True
            if opening:  # with the notices delivered together with it
                notice(text)
    return turn


# --- who is at the session -----------------------------------------------------------

def _proc_parent(pid):
    try:
        with open("/proc/{}/stat".format(pid)) as handle:
            return int(handle.read().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return 0


def _proc_is_claude(pid):
    """A Claude Code process: the native binary, or node running its cli.js."""
    try:
        with open("/proc/{}/comm".format(pid)) as handle:
            if handle.read().strip() == "claude":
                return True
        with open("/proc/{}/cmdline".format(pid), "rb") as handle:
            argv = handle.read().split(b"\0")
    except OSError:
        return False
    return any(b"claude-code" in word and word.endswith(b"cli.js") for word in argv[1:3])


def _proc_exe(pid):
    try:
        return os.readlink("/proc/{}/exe".format(pid))
    except OSError:
        return None


def unattended():
    """True for a headless session (`claude -p`, the SDK): no one to hear the sound, and a
    block would replace the session's final output with the reply to it. The one test of
    who is at a session: hooks/notify.py (sound, block) and hooks/agent-named.py (the
    thread rules) both ask it, so a session held to one is held to the other."""
    return (os.environ.get("CLAUDE_CODE_SESSION_ATTENDED", "").strip() == "0"
            or os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").strip().startswith("sdk"))


def autosync_child():
    """True inside the plan autosync's own planner run (hooks/autosync.py), which has no
    threads: PLAUDE_AUTOSYNC_CHILD is set and nobody is at the session. An attended session
    that inherited the variable is not one."""
    return (os.environ.get("PLAUDE_AUTOSYNC_CHILD", "").strip() not in ("", "0")
            and unattended())



# --- is the session still running ------------------------------------------------------

SESSION_PID_ENV = "PLAUDE_SESSION_PID"  # overrides the walk (tests): a pid, 0 for none


def _proc_start(pid):
    """The process's start time (/proc/<pid>/stat field 22, clock ticks since boot), else
    None: with the pid it names one process, never a later one that reused the pid."""
    try:
        with open("/proc/{}/stat".format(pid)) as handle:
            return int(handle.read().rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def _is_engine(pid):
    """A Claude Code process: named `claude`, node running its cli.js, or the resolved
    native binary (.../claude/versions/<n>)."""
    if _proc_is_claude(pid):
        return True
    parts = (_proc_exe(pid) or "").split("/")
    return len(parts) >= 3 and parts[-3:-1] == ["claude", "versions"]


def session_process():
    """[pid, start] of the Claude Code process this code runs under (a hook, or a
    `plaude-thread` from its Bash tool): the nearest such ancestor; None when there is
    none or no /proc. $PLAUDE_SESSION_PID, when set, names it instead (0: none)."""
    override = os.environ.get(SESSION_PID_ENV, "").strip()
    if override:
        pid = int(override) if override.isdigit() else 0
        return [pid, _proc_start(pid)] if pid > 0 else None
    if not os.path.isdir("/proc/self"):
        return None
    seen, pid = set(), os.getppid()
    while pid > 1 and pid not in seen:
        seen.add(pid)
        if _is_engine(pid):
            return [pid, _proc_start(pid)]
        pid = _proc_parent(pid)
    return None


def process_alive(pid, start=None):
    """Whether process pid still runs and, when `start` is known, is the same process."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.path.isdir("/proc/self"):
        now = _proc_start(pid)
        return now is not None and (start is None or now == start)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # exists, not ours to signal
    return True


def process_server(pid):
    """The tmux server process pid runs on: the socket path in the $TMUX it was started
    with, "" when it had none, None when its environment cannot be read (no /proc)."""
    try:
        with open("/proc/{}/environ".format(int(pid)), "rb") as handle:
            items = handle.read().split(b"\0")
    except (OSError, TypeError, ValueError):
        return None
    if not any(items):
        return None
    for item in items:
        if item.startswith(b"TMUX="):
            return os.fsdecode(item[len(b"TMUX="):]).split(",")[0]
    return ""


def tmux_server():
    """The tmux server $TMUX names (its socket path), None without one."""
    return os.environ.get("TMUX", "").split(",")[0] or None


def session_server(proc):
    """The tmux server of the session this code runs under, whose process is `proc`
    (session_process()): what the process was started with, which a command that changes
    or drops $TMUX does not hide, else $TMUX. "": it runs outside tmux; None: unknown.
    With $PLAUDE_SESSION_PID (tests) only $TMUX counts."""
    if proc and not os.environ.get(SESSION_PID_ENV, "").strip():
        server = process_server(proc[0])
        if server is not None:
            return server
    return tmux_server()


def registered(session_id):
    """Whether registered_pid() finds the session."""
    return registered_pid(session_id) is not None


def registered_pid(session_id):
    """The process under which Claude Code's own session registry (<config dir>/sessions/<pid>.json, one
    file per running process) names session_id, if it still runs, else None: the
    fallback for a record no save has stamped yet (older records; a resumed session
    whose new process has not saved yet)."""
    folder = os.path.join(config_dir(), "sessions")
    try:
        names = [n for n in os.listdir(folder) if n.endswith(".json")]
    except OSError:
        return None
    for name in names:
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                entry = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(entry, dict) or entry.get("sessionId") != session_id:
            continue
        start = entry.get("procStart")
        start = int(start) if isinstance(start, str) and start.isdigit() else None
        if process_alive(entry.get("pid"), start):
            return entry.get("pid")
    return None


def session_live(session_id, data):
    """Whether the session still runs: the process its record names (`proc`) does, or
    Claude Code's registry names it under a running process (registered())."""
    proc = data.get("proc")
    if proc and process_alive(proc[0], proc[1]):
        try:  # after /clear the same process runs a new session: this record is old
            with open(os.path.join(config_dir(), "sessions", "{}.json".format(proc[0])),
                      encoding="utf-8") as handle:
                named = json.load(handle).get("sessionId")
        except (OSError, ValueError, AttributeError):
            named = None
        if not (session_id and named and named != session_id):
            return True
    return bool(session_id) and registered(session_id)


def record_server(session_id, data):
    """The tmux server a live session runs on, None or "" when unknown or outside tmux:
    what its record says while the process that saved it runs; for a record without it (an
    older one), and for a session resumed by a process that has not saved yet, what that
    process was started with."""
    proc = data.get("proc")
    if proc and process_alive(proc[0], proc[1]):
        return data.get("server") or process_server(proc[0])
    server = process_server(registered_pid(session_id))
    return data.get("server") if server is None else server


# --- the record ------------------------------------------------------------------------

def records_dir():
    return os.path.join(config_dir(), "plaude-threads")


def state_path(session_id):
    safe = "".join(c for c in str(session_id) if c.isalnum() or c in "-_.") or "unknown"
    return os.path.join(records_dir(), safe + ".json")


class LockBusy(Exception):
    """The session record's lock stayed held past the wait locked() was given."""


LOCK_POLL_SECONDS = 0.05


@contextlib.contextmanager
def locked(session_id, timeout=None):
    """Hold the session record's lock: hooks of one session (a Stop and several
    SubagentStops) may run at once, and each loads, changes and saves the record.
    `timeout` (seconds) bounds the wait: past it LockBusy is raised, so a hook that must
    answer within Claude Code's hook timeout (hooks/agent-named.py's PreToolUse, which
    refuses the launch then) is never killed mid-wait; None waits as long as it takes."""
    handle = None
    if fcntl is not None and session_id:
        try:
            os.makedirs(records_dir(), exist_ok=True)
            handle = open(state_path(session_id) + ".lock", "a")
        except OSError:
            handle = None
        if handle is not None:
            try:
                if timeout is None:
                    fcntl.flock(handle, fcntl.LOCK_EX)
                else:
                    deadline = time.monotonic() + max(0.0, float(timeout))
                    while True:
                        try:
                            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            if time.monotonic() >= deadline:
                                handle.close()
                                handle = None
                                raise LockBusy("the thread record of session {} stayed "
                                               "locked for {:g} s".format(session_id, timeout))
                            time.sleep(LOCK_POLL_SECONDS)
            except OSError:
                if handle is not None:
                    handle.close()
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


def record_problem(session_id):
    """("read", why) when the session's record is there but load() finds nothing in it (so
    does not count its declarations), ("write", why) when save() cannot write it, else
    (None, None)."""
    path = state_path(session_id)
    folder = os.path.dirname(path)
    while not os.path.lexists(folder) and os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
    if not os.path.isdir(folder):
        return "write", folder + " is not a directory"
    if not os.access(folder, os.W_OK | os.X_OK):
        return "write", "no write access to its directory"
    if os.path.isdir(path):
        return "write", "it is a directory"
    try:
        with open(path, encoding="utf-8") as handle:
            if isinstance(json.load(handle), dict):
                return None, None
        return "read", "not a JSON object"
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as error:
        return "read", str(getattr(error, "strerror", None) or error)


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


def trail(items):
    """The well-typed [n, at] pairs of a `trail` field, oldest first, the last
    MAX_TRAIL; anything else (an older record without one) is []."""
    out = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            n, at = _thread_no(item[0]), _number(item[1])
            if n is not None and at is not None:
                out.append([n, at])
    out.sort(key=lambda pair: pair[1])
    return out[-MAX_TRAIL:]


def clean_wait(wait):
    """The well-typed fields of one `waits` entry; {} (a plain task) when none is."""
    wait = wait if isinstance(wait, dict) else {}
    out = {}
    after = wait.get("after") if isinstance(wait.get("after"), dict) else {}

    def text(key):
        return isinstance(after.get(key), str) and bool(after[key])

    if _thread_no(after.get("thread")) and text("piece"):
        out["after"] = {"thread": _thread_no(after["thread"]), "piece": after["piece"],
                        "label": after["label"] if text("label") else ""}
        if after.get("own") is True:
            out["after"]["own"] = True
    elif text("plan") and text("path"):
        out["after"] = {"plan": after["plan"], "path": after["path"]}
    if "after" in out:
        state = wait.get("state")
        out["state"] = state if isinstance(state, str) and state in WAIT_STATES else WAITING
    if isinstance(wait.get("hold"), str) and wait["hold"].strip():
        out["hold"] = wait["hold"]
    if _number(wait.get("told")) is not None:
        out["told"] = _number(wait["told"])
    if wait.get("sent") is True:  # the Stop has sent a turn back for it (send_back())
        out["sent"] = True
    return out


def prune_waits(info):
    """Drop the `waits` entries of thread entry `info` that say nothing or whose task is
    not in its queue."""
    waits = {t: w for t, w in (info.get("waits") or {}).items()
             if w and t in (info.get("queue") or ())}
    if waits:
        info["waits"] = waits
    else:
        info.pop("waits", None)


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
            if info.get("blink") is True:
                entry["blink"] = True
            if info.get("state") in STATES:
                entry["state"] = info["state"]
            if isinstance(info.get("reason"), str):
                entry["reason"] = info["reason"]
            if _number(info.get("opened")) is not None:
                entry["opened"] = _number(info.get("opened"))
            if info.get("settled") is True:
                entry["settled"] = True
            if _number(info.get("closed")) is not None:
                entry["closed"] = _number(info.get("closed"))
            if _number(info.get("ended")) is not None:
                entry["ended"] = _number(info.get("ended"))
            if isinstance(info.get("work"), list):
                entry["work"] = [i for i in info["work"] if isinstance(i, str) and i][-MAX_WORK:]
            if isinstance(info.get("queue"), list):
                queue = [t for t in info["queue"] if isinstance(t, str) and t.strip()]
                if queue:
                    entry["queue"] = queue[-MAX_QUEUE:]
            if isinstance(info.get("piece"), str) and info["piece"]:
                entry["piece"] = info["piece"]
            if isinstance(info.get("waits"), dict):
                entry["waits"] = {t: clean_wait(w) for t, w in info["waits"].items()}
                prune_waits(entry)
            if isinstance(info.get("pending"), list):
                pending = [p for p in info["pending"] if isinstance(p, dict)
                           and isinstance(p.get("name"), str) and isinstance(p.get("tool"), str)
                           and _number(p.get("at")) is not None]
                if pending:
                    entry["pending"] = pending[-MAX_QUEUE:]
            clean[str(n)] = entry
    data["threads"] = clean
    current, at = _thread_no(data.get("current")), _number(data.get("at"))
    if current is None or at is None:
        data.pop("current", None)
        data.pop("at", None)
    else:
        data["current"], data["at"] = current, at
    carry = data.pop("carry", None)
    if isinstance(carry, (list, tuple)) and len(carry) == 2:
        n, at = _thread_no(carry[0]), _number(carry[1])
        if n is not None and at is not None:
            data["carry"] = [n, at]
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
    data["trail"] = trail(data.get("trail"))
    touches = data.get("touches")
    data["touches"] = []
    if isinstance(touches, list):
        for item in touches:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                n, at = _thread_no(item[0]), _number(item[1])
                if n is not None and at is not None:
                    data["touches"].append([n, at])
    tasks = data.get("tasks")
    data["tasks"] = {}
    if isinstance(tasks, dict):
        for key, value in tasks.items():
            if isinstance(key, str) and key and (value == 0 or _thread_no(value)):
                data["tasks"][key] = 0 if value == 0 else _thread_no(value)
    done = data.get("done")
    data["done"] = [i for i in done if isinstance(i, str) and i] if isinstance(done, list) else []
    owners = data.get("owners")
    data["owners"] = {k: _thread_no(v) for k, v in owners.items() if isinstance(k, str)
                      and _thread_no(v)} if isinstance(owners, dict) else {}
    names = data.get("names")
    data["names"] = {k: v for k, v in names.items() if isinstance(k, str) and k
                     and isinstance(v, str) and k in data["tasks"]} if isinstance(names, dict) else {}
    roles = data.get("roles")
    data["roles"] = {k: v for k, v in roles.items() if isinstance(k, str) and k
                     and isinstance(v, str) and v} if isinstance(roles, dict) else {}
    forms = data.get("braille")
    data["braille"] = [i for i in forms if isinstance(i, str) and i in data["roles"]][-MAX_DONE:] \
        if isinstance(forms, list) else []
    workers = data.get("workers")
    if not isinstance(workers, dict):  # a record from before the field
        workers = migrated_workers(data)
    data["workers"] = {
        k: {"id": w["id"], "name": w["name"]} for k, w in workers.items()
        if k in clean and not clean[k].get("free") and isinstance(w, dict)
        and isinstance(w.get("id"), str) and isinstance(w.get("name"), str) and w["name"]}
    sounded = data.get("sounded")
    proc = data.pop("proc", None)
    if (isinstance(proc, list) and len(proc) == 2
            and type(proc[0]) is int and proc[0] > 0
            and (proc[1] is None or type(proc[1]) is int)):
        data["proc"] = proc
    if not (isinstance(data.get("server"), str) and data["server"]):
        data.pop("server", None)
    data["sounded"] = {}
    if isinstance(sounded, dict):
        for key, value in sounded.items():
            if _thread_no(key) and _number(value) is not None:
                data["sounded"][str(_thread_no(key))] = _number(value)
    return data


def migrated_workers(data):
    """`workers` for a record written before the field: per live thread its running named
    agent, else the last agent of its `work` whose role is known (shells have none)."""
    out = {}
    for key, info in data["threads"].items():
        n = int(key)
        ids = [i for i in info.get("work") or () if i in data["roles"]
               and data["owners"].get(i) == n]
        ids += [i for i, k in data["tasks"].items() if k == n and i in data["names"]]
        if ids and not info.get("free"):
            i = ids[-1]
            out[key] = {"id": i, "name": data["names"].get(i) or agent_name(
                n, data["roles"][i], launch_form(data, i))}
    return out


def save(session_id, data):
    proc = session_process()
    if proc:  # the process saving runs the session: the band's liveness test
        data["proc"] = proc
    server = session_server(proc)
    if server:
        data["server"] = server
    elif server == "":  # resumed outside tmux; None (unknown) keeps what is recorded
        data.pop("server", None)
    for info in data["threads"].values():
        if not info.get("piece"):  # a new entry, or a record from before the field
            new_piece(info)
    update_waits(data)
    drop_told(data)
    path = state_path(session_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp{}".format(os.getpid())
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    os.replace(tmp, path)


# --- what a queued task waits for ------------------------------------------------------

def new_piece(info):
    """Thread entry `info` starts another piece of work: a wait on the old one ends."""
    info["piece"] = os.urandom(6).hex()


def node_status(path):
    """The `status` in the front matter of plan file `path` ("" when it has none), or None
    when the file is missing or unreadable."""
    status = ""
    try:
        if not os.path.isfile(path):  # nor a pipe, which would block
            return None
        with open(path, encoding="utf-8", errors="replace") as handle:
            if handle.readline().strip() != "---":
                return None
            for line in handle:
                if line.strip() == "---":
                    return status
                key, _, value = line.partition(":")
                if key.strip() == "status":
                    status = value.strip()
    except (OSError, ValueError):
        pass
    return None


def wait_state(data, wait):
    """The state of one `waits` entry that has an `after`. Finished and gone last; parked
    is over when its thread goes on."""
    if wait.get("state") in (FINISHED, GONE):
        return wait["state"]
    after = wait["after"]
    if "path" in after:
        status = node_status(after["path"])
        return {"done": FINISHED, "stale": GONE, None: GONE}.get(status, WAITING)
    info = data["threads"].get(str(after["thread"])) or {}
    if info.get("piece") != after["piece"]:
        return GONE
    if after.get("own"):
        n = after["thread"]
        busy = n in (data.get("tasks") or {}).values() or kept(data, n)
        return WAITING if busy else FINISHED
    if info.get("free") or info.get("state") == DONE:
        return FINISHED
    return PARKED if info.get("state") == WAIT else WAITING


def update_waits(data):
    """Work out the state of every queued task's wait, in place. Reads one file per wait
    on a plan node that is still open."""
    for info in data["threads"].values():
        prune_waits(info)
        for wait in (info.get("waits") or {}).values():
            if wait.get("after"):
                wait["state"] = wait_state(data, wait)


def start_task(data, n):
    """An agent or workflow started on thread n: the oldest task there whose wait is over
    leaves the queue, as that launch is its start. This is no `--done`: the thread stays
    open. A held task stays, and so does one stored without a reason (older records)."""
    update_waits(data)
    info = data["threads"].get(str(n)) or {}
    waits = info.get("waits") or {}
    for text in info.get("queue") or ():
        if (waits.get(text) or {}).get("state") in (FINISHED, PARKED, GONE):
            info["queue"].remove(text)
            if not info["queue"]:
                info.pop("queue")
            prune_waits(info)
            return


class Refused(ValueError):
    """A wait that cannot be queued; the message says why and what to do instead."""


def node_file(plan):
    """The file of plan node `plan` in the session's PLANS_DIR (one project's tree, or
    the folder of all of them), or None. Refused without a PLANS_DIR."""
    named = os.environ.get("PLANS_DIR")
    if not named:
        raise Refused("no PLANS_DIR, so no plan node to wait for. Name a thread, or use "
                      "--hold")
    if not re.fullmatch(r"\w[\w.-]*", plan):
        return None
    root = os.path.abspath(os.path.expanduser(os.path.expandvars(named)))
    path = os.path.join(root, plan + ".md")
    found = [path] if os.path.isfile(path) else sorted(
        glob.glob(os.path.join(glob.escape(root), "*", plan + ".md")))
    return found[0] if found else None


def waits_on(data, m, n):
    """True when following the open thread waits of the tasks queued on m leads to n."""
    seen, todo = set(), [m]
    while todo:
        k = todo.pop()
        if k == n:
            return True
        if k in seen:
            continue
        seen.add(k)
        info = data["threads"].get(str(k)) or {}
        todo.extend(w["after"]["thread"] for w in (info.get("waits") or {}).values()
                    if "thread" in (w.get("after") or {})
                    and wait_state(data, w) in (WAITING, PARKED))
    return False


def build_after(data, n, target):
    """The `after` of a task on thread n that waits for `target`: a single digit is a
    thread (n itself: what runs there now), anything else a plan id. Refused when that wait
    could never end or is over."""
    if not re.fullmatch("[0-9]", target):
        path = node_file(target)
        status = node_status(path) if path else None
        if status is None:
            raise Refused("no plan node {}. Check the id, or use --hold".format(target))
        if status == "stale":
            raise Refused("{} is stale. Wait for another node, or use --hold".format(target))
        if status == "done":
            raise Refused("{} is done. Start the task now".format(target))
        return {"plan": target, "path": path}
    m = int(target)
    info = data["threads"].get(target) or {}
    if m == n:
        if n not in data["tasks"].values() and not kept(data, n):
            raise Refused("nothing runs on thread {}. Start the task now".format(n))
        if not info.get("piece"):
            new_piece(info)
        return {"thread": n, "piece": info["piece"], "label": info.get("label") or "",
                "own": True}
    if info.get("state") == DONE or (info.get("free") and info.get("rang") is not None):
        raise Refused("thread {} has finished. Start the task now".format(m))
    if not info or info.get("free"):
        raise Refused("thread {} is not live. Pick one from `plaude-thread list`".format(m))
    if waits_on(data, m, n):
        raise Refused("thread {} already waits for thread {}. --close that task "
                      "first".format(m, n))
    if not info.get("piece"):  # a record from before the field
        new_piece(info)
    return {"thread": m, "piece": info["piece"], "label": info.get("label") or ""}


def open_waits(data):
    """(thread, task) of every queued task whose recorded wait is not over."""
    return {(k, text) for k, info in data["threads"].items()
            for text, wait in (info.get("waits") or {}).items()
            if wait.get("state") in (WAITING, PARKED)}


def wait_note(data, wait):
    """What every list of queued tasks shows after one: ` (waiting for thread 5, docs)`;
    empty for a task stored without a reason."""
    if wait.get("hold"):
        return " (held: {})".format(wait["hold"])
    after = wait.get("after")
    if not after:
        return ""
    if "path" in after:
        who, over = after["plan"], "is done"
    else:
        info = data["threads"].get(str(after["thread"])) or {}
        same = info.get("piece") == after["piece"]  # else the number has another topic now
        label = (info.get("label") if same else "") or after.get("label")
        who = "thread {}{}".format(after["thread"], ", {},".format(label) if label else "")
        over = "has nothing running" if after.get("own") else "finished"
    state = wait_state(data, wait)
    if state == FINISHED:
        return " (ready: {} {})".format(who, over)
    if state in (PARKED, GONE):
        return " ({} is {})".format(who, state)
    return " (waiting for {})".format(who.rstrip(","))


def due(data):
    """[(thread, task)] of the queued tasks to act on now, by thread, oldest first: not
    held, waiting for nothing or for something over (update_waits() keeps that state), on a
    live thread not parked on the user where nothing runs. THE definition of "due"."""
    out = []
    running = set((data.get("tasks") or {}).values())
    for n in live(data):
        info = data["threads"][str(n)]
        if info.get("state") == WAIT or n in running or kept(data, n):
            continue
        waits = info.get("waits") or {}
        for text in info.get("queue") or ():
            wait = waits.get(text) or {}
            if not wait.get("hold") and not (wait.get("after")
                                             and wait.get("state") == WAITING):
                out.append((n, text))
    return out


def drop_told(data):
    """A task neither due nor held loses its `told`, so it is named at once when it is due
    again; one not due loses its `sent`, so the Stop asks again. At every save(): it may be
    due, not due and due again between two prompts."""
    ready = due(data)
    for key, info in data["threads"].items():
        for text, wait in (info.get("waits") or {}).items():
            if (int(key), text) not in ready:
                wait.pop("sent", None)
                if not wait.get("hold"):
                    wait.pop("told", None)
        prune_waits(info)


def send_back(data, since=None, extra=()):
    """[(thread, task)] of the due tasks the Stop sends this turn back for, marked `sent`:
    each once while it stays due. One that had a wait counts whatever the turn worked on;
    a plain one only on a thread the turn touched (touched())."""
    update_waits(data)
    mine = set(touched(data, since, extra))
    out = []
    for n, text in due(data):
        wait = data["threads"][str(n)].setdefault("waits", {}).setdefault(text, {})
        if not wait.get("sent") and (wait.get("after") or n in mine):
            wait["sent"] = True
            out.append((n, text))
    for info in data["threads"].values():
        prune_waits(info)
    return out


def tell(data, starting=False, compacted=False, now=None):
    """What queue_notice() names now, as (due, held, open waits), each [(thread, task)];
    marks it `told`. A due task is named at once, then every TOLD_SECONDS; a held one
    TOLD_SECONDS after it was first seen here and when a session starts (`starting`); an
    open wait only then, not after a compaction (`compacted`)."""
    now = time.time() if now is None else now
    update_waits(data)
    drop_told(data)
    ready = due(data)
    named = ([], [], [])
    for n in live(data):
        info = data["threads"][str(n)]
        for text in info.get("queue") or ():
            wait = info.setdefault("waits", {}).setdefault(text, {})
            told = wait.get("told")
            again = told is not None and not 0 <= now - told < TOLD_SECONDS
            if (n, text) in ready:
                if told is None or again:
                    named[0].append((n, text))
                    wait["told"] = now
            elif wait.get("hold"):
                if again or starting:
                    named[1].append((n, text))
                if again or starting or told is None:
                    wait["told"] = now
            elif starting and not compacted and wait.get("state") == WAITING:
                named[2].append((n, text))
        prune_waits(info)
    return named


def clip(text, size):
    return text if len(text) <= size else text[:max(0, size - 1)].rstrip() + "\u2026"


def task_lines(data, tasks, room):
    """A line `<thread> <task> (<why>)` per queued task, each at most `room` characters."""
    lines = []
    for n, text in tasks:
        wait = (data["threads"][str(n)].get("waits") or {}).get(text) or {}
        head = "{} ".format(n)
        why = clip(wait_note(data, wait) or " (nothing runs there)",
                   room - len(head) - min(len(text), 24))
        lines.append(head + clip(text, room - len(head) - len(why)) + why)
    return lines


def queue_notice(data, named):
    """The context line for the queued tasks tell() picked, under NOTICE_MAX characters:
    thread, task, why, and what to do. None when there are none."""
    tasks = [item for group in named for item in group]
    if not tasks:
        return None
    if len(tasks) > NOTICE_TASKS:
        counts = ", ".join("{} {}".format(len(group), word) for group, word in
                           zip(named, ("ready", "held", "waiting")) if group)
        lines = ["Queued tasks: {}. See `plaude-thread list`.".format(counts)]
    else:
        lines = ["Queued tasks not started:"]
    ways = ("Launch, SendMessage or Workflow on N, or `plaude-thread N` with `--close \"<task>\"`, "
            "`--task \"<task>\" --hold \"<why>\"` or `--wait \"<what you need>\"`.")
    if len(tasks) <= NOTICE_TASKS:
        room = (NOTICE_MAX - 1 - len(MARKER) - len(lines[0]) - len(ways) - 2) // len(tasks)
        lines += task_lines(data, tasks, room - 1)  # and its newline
    return MARKER + " " + "\n".join(lines + [ways])


def end_noticed(data, prompt):
    """End the tasks whose end `prompt`, a task notification, reports (no hook fires for a
    workflow's own end). Only a task that has a thread, and not an agent resumed since: the
    Stop syncs the rest. Returns their ids."""
    if not isinstance(prompt, str) or not harness_text(prompt):
        return []
    over = set()
    for part in prompt.split("<task-notification>")[1:]:
        found = NOTICE.match("<task-notification>" + part)
        n = (data.get("tasks") or {}).get(found.group(1)) if found else None
        if n and NOTICE_OVER.search(part) and (
                (data["threads"].get(str(n)) or {}).get("work") or []).count(found.group(1)) < 2:
            over.add(found.group(1))
    if over:
        now = time.time()  # this turn works on them, also when its Stop finds no prompt
        data.setdefault("touches", []).extend(
            [n, now] for n in sorted({data["tasks"][i] for i in over}))
        finish(data, ended=over)
    return sorted(over)


def track_shells(data, turn):
    """Track the background shells turn `turn` (read_turn()) has started so far, as its Stop
    will: until then their thread would look as if nothing runs there. Not one that has no
    thread yet: a later declaration may name it."""
    last = turn_thread(data, turn)
    for i, when in turn["shells"]:
        if _thread_no(thread_at(data, when, turn["opened"], last)):
            attribute(data, [(i, when)], last, turn["opened"])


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
    declared) is not activity. A kept launch (keep(): its reply named no id) runs too."""
    threads = data.get("threads") or {}
    running = {_thread_no(n) for n in (data.get("tasks") or {}).values()} - {None}
    running.update(n for n, _ in kept(data))
    declared = {_thread_no(item[0])
                for item in (data.get("decls") or []) + (data.get("touches") or [])
                if isinstance(item, (list, tuple)) and item}
    declared.add(_thread_no(data.get("current")))
    declared.discard(None)
    declared.update(int(k) for k, info in threads.items() if info.get("state") in STATES)
    shown = set(running)
    shown.update(n for n in declared if not (threads.get(str(n)) or {}).get("free"))
    return sorted(shown)


UNTITLED = "\u2026"  # the label of a shown thread that has none: [♪…], never the empty [♪]
UNOWNED_MARK = "?"  # the cue's entry for running tasks with no thread: [?]


def unowned(data):
    """Whether a tracked background task still runs with no thread (`tasks` value 0 or not
    a thread number): the band shows UNOWNED_MARK for it, so a running task never leaves
    the band empty."""
    return any(not _thread_no(n) for n in (data.get("tasks") or {}).values())


def idle(data):
    """The open threads with an empty queue, ascending: declared (state open), not rung,
    no tracked task attributed to them and no own task open, not waiting. Such a thread
    would stall silently: the Stop hook sends back the turn that touched it (stuck()) and
    nudges about the others (hooks/notify.py)."""
    return sorted(int(k) for k, info in (data.get("threads") or {}).items()
                  if info.get("state") == OPEN and not info.get("free")
                  and empty(data, int(k)))


def touched(data, since=None, extra=()):
    """The threads this turn worked on, ascending: declared since `since` (the turn's
    start; None: any unconsumed declaration, `decls` is cleared by each Stop), or whose
    task ended since then (`ended`, set by finish()), plus `extra` (the threads of tasks
    that ended at this very hook)."""
    out = {_thread_no(n) for n in extra}
    out.update(_thread_no(n) for n, at in (data.get("decls") or [])
               + (data.get("touches") or []) if since is None or at >= since)
    if since is not None:
        out.update(int(k) for k, info in (data.get("threads") or {}).items()
                   if (_number(info.get("ended")) or 0) >= since)
    out.discard(None)
    return sorted(out)


def stuck(data, since=None, extra=()):
    """The idle threads this turn touched (touched()): the Stop hook sends the turn back
    once for these. An idle thread the turn did not touch is left to the nudge."""
    mine = set(touched(data, since, extra))
    return [n for n in idle(data) if n in mine]


def empty(data, n):
    """True when thread n's queue is empty: no tracked task of it runs and no own task of
    it is open (pending launches do not count: they have not started; a kept one does,
    keep(): it runs, its id not known yet)."""
    info = (data.get("threads") or {}).get(str(n)) or {}
    return (not info.get("queue") and n not in set((data.get("tasks") or {}).values())
            and not kept(data, n))


def drain(data, n):
    """Thread n's queue just lost an entry: when it is now empty, n is live and not
    waiting on the user, and the orchestrator has said its own part is over (`settled`:
    `--done`, or `--close` of its last own task), n is finished: state "done", for the
    next ringing hook. An agent's end alone never finishes a thread the orchestrator has
    not called done: it rings (and blinks) only once the orchestrator is done with it;
    until then the thread is idle and the Stop hook asks for `--done` or `--wait`. THE
    decision of "thread finished"; True when it fired."""
    info = (data.get("threads") or {}).get(str(n))
    if (not info or info.get("free") or info.get("state") == WAIT or not empty(data, n)
            or not (info.get("settled") or info.get("state") == DONE)):
        return False
    info["state"] = DONE
    info.pop("reason", None)
    return True


def completed(data):
    """The threads whose queue drained and that have not rung yet (state done), ascending.
    hooks/notify.py rings exactly these (ring()), each once: the ring frees the number."""
    return sorted(int(k) for k, info in (data.get("threads") or {}).items()
                  if info.get("state") == DONE and not info.get("free"))


# --- agent names and the own-task queue ------------------------------------------------

PENDING_SECONDS = 600  # a reservation never confirmed by its PostToolUse lapses after this


def lapsed(p, now, done_tools=()):
    """Whether pending launch `p` is over: its call returned without starting anything
    (its tool_use_id in `done_tools`) or it was never confirmed in PENDING_SECONDS. A
    kept launch (keep(): its reply named no task id) never lapses here; the turn's Stop
    settles it (adopt_kept())."""
    if p.get("kept"):
        return False
    return p["tool"] in done_tools or now - p["at"] >= PENDING_SECONDS


def kept(data, n=None):
    """[(thread, pending entry)] of the kept launches (on thread n only, when given)."""
    out = []
    for key, info in (data.get("threads") or {}).items():
        if n is not None and key != str(n):
            continue
        out.extend((int(key), p) for p in info.get("pending") or () if p.get("kept"))
    return out


def agent_name(n, role, muted=None):
    """The visible name of an agent on thread n: `<glyph>-<role>`, `role` being its role or
    the name its launch gave (♫♫-short-refusals), e.g. ♫♫-implementer,
    or ⡇-implementer while muted (threadsound.glyph(); `muted` None reads the flag). A name
    keeps the form it was given at launch."""
    return threadsound.glyph(n, muted) + "-" + role


def parse_name(name):
    """(thread, role) of an agent name in either form (♫♪-verifier, ⠇-verifier), or None."""
    if not isinstance(name, str) or "-" not in name:
        return None
    head, role = name.strip().split("-", 1)
    n = threadsound.number(head)
    return (n, role) if n and role else None


def live_names(data, n):
    """The names held on thread n: its running tracked agents' and its pending launches'."""
    names = data.get("names") or {}
    held = {names[i] for i, k in (data.get("tasks") or {}).items() if k == n and i in names}
    info = (data.get("threads") or {}).get(str(n)) or {}
    held.update(p["name"] for p in info.get("pending") or ())
    return held


def worker(data, n):
    """{"id", "name"} of the agent or workflow that has run on thread n for its current
    piece of work, live or ended, else None (nothing ran yet, or the thread rang)."""
    if ((data.get("threads") or {}).get(str(n)) or {}).get("free"):
        return None
    return (data.get("workers") or {}).get(str(n))


def ran(data, n, task_id, name):
    """Agent or workflow `task_id` ("" when its call named none) ran on thread n as
    `name`: the thread is its (worker()), and a task that was ready there has started."""
    data.setdefault("workers", {})[str(n)] = {"id": task_id or "", "name": name}
    start_task(data, n)


def ran_foreground(data, n, name, agent):
    """A foreground call ran and ended on thread n under `name`: it counts as the thread's
    agent, and its id `agent`, when known, is kept so a SendMessage can continue it."""
    info = data["threads"].setdefault(str(n), {"last": time.time()})
    if info.pop("free", None):
        info["opened"] = time.time()
        new_piece(info)
        info.pop("work", None)
    ran(data, n, agent, name)
    if agent:
        owners = data.setdefault("owners", {})
        owners[agent] = n
        while len(owners) > MAX_DONE:
            owners.pop(next(iter(owners)))
        remember(data, agent, name.split("-", 1)[1], braille(name))


def reserve(data, n, role, tool, now=None, done_tools=(), workflow=False):
    """Reserve the name of a `role` agent (or "workflow") about to launch on thread n
    (tool_use_id `tool`). Returns (name, None), or (None, held) when an agent or workflow
    already runs or is launching on n (`held`: its name), or, unless this launch is a
    `workflow`, when one has run on n for its current piece of work and ended (worker()):
    outside a Workflow a thread has one agent, continued by SendMessage. Pending
    launches whose tool_use_id is in `done_tools` (their call already returned: refused
    or failed) or older than PENDING_SECONDS lapse first."""
    now = time.time() if now is None else now
    info = data["threads"].setdefault(str(n), {"last": now})
    info["pending"] = [p for p in info.get("pending") or ()
                       if not lapsed(p, now, done_tools)]
    name = agent_name(n, role)
    held = sorted(live_names(data, n))
    if held:
        return None, held[0]
    if worker(data, n) and not workflow:
        return None, worker(data, n)["name"]
    info["pending"].append({"name": name, "tool": tool or "", "at": now})
    del info["pending"][:-MAX_QUEUE]
    return name, None


def unreserve(data, tool):
    """Drop the pending launch with tool_use_id `tool`; returns (thread, name) or None."""
    for key, info in (data.get("threads") or {}).items():
        for p in info.get("pending") or ():
            if p["tool"] == tool:
                info["pending"].remove(p)
                if not info["pending"]:
                    info.pop("pending")
                return int(key), p["name"]
    return None


# A PostToolUse reply in this form is a foreground call that has ended: nothing runs on.
FOREGROUND_DONE = ("completed", "failed", "error", "cancelled", "canceled", "killed",
                   "stopped", "interrupted")


def ended_response(response):
    """True when a PostToolUse `tool_response` with no launched id (response_ids()) is a
    foreground call that ran and ended (its status in FOREGROUND_DONE). Any other reply,
    one plaude cannot read, may be a launch whose id it missed: keep() holds it."""
    return isinstance(response, dict) and response.get("status") in FOREGROUND_DONE


def keep(data, tool):
    """The launch `tool` returned a reply naming no task id that is not a finished
    foreground call (ended_response()): it may run on, so its reservation stays on its
    thread, marked kept: it holds its name and the thread (live_names(), empty(): the
    band lists it, the thread does not ring) and does not lapse with its returned call,
    until the turn's Stop settles it (adopt_kept()). Returns the thread, or None when
    `tool` was not reserved."""
    for key, info in (data.get("threads") or {}).items():
        for p in info.get("pending") or ():
            if p["tool"] == tool:
                p["kept"] = True
                return int(key)
    return None


def adopt_kept(data, running):
    """At the Stop, after the transcript's launches are attributed: the kept launches
    (keep()) take the running task ids the record still does not track (`running`, the
    Stop payload's running ids). With one thread holding kept launches, each such id
    joins it (a single id under the kept name); with several, the ids are recorded under
    no thread (UNOWNED_MARK on the band). Either way the band keeps listing what runs.
    Returns the ids adopted. The kept entries themselves lapse with drop_pending()."""
    held = kept(data)
    if not held or running is None:
        return []
    tasks = data.setdefault("tasks", {})
    done = set(data.get("done") or ())
    loose = [i for i in running if isinstance(i, str) and i and i not in tasks and i not in done]
    if not loose:
        return []
    homes = sorted({n for n, _ in held})
    n = homes[0] if len(homes) == 1 else 0
    attribute(data, loose, n)
    if n and len(loose) == 1 and len(held) == 1 and tasks.get(loose[0]) == n:
        name = held[0][1]["name"]
        data.setdefault("names", {})[loose[0]] = name
        remember(data, loose[0], name.split("-", 1)[1], braille(name))
        ran(data, n, loose[0], name)
    return loose


def drop_pending(data):
    """Every pending launch lapses (the turn ended: each launch has returned by then)."""
    for info in (data.get("threads") or {}).values():
        info.pop("pending", None)


def bind(data, tool, task_id, now=None):
    """The launch `tool` started background task `task_id`: it joins its thread's queue
    (`tasks`, `work`) under its reserved name. Returns the thread, or None when `tool` was
    not reserved (an unnamed launch: the Stop attributes it from the transcript)."""
    found = unreserve(data, tool)
    if not found or not task_id or task_id in (data.get("done") or ()):
        return None
    n, name = found
    attribute(data, [task_id], n)
    if data["tasks"].get(task_id) == n:
        data.setdefault("names", {})[task_id] = name
        remember(data, task_id, name.split("-", 1)[1], braille(name))
        ran(data, n, task_id, name)
    return n


RESUMED_ROLE = "agent"  # the role of a resumed agent whose launch named none


def remember(data, task_id, role, muted=None):
    """Keep agent `task_id`'s role past its end (`roles`), for its resumes, and the form
    its name launched in (`braille`: the ids named while muted; `muted` None leaves it),
    so a resume gives back the same name (launch_form())."""
    roles = data.setdefault("roles", {})
    roles.pop(task_id, None)
    roles[task_id] = role
    while len(roles) > MAX_DONE:
        roles.pop(next(iter(roles)))
    if muted is not None:
        forms = [i for i in data.get("braille") or () if i != task_id and i in roles]
        if muted:
            forms.append(task_id)
        data["braille"] = forms[-MAX_DONE:]


def braille(name):
    """True when agent name `name` is in the braille form (⠇-verifier), False for notes,
    None when it is neither."""
    head = name.split("-", 1)[0] if isinstance(name, str) else ""
    if not head:
        return None
    return head[0] not in (threadsound.NOTE1, threadsound.NOTE2) if threadsound.number(head) else None


def launch_form(data, agent):
    """Whether agent `agent` was named while muted (braille), as remember() kept it: True
    or False for a known agent (its role is kept), None for one plaude never named (the
    mute flag then decides). An agent keeps the name it launched with: a resume names it
    in this form, whatever the mute state is now."""
    if agent not in (data.get("roles") or {}):
        return None
    return agent in (data.get("braille") or ())


def resume_target(data, agent, n=None, now=None):
    """The thread a resume of ended agent `agent` would run on (attribute()): the thread
    it first ran for while that slot is live or still held, else the declared thread n."""
    k = _thread_no((data.get("owners") or {}).get(agent))
    if k and (data["threads"].get(str(k)) or {}).get("free") and not held(data, k, now):
        k = None
    return k or _thread_no(n)


def resume_conflict(data, agent, n=None, now=None, done_tools=()):
    """(thread, held name) when resuming agent `agent` would put a second live agent on
    its thread (a running named agent, or a pending launch not yet returned (`done_tools`)
    nor older than PENDING_SECONDS), or when another agent or a workflow has run there
    for the thread's current piece of work (worker()), else None. A running agent (a
    message, not a resume), an unknown one, or the thread's own agent passes."""
    now = time.time() if now is None else now
    if agent in (data.get("tasks") or {}):
        return None
    k = resume_target(data, agent, n, now)
    if not k:
        return None
    names = data.get("names") or {}
    others = {names[i] for i, t in (data.get("tasks") or {}).items()
              if t == k and i in names and i != agent}
    info = (data.get("threads") or {}).get(str(k)) or {}
    others.update(p["name"] for p in info.get("pending") or ()
                  if not lapsed(p, now, done_tools) and p.get("agent") != agent)
    if others:
        return k, sorted(others)[0]
    last = worker(data, k)
    return (k, last["name"]) if last and last["id"] != agent else None


def reserve_resume(data, agent, n, tool, now=None, done_tools=()):
    """Reserve the thread a SendMessage `tool` resuming ended agent `agent` runs on, as
    reserve() does for a launch, so a launch or another resume in the same message is
    refused until its PostToolUse (unreserve()). Returns (thread, None), (thread, held)
    when another agent is live, launching or has run there, or (None, None) when no reservation is
    needed (a running or unknown agent, no thread)."""
    now = time.time() if now is None else now
    if agent in (data.get("tasks") or {}):
        return None, None
    clash = resume_conflict(data, agent, n, now, done_tools)
    if clash:
        return clash
    k = resume_target(data, agent, n, now)
    if not k:
        return None, None
    info = data["threads"].setdefault(str(k), {"last": now})
    info["pending"] = [p for p in info.get("pending") or ()
                       if not lapsed(p, now, done_tools) and p.get("agent") != agent]
    role = (data.get("roles") or {}).get(agent) or RESUMED_ROLE
    info["pending"].append({"name": agent_name(k, role, launch_form(data, agent)),
                            "tool": tool or "", "at": now,
                            "agent": agent})
    del info["pending"][:-MAX_QUEUE]
    return k, None


def find_agent(data, to):
    """The task id a SendMessage `to` names: a known agent id, else the `<glyph>-<name>`
    name of a tracked or ended named agent (the most recent), else None."""
    if not isinstance(to, str) or not to.strip():
        return None
    to = to.strip()
    known = set(data.get("tasks") or {}) | set(data.get("owners") or {}) | set(data.get("roles") or {})
    if to in known:
        return to
    wanted = parse_name(to)  # either form names the agent: ⠇-verifier is ♫♪-verifier
    for i, name in (data.get("names") or {}).items():
        if name == to or (wanted and parse_name(name) == wanted):
            return i
    owners = data.get("owners") or {}
    for i, role in reversed(list((data.get("roles") or {}).items())):
        k = _thread_no(owners.get(i))
        if k and wanted == (k, role):
            return i
    return None


def task_text(text):
    """An own task's text as it is stored; compared with case ignored (same_task())."""
    return " ".join(text.split())


def same_task(queue, text):
    """The entries of `queue` that are the task `text`: the same text, else one an older
    record cut to TASK_SHOWN characters."""
    key = task_text(text).lower()
    return ([t for t in queue if task_text(t).lower() == key]
            or [t for t in queue
                if len(t) == TASK_SHOWN and key.startswith(task_text(t).lower())])


def close_tasks(info, texts=None):
    """Close own tasks of a thread entry: those whose text matches one of `texts`
    (case and spacing ignored), or all with None. Returns the closed texts."""
    queue = info.get("queue") or []
    closed = list(queue) if texts is None else [t for x in texts for t in same_task(queue, x)]
    rest = [t for t in queue if t not in closed]
    if rest:
        info["queue"] = rest
    else:
        info.pop("queue", None)
    prune_waits(info)
    return closed


SLOT_HOLD_SECONDS = 10      # a rung thread's number stays its own this long
STALE_SLOT_SECONDS = 12 * 3600  # a live thread idle this long, nothing running, frees its slot


def held(data, n, now=None):
    """True while thread n's number is still its own after its ring: rang less than
    SLOT_HOLD_SECONDS ago. Then the same topic (its label, or a resumed agent of it) keeps
    the number; afterwards the slot is free for anyone, lowest first."""
    info = (data.get("threads") or {}).get(str(n)) or {}
    rang = _number(info.get("rang"))
    now = time.time() if now is None else now
    return bool(info.get("free")) and rang is not None and 0 <= now - rang < SLOT_HOLD_SECONDS


def stale(data, n, now=None):
    """True for a live thread that never rang and has been idle STALE_SLOT_SECONDS with
    nothing of it running and no own task open: its slot may go to a new topic."""
    info = (data.get("threads") or {}).get(str(n)) or {}
    now = time.time() if now is None else now
    return (not info.get("free") and now - (info.get("last") or 0) >= STALE_SLOT_SECONDS
            and empty(data, n))


def assign(data, label, now=None):
    """The number (slot) for `label`: the live thread with that label; else the slot it
    rang on less than SLOT_HOLD_SECONDS ago; else the lowest slot neither live nor held
    (a stale live thread's slot counts as free); else (9 live threads) the least recently
    active one, those without own tasks first."""
    threads = data["threads"]
    now = time.time() if now is None else now
    wanted = label.strip().lower()
    for key, info in threads.items():
        if (info.get("label") or "").strip().lower() == wanted:
            if not info.get("free") or held(data, int(key), now):
                return int(key)
    taken = {n for n in live(data) if not stale(data, n, now)}
    taken.update(int(k) for k in threads if held(data, int(k), now))
    for n in range(1, MAX_THREADS + 1):
        if n not in taken:
            return n
    return int(min(threads, key=lambda k: (
        bool(threads[k].get("queue")), threads[k].get("last", 0), int(k))))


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
            changed=None, task=None, close=None, missing=None, after=None, hold=None,
            ready=None):
    """Declare thread n (or the label's thread) for the current turn; returns n.
    `since` is the turn's last user prompt (epoch), when known. `mark`: None (the
    thread is open: work for it is about to start or goes on), DONE (the orchestrator's
    own work on it is complete: all its own tasks close, and it rings once its queue is
    empty, the declaration itself counting as the last own task) or WAIT (parked: it waits
    on the user, for `reason`). `task`: an own task text joins the thread's queue. `close`:
    the own task with that text leaves it (`missing`, a list, gets the text when no open
    task matches); the queue left empty finishes the thread (drain()). `changed`, a list,
    gets True appended when this WAIT is new (the thread was not already waiting for the
    same reason): the caller then plays needs-you. `after` (a thread digit or a plan id)
    or `hold` (a reason) says why `task` is not started now; the same text again replaces
    it, or clears it with neither (bin/plaude-thread refuses that). Raises Refused, nothing written, when `after` cannot be
    waited for (build_after()). `ready`, a list, gets (thread, task text) of each queued
    task whose wait finished with this declaration.

    A new topic on n (n live, or free and not a report): n is live, a label replaces
    the old one, and a free n forgets its last ring, so its own done sound plays. A freed
    n, or one under another label with nothing live on it, also forgets the agent that ran
    there (worker()). A
    report (is_report: n rang since the prompt, nothing runs for it): only the
    declaration is recorded, so the Stop is not sent back and stays silent; n stays
    free and keeps its label and ring time. A launch the turn attributes to n revives
    n either way (attribute()).

    Only a declaration (a label given, or no `task` or `close`; DONE and WAIT declare:
    `N --done` then a launch hands N's rest to that agent) makes n the current thread, the one the
    next agent launch counts for (`current`, `decls`); a queue edit is recorded in
    `touches` instead, so `plaude-thread 3 x; plaude-thread 1 --task y` launches for 3."""
    label = " ".join(label.split())[:LABEL_MAX]
    with locked(session_id):
        data = load(session_id)
        waiting = open_waits(data)
        by_label = n is None
        if by_label:
            n = assign(data, label, now)
            if stale(data, n, now):  # an abandoned topic's slot: a new topic now
                data["threads"].pop(str(n), None)
                data["workers"].pop(str(n), None)
        n = clamp(n)
        at = time.time() if now is None else now
        if task or not is_report(data, n, label, since, by_label):
            info = data["threads"].get(str(n), {})
            if info.pop("free", False) or str(n) not in data["threads"]:
                data["sounded"].pop(str(n), None)  # a new topic on a freed number
                info.pop("rang", None)
                info.pop("blink", None)
                info.pop("work", None)
                info["opened"] = at
                new_piece(info)
                data["workers"].pop(str(n), None)
            old = (info.get("label") or "").strip().lower()
            if label and old and label.lower() != old and (by_label or not live_names(data, n)):
                data["workers"].pop(str(n), None)  # the slot goes to another piece of work
                new_piece(info)
            info.pop("closed", None)  # declared again: the turn closing it is a later one
            if label:
                info["label"] = label
            info["last"] = at
            reason = " ".join((reason or "").split())[:200]
            fresh = not (info.get("state") == WAIT and info.get("reason", "") == reason)
            info["state"] = WAIT if mark == WAIT else OPEN
            info.setdefault("opened", at)
            data["threads"][str(n)] = info
            if task and task.strip():
                text = task_text(task)
                queue = info.setdefault("queue", [])
                same = same_task(queue, text)
                if not same and len(text) > TASK_MAX:
                    raise Refused("the task text is over {} characters. Shorten it"
                                  .format(TASK_MAX))
                if not same:
                    queue.append(text)
                wait = {}
                if after is not None:
                    wait["after"] = build_after(data, n, after)
                elif hold is not None:
                    wait["hold"] = " ".join(hold.split())[:HOLD_MAX]
                info.setdefault("waits", {})[same[0] if same else text] = wait
                del queue[:-MAX_QUEUE]
            closing = mark == DONE
            if close is not None and close.strip():
                found = close_tasks(info, [close])
                if not found and missing is not None:
                    missing.append(close)
                # only the close of the last own task ends the orchestrator's part
                closing = bool(found and not info.get("queue")) or closing
            if mark == DONE:
                close_tasks(info)
            if closing:  # this turn closes the orchestrator's part: its closing message
                info["settled"] = True
                drain(data, n)
            elif not (close is not None and close.strip() and not task and mark is None):
                # declared again without --done: the orchestrator works on it again. A
                # bare --close (one that matched nothing, or not the last task) changes
                # nothing of that: a settled thread stays settled.
                info.pop("settled", None)
            if mark == WAIT:
                info["reason"] = reason
                if fresh and changed is not None:  # a new question
                    changed.append(True)
            else:
                info.pop("reason", None)
            data["threads"][str(n)] = info
        if (task is None and close is None) or label:
            data["current"] = n
            data["at"] = at
            decls = data.setdefault("decls", [])
            # only a declaration enters the trail (hooks/threadview.py tags turns by it)
            data["trail"] = trail(data.get("trail")) + [[n, at]]
            del data["trail"][:-MAX_TRAIL]
        else:  # a queue edit: work on n, but the next launch still counts for `current`
            decls = data.setdefault("touches", [])
        decls.append([n, at])
        del decls[:-MAX_DECLS]
        save(session_id, data)
        if ready is not None:
            ready.extend((int(k), text) for k, info in sorted(data["threads"].items())
                         for text in info.get("queue") or () if (k, text) in waiting
                         and (info.get("waits") or {}).get(text, {}).get("state") == FINISHED)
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


def turn_thread(data, turn):
    """The thread the turn `turn` (read_turn(); None: no transcript) works for, else None:
    the one declared in it. A declaration sorts the user's text, so in a turn Claude Code
    opened itself, with nothing typed by the user in it, the thread is known without one:
    that of the task whose notice opened it (its topic still open), or, when the record
    knows no thread for that task, the latest declaration since the user's last message.
    Notices of several threads, or a thread that is finished, parked on the user or taken
    by another topic, name none: the launch is refused until one is declared."""
    if not turn:
        return declared(data)
    n = declared(data, turn["opened"] if turn["harness"] else turn["prompt"])
    if n or not turn["harness"] or turn["typed"]:
        return n
    threads, owners = data.get("threads") or {}, data.get("owners") or {}
    named = {i: _thread_no(owners.get(i)) for i in turn["tasks"]}
    named = {i: k for i, k in named.items() if k}
    if named:
        if len(set(named.values())) > 1:
            return None
        n = next(iter(named.values()))
        if not set(named) <= set((threads.get(str(n)) or {}).get("work") or ()):
            return None  # the number has another topic now
    else:
        made = [d for d in (data.get("carry"), [data.get("current"), data.get("at")]) if d and d[0]]
        n, at = max(made, key=lambda d: d[1]) if made else (None, 0)
        if n is None or turn["said"] is None or at < turn["said"]:
            return None
    info = threads.get(str(n)) or {}
    return n if info.get("state") == OPEN and not info.get("free") and not info.get("settled") else None


def in_hand(data, turn):
    """The threads the still-running turn `turn` (read_turn()) works on: touched since it
    opened, or named by the notice that opened it. Empty for a turn that is over."""
    if not turn or not turn["running"]:
        return set()
    owners = data.get("owners") or {}
    return set(touched(data, turn["opened"], [owners.get(i) for i in turn["tasks"]]))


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


def listing(data, queues=False, marks=False, is_muted=None):
    """`plaude-thread list` lines: live numbers and labels, most recently active first;
    with `queues`, each thread's live agents and own open tasks after it, a task with what
    it waits for or why it is held (wait_note()). With `marks`
    each number is followed by its glyph as the band draws it (glyph(): notes, braille
    while muted), `3  ♫♪ docs`; agent names as given at launch (braille if muted then)."""
    threads = data.get("threads") or {}
    keys = [str(n) for n in live(data)]
    out = []
    for k in sorted(keys, key=lambda k: -threads[k].get("last", 0)):
        mark = (glyph(int(k), is_muted) + " ") if marks else ""
        out.append("{}  {}{}".format(k, mark, threads[k].get("label", "")))
        if queues:
            out.extend("     agent " + name for name in sorted(live_names(data, int(k))))
            waits = threads[k].get("waits") or {}
            out.extend("     task  " + text + (wait_note(data, waits.get(text) or {})
                                             or " (waits for nothing: start it)")
                       for text in threads[k].get("queue") or ())
    return out


BLOCK_MAX = 400      # a Stop block's text stays under this many characters
# "Ending" and "Thread" are rules of templates/launch-rules.md, whose heading the session sees
RULE_POINTER = ('Rule: "Ending" in "Before you launch any agent" (session start); '
                "live threads: `plaude-thread list`.")
UNDECLARED_POINTER = RULE_POINTER.replace('"Ending"', '"Thread"')


def idle_names(data, numbers):
    names = data.get("threads") or {}
    return ", ".join("{} ({})".format(n, (names.get(str(n)) or {}).get("label") or "-")
                     for n in numbers)


def block_reason(data, stalled=(), queued=()):
    """The Stop hook's block reason, under BLOCK_MAX characters: the idle threads this turn
    touched (`stalled`; none: the turn declared no thread), the command that fixes it, and
    one line pointing at the rule. Labels are dropped when they would not fit. `queued`:
    the due tasks (send_back()) it is sent back for too, or only; when their texts would not
    fit, just their threads."""
    if queued:
        return queued_reason(data, stalled, queued)
    if not stalled:
        return ("{} This turn declared no thread. Run `plaude-thread <N> <short label>`.\n{}"
                .format(MARKER, UNDECLARED_POINTER))
    n = stalled[0] if len(stalled) == 1 else "<N>"
    text = ("{} Not ended: thread(s) {{}}. Run `plaude-thread {} --done`, or "
            "`plaude-thread {} --wait \"<what you need>\"` if it waits on the user, or launch "
            "its next step.\n{}").format(MARKER, n, n, RULE_POINTER)
    named = text.format(idle_names(data, stalled))
    return named if len(named) < BLOCK_MAX else text.format(", ".join(map(str, stalled)))


def queued_reason(data, stalled, queued):
    """block_reason() of a turn that leaves the due tasks `queued` unstarted."""
    on = sorted(set(stalled) | {n for n, _ in queued})
    ways = ("Launch the next step, or `plaude-thread {}` with {}`--close \"<task>\"`, `--task "
            "\"<task>\" --hold \"<why>\"` or `--wait \"<what you need>\"`.\n{}").format(
                on[0] if len(on) == 1 else "<N>", "`--done`, " if stalled else "", RULE_POINTER)
    for names in (idle_names(data, stalled), ", ".join(map(str, stalled))):
        head = MARKER + " Not ended: " + ("thread(s) {}. ".format(names) if stalled else "")
        lines = head + "Task(s) not started:\n"
        room = (BLOCK_MAX - 1 - len(lines) - len(ways)) // len(queued) - 1
        if room >= 40:
            return lines + "\n".join(task_lines(data, queued, room)) + "\n" + ways
    return "{}{} ready task(s) on thread(s) {}. {}".format(
        head, len(queued), ", ".join(map(str, sorted({n for n, _ in queued}))), ways)


def nudge(data, stalled):
    """The context line for idle threads left from earlier turns (`stalled`): handed to
    Claude at the next prompt (UserPromptSubmit, SessionStart additionalContext), never as
    a Stop block. None when there are none."""
    if not stalled:
        return None
    return (MARKER + " Thread(s) {} are open with an empty queue: nothing runs for them, "
            "no own task is open, and they are neither done nor waiting, so they would "
            "stall silently. If you worked on one, close it: `plaude-thread <N> --done` if "
            "its work is complete, `plaude-thread <N> --wait \"<what you need>\"` if it "
            "waits on the user, or launch its next step.").format(idle_names(data, stalled))


# --- background tasks ------------------------------------------------------------------

def attribute(data, launches, n, since=None):
    """Record each launch not seen before under the thread it was launched for.
    `launches` holds (id, epoch or None) pairs (a bare id has no time); each goes to
    thread_at(): the latest declaration made before it in the turn (since `since`), else
    the turn's final declaration n, else 0 (unattributed). Returns the newly seen ids.
    An id keeps the thread it was first recorded under; a finished id (`done`) is never
    recorded again, except by a resume: an (id, epoch, tool_use_id) triple (resumes(), a
    SendMessage that woke the ended agent) tracks it again, once per tool_use_id, under
    the thread it first ran for (`owners`), else as a launch. A thread given work is live
    again."""
    tasks = data.setdefault("tasks", {})
    done = data.setdefault("done", [])
    owners = data.setdefault("owners", {})
    new = []
    for item in launches:
        i, when = (item, None) if isinstance(item, str) else item[:2]
        resume = None if isinstance(item, str) or len(item) < 3 else "resume:" + item[2]
        if i in tasks or (resume or i) in done:
            continue
        if resume:
            done.append(resume)
            if i in done:
                done.remove(i)
        k = (_thread_no(owners.get(i)) if resume else None)
        if k and (data["threads"].get(str(k)) or {}).get("free") and not held(data, k):
            k = None  # its slot was freed SLOT_HOLD_SECONDS after its ring: a fresh one
        k = k or _thread_no(thread_at(data, when, since, n)) or 0
        tasks[i] = k
        if resume and k:  # it runs again under its name: its thread holds it
            role = (data.get("roles") or {}).get(i) or RESUMED_ROLE
            data.setdefault("names", {})[i] = agent_name(k, role, launch_form(data, i))
        if k:
            owners[i] = k
            while len(owners) > MAX_DONE:
                owners.pop(next(iter(owners)))
        if k:
            info = data["threads"].setdefault(str(k), {"last": time.time()})
            if info.pop("free", None):
                info["opened"] = time.time()  # a new topic on a freed number
                new_piece(info)
                info.pop("work", None)
                data.setdefault("workers", {}).pop(str(k), None)
            if resume:
                ran(data, k, i, data["names"][i])
            info.setdefault("opened", time.time())
            work = info.setdefault("work", [])
            work.append(i)
            del work[:-MAX_WORK]
            info["state"] = OPEN  # it works now: its queue is not empty, not parked
            info.pop("reason", None)
        new.append(i)
    while len(tasks) > MAX_TASKS:
        tasks.pop(next(iter(tasks)))
    return new


def finish(data, running=None, ended=()):
    """End the tracked tasks that are over: ids in `ended`, and, when `running` (the
    payload's running ids) is known, every tracked id not in it. They leave their
    thread's queue and move to `done`. Returns the threads whose queue this emptied
    (drain(): now done), ascending: the SubagentStop and PostToolUse hooks ring exactly
    these; the Stop hook rings every completed() thread."""
    tasks = data.get("tasks") or {}
    ended = set(ended)
    gone = [i for i in tasks if i in ended or (running is not None and i not in running)]
    touched = {tasks[i] for i in gone if tasks[i]}
    now = time.time()
    for n in touched:  # the turn that saw a thread's task end worked on it (touched())
        info = (data.get("threads") or {}).get(str(n))
        if info is not None:
            info["ended"] = now
    names = data.setdefault("names", {})
    for i in gone:
        del tasks[i]
        names.pop(i, None)
    done = data.setdefault("done", [])
    done.extend(i for i in gone if i not in done)
    del done[:-MAX_DONE]
    return sorted(n for n in touched if drain(data, n))


def stopped(data, task_id, shell=False):
    """TaskStop ended task `task_id`: it leaves its thread's queue now, not at the turn's
    Stop (a stopped agent fires no SubagentStop). It stays the thread's worker(): it ran.
    Being stopped is not finishing: a thread already called done, in this turn or an
    earlier one, is open again, whatever else is still on its queue, so neither this stop
    nor the end of the rest rings it (the Stop asks for `--done` or `--wait`). Only a
    `shell` is a leftover, not the thread's work: stopping one changes nothing of that, and
    a done thread it leaves empty is finished. Returns True when the task was tracked."""
    tasks = data.get("tasks") or {}
    if task_id not in tasks:
        return False
    info = (data.get("threads") or {}).get(str(tasks[task_id]))
    if info and not shell and (info.get("settled") or info.get("state") == DONE):
        info["state"] = OPEN  # before finish(): its drain() must not call this finished
        info.pop("settled", None)
        info.pop("closed", None)
    finish(data, ended={task_id})
    return True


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


def played(data, n, now=None, blink=True):
    """Thread n's done sound has played: free its number, remember when."""
    n = _thread_no(n)
    if n is None:
        return
    now = time.time() if now is None else now
    info = data["threads"].setdefault(str(n), {"last": now})
    info["free"] = True
    info["rang"] = now
    if blink:  # the band keeps it, marked, until the next prompt (lingering())
        info["blink"] = True
    else:
        info.pop("blink", None)
    for key in ("state", "reason", "work", "closed", "queue", "waits", "pending", "settled",
                "ended"):
        info.pop(key, None)
    data.setdefault("workers", {}).pop(str(n), None)  # the next work here starts clean
    data["sounded"][str(n)] = now


def close(data, now=None):
    """The turn ends (a Stop that does not send it back): every live thread whose queue
    drained, or whose own tasks this turn's --close/--done settled (`settled`), and not
    yet closed is closed now (`closed`), so its closing message is this turn's last one
    even when it rings later, at its last agent's end. Returns the closed numbers,
    ascending."""
    now = time.time() if now is None else now
    out = []
    for key, info in (data.get("threads") or {}).items():
        if ((info.get("state") == DONE or info.get("settled")) and not info.get("free")
                and "closed" not in info):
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
    """End the turn: drop its declarations (the last one is kept as `carry`, for
    turn_thread()) and block mark, and done-sound times older than its start."""
    if data.get("current"):
        data["carry"] = [data["current"], data.get("at")]
    for key in ("current", "at", "blocked"):
        data.pop(key, None)
    data["decls"] = []
    data["touches"] = []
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


def lingering(data):
    """The thread numbers that rang and the user has not prompted since (`blink`, set by
    played(), cleared by seen()) and that are not active again, ascending: the band keeps
    a finished thread, marked, until the user's next message in its session."""
    shown = set(active(data))
    return sorted(int(key) for key, info in (data.get("threads") or {}).items()
                  if info.get("free") and info.get("blink") and int(key) not in shown)


def seen(data, n=None):
    """The user prompted (UserPromptSubmit): every finished thread stops blinking (leaves
    the band). With `n`, only thread n: the user clicked it on the band (`plaude-mute
    click`). Returns whether anything changed."""
    changed = False
    for key, info in (data.get("threads") or {}).items():
        if n is not None and key != str(n):
            continue
        if info.pop("blink", None) is not None:
            changed = True
    return changed


def band(data, is_muted=False, width=None, project=None, label_width=None, linger=False,
         style=None, now=None, sel_style=None, shown=()):
    """(text, moving): the cue and whether it changes with time alone.

    The entries are the active threads (active()) and, with `linger` (the tmux band),
    those still lingering after their ring until the user's next prompt (lingering()),
    by number, each id drawn by glyph()
    and joined to its topic slugged to `label_width` characters (None: whole):
    [♪docs, ♫cleaning-tests]; [♪] with none. A thread waiting on the user (`--wait`)
    carries WAIT_MARK after its id: [♫ ? cleaning-tests], and never blinks. Muted, every id is braille dots,
    one per thread number (threadsound.glyph()): [⠁docs, ⠃cleaning-tests], [⠁].
    With `project` (the tmux band) the name leads: [demo: ♪docs], [demo: ⠁docs] muted,
    and [demo] with none, muted or not (no glyph to swap). A running task with no thread (unowned()) adds the
    entry UNOWNED_MARK, [♪docs, ?]: the band lists an entry whenever a task runs.

    `style` (a tmux style, e.g. "blink"; the band passes @plaude_linger_style) wraps
    each lingering entry as #[style]...#[default], and the text becomes a tmux format
    ('#' doubled); None gives plain text. The text never exceeds `width` cells (default
    CUE_WIDTH): longer, it marches (marquee()) by one cell per second of `now`. `moving`
    is True while the text marches: the band must be redrawn on a timer, not only on the
    next event (a lingering entry blinks by its style and leaves at an event, the next
    prompt).

    `shown`: the threads whose chat the band's session shows (or was just asked to):
    each keeps its entry, finished and seen or not, so it can be clicked to go back to
    the main chat; it blinks only while it lingers.

    As a tmux format (`style` given) every cell also says what a click on it does
    (render_cells()): the project head is the range `plaude_mute`, thread n's entry the
    range `plaude_t<n>` (`plaude-mute click`), and the separators, the closing bracket,
    the `?` entry and the march's gap are no range (tmux selects the window). With
    `sel_style` (a tmux style, formats allowed; the band passes @plaude_sel_style) the
    entry of the thread the viewed pane's claude shows (its @plaude_sel) is drawn in
    it; the status line expands the band with #{E:...} for that. A WAIT_MARK's "?" is
    yellow (WAIT_FG), dark red (WAIT_FG_LIGHT) on a LIGHT_BG background: the viewed
    session's status-style, or @plaude_sel_style's on the selected thread."""
    data = data or {}
    now = time.time() if now is None else now
    threads = data.get("threads") or {}
    width = max(1, int(CUE_WIDTH if width is None else width))
    listed = set(active(data))
    after = (set(lingering(data)) - listed) if linger else set()
    entries = []  # (text, blinking, n, index of the waiting "?" in text or None)
    for n in sorted(listed | after | {n for n in shown if str(n) in threads}):
        info = threads.get(str(n)) or {}
        head, at = glyph(n, is_muted), None
        if info.get("state") == WAIT:
            at = len(head) + WAIT_MARK.index("?")
            head += WAIT_MARK
        entries.append((head + (slug(info.get("label", ""), label_width) or UNTITLED),
                        n in after, n, at))
    if unowned(data):  # a running task with no thread still shows: never an empty band
        entries.append((UNOWNED_MARK, False, None, None))
    if project:  # idle: [demo], muted or not (mute swaps glyphs, and idle draws none)
        head = "[" + project + (": " if entries else "")
    else:
        head = "[" if entries else "[" + glyph(1, is_muted)
    # (char, marked, owner[, waiting "?"]): owner 0 the head (mute), n thread n, None no range
    cells = [(c, False, 0 if entries else None) for c in head]
    for i, (text, marked, n, at) in enumerate(entries):
        if i:
            cells.extend((c, False, None) for c in ", ")
        cells.extend((c, marked, n, k == at) for k, c in enumerate(text))
    cells.append(("]", False, None))
    moving = False
    if len(cells) > width:
        cells = marquee(cells, width, int(now))
        moving = True
    return render_cells(cells, style, sel_style, ranges=bool(entries)), moving


MARQUEE_GAP = 3  # blank cells between the end of the marching text and its start again


def marquee(cells, width, step):
    """The `width` cells of `cells` (followed by MARQUEE_GAP blanks, round and round)
    seen at `step`: one cell further left per step, back to the start every
    len(cells) + MARQUEE_GAP steps. Cells keep their marks, so a style never breaks."""
    loop = list(cells) + [(" ", False, None)] * MARQUEE_GAP
    start = step % len(loop)
    return [loop[(start + i) % len(loop)] for i in range(width)]


def range_name(owner):
    """The tmux user range of a band cell's owner: 0 the head, n thread n."""
    return "plaude_mute" if owner == 0 else "plaude_t{}".format(owner)


# The thread whose chat the band's session shows: @plaude_band_sel when `plaude-mute sync`
# found that session's pane (@plaude_band_pane; mods/thread-chat keeps @plaude_band_sel in
# step as its chat changes), else the viewed pane's own @plaude_sel.
SEL_FORMAT = "#{?@plaude_band_pane,#{@plaude_band_sel},#{@plaude_sel}}"


def tmux_text(text):
    """User text (a project name, a label) as literal text in the band's format, which
    the status line expands twice (#{E:@plaude_mute}, then format_draw): '#' as
    '#{l:####}' (E: yields '##', which draws one '#': never a format, a style or a
    #(command)), '%' as '%%' (E: runs strftime: never the hour). Not a bare '####': E:
    keeps '##' before a '[' and the drawing then shows '##', and before a style tag
    '####' turns the tag into text."""
    return text.replace("#", "#{l:####}").replace("%", "%%")


def mark_style(owner, sel_style):
    """The waiting "?" of thread `owner` as a tmux style, decided as the status line is
    drawn: its background is the last bg= of status-style, followed on the selected
    thread by @plaude_sel_style."""
    selected = ("#{?#{==:%s,%d},#,#{E:@plaude_sel_style},}" % (SEL_FORMAT, owner)
                if sel_style else "")
    background = "#{s/.*bg=//;s/,.*//:#{status-style}" + selected + "}"
    return "#[fg=#{?#{m/r:%s,%s},%s,%s},bold]" % (LIGHT_BG, background,
                                                  WAIT_FG_LIGHT, WAIT_FG)


def render_cells(cells, style, sel_style=None, ranges=None):
    """The text of (char, marked[, owner[, waiting]]) cells: plain without `style`; else a tmux
    format for the status line to expand once more (#{E:@plaude_mute}): text through
    tmux_text() ('#' as '#{l:####}', '%' as '%%'),
    each run of marked cells as #[style]...#[default], each owner's run in its click
    range (#[range=user|plaude_mute], #[range=user|plaude_t<n>], range_name()) and
    #[norange] where no owner, and with `sel_style` each thread run opened by
    #{?#{==:SEL_FORMAT,<n>},#[sel_style],}, closed by #[default]; a waiting cell is
    drawn in mark_style() on top, and the run's styles are opened anew after it. `ranges` False
    (None: whether any cell has an owner) draws no ranges at all: status-right's own
    plaude_mute covers the band, as for the idle [demo].

    tmux 3.4 counts the cell just past a range's end as the range's own, so a range
    followed at once by another one is closed a cell early: that cell is still the
    first range's, and the next range's first cell is its own."""
    style = re.sub(r"[\]\s]", "", style or "") if style is not None else None
    if style is None:
        return "".join(c[0] for c in cells)
    sel_style = re.sub(r"\s", "", sel_style or "")
    owners = [c[2] if len(c) > 2 else None for c in cells]
    if ranges is None:
        ranges = any(owner is not None for owner in owners)
    if not ranges:  # nothing to click but the band: status-right's mute range, whole
        owners = [None] * len(cells)
    ranged = object() if ranges else None
    # the range each cell is drawn in: its owner's, but none for a range's last cell
    # when another range follows at once
    cell_ranges = [None if owner is not None and nxt is not None and nxt != owner else owner
                   for owner, nxt in zip(owners, owners[1:] + [None])]
    out, state, styled = [], None, False
    for i, cell in enumerate(cells):
        c, marked, owner = cell[0], cell[1], owners[i]
        waiting = len(cell) > 3 and cell[3]
        if (marked, owner, waiting) != state and styled:
            out.append("#[default]")
            styled = False
        if cell_ranges[i] != ranged:
            out.append("#[norange]" if cell_ranges[i] is None else
                       "#[range=user|" + range_name(cell_ranges[i]) + "]")
            ranged = cell_ranges[i]
        if (marked, owner, waiting) != state:
            if owner and sel_style:
                out.append("#{?#{==:%s,%d},#[%s],}" % (SEL_FORMAT, owner, sel_style))
                styled = True
            if marked and style:
                out.append("#[" + style + "]")
                styled = True
            if waiting:
                out.append(mark_style(cell[2], sel_style))
                styled = True
            state = (marked, owner, waiting)
        out.append(tmux_text(c))
    if styled:
        out.append("#[default]")
    if ranged is not None:
        out.append("#[norange]")
    return "".join(out)


def cue(data, is_muted=False, width=None, project=None, label_width=None, linger=False,
        style=None, now=None):
    """The cue text alone (band())."""
    return band(data, is_muted, width, project, label_width, linger, style, now)[0]


def glyph(n, is_muted=False):
    """Thread id n as the cue draws it (threadsound.glyph()): as many ♫ (2 each) as fit,
    plus ♪ for an odd n (1 ♪, 2 ♫, 3 ♫♪, 4 ♫♫, 5 ♫♫♪); muted, braille dots, n of them
    (1 ⠁, 2 ⠃, 3 ⠇, ... 8 ⣿, 9 ⣿⠁). `is_muted` None reads the flag. Display only."""
    return threadsound.glyph(n, is_muted)


def latest_record(max_age=CUE_FRESH_SECONDS, server=None):
    """The most recently changed record, not older than max_age, of a session that still
    runs (session_live()), else {}: an ended session's record (a thread it left waiting,
    a ring it left blinking) never reaches the band. `server`: see latest_session()."""
    return latest_session(max_age, server)[1]


def latest_session(max_age=CUE_FRESH_SECONDS, server=None):
    """(session id, record) of latest_record(); (None, {}) when there is none. With
    `server`, a tmux socket path, only sessions known to run on that server count
    (record_server()): one server is one project, and its band and clicks must never
    reach another project's session. None: any session."""
    wanted = os.path.realpath(server) if server else None
    try:
        names = [n for n in os.listdir(records_dir()) if n.endswith(".json")]
    except OSError:
        return None, {}
    stamped = []
    for name in names:
        try:
            stamped.append((os.path.getmtime(os.path.join(records_dir(), name)), name))
        except OSError:
            continue
    now = time.time()
    for mtime, name in sorted(stamped, reverse=True):
        if now - mtime > max_age:
            break
        session = name[:-len(".json")]
        data = load(session)
        if not session_live(session, data):
            continue
        if wanted:
            runs_on = record_server(session, data)
            if not runs_on or os.path.realpath(runs_on) != wanted:
                continue
        return session, data
    return None, {}


def session_band(session_id=None, width=None, project=None, label_width=None, linger=False,
                 style=None, sel_style=None):
    """band() for a session (None: the most recently active one still running)."""
    return session_band_of(session_id, width, project, label_width, linger, style,
                           sel_style)[1:]


def session_band_of(session_id=None, width=None, project=None, label_width=None,
                    linger=False, style=None, sel_style=None, shown=None, server=None):
    """(session id, text, moving): session_band() and the session it drew (None: none).
    `shown`: {session id: the threads its claude shows} (band()). `server`: without a
    session, only one on that tmux server (latest_session())."""
    try:
        if session_id:
            data = load(session_id)
        else:
            session_id, data = latest_session(server=server)
    except Exception:
        data = {}
    text, moving = band(data, muted(), width, project, label_width, linger, style,
                        sel_style=sel_style, shown=(shown or {}).get(session_id, ()))
    return session_id or None, text, moving


def parse_shown(text):
    """{session id: [thread, ...]} of `band --shown`: "SESSION=N[,N] ..." (plaude-mute)."""
    out = {}
    for item in (text or "").split():
        session, _, numbers = item.partition("=")
        out[session] = [n for n in map(_thread_no, numbers.split(",")) if n]
    return out


def band_seen(n, session_id=None, server=None):
    """The user clicked thread n on the band (`plaude-mute click`), or opened or left its
    chat (`plaude-mute seen`): it counts as seeing it, as a prompt does (seen()), in the
    session `session_id` (None: the one the band of tmux server `server` shows,
    latest_session()). Returns whether its blink stopped (the band needs a redraw)."""
    n = _thread_no(n)
    if n is None:
        return False
    if not session_id:
        session_id = latest_session(server=server)[0]
    if not session_id or not os.path.exists(state_path(session_id)):
        return False
    with locked(session_id):
        record = load(session_id)
        if not seen(record, n):
            return False
        save(session_id, record)
    return True


def session_cue(session_id=None, width=None, project=None, label_width=None, server=None):
    """The plain cue for a session (None: the most recently active one still running, on
    tmux server `server` when given), at most `width` cells, led by `project` when given."""
    return session_band_of(session_id, width, project, label_width, server=server)[1]


USAGE = ("usage: threads.py cue [--session ID | --server SOCKET] [--width N] [--project NAME]\n"
         "                      [--label-width N]\n"
         "       threads.py band [same] [--style STYLE] [--sel-style STYLE]\n"
         "                       [--shown 'SESSION=N[,N] ...']\n"
         "         (prints the format, 1/0 moving, and the session id it drew)\n"
         "       threads.py seen N [--session ID | --server SOCKET]\n")


def _int(text):
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def main(argv):
    if argv and argv[0] == "seen" and len(argv) in (2, 4):
        if len(argv) == 4 and argv[2] not in ("--session", "--server"):
            sys.stderr.write(USAGE)
            return 2
        which = {"--session": None, "--server": None}
        which.update([argv[2:]] if len(argv) == 4 else [])
        print("1" if band_seen(argv[1], which["--session"], which["--server"]) else "0")
        return 0
    if argv and argv[0] in ("cue", "band"):
        opts, rest = {}, argv[1:]
        names = ("--session", "--server", "--width", "--project", "--label-width", "--style",
                 "--sel-style", "--shown")
        while len(rest) >= 2 and rest[0] in names:
            opts[rest[0]] = rest[1]
            rest = rest[2:]
        if not rest:
            args = (opts.get("--session") or None, _int(opts.get("--width")),
                    opts.get("--project") or None, _int(opts.get("--label-width")))
            if argv[0] == "cue":
                print(session_cue(*args, server=opts.get("--server") or None))
            else:  # the tmux band: the format on line 1, "1" on line 2 while it moves,
                # line 3 the session it draws (empty: none; plaude-mute finds its pane)
                session, text, moving = session_band_of(
                    *args, linger=True, style=opts.get("--style", "blink"),
                    sel_style=opts.get("--sel-style") or None,
                    shown=parse_shown(opts.get("--shown")),
                    server=opts.get("--server") or None)
                print(text)
                print("1" if moving else "0")
                print(session or "")
            return 0
    sys.stderr.write(USAGE)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""What belongs to each thread of a session: the per-thread view the tui's tabs read.

    python3 threadview.py [--session ID] [--thread N]
                    the view as one JSON object on stdout (default session:
                    $CLAUDE_CODE_SESSION_ID); --thread N: only thread N's entry

Read-only: it joins the thread record (hooks/threads.py, <config dir>/plaude-threads/
<session>.json) with the session's main transcript (<config dir>/projects/*/<session>.jsonl)
and its agents' transcripts (<that dir>/<session>/subagents/agent-<id>.jsonl).

Turns. The main transcript splits into turns at each opener: a user prompt (threads.
is_prompt) or a task notification (a background task ended; Claude Code runs a turn for
it, and each turn's Stop consumes its declarations). A turn belongs to the thread its
latest `plaude-thread N` declaration names (the record's `trail`, by time: made at or
after the turn's opener and before the next one) -- the rule hooks/agent-named.py applies
to launches (threads.thread_at). A turn that switches thread mid-way goes to the later
one. A notification turn with no declaration of its own belongs to the thread that owns
the notified task (`owners`, from the notification's <task-id>): the agent's result lands
there, so the thread's last message shows on its tab. Any other turn with no declaration
belongs to no thread (it shows on tab 0 only, which shows every turn). A record from before `trail` tags no turn.

Output:
  {"session": ID, "transcript": path or null,
   "turns": [{"uuid", "at" (epoch), "kind": "prompt"|"notification", "thread": N or null}],
   "threads": {"N": {"label", "state", "free", "turns": [uuid, ...],
                     "agents": [{"id", "name", "role", "running", "transcript"}]}}}
`turns` lists every turn oldest first (tab 0); a thread's `turns` are the uuids of its
own. A thread's agents are the tasks it ran (`owners`, kept after they end, and its
`work`), oldest first, running or finished; `transcript` is the agent's transcript when
it exists, else null (a shell or workflow has none). Every thread with a record entry,
a tagged turn or an agent is listed.

Why Python and not a JS reader in tui/src: the tagging rule and the record's sanitizing
already live here (threads.thread_at, threads.sanitize); one implementation keeps the tabs
and the launch attribution from drifting apart. The tui runs this when the record or the
transcript changes.
"""
import glob
import json
import os
import re
import sys

if os.path.dirname(os.path.realpath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import threads  # noqa: E402

NOTIFICATION = "<task-notification>"
TASK_ID = re.compile(r"<task-id>\s*([A-Za-z0-9_-]+)\s*</task-id>")
USAGE = "usage: threadview.py [--session ID] [--thread N]\n"


def is_opener(entry):
    """(True, kind) for a main-transcript entry that starts a turn: a user prompt, or
    a task notification; else (False, None)."""
    if not isinstance(entry, dict):
        return False, None
    if threads.is_prompt(entry):
        return True, "prompt"
    if entry.get("type") != "user" or entry.get("isSidechain") or entry.get("isMeta"):
        return False, None
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list) and any(isinstance(p, dict) and p.get("type") == "tool_result"
                                         for p in content):
        return False, None
    if threads.entry_text(content).lstrip().startswith(NOTIFICATION):
        return True, "notification"
    return False, None


def notified_task(entry):
    """The task id a task-notification entry names (<task-id>), else None."""
    text = threads.entry_text((entry.get("message") or {}).get("content"))
    found = TASK_ID.search(text)
    return found.group(1) if found else None


def turn_openers(lines):
    """[(uuid, epoch, kind, task id or None)] of the turns in the transcript lines,
    oldest first (the task id: a notification's). An opener without a timestamp or
    uuid is skipped (it cannot be placed)."""
    out = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        ok, kind = is_opener(entry)
        if not ok:
            continue
        uuid, at = entry.get("uuid"), threads.epoch(entry.get("timestamp"))
        if isinstance(uuid, str) and uuid and at is not None:
            out.append((uuid, at, kind,
                        notified_task(entry) if kind == "notification" else None))
    return out


def tag_turns(openers, trail, owners=None):
    """[{"uuid", "at", "kind", "thread"}] for each opener: the thread of the latest
    declaration in `trail` ([n, at] pairs) made in [its time, the next opener's time),
    else, for a notification, the thread `owners` gives its task, else None."""
    out = []
    owners = owners or {}
    for i, (uuid, start, kind, task) in enumerate(openers):
        end = openers[i + 1][1] if i + 1 < len(openers) else None
        best = None
        for n, at in trail:
            if at >= start and (end is None or at < end) and (best is None or at >= best[1]):
                best = (n, at)
        n = best[0] if best else (threads._thread_no(owners.get(task)) if task else None)
        out.append({"uuid": uuid, "at": start, "kind": kind, "thread": n})
    return out


def agent_transcript(main, session_id, task_id):
    """The agent's transcript beside the main one, else None."""
    if not main:
        return None
    sub = os.path.join(os.path.dirname(main), session_id, "subagents")
    exact = os.path.join(sub, "agent-{}.jsonl".format(task_id))
    if os.path.isfile(exact):
        return exact
    hits = sorted(glob.glob(os.path.join(glob.escape(sub), "*" + glob.escape(task_id) + "*.jsonl")))
    return hits[0] if hits else None


def agents(data, main, session_id):
    """{N: [agent entry]} from `owners` and each thread's `work`, oldest first."""
    by_thread = {}
    seen = set()
    order = list((data.get("owners") or {}).items())
    for key, info in sorted((data.get("threads") or {}).items(), key=lambda kv: int(kv[0])):
        order.extend((i, int(key)) for i in info.get("work") or [])
    running = data.get("tasks") or {}
    names, roles = data.get("names") or {}, data.get("roles") or {}
    for task_id, n in order:
        n = threads._thread_no(n)
        if n is None or task_id in seen:
            continue
        seen.add(task_id)
        by_thread.setdefault(n, []).append({
            "id": task_id,
            "name": names.get(task_id),
            "role": roles.get(task_id),
            "running": task_id in running and task_id not in (data.get("done") or []),
            "transcript": agent_transcript(main, session_id, task_id)})
    return by_thread


def view(session_id, transcript=None):
    """The per-thread view of the session (the module doc's Output). `transcript`: the
    main transcript path (default: threads.find_transcript)."""
    data = threads.load(session_id)
    main = transcript if transcript is not None else threads.find_transcript(session_id)
    lines = []
    if main:
        try:
            with open(main, encoding="utf-8", errors="replace") as handle:
                lines = handle.read().splitlines()
        except OSError:
            main, lines = None, []
    turns = tag_turns(turn_openers(lines), data.get("trail") or [], data.get("owners"))
    by_agent = agents(data, main, session_id)
    numbers = {int(k) for k in data.get("threads") or {}}
    numbers.update(t["thread"] for t in turns if t["thread"])
    numbers.update(by_agent)
    out = {}
    for n in sorted(numbers):
        info = (data.get("threads") or {}).get(str(n)) or {}
        out[str(n)] = {"label": info.get("label", ""), "state": info.get("state"),
                       "free": bool(info.get("free")),
                       "turns": [t["uuid"] for t in turns if t["thread"] == n],
                       "agents": by_agent.get(n, [])}
    return {"session": session_id, "transcript": main, "turns": turns, "threads": out}


def main(argv):
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    only = None
    while len(argv) >= 2 and argv[0] in ("--session", "--thread"):
        if argv[0] == "--session":
            session = argv[1]
        else:
            only = threads._thread_no(argv[1])
            if only is None:
                sys.stderr.write("threadview: N is 1..9\n")
                return 2
        argv = argv[2:]
    if argv or not session:
        sys.stderr.write(USAGE)
        return 2
    out = view(session)
    if only is not None:
        out = out["threads"].get(str(only)) or {"label": "", "state": None, "free": False,
                                                   "turns": [], "agents": []}
    json.dump(out, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

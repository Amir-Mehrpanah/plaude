"""What belongs to each thread of a session: the per-thread view the tui's tabs read.

    python3 threadview.py [--session ID] [--thread N]
                    the view as one JSON object on stdout (default session:
                    $CLAUDE_CODE_SESSION_ID); --thread N: only thread N's entry

Read-only: it joins the thread record (hooks/threads.py, <config dir>/plaude-threads/
<session>.json) with the session's main transcript (<config dir>/projects/*/<session>.jsonl)
and its agents' transcripts (<that dir>/<session>/subagents/agent-<id>.jsonl).

Turns. The main transcript splits into turns at each opener. Claude Code marks the entry
that starts a turn with `turnPosition` (its `turnIndex` counts every turn: a user prompt,
an agent's peer hand-back, a notification that ran a turn); when the transcript carries
such markers, the marked entries are the openers from the first one on. Entries before
it (an older transcript, or a session resumed across a Claude Code upgrade) fall back
to: a user prompt (threads.is_prompt), a task notification, or a peer
hand-back (a meta user entry with `origin.kind` "peer", "Another Claude session sent a
message: <agent-message from=...>"). Sidechain entries never open a turn.

A turn's time span runs from its opener's timestamp (else its first timestamped entry)
to the next turn's start. It belongs to the thread its latest `plaude-thread N`
declaration in that span names (the record's `trail`) -- the rule hooks/agent-named.py
applies to launches (threads.thread_at). A turn that switches thread mid-way goes to the
later one. Two things outrank the declarations, both read from the thread's agents
(agents(): `work`, and the `owners` entries still live on their number, so a freed
number declared again does not inherit an old topic's agents):
  * a hand-back or notification turn belongs to the thread that owns the task it
    reports (the hand-back's `origin.senderTaskId` or `from=`, the notification's
    <task-id>): the agent's result lands there, whatever thread the main chat goes on
    to declare while answering it;
  * a turn that launched background tasks belongs to the thread that owns its last
    launch: the launch was made for the thread its declaration named (hooks/agent-named.py).
Any other turn with no declaration belongs to no thread (tab 0 only, which shows every
turn); a turn whose time is unknown is still its own turn, tagged by its tasks alone. A
record from before `trail` tags turns by their tasks only.

Output:
  {"session": ID, "transcript": path or null,
   "turns": [{"uuid", "at" (epoch or null), "kind": "prompt"|"handback"|"notification"|"other",
              "thread": N or null}],
   "threads": {"N": {"label", "state", "free", "opened" (epoch or null), "turns": [uuid, ...],
                     "agents": [{"id", "name", "role", "running", "transcript"}]}}}
`turns` lists every turn oldest first (tab 0); a thread's `turns` are the uuids of its
own. A thread's agents are the tasks in its `work` (kept after they end) and the
`owners` entries whose task still runs; a freed number declared again starts over: its
`opened` is the new topic's, and earlier declarations, tasks and turns are not its
own, oldest first, running or finished; `transcript` is the agent's transcript when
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
PEER = threads.PEER
FROM = re.compile(r'<agent-message from="?([A-Za-z0-9_-]+)')
TASK_ID = re.compile(r"<task-id>\s*([A-Za-z0-9_-]+)\s*</task-id>")
USAGE = "usage: threadview.py [--session ID] [--thread N]\n"


def _content_text(entry):
    return threads.entry_text((entry.get("message") or {}).get("content")).lstrip()


def _is_tool_result(entry):
    content = (entry.get("message") or {}).get("content")
    return isinstance(content, list) and any(
        isinstance(p, dict) and p.get("type") == "tool_result" for p in content)


def opener_kind(entry):
    """What a main-transcript user entry would open: "prompt", "handback",
    "notification" or "other" (a marked opener of an unknown origin)."""
    origin = entry.get("origin") if isinstance(entry.get("origin"), dict) else {}
    kind = origin.get("kind") or entry.get("turnOrigin")
    text = _content_text(entry)
    if kind == "peer" or text.startswith(PEER):
        return "handback"
    if kind == "task-notification" or text.startswith(NOTIFICATION):
        return "notification"
    if kind == "human" or threads.is_prompt(entry):
        return "prompt"
    return "other"


def is_opener(entry, marked=False):
    """The kind of turn a main-transcript entry opens, else None. `marked`: the
    transcript carries turn markers, so only an entry with `turnPosition` opens one."""
    if not isinstance(entry, dict) or entry.get("isSidechain"):
        return None
    if marked:
        return opener_kind(entry) if isinstance(entry.get("turnPosition"), dict) else None
    if entry.get("type") != "user" or _is_tool_result(entry):
        return None
    kind = opener_kind(entry)
    if kind == "prompt" and not threads.is_prompt(entry):
        return None
    if kind == "other" or (entry.get("isMeta") and kind != "handback"):
        return None
    return kind


def reported_task(entry, kind):
    """The task id a hand-back (origin.senderTaskId, else from=) or a notification
    (<task-id>) reports, else None."""
    if kind == "handback":
        origin = entry.get("origin") if isinstance(entry.get("origin"), dict) else {}
        for key in ("senderTaskId", "from"):
            if isinstance(origin.get(key), str) and origin[key]:
                return origin[key]
        found = FROM.search(_content_text(entry))
        return found.group(1) if found else None
    if kind == "notification":
        found = TASK_ID.search(_content_text(entry))
        return found.group(1) if found else None
    return None


def turn_openers(lines):
    """[(uuid, start epoch or None, kind, task id or None, [launched task ids], prompt
    hash or None)] of the turns in the transcript lines, oldest first. The start is the opener's timestamp,
    else the turn's first timestamped entry. An opener without a uuid gets
    "turn-<index>". The launches are the background tasks the turn's own (non-sidechain)
    tool results report starting (threads.launched_ids), oldest first. The hash, of a
    prompt turn only, is threads.prompt_hash of its text."""
    entries = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    marked = False  # from the first marked entry on, only markers open turns
    out = []
    for entry in entries:
        if isinstance(entry.get("turnPosition"), dict) and not entry.get("isSidechain"):
            marked = True
        kind = is_opener(entry, marked)
        when = threads.epoch(entry.get("timestamp"))
        if kind:
            uuid = entry.get("uuid")
            if not (isinstance(uuid, str) and uuid):
                uuid = "turn-{}".format(len(out))
            text_hash = (threads.prompt_hash((entry.get("message") or {}).get("content"))
                         if kind == "prompt" else None)
            out.append([uuid, when, kind, reported_task(entry, kind), [], text_hash])
            continue
        if out and not entry.get("isSidechain"):
            if out[-1][1] is None and when is not None:
                out[-1][1] = when
            out[-1][4].extend(threads.launched_ids(entry))
    return [tuple(t) for t in out]


def tag_turns(openers, trail, owners=None, opened=None):
    """[{"uuid", "at", "kind", "thread", "h"}] for each opener (turn_openers(); the launch
    list and the hash may be left off; "h" is the prompt hash, the plaude tui matches
    its sends by it). Its thread is, first found:
      * a hand-back's or notification's: the thread `owners` ({task id: N}, the
        agents' threads) gives the task it reports;
      * the thread `owners` gives the turn's last launch it knows;
      * the latest declaration in `trail` ([n, at] pairs) made in [its start, the next
        known start) -- a turn with no start takes none; `opened` ({N: epoch}): a
        declaration of N made before N's current topic opened (the number was freed and
        declared again) is ignored;
      * else None."""
    out = []
    owners = owners or {}
    opened = opened or {}
    for i, opener in enumerate(openers):
        uuid, start, kind, task = opener[:4]
        launched = opener[4] if len(opener) > 4 else ()
        n = threads._thread_no(owners.get(task)) if task else None
        if n is None:
            n = next((m for m in (threads._thread_no(owners.get(t)) for t in reversed(launched))
                      if m is not None), None)
        if n is None and start is not None:
            end = next((o[1] for o in openers[i + 1:] if o[1] is not None), None)
            best = None
            for d, at in trail:
                if opened.get(d) is not None and at < opened[d]:
                    continue
                if at >= start and (end is None or at < end) and (best is None or at >= best[1]):
                    best = (d, at)
            n = best[0] if best else None
        out.append({"uuid": uuid, "at": start, "kind": kind, "thread": n,
                    "h": opener[5] if len(opener) > 5 else None})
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
    running = data.get("tasks") or {}
    # an owners entry outlives its task; only a live one still belongs to its number,
    # which may since have been freed and declared again for a new topic
    # (a record from before `opened` keeps all its owners)
    stamped = {k for k, v in (data.get("threads") or {}).items()
               if isinstance(v, dict) and isinstance(v.get("opened"), (int, float))}
    order = []
    for key, info in sorted((data.get("threads") or {}).items(), key=lambda kv: int(kv[0])):
        order.extend((i, int(key)) for i in info.get("work") or [])
    order.extend((i, n) for i, n in (data.get("owners") or {}).items()
                 if i in running or str(n) not in stamped)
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
    by_agent = agents(data, main, session_id)
    opened = {}
    for k, info in (data.get("threads") or {}).items():
        if isinstance(info, dict) and isinstance(info.get("opened"), (int, float)):
            opened[int(k)] = info["opened"]
    # each agent's thread, as the tabs list it (agents()): a hand-back, a notification
    # or a launch names one of these tasks
    mine = {a["id"]: n for n, found in by_agent.items() for a in found}
    turns = tag_turns(turn_openers(lines), data.get("trail") or [], mine, opened)
    numbers = {int(k) for k in data.get("threads") or {}}
    numbers.update(t["thread"] for t in turns if t["thread"])
    numbers.update(by_agent)
    out = {}
    for n in sorted(numbers):
        info = (data.get("threads") or {}).get(str(n)) or {}
        out[str(n)] = {"label": info.get("label", ""), "state": info.get("state"),
                       "free": bool(info.get("free")),
                       "opened": opened.get(n),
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
                                                   "opened": None, "turns": [], "agents": []}
    json.dump(out, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

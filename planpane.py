"""The data side of plaude's events pane: reads, returns plain rows, draws nothing.

No `curses` import: the pane's readings and rendering rules are testable without a
terminal, and `plantui` maps a row's style name to a curses attribute.

A row is `(text, style_name)`, `style_name` one of STYLES. Every state a row shows
names its source, and the sources here are:

  * `planwatch.kinds`  -- which KIND wakes and which is quiet (the tree's `watch:`
    declarations plus the built-ins); events are coloured and counted by the KIND
    field alone, never by a pattern over the detail text;
  * the events file    -- the lines, through `planwatch.line_kind`;
  * `watch.json`       -- the last gate verdict per event (labelled `(watch.json)`);
  * the watch lock     -- whether a watch runs and its pid (`planwatch.lock_held`);
  * `journal`          -- a workflow run's journal: which agent started, finished;
  * `transcript`       -- an agent's own transcript: tokens, first/last timestamp;
  * `run file`         -- the run state file, which exists only once a run ended;
  * `inferred: <name>` -- a state read off no typed field (OPEN_JOURNAL,
    CLOSED_JOURNAL below), named as the heuristic it is.

The module only reads. It never starts the watch; `planwatch.ensure` is the pane's
one allowed write and is called by `plantui`, once per opening.
"""

import calendar
import glob
import json
import os
import time
import unicodedata

import plantree
import planwatch

STYLES = ("wake", "quiet", "bad", "dim", "running", "done", "failed", "inferred")

SHRANK = "events file shrank -- re-read from the start"

# Copied from plantui.text_width / fit_width, because importing plantui imports
# curses. The rule must stay the same as theirs: a wide glyph is two columns and
# is dropped rather than half-drawn.
WIDE_EAW = ("W", "F")


def fit_width(text, columns):
    """`text` cut to whole glyphs fitting `columns` terminal columns."""
    kept, used = [], 0
    for ch in text:
        step = 2 if unicodedata.east_asian_width(ch) in WIDE_EAW else 1
        if used + step > columns:
            break
        kept.append(ch)
        used += step
    return "".join(kept)


class EventReader(object):
    """Incremental reader of the append-only events file, by byte offset.

    `read_new()` returns `[(lineno, line)]` for the newline-terminated lines
    appended since the last call; a half-written tail is held back until its
    newline arrives (the rule `plans wait` uses). Line numbers count as read, from
    1, so they are the addresses `plans wait --after` takes."""

    def __init__(self, path):
        self.path = path
        self.offset = 0
        self.count = 0
        self.notices = []

    def read_new(self):
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return []
        if size < self.offset:
            # The file is append-only, so this should never happen; say so.
            self.notices.append((SHRANK, "bad"))
            self.offset = 0
            self.count = 0
        if size == self.offset:
            return []
        try:
            with open(self.path, "rb") as handle:
                handle.seek(self.offset)
                data = handle.read(size - self.offset)
        except IOError:
            return []
        end = data.rfind(b"\n") + 1
        out = []
        for raw in data[:end].split(b"\n")[:-1]:
            self.count += 1
            out.append((self.count, raw.decode("utf-8", "replace")))
        self.offset += end
        return out

    def take_notices(self):
        """Rows for what the reader noticed about the file itself, once each."""
        notices, self.notices = self.notices, []
        return notices


def parse_line(line):
    """`(when, kind, detail)`: the line's fields. The KIND comes from
    `planwatch.line_kind`; `kind` is "" when the line has none."""
    fields = line.split(" ", 2)
    kind = planwatch.line_kind(line)
    detail = fields[2] if len(fields) > 2 else ""
    return fields[0], kind, detail


def local_clock(when):
    """`HH:MM:SS` local time of a `<UTC ISO>` stamp, or the stamp as given when it
    does not parse (a bad stamp is shown, not hidden)."""
    try:
        return time.strftime("%H:%M:%S", time.localtime(
            calendar.timegm(time.strptime(when, "%Y-%m-%dT%H:%M:%SZ"))))
    except ValueError:
        return when


def event_style(kind, kinds):
    """`(style_name, suffix)` from the KIND field only: `bad` for a malformed
    kind, `wake` / `quiet` from `kinds`, `quiet` plus `(undeclared)` for a
    well-formed kind the table does not know."""
    if not planwatch.KIND.match(kind):
        return "bad", " (malformed kind)"
    if kind not in kinds:
        return "quiet", " (undeclared)"
    return ("wake" if kinds[kind] else "quiet"), ""


def event_rows(lines, kinds, width):
    """One row per `(lineno, line)`: `<lineno> <local HH:MM:SS> KIND detail`, cut
    to `width` columns; the style comes from the KIND field via `kinds`."""
    rows = []
    for lineno, line in lines:
        when, kind, detail = parse_line(line)
        style, suffix = event_style(kind, kinds)
        if style == "bad" and not kind:
            text = "{} {}".format(lineno, line)
        else:
            text = "{} {} {} {}".format(lineno, local_clock(when), kind, detail)
        rows.append((fit_width(text.rstrip(" ") + suffix, width), style))
    return rows


def last_gate_reasons(lines, event):
    """The reasons of the newest `GATE_CHANGE <event> <verdict> <reasons>` line in
    `lines`, found by its KIND field and its first detail word; "" if none."""
    for _lineno, line in reversed(list(lines)):
        _when, kind, detail = parse_line(line)
        if kind != "GATE_CHANGE":
            continue
        words = detail.split(" ", 2)
        if words[0] == event:
            return words[2] if len(words) > 2 else ""
    return ""


def watch_header(plans_dir, project, count=None, lines=()):
    """The pane's top line: `watch <pid> -- line <n>` or `no watch running -- line
    <n>` (source: the lock file and the events file), then each event's last gate
    verdict, `gate <event> <verdict> (watch.json)`. watch.json holds verdicts only,
    so a NO-GO's reasons come from the newest GATE_CHANGE line in `lines` and are
    labelled `(event)`. `count` is the reader's line count; counted off the file
    when not given."""
    if count is None:
        try:
            with open(planwatch.events_path(plans_dir, project), "rb") as handle:
                count = planwatch.count_lines(handle.read())
        except IOError:
            count = 0
    lock = planwatch.state_path(plans_dir, project, planwatch.LOCK_FILE)
    if planwatch.lock_held(lock):
        pid = planwatch.lock_pid(lock, patience=0.0)
        head = "watch {}".format(pid if pid is not None else "?")
    else:
        head = "no watch running"
    parts = ["{} -- line {} (lock)".format(head, count)]
    state = planwatch.read_state(planwatch.state_path(plans_dir, project,
                                                      planwatch.STATE_FILE))
    gates = state.get("gates")
    for event in sorted(gates) if isinstance(gates, dict) else ():
        part = "gate {} {} (watch.json)".format(event, gates[event])
        reasons = last_gate_reasons(lines, event) if gates[event] == "NO-GO" else ""
        if reasons:
            part += " {} (event)".format(reasons)
        parts.append(part)
    return "  |  ".join(parts)


# ---------------------------------------------------------------------------
# Workflow runs, read off the session's directory while they run.
#
# Step 0 measured that mid-run only the journal, each agent's `meta.json` and
# transcript, and the script file are on disk; the run state file (with `log()`
# lines, `durationMs`, per-agent `state` and `startedAt`) appears at run end.

# The two named heuristics behind a run's shown state when no run file exists.
OPEN_JOURNAL = "open-journal"
CLOSED_JOURNAL = "closed-journal"

# What each rests on -- a string constant cannot carry a docstring, so it is
# said here; `Run.state` is the only reader of either name.
RUN_HEURISTICS = {
    OPEN_JOURNAL: (
        "some `started` line has no matching `result`, and there is no run file. "
        "Rests on step 0: the run file is absent for the whole of a live run and "
        "appears at its end (one two-agent run). Not measured: a longer run never "
        "rewriting it mid-run; an agent that died without a `result` reads the same."),
    CLOSED_JOURNAL: (
        "every `started` has a `result` and there is no run file. A closed journal "
        "with no run file can still be a script running non-agent code, or one about "
        "to start its next agent -- which is why the shown state carries a `?`."),
}

# A completed run that ended longer ago than this is folded to its one line.
FOLD_AFTER_SECONDS = 3600


def iso_clock(stamp):
    """`HH:MM:SS` local time of a transcript's ISO timestamp (which carries
    milliseconds), or the stamp as given if it does not parse."""
    return local_clock(stamp.split(".")[0] + "Z" if "." in stamp else stamp)


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def ms_clock(millis):
    """`HH:MM:SS` local time of an epoch-milliseconds number, "?" if it is not one."""
    if not is_number(millis):
        return "?"
    return time.strftime("%H:%M:%S", time.localtime(millis / 1000.0))


def read_json(path):
    """A JSON object read from `path`, or None if absent or not valid."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


USAGE_FIELDS = ("input_tokens", "output_tokens", "cache_creation_input_tokens",
                "cache_read_input_tokens")


class TranscriptReader(object):
    """An agent's transcript, read incrementally by byte offset (transcripts reach
    hundreds of KB). Keeps the first and last `timestamp` and the tokens of the
    **last** assistant line -- its four `message.usage` fields summed (not the sum
    over turns). The run file's `workflowProgress[].tokens` is close to this figure
    but not equal: on the four agents of the real round that had both, they differed
    by 282 to 1480, and why is unknown. The two are kept apart, never reconciled.
    Unreadable lines are counted in `bad`, not hidden."""

    def __init__(self, path):
        self.reader = EventReader(path)
        self.first = self.last = None
        self.tokens = None
        self.bad = 0

    def poll(self):
        new = self.reader.read_new()
        if self.reader.take_notices():
            # The file shrank and `new` is its re-read from the start.
            self.first = self.last = self.tokens = None
            self.bad = 0
        for _lineno, line in new:
            try:
                record = json.loads(line)
            except ValueError:
                self.bad += 1
                continue
            if not isinstance(record, dict):
                self.bad += 1
                continue
            stamp = record.get("timestamp")
            if isinstance(stamp, str):
                self.first = self.first or stamp
                self.last = stamp
            message = record.get("message")
            usage = message.get("usage") if isinstance(message, dict) \
                and record.get("type") == "assistant" else None
            if isinstance(usage, dict):
                self.tokens = sum(usage[name] for name in USAGE_FIELDS
                                  if is_number(usage.get(name)))


def compact(value):
    """A journal `result` for one line: a string as given (newlines folded to a
    space), anything else -- an object from a schema'd agent -- as compact JSON,
    never by picking fields out of it."""
    if isinstance(value, str):
        return " ".join(value.split())
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


class Run(object):
    """One workflow run of one session: the journal folded, plus what the agents'
    `meta.json` and transcripts and the run state file add. `poll()` reads only
    what is new."""

    def __init__(self, row_key, session_id, journal):
        self.row_key = row_key
        self.session_id = session_id
        self.journal = journal
        self.dir = os.path.dirname(journal)
        self.run_id = os.path.basename(self.dir)
        # <session dir>/subagents/workflows/<runId>/journal.jsonl
        session_dir = os.path.dirname(os.path.dirname(os.path.dirname(self.dir)))
        self.run_file_path = os.path.join(session_dir, "workflows",
                                          self.run_id + ".json")
        self.reader = EventReader(journal)
        self.launched = 0
        self.agents = {}     # journal key -> agent dict
        self.order = []      # journal keys, in first-start order
        self.bad = []        # (text, "bad") rows for journal lines skipped
        self.meta = {}       # agentId -> meta.json dict
        self.transcripts = {}
        self.run_file = None
        self.mtime = 0

    def poll_journal(self):
        """Read only the journal: its mtime and what is new, folded."""
        try:
            self.mtime = os.path.getmtime(self.journal)
        except OSError:
            pass
        new = self.reader.read_new()
        if self.reader.take_notices():
            # The journal shrank and `new` is its re-read from the start.
            self.launched, self.agents, self.order, self.bad = 0, {}, [], []
        for lineno, line in new:
            self.fold(lineno, line)

    def poll(self):
        self.poll_journal()
        for agent in self.agents.values():
            aid = agent["agentId"]
            if not isinstance(aid, str):
                continue
            if aid not in self.meta:
                data = read_json(os.path.join(self.dir, "agent-{}.meta.json".format(aid)))
                if data is not None:
                    self.meta[aid] = data
            reader = self.transcripts.get(aid)
            if reader is None:
                reader = self.transcripts[aid] = TranscriptReader(
                    os.path.join(self.dir, "agent-{}.jsonl".format(aid)))
            reader.poll()
        self.run_file = read_json(self.run_file_path)

    def fold(self, lineno, line):
        try:
            record = json.loads(line)
        except ValueError:
            record = None
        kind = record.get("type") if isinstance(record, dict) else None
        if kind == "launched":
            self.launched += 1
        elif kind in ("started", "result") and isinstance(record.get("key"), str):
            agent = self.agents.get(record["key"])
            if agent is None:
                agent = {"key": record["key"], "agentId": record.get("agentId"),
                         "label": None, "phase": None, "finished": False,
                         "result": None}
                self.agents[record["key"]] = agent
                self.order.append(record["key"])
            if kind == "started":
                agent["agentId"] = record.get("agentId") or agent["agentId"]
                agent["label"] = record.get("label")
                agent["phase"] = record.get("phase")
            else:
                agent["finished"] = True
                agent["result"] = record.get("result")
        else:
            self.bad.append(("journal line {} unreadable -- skipped".format(lineno),
                             "bad"))

    # -- what the pane shows ------------------------------------------------

    def name(self):
        """The run file's `workflowName`, else the run id alone (never read off
        the script file name)."""
        given = (self.run_file or {}).get("workflowName")
        return given if isinstance(given, str) and given else self.run_id

    def started(self):
        return len(self.agents)

    def finished(self):
        return sum(1 for agent in self.agents.values() if agent["finished"])

    def state(self):
        """`(text, source)`: the run file's `status` when that file exists, else
        one of the two named heuristics (OPEN_JOURNAL, CLOSED_JOURNAL)."""
        if self.run_file is not None and isinstance(self.run_file.get("status"), str):
            return self.run_file["status"], "run file"
        if self.started() > self.finished():
            return "running", "inferred: " + OPEN_JOURNAL
        return "ended?", "inferred: " + CLOSED_JOURNAL + ", no run file"

    def ended_at(self):
        """Epoch seconds the run ended, from the run file only (`startTime` plus
        `durationMs`, else its mtime); None when there is no run file."""
        if self.run_file is None:
            return None
        start, took = self.run_file.get("startTime"), self.run_file.get("durationMs")
        if is_number(start) and is_number(took):
            return (start + took) / 1000.0
        try:
            return os.path.getmtime(self.run_file_path)
        except OSError:
            return None

    def file_agent(self, agent_id):
        """The run file's `workflowProgress` entry for an agent, or {}."""
        progress = (self.run_file or {}).get("workflowProgress")
        for entry in progress if isinstance(progress, list) else ():
            if isinstance(entry, dict) and entry.get("agentId") == agent_id:
                return entry
        return {}

    def transcript_tokens(self):
        return sum(t.tokens or 0 for t in self.transcripts.values())


def poll_runs(sessions, cache, claude_dir=None):
    """The runs of `sessions` (`{row key: sessionId}`), newest journal first.

    Globs `<claude dir>/projects/*/<sessionId>/subagents/workflows/*/journal.jsonl`
    (the session id is unique, so no cwd-to-slug mapping is computed); the claude
    dir is `plantree.claude_dir()` unless given. `cache` (path -> Run) keeps each
    run's read offsets between calls; runs whose journal is gone are dropped."""
    base = os.path.join(claude_dir or plantree.claude_dir(), "projects")
    seen, ids = set(), set()
    for row_key, session_id in sorted(sessions.items()):
        if session_id in ids:
            continue
        ids.add(session_id)
        pattern = os.path.join(glob.escape(base), "*", glob.escape(session_id),
                               "subagents", "workflows", "*", "journal.jsonl")
        for journal in sorted(glob.glob(pattern)):
            seen.add(journal)
            run = cache.get(journal)
            if run is None:
                run = cache[journal] = Run(row_key, session_id, journal)
            run.row_key = row_key
            run.poll()
    for gone in [path for path in cache if path not in seen]:
        del cache[gone]
    return sorted((cache[path] for path in seen), key=lambda r: -r.mtime)


def runs_for_round(round_id, claude_dir=None):
    """The runs whose agents all carry `round_id`, across every session, newest first.

    Globs `<claude dir>/projects/*/*/subagents/workflows/*/journal.jsonl` and reads
    only each journal; the runs of the round are then polled in full, so no other
    run's transcripts, `meta.json` or run file is read."""
    base = os.path.join(glob.escape(claude_dir or plantree.claude_dir()), "projects")
    pattern = os.path.join(base, "*", "*", "subagents", "workflows", "*", "journal.jsonl")
    found = []
    for journal in sorted(glob.glob(pattern)):
        run_dir = os.path.dirname(journal)
        session_id = os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(run_dir))))
        run = Run(session_id, session_id, journal)
        run.poll_journal()
        if run_round_id(run) == round_id:
            found.append(run)
    for run in found:
        run.poll()
    return sorted(found, key=lambda r: -r.mtime)


def runs_for_session(session_id, claude_dir=None):
    """The runs of one session, folded once, newest first."""
    return poll_runs({session_id: session_id}, {}, claude_dir)


def folded(run, now):
    """Whether the run file says `completed` and the run ended over
    `FOLD_AFTER_SECONDS` ago -- shown as its one line."""
    ended = run.ended_at()
    return run.state() == ("completed", "run file") and ended is not None \
        and now - ended > FOLD_AFTER_SECONDS


def agent_rows(run):
    """The indented lines under a run: `(text, style)` per agent in start order."""
    rows = []
    for key in run.order:
        agent = run.agents[key]
        aid = agent["agentId"]
        meta = run.meta.get(aid) or {}
        reader = run.transcripts.get(aid)
        entry = run.file_agent(aid)
        parts = ["  " + str(agent["label"] or agent["key"])]
        if agent["phase"]:
            parts.append("phase " + str(agent["phase"]))
        if meta.get("agentType"):
            parts.append(str(meta["agentType"]))
        parts.append("done (journal)" if agent["finished"] else "running (journal)")
        if reader is not None and reader.tokens is not None:
            parts.append("tok {} (transcript)".format(reader.tokens))
        if reader is not None and reader.first:
            parts.append("{}-{} (transcript)".format(iso_clock(reader.first),
                                                     iso_clock(reader.last)))
        if entry:
            took = entry.get("durationMs")
            parts.append("run file: {} tok {} {} start {}".format(
                entry.get("state", "?"), entry.get("tokens", "?"),
                "{:.1f}s".format(took / 1000.0) if is_number(took) else "?s",
                ms_clock(entry.get("startedAt"))))
        if meta.get("worktreePath"):
            parts.append("worktree " + str(meta["worktreePath"]))
        if agent["finished"] and agent["result"] is not None:
            parts.append("=> " + compact(agent["result"]))
        rows.append(("  ".join(parts), "done" if agent["finished"] else "running"))
        if reader is not None and reader.bad:
            rows.append(("    {} transcript line(s) unreadable -- skipped (transcript)"
                         .format(reader.bad), "bad"))
    return rows


def run_lines(runs, sessions=0, now=None, events=(), facts_for=None):
    """The pane's `runs` section as `(text, style, row_key)`: a heading, then per
    run (newest first) one line and, unless the run file says `completed` and it
    ended over `FOLD_AFTER_SECONDS` ago, the run's unreadable journal lines and
    one indented line per agent. `row_key` is the tree row whose session owns the
    line (what <CR> attaches to). A run file `status` other than `completed` is
    shown as given in `dim`: no other value has been measured."""
    now = time.time() if now is None else now
    out = [("runs -- {} run(s) in {} session(s) with a plaude record "
            "(journal; tokens from transcripts unless marked)".format(
                len(runs), sessions), "dim", None)]
    rounds, runs = split_rounds(runs)
    for round_id, round_runs in rounds.items():
        block = round_rows(round_id, round_runs, events, facts_for)
        if all(folded(run, now) for run in round_runs):
            block = block[:1]
        out.extend(block)
    for run in runs:
        text, source = run.state()
        if source == "run file":
            style = "done" if text == "completed" else "dim"
        else:
            style = "running" if text == "running" else "inferred"
        head = "{} {} {} ({})  agents {}/{}  tok {} (transcript)".format(
            run.row_key, run.name(), text, source, run.finished(), run.started(),
            run.transcript_tokens())
        if run.run_file is not None and run.run_file.get("totalTokens") is not None:
            head += "  tok {} (run file)".format(run.run_file["totalTokens"])
        took = run.run_file.get("durationMs") if run.run_file else None
        if is_number(took):
            head += "  {:.1f}s (run file)".format(took / 1000.0)
        out.append((head, style, run.row_key))
        if folded(run, now):
            continue
        for row in run.bad:
            out.append(("  " + row[0], row[1], run.row_key))
        for row in agent_rows(run):
            out.append((row[0], row[1], run.row_key))
    return out


# ---------------------------------------------------------------------------
# The round view (step 5): a run whose agents are labelled by the round script.
#
# `workflows/plaude-round.js` labels every agent `<roundId> <stage> <task>`, exactly
# three words, and returns `{roundId, table, pause, toRecord, tasks, ...}`; its
# `log()` of the table and that return reach disk only in the run file, at run
# end (step 0). So live, the pane has round id, stage and task from the journal's
# labels and nothing of the table; the table-derived parts say `table: not yet on
# disk` until a run file carries it.

# The pinned label grammar, read by splitting on whitespace -- never by matching
# prose. A run is a round only when every `started.label` parses and they agree on
# one round id; one label that does not demotes the run to the generic view.
ROUND_STAGES = ("implement", "verify")

# Named heuristics behind a round's shown states (rule T5); a state built from one
# carries `inferred: <name>` on screen. A string constant cannot carry a docstring,
# so what each rests on is said here.
UNMET_CONDITIONS = "unmet-conditions"
RECORDED_BY_TREE = "status-and-outcome"
ROUND_HEURISTICS = {
    UNMET_CONDITIONS: (
        "a task with no agent yet and a table is `waiting` with the table conditions "
        "unmet right now: an `after` task not recorded in the tree, a `landed` task with "
        "no LANDED event, a lock held by a task whose agent runs (journal), the newest "
        "run's returned pause (run file). Which one the scheduler is actually waiting "
        "on is not on disk -- the round's `log()` lines reach disk only at run end "
        "(step 0) -- and the budget `cap` is not a condition read here, so a task can "
        "wait for a reason this list does not know; the line then says none is unmet."),
    RECORDED_BY_TREE: (
        "a node is `recorded` when its tree status is one of RECORDED_STATUSES and its "
        "file has a `## Outcome <date>` heading (planrecord's own block). A hand-edited "
        "status or heading reads the same; a recorded retry that left the status "
        "unchanged is not seen."),
}
RECORDED_STATUSES = ("done", "trial")
LANDING_KINDS = ("LANDED", "LAND_FAIL")


def parse_label(label):
    """`(roundId, stage, task)` for a label of the pinned grammar, else None."""
    words = label.split() if isinstance(label, str) else []
    if len(words) == 3 and words[1] in ROUND_STAGES:
        return tuple(words)
    return None


def run_round_id(run):
    """The round id every agent of `run` carries, or None when the run has no
    agent, a label does not parse, or two ids disagree (generic view)."""
    ids = set()
    for agent in run.agents.values():
        parsed = parse_label(agent["label"])
        if parsed is None:
            return None
        ids.add(parsed[0])
    return ids.pop() if len(ids) == 1 else None


def split_rounds(runs):
    """`({roundId: [run, ...] in the given order}, [generic run, ...])`."""
    rounds, generic = {}, []
    for run in runs:
        round_id = run_round_id(run)
        if round_id is None:
            generic.append(run)
        else:
            rounds.setdefault(round_id, []).append(run)
    return rounds, generic


def round_agents(runs):
    """The round's agents, one per journal key across its runs (a resume replays the
    earlier `started` / `result`; the newest run's reading of a key wins):
    `{key, stage, task, agentId, finished, result, tokens, fileTokens}`; `fileTokens` is
    the run file's `workflowProgress` figure for the agent, None when it has none.
    `runs` newest first."""
    by_key = {}
    for run in reversed(runs):          # oldest first, so a newer run overrides
        for key in run.order:
            agent = run.agents[key]
            _round, stage, task = parse_label(agent["label"])
            reader = run.transcripts.get(agent["agentId"])
            found = run.file_agent(agent["agentId"]).get("tokens")
            file_tokens = found if is_number(found) else None
            by_key[key] = {"key": key, "stage": stage, "task": task,
                           "agentId": agent["agentId"], "finished": agent["finished"],
                           "result": agent["result"],
                           "tokens": reader.tokens if reader else None,
                           "fileTokens": file_tokens}
    return list(by_key.values())


def run_result(run):
    """The `result` of a run's run file (what the script returned), or None."""
    result = (run.run_file or {}).get("result")
    return result if isinstance(result, dict) else None


def round_table(runs, round_id):
    """`(table, source)`: the table the round returned (`result.table`), else the one
    its `round <id> table <json>` log line carries, from the newest run file that
    has either and names this round; `(None, None)` while none is on disk."""
    for run in runs:
        result = run_result(run)
        if result is not None and isinstance(result.get("table"), dict) \
                and result.get("roundId", round_id) == round_id:
            return result["table"], "run file"
        logs = (run.run_file or {}).get("logs")
        for entry in logs if isinstance(logs, list) else ():
            words = entry.split(" ", 3) if isinstance(entry, str) else []
            if len(words) == 4 and words[0] == "round" and words[1] == round_id \
                    and words[2] == "table":
                try:
                    table = json.loads(words[3])
                except ValueError:
                    continue
                if isinstance(table, dict):
                    return table, "run file log"
    return None, None


def landing_events(events):
    """`{task: (lineno, kind, rest of detail)}` -- the newest LANDED / LAND_FAIL line
    per task, by the KIND field and the first detail word."""
    found = {}
    for lineno, line in events:
        _when, kind, detail = parse_line(line)
        if kind in LANDING_KINDS:
            words = detail.split(" ", 1)
            if words[0]:
                found[words[0]] = (lineno, kind, words[1] if len(words) > 1 else "")
    return found


def tree_facts(plans_dir, ids):
    """`{id: {"status", "outcome"}}` for the ids the tree has: the node's `status:` and
    the greatest `## Outcome <date>` heading in its file (None when it has none)."""
    plans = plantree.load(plans_dir)[0]
    facts = {}
    for plan_id in ids:
        plan = plans.get(plan_id)
        if plan is None:
            continue
        dates = []
        try:
            with open(plan["path"], encoding="utf-8") as handle:
                for line in handle:
                    if line.startswith("## Outcome "):
                        dates.append(line[len("## Outcome "):].strip())
        except (OSError, ValueError):
            pass
        facts[plan_id] = {"status": plan.get("status"),
                          "outcome": max(dates) if dates else None}
    return facts


def is_recorded(fact):
    return bool(fact) and fact.get("status") in RECORDED_STATUSES \
        and fact.get("outcome") is not None


def round_fold(table, agents, events=(), facts=None, pause=None, file_tasks=None):
    """The round's per-task state and per-role counts, from plain inputs. This is the
    fold `plaude-orchestrate-roles` step 6 reuses for agents and tokens per role.

    `table`: the round table dict or None (not yet on disk); `agents`: `round_agents`;
    `events`: `(lineno, line)` of the project's stream; `facts`: `tree_facts` or None;
    `pause`: the newest run's `(why, n)` from its run file, or None; `file_tasks`: its
    `result.tasks` or None. Returns `{tasks: [{task, parts, detail}], byRole:
    {role: {agents, tokens, fileTokens, fileAgents}}, started, role_source}`. `tokens`
    is the transcripts' figure over all the role's agents; `fileTokens` is the run
    file's, summed over the `fileAgents` agents that have one. A task's `parts` are
    `(text, source)`, each naming the source it was read from; two sources that
    disagree are both shown, never reconciled."""
    facts = facts or {}
    landings = landing_events(events)
    file_by_task = {}
    for entry in file_tasks if isinstance(file_tasks, list) else ():
        if isinstance(entry, dict) and isinstance(entry.get("plan"), str):
            file_by_task[entry["plan"]] = entry
    table_tasks, order = {}, []
    for item in (table or {}).get("tasks", []):
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            table_tasks[item["id"]] = item
            order.append(item["id"])
    by_task = {}
    for agent in agents:
        by_task.setdefault(agent["task"], []).append(agent)
        if agent["task"] not in order:
            order.append(agent["task"])

    def running(task):
        return any(not a["finished"] for a in by_task.get(task, ()))

    tasks = []
    for task in order:
        mine = by_task.get(task, [])
        parts, detail = [], []
        for stage in ROUND_STAGES:
            staged = [a for a in mine if a["stage"] == stage]
            if staged:
                open_ = [a for a in staged if not a["finished"]]
                parts.append(("running " + stage if open_ else stage + " done",
                              "journal"))
                if stage == "verify" and not open_ and staged[-1]["result"] is not None:
                    detail.append("verify => " + compact(staged[-1]["result"]))
        landed = landings.get(task)
        if landed:
            parts.append(("landed " + landed[2] if landed[1] == "LANDED"
                          else "not landed " + landed[2],
                          "event line {}".format(landed[0])))
        entry = file_by_task.get(task)
        attempts = entry.get("attempts") if entry else None
        if isinstance(attempts, list) and attempts and isinstance(attempts[-1], dict):
            last = attempts[-1]
            land = last.get("land") if isinstance(last.get("land"), dict) else {}
            parts.append(("attempts {} last verdict {} land {} {}".format(
                len(attempts), last.get("verdict"), land.get("result"),
                land.get("sha") or "").rstrip(), "run file"))
        fact = facts.get(task)
        recorded = is_recorded(fact)
        if fact:
            note = "tree status {}".format(fact.get("status"))
            if fact.get("outcome"):
                note += ", Outcome " + fact["outcome"]
            parts.append(("recorded; " + note if recorded else note,
                          "inferred: " + RECORDED_BY_TREE if recorded else "tree"))
        if not mine and not landed and not recorded:
            if table is None:
                parts.append(("not started; table: not yet on disk", "journal"))
            else:
                item = table_tasks.get(task, {})
                unmet = []
                for after in item.get("after", []):
                    if not is_recorded(facts.get(after)):
                        unmet.append("after {} not recorded".format(after))
                for need in item.get("landed", []):
                    got = landings.get(need)
                    if not got or got[1] != "LANDED":
                        unmet.append("landed {} has no LANDED event".format(need))
                for lock in item.get("locks", []):
                    for other, other_item in table_tasks.items():
                        if other != task and lock in other_item.get("locks", []) \
                                and running(other):
                            unmet.append("lock {} held by {}".format(lock, other))
                if pause:
                    unmet.append("run returned pause {}".format(pause[0]))
                parts.append(("waiting: " + ("; ".join(unmet) if unmet
                                             else "none of the listed conditions unmet"),
                              "inferred: " + UNMET_CONDITIONS))
        tasks.append({"task": task, "parts": parts, "detail": detail})
    roles = {}
    for name, spec in (table or {}).get("stages", {}).items():
        if isinstance(spec, dict) and isinstance(spec.get("role"), str):
            roles[name] = spec["role"]
    by_role = {}
    for agent in agents:
        role = roles.get(agent["stage"], "?" if table is not None else agent["stage"])
        slot = by_role.setdefault(role, {"agents": 0, "tokens": 0,
                                         "fileTokens": 0, "fileAgents": 0})
        slot["agents"] += 1
        slot["tokens"] += agent["tokens"] or 0
        if agent.get("fileTokens") is not None:
            slot["fileTokens"] += agent["fileTokens"]
            slot["fileAgents"] += 1
    return {"tasks": tasks, "byRole": by_role, "started": len(agents),
            "role_source": "table" if table is not None else None}


def round_rows(round_id, runs, events=(), facts_for=None):
    """The round's block as `(text, style, row_key)`: a header, the newest run's
    returned pause (run file), one line per task (its verifier's result beneath), one
    per role, then one line per run. `runs` is newest first; `facts_for(ids)` is
    `tree_facts` bound to a plans dir, called once."""
    table, table_source = round_table(runs, round_id)
    agents = round_agents(runs)
    newest = runs[0]
    result = run_result(newest)
    key = newest.row_key
    pause = None
    if result is not None and isinstance(result.get("pause"), dict):
        pause = (result["pause"].get("why"), result["pause"].get("n"))
    ids = [t.get("id") for t in (table or {}).get("tasks", []) if isinstance(t, dict)]
    ids += [a["task"] for a in agents if a["task"] not in ids]
    facts = facts_for(ids) if facts_for else None
    fold = round_fold(table, agents, events, facts, pause,
                      result.get("tasks") if result else None)
    cap = None
    for run in runs:
        found = (run_result(run) or {}).get("maxAgents")
        if is_number(found):
            cap = found
            break
    head = "round {} -- {} task(s) {}, agents {}{} (journal)".format(
        round_id, len(fold["tasks"]),
        "(table: {})".format(table_source) if table else "(table: not yet on disk)",
        fold["started"], "/{} (run file)".format(cap) if cap is not None else "")
    live = any(r.state()[0] == "running" for r in runs)
    out = [(head, "running" if live else "done", key)]
    if result is not None:
        if pause:
            queued = [r.get("plan") for r in result.get("toRecord", [])
                      if isinstance(r, dict)]
            out.append(("  newest run returned pause {} n={}; to record {} (run file)"
                        .format(pause[0], pause[1], queued), "dim", key))
        else:
            out.append(("  newest run returned final, stoppedBecause {} (run file)"
                        .format(result.get("stoppedBecause")), "dim", key))
    elif newest.run_file is None:
        out.append(("  newest run has no run file yet: its pause, if any, is not on disk",
                    "dim", key))
    for item in fold["tasks"]:
        text = "  {}  {}".format(item["task"], "  ".join(
            "{} ({})".format(t, s) for t, s in item["parts"]))
        style = "running" if any(t.startswith("running") for t, _s in item["parts"]) \
            else "inferred" if any(s.startswith("inferred") for _t, s in item["parts"]) \
            else "done"
        out.append((text, style, key))
        for line in item["detail"]:
            out.append(("      " + line + " (journal)", "dim", key))
    for role in sorted(fold["byRole"]):
        slot = fold["byRole"][role]
        out.append(("  role {} -- agents {} tok {} (journal; transcript){}{}".format(
            role, slot["agents"], slot["tokens"],
            "  tok {} (run file, {} of {} agents)".format(
                slot["fileTokens"], slot["fileAgents"], slot["agents"])
            if slot["fileAgents"] else "",
            "" if fold["role_source"] else "  [by stage: table not yet on disk]"),
            "dim", key))
    for run in runs:
        text, source = run.state()
        out.append(("  run {} {} ({}) agents {}/{}".format(
            run.run_id, text, source, run.finished(), run.started()),
            "dim", run.row_key))
    return out


# ---------------------------------------------------------------------------
# The pane as a view: what `plantui` keeps between passes of its loop.

# The newest lines kept in memory; older ones are dropped from the front, and the
# line numbers of the rest are unchanged.
MAX_LINES = 5000


class Stream(object):
    """One project's events as read so far: the reader plus the items it produced.

    An item is `(lineno, line)` for an event, or `(None, text)` for a notice about
    the file itself (shown `bad`). `poll()` is what the loop calls every pass,
    whatever the view, so the stream is current the moment the pane opens."""

    def __init__(self, plans_dir, project):
        self.project = project
        self.plans_dir = plans_dir
        self.reader = EventReader(planwatch.events_path(plans_dir, project))
        self.items = []
        self.version = 0
        self._cache = None

    def poll(self):
        """Read what was appended; returns the number of new items."""
        new = self.reader.read_new()
        notices = self.reader.take_notices()
        added = [(None, text) for text, _style in notices] + new
        if added:
            self.items.extend(added)
            del self.items[:-MAX_LINES]
            self.version += 1
        return len(added)

    def count(self):
        """How many display rows there are: one per item."""
        return len(self.items)

    def lines(self):
        return [item for item in self.items if item[0] is not None]

    def rows(self, kinds, width):
        """The display rows, one per item, cached until the items, `width` or
        `kinds` change."""
        key = (self.version, width, tuple(sorted(kinds.items())))
        if self._cache is not None and self._cache[0] == key:
            return self._cache[1]
        rows, run = [], []
        for item in self.items + [(None, None)]:
            if item[0] is not None:
                run.append(item)
                continue
            rows.extend(event_rows(run, kinds, width))
            run = []
            if item[1] is not None:
                rows.append((fit_width(item[1], width), "bad"))
        self._cache = (key, rows)
        return rows


class PaneView(object):
    """The events pane's cursor and window over a `Stream`. No curses.

    Opening it calls `ensure(plans_dir, project)` -- `planwatch.ensure` -- exactly
    once, here and nowhere else; `message` is its status line (or why it failed).
    The cursor follows new lines only while it sits on the last row."""

    def __init__(self, stream, ensure=planwatch.ensure):
        self.stream = stream
        self.top = 0
        self.cursor = None
        # The workflow runs of the tree's sessions, below the stream: polled by
        # `poll_runs` only while the pane is the view. `targets[i]` is the row key
        # whose session owns display row `i`, None for an event row.
        self.run_cache = {}
        self.run_lines = []
        self.targets = []
        try:
            self.message = ensure(stream.plans_dir, stream.project)
        except (OSError, IOError, ValueError) as problem:
            self.message = "watch not started -- {}".format(problem)

    def poll_runs(self, sessions, now=None, claude_dir=None):
        """Re-read the runs of `sessions` (`{row key: sessionId}`) and rebuild the
        run lines. Called every pass the pane is open, never from the tree."""
        runs = poll_runs(sessions, self.run_cache, claude_dir)
        plans_dir = self.stream.plans_dir
        # A round's landings are read from this pane's stream and its states from the
        # tree; each is labelled with its source in the row, never assumed to be the
        # round's own project's.
        self.run_lines = run_lines(
            runs, len(sessions), time.time() if now is None else now,
            [(n, l) for n, l in self.stream.lines()],
            lambda ids: tree_facts(plans_dir, ids))

    def total(self):
        """How many display rows there are: the stream's, then the runs'."""
        return self.stream.count() + len(self.run_lines)

    def rows(self, kinds, width):
        """The event rows, then the `runs` section, cut to `width`; fills
        `targets` to match."""
        events = self.stream.rows(kinds, width)
        self.targets = [None] * len(events) + [t[2] for t in self.run_lines]
        return events + [(fit_width(text, width), style)
                         for text, style, _key in self.run_lines]

    def settle(self, count, was_last):
        """Keep the cursor valid; a cursor that was on the last row (or none yet)
        stays on the last row as it grows."""
        if count == 0:
            self.cursor = None
        elif self.cursor is None or was_last:
            self.cursor = count - 1
        else:
            self.cursor = min(self.cursor, count - 1)

    def on_last(self, count):
        return self.cursor is None or self.cursor >= count - 1

    def step(self, count, delta):
        """One row along, wrapping like the tree's `move_selection`; `delta` of
        `"home"` / `"end"` jump."""
        if not count:
            return
        if delta == "home":
            self.cursor = 0
        elif delta == "end":
            self.cursor = count - 1
        else:
            self.cursor = ((self.cursor if self.cursor is not None else count - 1)
                           + delta) % count

    def window(self, count, room):
        """`top` for `room` visible event rows, keeping the cursor in view."""
        cursor = self.cursor if self.cursor is not None else 0
        self.top = max(0, min(self.top, cursor), cursor - room + 1)
        self.top = min(self.top, max(count - room, 0))
        return self.top

    def row_at(self, count, room, y):
        """The row a click on screen line `y` landed on, or None: line 0 is the
        header, the event rows start at line 1, `room` of them."""
        index = self.top + y - 1
        return index if 1 <= y <= room and 0 <= index < count else None


def unseen_wakes(lines, kinds, mark):
    """How many `(lineno, line)` after line number `mark` are wake lines, by the
    KIND field through `kinds` alone; quiet, undeclared and malformed ones are not
    counted."""
    return sum(1 for lineno, line in lines if lineno > mark
               and event_style(parse_line(line)[1], kinds)[0] == "wake")


def last_lineno(lines):
    """The newest line number in `lines`, 0 when there are none."""
    return lines[-1][0] if lines else 0


def pane_hint():
    return ("↑↓ move  home/end jump  wheel  click select  <CR>/dbl-click on a run attaches  "
            "drag copy  r reload  w ← esc back  ? keys")

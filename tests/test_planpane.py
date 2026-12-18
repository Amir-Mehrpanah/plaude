"""Tests for planpane's event reader, rows and watch header. No curses, no
terminal: each test builds a scratch plans tree under `tempfile.mkdtemp()`."""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import planpane  # noqa: E402
import planwatch  # noqa: E402

KINDS = {"LANDED": True, "HOT": False}
STAMP = "2026-10-12T10:00:00Z"


class Scratch(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, "proj"))
        self.path = planwatch.events_path(self.root, "proj")
        os.makedirs(os.path.dirname(self.path))

    def put(self, text, mode="ab"):
        with open(self.path, mode) as handle:
            handle.write(text.encode("utf-8"))


class Reader(Scratch):

    def test_incremental_reads_across_appends(self):
        reader = planpane.EventReader(self.path)
        self.put(STAMP + " LANDED a 1\n")
        self.assertEqual(reader.read_new(), [(1, STAMP + " LANDED a 1")])
        self.assertEqual(reader.read_new(), [])
        self.put(STAMP + " HOT x\n" + STAMP + " HOT y\n")
        self.assertEqual([n for n, _ in reader.read_new()], [2, 3])

    def test_partial_last_line_held_back(self):
        reader = planpane.EventReader(self.path)
        self.put(STAMP + " HOT a\n" + STAMP + " HO")
        self.assertEqual([n for n, _ in reader.read_new()], [1])
        self.assertEqual(reader.read_new(), [])
        self.put("T b\n")
        self.assertEqual(reader.read_new(), [(2, STAMP + " HOT b")])

    def test_missing_file_is_no_lines(self):
        reader = planpane.EventReader(os.path.join(self.root, "nope"))
        self.assertEqual(reader.read_new(), [])
        self.assertEqual(reader.take_notices(), [])

    def test_shrunk_file_resets_and_says_so(self):
        reader = planpane.EventReader(self.path)
        self.put(STAMP + " HOT a\n" + STAMP + " HOT b\n")
        reader.read_new()
        self.put(STAMP + " HOT c\n", "wb")
        self.assertEqual(reader.read_new(), [(1, STAMP + " HOT c")])
        self.assertEqual(reader.take_notices(), [(planpane.SHRANK, "bad")])
        self.assertEqual(reader.take_notices(), [])


class Rows(unittest.TestCase):

    def row(self, line, width=80):
        return planpane.event_rows([(7, line)], KINDS, width)[0]

    def test_wake_quiet_undeclared_malformed(self):
        self.assertEqual(self.row(STAMP + " LANDED t 1")[1], "wake")
        self.assertEqual(self.row(STAMP + " HOT t")[1], "quiet")
        text, style = self.row(STAMP + " OTHER t")
        self.assertEqual(style, "quiet")
        self.assertTrue(text.endswith("(undeclared)"))
        self.assertEqual(self.row(STAMP + " lower t")[1], "bad")
        self.assertEqual(self.row("garbage")[1], "bad")

    def test_style_ignores_detail_text(self):
        # A quiet kind whose detail says LANDED stays quiet; the KIND decides.
        self.assertEqual(self.row(STAMP + " HOT LANDED now")[1], "quiet")

    def test_row_shape(self):
        stamp = planwatch.format_line(time.gmtime(0), "LANDED", "t abc")
        clock = time.strftime("%H:%M:%S", time.localtime(0))
        self.assertEqual(self.row(stamp)[0], "7 {} LANDED t abc".format(clock))

    def test_width_cut_by_display_width(self):
        self.assertEqual(planpane.fit_width("a中", 2), "a")
        self.assertEqual(planpane.fit_width("中中", 4), "中中")
        self.assertEqual(planpane.fit_width("中中", 3), "中")
        text, _ = self.row(STAMP + " LANDED 中中中", width=1000)
        columns = len(text) + 3  # three wide glyphs, two columns each
        cut, _ = self.row(STAMP + " LANDED 中中中", width=columns - 1)
        self.assertEqual(cut, text[:-1])


class Header(Scratch):

    def test_without_lock_or_state(self):
        self.put(STAMP + " HOT a\n")
        self.assertEqual(planpane.watch_header(self.root, "proj"),
                         "no watch running -- line 1 (lock)")

    def test_with_lock_held(self):
        fd = planwatch.try_lock(planwatch.state_path(self.root, "proj",
                                                     planwatch.LOCK_FILE))
        self.addCleanup(os.close, fd)
        os.write(fd, b"4242")
        self.assertEqual(planpane.watch_header(self.root, "proj", count=5),
                         "watch 4242 -- line 5 (lock)")

    def test_gate_verdicts_from_watch_json(self):
        state = planwatch.state_path(self.root, "proj", planwatch.STATE_FILE)
        planwatch.write_state(state, {"gates": {"PreToolUse:Agent": "NO-GO",
                                                "PreToolUse:Workflow": "GO"}})
        lines = [(1, STAMP + " GATE_CHANGE PreToolUse:Agent NO-GO heat high")]
        head = planpane.watch_header(self.root, "proj", count=1, lines=lines)
        self.assertIn("gate PreToolUse:Agent NO-GO (watch.json) heat high (event)", head)
        self.assertIn("gate PreToolUse:Workflow GO (watch.json)", head)


class Unseen(unittest.TestCase):
    LINES = [(1, STAMP + " LANDED a"), (2, STAMP + " HOT b"),
             (3, STAMP + " LANDED c"), (4, STAMP + " NOVEL d"),
             (5, "garbage"), (6, STAMP + " LANDED e")]

    def test_counts_only_wakes_after_the_mark(self):
        self.assertEqual(planpane.unseen_wakes(self.LINES, KINDS, 0), 3)
        self.assertEqual(planpane.unseen_wakes(self.LINES, KINDS, 3), 1)

    def test_quiet_undeclared_and_malformed_are_not_counted(self):
        self.assertEqual(planpane.unseen_wakes(self.LINES[1:2] + self.LINES[3:5],
                                               KINDS, 0), 0)

    def test_mark_past_the_end_counts_nothing(self):
        self.assertEqual(planpane.unseen_wakes(self.LINES, KINDS, 99), 0)
        self.assertEqual(planpane.last_lineno(self.LINES), 6)
        self.assertEqual(planpane.last_lineno([]), 0)


class StreamAndView(Scratch):

    def stream(self):
        return planpane.Stream(self.root, "proj")

    def test_stream_polls_incrementally_and_rows_follow(self):
        self.put(STAMP + " LANDED a\n" + STAMP + " HOT b\n")
        stream = self.stream()
        self.assertEqual(stream.poll(), 2)
        self.assertEqual(stream.poll(), 0)
        self.put(STAMP + " LANDED c\n")
        self.assertEqual(stream.poll(), 1)
        rows = stream.rows(KINDS, 80)
        self.assertEqual([style for _t, style in rows], ["wake", "quiet", "wake"])
        self.assertEqual(stream.count(), 3)
        self.assertIs(stream.rows(KINDS, 80), rows)

    def test_shrink_notice_is_a_bad_row_before_new_lines(self):
        self.put(STAMP + " LANDED a\n" + STAMP + " LANDED b\n")
        stream = self.stream()
        stream.poll()
        self.put(STAMP + " HOT x\n", mode="wb")
        stream.poll()
        styles = [style for _t, style in stream.rows(KINDS, 80)]
        self.assertEqual(styles, ["wake", "wake", "bad", "quiet"])

    def test_items_are_capped_keeping_line_numbers(self):
        self.put("".join(STAMP + " HOT n{}\n".format(i)
                         for i in range(planpane.MAX_LINES + 3)))
        stream = self.stream()
        stream.poll()
        self.assertEqual(stream.count(), planpane.MAX_LINES)
        self.assertEqual(stream.lines()[-1][0], planpane.MAX_LINES + 3)

    def test_opening_calls_ensure_once_and_poll_never(self):
        calls = []
        stream = self.stream()
        view = planpane.PaneView(
            stream, ensure=lambda plans, project: calls.append((plans, project))
            or "watch 1 x line 0")
        self.assertEqual(calls, [(self.root, "proj")])
        self.assertEqual(view.message, "watch 1 x line 0")
        self.put(STAMP + " LANDED a\n")
        stream.poll()
        view.settle(stream.count(), True)
        self.assertEqual(len(calls), 1)

    def test_ensure_failure_is_a_message(self):
        def boom(plans, project):
            raise OSError("no disk")
        view = planpane.PaneView(self.stream(), ensure=boom)
        self.assertIn("no disk", view.message)

    def view(self):
        return planpane.PaneView(self.stream(), ensure=lambda *a: "")

    def test_follow_only_on_the_last_row(self):
        view = self.view()
        view.settle(3, True)
        self.assertEqual(view.cursor, 2)
        self.assertTrue(view.on_last(3))
        view.settle(5, view.on_last(3))
        self.assertEqual(view.cursor, 4)
        view.step(5, -1)
        was = view.on_last(5)
        self.assertFalse(was)
        view.settle(8, was)
        self.assertEqual(view.cursor, 3)

    def test_step_wraps_and_jumps(self):
        view = self.view()
        view.settle(4, True)
        view.step(4, 1)
        self.assertEqual(view.cursor, 0)
        view.step(4, -1)
        self.assertEqual(view.cursor, 3)
        view.step(4, "home")
        self.assertEqual(view.cursor, 0)
        view.step(4, "end")
        self.assertEqual(view.cursor, 3)
        view.settle(0, False)
        view.step(0, 1)
        self.assertIsNone(view.cursor)

    def test_window_keeps_cursor_in_view(self):
        view = self.view()
        view.settle(50, True)
        self.assertEqual(view.window(50, 10), 40)
        view.cursor = 5
        self.assertEqual(view.window(50, 10), 5)
        view.cursor = 12
        self.assertEqual(view.window(50, 10), 5)

    def test_row_at_skips_the_header_and_the_unfilled(self):
        view = self.view()
        view.top = 7
        self.assertIsNone(view.row_at(20, 10, 0))
        self.assertEqual(view.row_at(20, 10, 1), 7)
        self.assertEqual(view.row_at(20, 10, 10), 16)
        self.assertIsNone(view.row_at(20, 10, 11))
        self.assertIsNone(view.row_at(9, 10, 5))


SID = "d2e9610f-aeae-4a8d-8c99-5c96e92feb46"


def usage(n):
    return {"input_tokens": n, "output_tokens": 1, "cache_creation_input_tokens": 2,
            "cache_read_input_tokens": 3}


class Runs(unittest.TestCase):
    """A fabricated session dir shaped like the measured ones (step 0)."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.session = os.path.join(self.root, "projects", "-slug", SID)
        os.makedirs(os.path.join(self.session, "workflows"))

    def run_dir(self, run_id):
        path = os.path.join(self.session, "subagents", "workflows", run_id)
        os.makedirs(path, exist_ok=True)
        return path

    def journal(self, run_id, lines, mode="w"):
        with open(os.path.join(self.run_dir(run_id), "journal.jsonl"), mode) as handle:
            for line in lines:
                handle.write((line if isinstance(line, str) else json.dumps(line)) + "\n")

    def transcript(self, run_id, agent, assistants, mode="w"):
        with open(os.path.join(self.run_dir(run_id), "agent-{}.jsonl".format(agent)),
                  mode) as handle:
            for i, n in enumerate(assistants):
                handle.write(json.dumps({
                    "type": "assistant", "timestamp": "2026-10-12T10:00:0{}.250Z".format(i),
                    "message": {"usage": usage(n)}}) + "\n")

    def meta(self, run_id, agent, **extra):
        data = {"agentType": "workflow-subagent", "description": "x"}
        data.update(extra)
        with open(os.path.join(self.run_dir(run_id), "agent-{}.meta.json".format(agent)),
                  "w") as handle:
            json.dump(data, handle)

    def runfile(self, run_id, **fields):
        data = {"workflowName": "wf-name", "status": "completed", "totalTokens": 99,
                "durationMs": 5000, "startTime": 1791742130487, "workflowProgress": []}
        data.update(fields)
        with open(os.path.join(self.session, "workflows", run_id + ".json"), "w") as h:
            json.dump(data, h)

    def poll(self, cache=None):
        return planpane.poll_runs({"row-a": SID}, {} if cache is None else cache,
                                  self.root)

    def test_finished_run_with_all_sources(self):
        self.journal("wf_1", [{"type": "launched"},
                              {"type": "started", "key": "k1", "agentId": "a1",
                               "label": "probe", "phase": "probe"},
                              {"type": "result", "key": "k1", "agentId": "a1",
                               "result": "done"}])
        self.meta("wf_1", "a1", worktreePath="/tmp/wt")
        self.transcript("wf_1", "a1", [10])
        self.runfile("wf_1", workflowProgress=[
            {"type": "workflow_agent", "agentId": "a1", "state": "done",
             "tokens": 16, "startedAt": 1791742130570, "durationMs": 6199}])
        (run,) = self.poll()
        self.assertEqual(run.state(), ("completed", "run file"))
        self.assertEqual(run.name(), "wf-name")
        lines = planpane.run_lines([run], 1, 1791742130.5 + 60)
        self.assertEqual(lines[1][2], "row-a")
        self.assertIn("completed (run file)", lines[1][0])
        self.assertIn("agents 1/1", lines[1][0])
        self.assertIn("tok 16 (transcript)", lines[1][0])
        self.assertIn("tok 99 (run file)", lines[1][0])
        agent = lines[2][0]
        self.assertIn("phase probe", agent)
        self.assertIn("workflow-subagent", agent)
        self.assertIn("done (journal)", agent)
        self.assertIn("tok 16 (transcript)", agent)
        self.assertIn("run file: done tok 16", agent)
        self.assertIn("worktree /tmp/wt", agent)
        self.assertIn("=> done", agent)

    def test_unfinished_run_is_inferred_open_journal(self):
        self.journal("wf_2", [{"type": "launched"},
                              {"type": "started", "key": "k1", "agentId": "a1",
                               "label": "slow"}])
        self.transcript("wf_2", "a1", [5])
        (run,) = self.poll()
        self.assertEqual(run.state(), ("running", "inferred: open-journal"))
        self.assertEqual(run.name(), "wf_2")
        lines = planpane.run_lines([run], 1)
        self.assertIn("running (inferred: open-journal)", lines[1][0])
        self.assertEqual(lines[1][1], "running")
        self.assertIn("running (journal)", lines[2][0])
        self.assertNotIn("phase", lines[2][0])

    def test_closed_journal_without_run_file_carries_a_question_mark(self):
        self.journal("wf_3", [{"type": "launched"},
                              {"type": "started", "key": "k1", "agentId": "a1"},
                              {"type": "result", "key": "k1", "agentId": "a1",
                               "result": "x"}])
        (run,) = self.poll()
        self.assertEqual(run.state()[0], "ended?")
        self.assertIn("closed-journal", run.state()[1])
        self.assertIn(planpane.OPEN_JOURNAL, planpane.RUN_HEURISTICS)
        self.assertIn(planpane.CLOSED_JOURNAL, planpane.RUN_HEURISTICS)

    def test_object_result_beside_string_result(self):
        self.journal("wf_4", [{"type": "started", "key": "k1", "agentId": "a1", "label": "s"},
                              {"type": "result", "key": "k1", "agentId": "a1",
                               "result": {"answer": "hi", "n": 7}},
                              {"type": "started", "key": "k2", "agentId": "a2", "label": "t"},
                              {"type": "result", "key": "k2", "agentId": "a2",
                               "result": "plain\ntext"}])
        (run,) = self.poll()
        rows = planpane.agent_rows(run)
        self.assertIn('=> {"answer":"hi","n":7}', rows[0][0])
        self.assertIn("=> plain text", rows[1][0])

    def test_token_figure_is_the_last_assistant_line_of_three(self):
        self.journal("wf_5", [{"type": "started", "key": "k1", "agentId": "a1"}])
        self.transcript("wf_5", "a1", [100, 200, 300])
        (run,) = self.poll()
        reader = run.transcripts["a1"]
        self.assertEqual(reader.tokens, 306)
        self.assertEqual(reader.first, "2026-10-12T10:00:00.250Z")
        self.assertEqual(reader.last, "2026-10-12T10:00:02.250Z")

    def test_transcript_grown_between_polls_is_read_once(self):
        self.journal("wf_6", [{"type": "started", "key": "k1", "agentId": "a1"}])
        self.transcript("wf_6", "a1", [1])
        cache = {}
        (run,) = self.poll(cache)
        reader = run.transcripts["a1"]
        offset = reader.reader.offset
        self.assertEqual(reader.tokens, 7)
        self.transcript("wf_6", "a1", [50], mode="a")
        (again,) = self.poll(cache)
        self.assertIs(again, run)
        self.assertIs(run.transcripts["a1"], reader)
        self.assertEqual(reader.reader.count, 2)
        self.assertGreater(reader.reader.offset, offset)
        self.assertEqual(reader.tokens, 56)

    def test_journal_grown_between_polls(self):
        self.journal("wf_7", [{"type": "started", "key": "k1", "agentId": "a1"}])
        cache = {}
        (run,) = self.poll(cache)
        self.assertEqual((run.started(), run.finished()), (1, 0))
        self.journal("wf_7", [{"type": "result", "key": "k1", "agentId": "a1",
                              "result": "ok"}], mode="a")
        self.poll(cache)
        self.assertEqual((run.started(), run.finished()), (1, 1))

    def test_run_file_disagreeing_with_transcript_shows_both(self):
        self.journal("wf_8", [{"type": "started", "key": "k1", "agentId": "a1"},
                              {"type": "result", "key": "k1", "agentId": "a1",
                               "result": "x"}])
        self.transcript("wf_8", "a1", [10])
        self.runfile("wf_8", workflowProgress=[
            {"agentId": "a1", "state": "done", "tokens": 231, "durationMs": 1000}])
        (run,) = self.poll()
        agent = planpane.agent_rows(run)[0][0]
        self.assertIn("tok 16 (transcript)", agent)
        self.assertIn("run file: done tok 231", agent)

    def test_malformed_journal_line_skipped_and_shown_bad(self):
        self.journal("wf_9", [{"type": "launched"}, "{not json",
                              {"type": "started", "key": "k1", "agentId": "a1"}])
        (run,) = self.poll()
        self.assertEqual(run.started(), 1)
        lines = planpane.run_lines([run], 1)
        bad = [line for line in lines if line[1] == "bad"]
        self.assertEqual(len(bad), 1)
        self.assertIn("journal line 2", bad[0][0])

    def test_old_completed_run_folds_to_its_one_line(self):
        self.journal("wf_a", [{"type": "started", "key": "k1", "agentId": "a1"},
                              {"type": "result", "key": "k1", "agentId": "a1",
                               "result": "x"}])
        self.runfile("wf_a")
        (run,) = self.poll()
        end = 1791742130.487 + 5
        self.assertEqual(len(planpane.run_lines([run], 1, end + 7200)), 2)
        self.assertEqual(len(planpane.run_lines([run], 1, end + 60)), 3)

    def test_newest_run_first_and_runs_of_other_sessions_ignored(self):
        self.journal("wf_old", [{"type": "launched"}])
        self.journal("wf_new", [{"type": "launched"}])
        os.utime(os.path.join(self.run_dir("wf_old"), "journal.jsonl"), (1000, 1000))
        other = os.path.join(self.root, "projects", "-slug", "other-session",
                             "subagents", "workflows", "wf_x")
        os.makedirs(other)
        with open(os.path.join(other, "journal.jsonl"), "w") as handle:
            handle.write('{"type":"launched"}\n')
        runs = self.poll()
        self.assertEqual([r.run_id for r in runs], ["wf_new", "wf_old"])
        self.assertEqual([r.run_id for r in
                          planpane.runs_for_session(SID, self.root)],
                         ["wf_new", "wf_old"])

    def test_claude_config_dir_is_honoured(self):
        self.journal("wf_b", [{"type": "launched"}])
        was = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = self.root
        try:
            runs = planpane.runs_for_session(SID)
        finally:
            if was is None:
                del os.environ["CLAUDE_CONFIG_DIR"]
            else:
                os.environ["CLAUDE_CONFIG_DIR"] = was
        self.assertEqual([r.run_id for r in runs], ["wf_b"])

    def test_view_appends_run_rows_below_the_events(self):
        self.journal("wf_c", [{"type": "started", "key": "k1", "agentId": "a1",
                               "label": "L"}])
        plans = os.path.join(self.root, "plans")
        os.makedirs(os.path.join(plans, "proj", ".plaude"))
        view = planpane.PaneView(planpane.Stream(plans, "proj"),
                                 ensure=lambda *a: "ok")
        view.poll_runs({"row-a": SID}, now=0, claude_dir=self.root)
        rows = view.rows({}, 200)
        self.assertEqual(view.total(), len(rows))
        self.assertEqual(view.targets[0], None)
        self.assertEqual(view.targets[-1], "row-a")
        self.assertTrue(rows[0][0].startswith("runs --"))


RID = "proj-20261018T140308Z"
TA, TB, TC = "proj-a", "proj-b", "proj-c"
TABLE = {
    "project": "proj", "roundId": RID, "baseAgents": 6,
    "tasks": [
        {"id": TA, "after": [], "landed": [], "locks": ["readme"], "tests": True},
        {"id": TB, "after": [], "landed": [], "locks": ["readme"], "tests": True},
        {"id": TC, "after": [TA], "landed": [], "locks": [], "tests": True}],
    "stages": {"implement": {"role": "implementer"}, "verify": {"role": "verifier"}},
}


def started(key, agent, stage, task, rid=RID):
    return {"type": "started", "key": key, "agentId": agent, "phase": "run",
            "label": "{} {} {}".format(rid, stage, task)}


def result(key, agent, value):
    return {"type": "result", "key": key, "agentId": agent, "result": value}


class Rounds(Runs):
    """A round as the round script labels it, at several moments: live (no run
    file, no table), paused for a record, resumed, and finished."""

    def setUp(self):
        Runs.setUp(self)
        self.plans = os.path.join(self.root, "plans")
        os.makedirs(os.path.join(self.plans, "proj"))

    def node(self, plan, status, outcome=None):
        text = "---\nplan: {}\nproject: proj\nstatus: {}\n---\n\n# {}\n".format(
            plan, status, plan)
        if outcome:
            text += "\n## Outcome {}\n\n- commit: `abc`\n".format(outcome)
        with open(os.path.join(self.plans, "proj", plan + ".md"), "w") as handle:
            handle.write(text)

    def rows(self, events=()):
        runs = self.poll()
        return planpane.run_lines(
            runs, 1, 1791742130.5 + 60, list(events),
            lambda ids: planpane.tree_facts(self.plans, ids))

    def text(self, events=()):
        return "\n".join(row[0] for row in self.rows(events))

    def line(self, task, events=()):
        (found,) = [row[0] for row in self.rows(events) if row[0].startswith("  " + task)]
        return found

    def pass_one(self):
        """A, verified; B never started (lock); the run paused for a record."""
        self.journal("wf_1", [{"type": "launched"},
                              started("k1", "a1", "implement", TA),
                              result("k1", "a1", {"handoff": {"commit": "c1"}}),
                              started("k2", "a2", "verify", TA),
                              result("k2", "a2", {"verdict": {"verdict": "pass"}})])
        self.transcript("wf_1", "a1", [100, 110])
        self.transcript("wf_1", "a2", [50])

    def paused_file(self):
        self.runfile("wf_1", result={
            "roundId": RID, "table": TABLE, "maxAgents": 6, "agents": 2,
            "pause": {"n": 0, "why": "record"},
            "toRecord": [{"plan": TA}], "stoppedBecause": None,
            "tasks": [{"plan": TA, "attempts": [
                {"commit": "c1", "verdict": "pass",
                 "land": {"result": "LANDED", "sha": "5dc6d27", "why": ""}}]}]})

    def test_live_round_has_labels_but_no_table(self):
        self.journal("wf_1", [{"type": "launched"},
                              started("k1", "a1", "implement", TA)])
        self.transcript("wf_1", "a1", [100])
        text = self.text()
        self.assertIn("round {} -- 1 task(s) (table: not yet on disk), agents 1".format(RID),
                      text)
        self.assertIn("proj-a  running implement (journal)", text)
        self.assertIn("newest run has no run file yet", text)
        self.assertIn("role implement -- agents 1", text)
        self.assertIn("[by stage: table not yet on disk]", text)
        self.assertEqual(self.rows()[1][1], "running")

    def test_paused_for_record_shows_waiting_as_inferred(self):
        self.pass_one()
        self.paused_file()
        self.node(TA, "done", "2026-10-18")
        text = self.text()
        self.assertIn("(table: run file), agents 2/6 (run file)", text)
        self.assertIn("newest run returned pause record n=0; to record ['proj-a']"
                      " (run file)", text)
        self.assertIn("attempts 1 last verdict pass land LANDED 5dc6d27 (run file)",
                      self.line(TA))
        self.assertIn("recorded; tree status done, Outcome 2026-10-18 "
                      "(inferred: status-and-outcome)", self.line(TA))
        # B: nothing running holds the lock, so no lock reason; only the pause.
        self.assertIn("waiting: run returned pause record (inferred: unmet-conditions)",
                      self.line(TB))
        # C waits on A, which the tree shows recorded: that condition is met.
        self.assertNotIn("after proj-a not recorded", self.line(TC))
        self.assertIn("role implementer -- agents 1 tok 116", text)
        self.assertIn("role verifier -- agents 1 tok 56", text)

    def test_after_unmet_until_the_tree_says_recorded(self):
        self.pass_one()
        self.paused_file()
        self.node(TA, "live")
        self.assertIn("after proj-a not recorded", self.line(TC))
        self.assertIn("tree status live", self.line(TA))
        self.assertNotIn("recorded;", self.line(TA))

    def test_lock_held_by_a_running_task(self):
        self.journal("wf_1", [started("k1", "a1", "implement", TA)])
        self.runfile("wf_1", status="running", result={
            "roundId": RID, "table": TABLE, "pause": None, "toRecord": [],
            "tasks": [], "stoppedBecause": None})
        self.assertIn("lock readme held by proj-a", self.line(TB))
        self.assertIn("(inferred: unmet-conditions)", self.line(TB))

    def test_resume_replays_earlier_lines_and_counts_each_agent_once(self):
        self.pass_one()
        self.paused_file()
        self.node(TA, "done", "2026-10-18")
        os.utime(os.path.join(self.run_dir("wf_1"), "journal.jsonl"), (1, 1))
        # The resumed run's journal keeps the earlier started / result, then goes on.
        self.journal("wf_2", [
            {"type": "launched"},
            started("k1", "a1", "implement", TA), result("k1", "a1", {"handoff": {}}),
            started("k2", "a2", "verify", TA), result("k2", "a2", {"verdict": {}}),
            started("k3", "a3", "implement", TB),
            started("k4", "a4", "implement", TC)])
        self.transcript("wf_2", "a3", [10])
        text = self.text()
        self.assertIn("agents 4/6 (run file)", text)     # not 6: k1, k2 once each
        self.assertIn("running implement (journal)", self.line(TB))
        self.assertIn("running implement (journal)", self.line(TC))
        # The newest run (wf_2) has no run file: wf_1's pause is not shown as current.
        self.assertIn("newest run has no run file yet", text)
        self.assertNotIn("newest run returned pause", text)
        self.assertIn("run wf_1 completed (run file)", text)
        self.assertIn("run wf_2 running (inferred: open-journal)", text)

    def test_event_and_run_file_disagree_both_shown(self):
        self.pass_one()
        self.paused_file()
        event = "2026-10-18T10:00:00Z LAND_FAIL proj-a pre-push failed"
        line = self.line(TA, [(7, event)])
        self.assertIn("not landed pre-push failed (event line 7)", line)
        self.assertIn("land LANDED 5dc6d27 (run file)", line)

    def test_landing_read_by_kind_and_first_detail_word_only(self):
        events = [(1, "2026-10-18T10:00:00Z LANDED proj-a abc1234"),
                  (2, "2026-10-18T10:00:01Z HOT proj-a LANDED"),
                  (3, "2026-10-18T10:00:02Z LAND_FAIL proj-b nope"),
                  (4, "2026-10-18T10:00:03Z LANDED proj-b def5678")]
        self.assertEqual(planpane.landing_events(events), {
            "proj-a": (1, "LANDED", "abc1234"), "proj-b": (4, "LANDED", "def5678")})

    def test_final_return_and_the_table_from_the_log_line(self):
        self.pass_one()
        self.runfile("wf_1", logs=["round {} table {}".format(RID, json.dumps(TABLE))],
                     result={"pause": None, "toRecord": [], "tasks": [],
                             "stoppedBecause": "done", "maxAgents": 6})
        text = self.text()
        self.assertIn("(table: run file log)", text)
        self.assertIn("newest run returned final, stoppedBecause done (run file)", text)

    def test_unparseable_label_demotes_to_the_generic_view(self):
        self.journal("wf_1", [started("k1", "a1", "implement", TA),
                              {"type": "started", "key": "k2", "agentId": "a2",
                               "label": "scout the repo"}])
        text = self.text()
        self.assertNotIn("round ", text)
        self.assertIn("agents 0/2", text)
        self.assertIn("{} implement {}".format(RID, TA), text)

    def test_two_round_ids_in_one_run_is_not_a_round(self):
        self.journal("wf_1", [started("k1", "a1", "implement", TA),
                              started("k2", "a2", "implement", TB, rid="other")])
        self.assertNotIn("round ", self.text())

    def test_labels_outside_the_grammar_do_not_parse(self):
        for label in (RID + " record " + TA, RID + " implement", RID + " implement a b",
                      None):
            self.assertIsNone(planpane.parse_label(label))
        self.assertEqual(planpane.parse_label(RID + " verify " + TA),
                         (RID, "verify", TA))

    def test_finished_round_older_than_an_hour_folds_to_its_header(self):
        self.pass_one()
        self.paused_file()
        runs = self.poll()
        rows = planpane.run_lines(runs, 1, 1791742130.5 + 4 * 3600)
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[1][0].startswith("round " + RID))

    def test_fold_maps_stage_to_role_through_the_table(self):
        agents = [{"key": "k", "stage": "implement", "task": TA, "finished": True,
                   "result": None, "tokens": 5, "agentId": "a"},
                  {"key": "j", "stage": "verify", "task": TA, "finished": True,
                   "result": None, "tokens": None, "agentId": "b"}]
        table = dict(TABLE, stages={"implement": {"role": "coder"},
                                    "verify": {"role": "checker"}})
        fold = planpane.round_fold(table, agents)
        self.assertEqual(fold["byRole"], {
            "coder": {"agents": 1, "tokens": 5, "fileTokens": 0, "fileAgents": 0},
            "checker": {"agents": 1, "tokens": 0, "fileTokens": 0, "fileAgents": 0}})
        self.assertEqual(set(planpane.round_fold(None, agents)["byRole"]),
                         {"implement", "verify"})

    def other_session(self, sid="aaaaaaaa-0000-4000-8000-000000000000"):
        """A second session dir under another project slug, in the same config dir."""
        path = os.path.join(self.root, "projects", "-other", sid, "subagents",
                            "workflows", "wf_9")
        os.makedirs(path)
        return path

    def test_runs_for_round_spans_sessions_and_skips_others_without_transcripts(self):
        self.pass_one()                              # this round, session SID
        mine = self.other_session()
        with open(os.path.join(mine, "journal.jsonl"), "w") as handle:
            handle.write(json.dumps(started("k9", "a9", "verify", TB)) + "\n")
        foreign = self.other_session("bbbbbbbb-0000-4000-8000-000000000000")
        with open(os.path.join(foreign, "journal.jsonl"), "w") as handle:
            handle.write(json.dumps(started("k8", "a8", "verify", TB, rid="other")) + "\n")
            handle.write(json.dumps(started("k7", "a7", "implement", TB, rid="other")) + "\n")
        generic = self.other_session("cccccccc-0000-4000-8000-000000000000")
        with open(os.path.join(generic, "journal.jsonl"), "w") as handle:
            handle.write(json.dumps({"type": "started", "key": "g", "agentId": "ag",
                                     "label": "scout"}) + "\n")
        for directory, agent in ((foreign, "a8"), (generic, "ag")):
            with open(os.path.join(directory, "agent-{}.jsonl".format(agent)), "w") as h:
                h.write(json.dumps({"type": "assistant", "message": {"usage": usage(1)}})
                        + "\n")
        runs = planpane.runs_for_round(RID, self.root)
        self.assertEqual(sorted(r.session_id for r in runs),
                         sorted([SID, "aaaaaaaa-0000-4000-8000-000000000000"]))
        self.assertEqual({r.row_key for r in runs}, {r.session_id for r in runs})
        self.assertTrue(all(r.transcripts for r in runs))
        self.assertEqual(planpane.runs_for_round("nope", self.root), [])
        # A non-matching run is journal-only: poll_journal alone reads no transcript.
        run = planpane.Run("x", "x", os.path.join(foreign, "journal.jsonl"))
        run.poll_journal()
        self.assertEqual(run.transcripts, {})

    def test_file_tokens_and_agents_with_one_agent_absent(self):
        self.pass_one()
        self.runfile("wf_1", workflowProgress=[{"agentId": "a1", "tokens": 120}],
                     result={"roundId": RID, "table": TABLE, "maxAgents": 6})
        agents = planpane.round_agents(self.poll())
        self.assertEqual({a["agentId"]: a["fileTokens"] for a in agents},
                         {"a1": 120, "a2": None})
        fold = planpane.round_fold(TABLE, agents)
        self.assertEqual(fold["byRole"]["implementer"],
                         {"agents": 1, "tokens": 116, "fileTokens": 120, "fileAgents": 1})
        self.assertEqual(fold["byRole"]["verifier"],
                         {"agents": 1, "tokens": 56, "fileTokens": 0, "fileAgents": 0})
        self.assertIn("role implementer -- agents 1 tok 116 (journal; transcript)"
                      "  tok 120 (run file, 1 of 1 agents)", self.text())
        self.assertIn("role verifier -- agents 1 tok 56 (journal; transcript)\n",
                      self.text() + "\n")
        self.assertNotIn("not yet on disk]", self.text())

    def test_tree_facts(self):
        self.node(TA, "done", "2026-10-12")
        self.node(TB, "live")
        with open(os.path.join(self.plans, "proj", TA + ".md"), "a") as handle:
            handle.write("\n## Outcome 2026-10-18\n")
        facts = planpane.tree_facts(self.plans, [TA, TB, "gone"])
        self.assertEqual(facts, {TA: {"status": "done", "outcome": "2026-10-18"},
                                 TB: {"status": "live", "outcome": None}})
        self.assertTrue(planpane.is_recorded(facts[TA]))
        self.assertFalse(planpane.is_recorded(facts[TB]))

    def test_heuristics_are_named_with_what_they_rest_on(self):
        self.assertEqual(set(planpane.ROUND_HEURISTICS),
                         {planpane.UNMET_CONDITIONS, planpane.RECORDED_BY_TREE})

    def test_pane_view_feeds_the_stream_and_tree_to_the_round(self):
        self.pass_one()
        self.paused_file()
        self.node(TA, "done", "2026-10-18")
        events_path = planwatch.events_path(self.plans, "proj")
        os.makedirs(os.path.dirname(events_path))
        with open(events_path, "w") as handle:
            handle.write("2026-10-18T10:00:00Z LANDED proj-a 5dc6d27\n")
        stream = planpane.Stream(self.plans, "proj")
        stream.poll()
        view = planpane.PaneView(stream, ensure=lambda *a: "ok")
        view.poll_runs({"row-a": SID}, now=1791742130.5 + 60, claude_dir=self.root)
        joined = "\n".join(t[0] for t in view.run_lines)
        self.assertIn("landed 5dc6d27 (event line 1)", joined)
        self.assertIn("recorded; tree status done", joined)


class RunsNoSessions(unittest.TestCase):

    def test_no_sessions_no_runs(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        self.assertEqual(planpane.poll_runs({}, {}, root), [])
        self.assertEqual(len(planpane.run_lines([], 0)), 1)


if __name__ == "__main__":
    unittest.main()

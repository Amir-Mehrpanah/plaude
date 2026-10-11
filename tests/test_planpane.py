"""Tests for planpane's event reader, rows and watch header. No curses, no
terminal: each test builds a scratch plans tree under `tempfile.mkdtemp()`."""

import os
import shutil
import sys
import tempfile
import time
import unittest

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


if __name__ == "__main__":
    unittest.main()

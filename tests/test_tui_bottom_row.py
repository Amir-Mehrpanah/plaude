"""The TUI's bottom row: `? for help` and the quota figures on one line."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantui  # noqa: E402

QUOTA = {"five_hour": 21, "seven_day": 8}


WHERE = ("/work/demo", " (launch dir)")
PATH = ".../alpha/demo.md"


class FakeScreen:
    """Just enough of a curses window for `draw`: text lands in a grid."""

    def __init__(self, height, width):
        self.height, self.width = height, width
        self.grid = [[" "] * width for _ in range(height)]

    def getmaxyx(self):
        return self.height, self.width

    def erase(self):
        pass

    def refresh(self):
        pass

    def chgat(self, *args):
        pass

    def addnstr(self, y, x, text, n, attr=0):
        for i, ch in enumerate(text[:max(n, 0)]):
            if x + i < self.width:
                self.grid[y][x + i] = ch

    def lines(self):
        return ["".join(row) for row in self.grid]


def texts(pieces):
    return [text for _x, text, _level in pieces]


def line(pieces, width):
    row = [" "] * (width - 1)
    for x, text, _level in pieces:
        row[x:x + len(text)] = text
    return "".join(row)


class BottomRow(unittest.TestCase):

    def test_hint_left_budget_right_on_one_row(self):
        pieces = plantui.bottom_row(40, QUOTA, 0)
        self.assertEqual(texts(pieces), ["? for help", "5h 21%", "7d 8%"])
        self.assertEqual(pieces[0][0], 0)
        self.assertEqual(pieces[0][2], "hint")
        self.assertEqual(line(pieces, 40), "? for help" + " " * 16 + "5h 21%  7d 8%")
        # No pace without resets_at, so the figures stay dim.
        self.assertEqual([level for _x, _t, level in pieces[1:]], [None, None])

    def test_cwd_sits_between_hint_and_budget_on_one_row(self):
        pieces = plantui.bottom_row(60, QUOTA, 0, WHERE)
        self.assertEqual(texts(pieces), ["? for help", "cwd: /work/demo (launch dir)",
                                         "5h 21%", "7d 8%"])
        self.assertEqual(pieces[1][0], 12)
        self.assertEqual(pieces[1][2], "where")
        self.assertEqual(line(pieces, 60), "? for help  cwd: /work/demo (launch dir)"
                         + " " * 6 + "5h 21%  7d 8%")
        self.assertEqual(texts(plantui.bottom_row(60, None, 0, ("~/alpha", ""))),
                         ["? for help", "cwd: ~/alpha"])

    def test_narrow_cuts_cwd_then_budget_then_cwd_keeps_hint(self):
        def row(width):
            return line(plantui.bottom_row(width, QUOTA, 0, WHERE), width)
        self.assertEqual(row(56).strip(), "? for help  cwd: /work/demo (launch dir)  5h 21%  7d 8%")
        self.assertIn("…", row(50))
        self.assertIn("7d 8%", row(50))
        self.assertTrue(row(43).endswith("5h 21%") and "7d" not in row(43))
        self.assertNotIn("5h", row(40))
        self.assertIn("(launch dir)", row(40))
        self.assertEqual(row(34).strip(), "? for help")
        self.assertEqual(row(6).strip(), "? for")

    def test_no_budget_is_just_the_hint(self):
        for quota in (None, {}, {"other": 3}):
            self.assertEqual(plantui.bottom_row(40, quota, 0), [(0, "? for help", "hint")])

    def test_narrow_drops_budget_first_whole_figures(self):
        # 10 hint + 2 gap + "5h 21%  7d 8%" (13) = 25 columns, so width 26 fits all.
        self.assertEqual(texts(plantui.bottom_row(26, QUOTA, 0)),
                         ["? for help", "5h 21%", "7d 8%"])
        self.assertEqual(texts(plantui.bottom_row(25, QUOTA, 0)), ["? for help", "5h 21%"])
        self.assertEqual(line(plantui.bottom_row(25, QUOTA, 0), 25), "? for help" + " " * 8 + "5h 21%")
        self.assertEqual(texts(plantui.bottom_row(18, QUOTA, 0)), ["? for help"])
        self.assertEqual(texts(plantui.bottom_row(6, QUOTA, 0)), ["? for"])
        self.assertEqual(plantui.bottom_row(1, QUOTA, 0), [])

    def test_plan_path_sits_after_hint_before_cwd_on_one_row(self):
        pieces = plantui.bottom_row(80, QUOTA, 0, WHERE, PATH)
        self.assertEqual(texts(pieces), ["? for help", PATH,
                                         "cwd: /work/demo (launch dir)", "5h 21%", "7d 8%"])
        self.assertEqual([level for _x, _t, level in pieces[:3]], ["hint", "path", "where"])
        self.assertEqual(line(pieces, 80),
                         "? for help  .../alpha/demo.md  cwd: /work/demo (launch dir)"
                         + " " * 7 + "5h 21%  7d 8%")

    def test_narrow_cuts_cwd_then_path_from_the_left(self):
        # Whole it takes 74 columns, so width 75 fits it all.
        row = line(plantui.bottom_row(70, QUOTA, 0, WHERE, PATH), 70)
        self.assertEqual(row, "? for help  .../alpha/demo.md  cwd: …demo (launch dir)"
                         "  5h 21%  7d 8%")
        row = line(plantui.bottom_row(60, QUOTA, 0, WHERE, PATH), 60)
        # The plan path is already `short_path`ed, so it gives up its parent
        # whole rather than taking a second ellipsis; the budget then gives way.
        self.assertEqual(row, "? for help  .../demo.md  cwd: …emo (launch dir)"
                         + " " * 6 + "5h 21%")
        # Narrower still: figures go, then the cwd, and the path holds on longest.
        self.assertEqual(texts(plantui.bottom_row(31, QUOTA, 0, WHERE, PATH)),
                         ["? for help", PATH])
        self.assertEqual(texts(plantui.bottom_row(28, QUOTA, 0, WHERE, PATH)),
                         ["? for help", ".../demo.md"])
        self.assertEqual(texts(plantui.bottom_row(12, QUOTA, 0, WHERE, PATH)),
                         ["? for help"])

    def test_footer_has_no_plain_path_line(self):
        # The selected plan's path lives on the bottom row only: with no message and
        # no cue the footer is empty, so `draw` gives that line back to the tree.
        plan = {"plan": "demo", "path": "/work/alpha/demo.md", "status": "live"}
        rows = [{"kind": "plan", "key": "demo", "plan": plan, "report": None}]
        text, _ = plantui.footer_for("", rows, 0, {}, {}, {"demo": plan}, {}, [], "/work")
        self.assertEqual(text, "")
        text, _ = plantui.footer_for("saved", rows, 0, {}, {}, {"demo": plan}, {}, [], "/work")
        self.assertEqual(text, "saved")

    def test_draw_paints_path_on_bottom_row_and_tree_on_the_line_above(self):
        plan = {"plan": "demo", "path": "/work/alpha/demo.md", "status": "live"}
        rows = [{"kind": "plan", "key": "demo", "plan": plan, "report": None,
                 "text": "row-{}".format(i), "status": ""} for i in range(10)]
        screen = FakeScreen(6, 100)
        with mock.patch.object(plantui.curses, "color_pair", lambda n: 0):
            plantui.draw(screen, rows, 0, {}, QUOTA, 0, "", "/plans", 0,
                         plans={"demo": plan}, default_cwd="/work/demo")
        lines = screen.lines()
        self.assertTrue(lines[4].startswith("row-4"), lines)   # tree, not a path
        self.assertTrue(lines[5].startswith("? for help  .../alpha/demo.md  cwd: "), lines)
        self.assertTrue(lines[5].rstrip().endswith("5h 21%  7d 8%"), lines)
        self.assertEqual(sum("demo.md" in l for l in lines), 1)
        screen = FakeScreen(6, 100)
        with mock.patch.object(plantui.curses, "color_pair", lambda n: 0):
            plantui.draw(screen, rows, 0, {}, QUOTA, 0, "saved", "/plans", 0,
                         plans={"demo": plan}, default_cwd="/work/demo")
        self.assertEqual(screen.lines()[4].strip(), "saved")   # a message keeps its line

    def test_tree_gets_the_footer_line_when_it_is_empty(self):
        self.assertEqual(plantui.tree_height(6, ""), 5)
        self.assertEqual(plantui.tree_height(6, "saved"), 4)
        rows = list(range(10))
        # A click on line 4 -- the line the footer gives back -- selects that row.
        self.assertEqual(plantui.mouse_row(rows, 0, plantui.tree_height(6, ""), 4), 4)
        self.assertIsNone(plantui.mouse_row(rows, 0, plantui.tree_height(6, "saved"), 4))
        self.assertIsNone(plantui.mouse_row(rows, 0, plantui.tree_height(6, ""), 5))
        # Moving down onto line 4 does not scroll while it is the tree's.
        self.assertEqual(plantui.keep_in_view(0, 4, plantui.tree_height(6, "")), 0)
        self.assertEqual(plantui.keep_in_view(0, 4, plantui.tree_height(6, "saved")), 1)
        self.assertEqual(plantui.keep_in_view(0, 9, plantui.tree_height(6, "")), 5)

    def test_shortened_path_is_not_cut_twice(self):
        # `.../X/Y` gives up only its parent, never a second ellipsis.
        self.assertEqual(texts(plantui.bottom_row(28, QUOTA, 0, None, PATH)),
                         ["? for help", ".../demo.md"])
        self.assertEqual(texts(plantui.bottom_row(74, QUOTA, 0,
                                                  (".../projects/alpha", " (launch dir)"),
                                                  PATH)),
                         ["? for help", PATH, "cwd: .../alpha (launch dir)",
                          "5h 21%", "7d 8%"])
        for width in range(1, 120):
            for where in (None, WHERE, (".../projects/alpha", "")):
                for text in texts(plantui.bottom_row(width, QUOTA, 0, where, PATH)):
                    self.assertFalse("…" in text and "..." in text, text)

    def test_everything_fits_inside_width(self):
        for width in range(1, 60):
            for where in (None, WHERE, ("~/alpha", "")):
                for path in (None, PATH):
                    pieces = plantui.bottom_row(width, QUOTA, 0, where, path)
                    end = 0
                    for x, text, _level in pieces:
                        self.assertGreaterEqual(x, end)   # in order, no overlap
                        end = x + len(text)
                        self.assertLessEqual(end, width - 1)


CASES = [  # (path relative to a fake home, or absolute when it starts with "/"), shown
    ("~/temp/plaude/plans/a.md", ".../plans/a.md"),   # long, under home
    ("~", "~"),                                        # home itself
    ("~/x", "~/x"),                                    # short, under home
    ("~/x/y", ".../x/y"),
    ("/", "/"),                                        # root
    ("/usr/bin", "/usr/bin"),                          # short absolute
    ("/usr/share/doc", ".../share/doc"),                # long absolute
]


class ShortPath(unittest.TestCase):

    def setUp(self):
        self.home = tempfile.mkdtemp()
        old = os.environ.get("HOME")
        os.environ["HOME"] = self.home
        self.addCleanup(lambda: os.environ.__setitem__("HOME", old) if old is not None
                        else os.environ.pop("HOME", None))

    def real(self, path):
        return self.home + path[1:] if path.startswith("~") else path

    def test_cases(self):
        for path, shown in CASES:
            self.assertEqual(plantui.short_path(self.real(path)), shown, path)
        self.assertEqual(plantui.short_path("~/a/b/c"), ".../b/c")   # written with ~
        self.assertEqual(plantui.short_path(self.home + "x/y"), ".../{}/y".format(
            os.path.basename(self.home) + "x"))                      # not under home
        self.assertEqual(plantui.short_path(""), "")

    def test_footer_cwd_is_short(self):
        self.assertEqual(plantui.cwd_parts({"cwd": "/a/b/c/d"}, "/l"), (".../c/d", ""))
        self.assertEqual(plantui.cwd_parts({}, "/a/b/c"), (".../b/c", " (launch dir)"))

    def test_tmux_status_right_has_no_cwd(self):
        # Claude's own status line shows the working directory: the tmux bar gives
        # that width to the thread cue
        conf = os.path.join(TOOLS, "plaude.tmux.conf")
        with open(conf, encoding="utf-8") as handle:
            line = next(l for l in handle if l.startswith("set-option -g status-right "))
        self.assertNotIn("pane_current_path", line)
        self.assertIn("@plaude_mute", line)

if __name__ == "__main__":
    unittest.main()

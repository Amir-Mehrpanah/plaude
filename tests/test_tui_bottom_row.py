"""The TUI's bottom row: `? for help` and the quota figures on one line."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantui  # noqa: E402

QUOTA = {"five_hour": 21, "seven_day": 8}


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

    def test_everything_fits_inside_width(self):
        for width in range(1, 60):
            for x, text, _level in plantui.bottom_row(width, QUOTA, 0):
                self.assertLessEqual(x + len(text), width - 1)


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
        self.assertEqual(plantui.cwd_label({"cwd": "/a/b/c/d"}, "/l"), "cwd: .../c/d")
        self.assertEqual(plantui.cwd_label({}, "/a/b/c"), "cwd: .../b/c (launch dir)")

    @unittest.skipUnless(shutil.which("tmux"), "no tmux")
    def test_tmux_status_right_agrees(self):
        conf = os.path.join(TOOLS, "plaude.tmux.conf")
        with open(conf, encoding="utf-8") as handle:
            line = next(l for l in handle if l.startswith("set-option -g status-right "))
        fmt = re.search(r"#\{s\|\^\.\*.*:pane_current_path\}+", line).group(0)
        socket = "plaude-path-test-{}".format(os.getpid())
        env = dict(os.environ, HOME=self.home)
        env.pop("TMUX", None)

        def tmux(*args):
            return subprocess.run(["tmux", "-L", socket, "-f", os.devnull] + list(args),
                                  env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, universal_newlines=True)

        self.assertEqual(tmux("new-session", "-d", "-s", "t").returncode, 0)
        self.addCleanup(tmux, "kill-server")
        for path, shown in CASES:
            real = self.real(path)
            os.makedirs(real, exist_ok=True)
            tmux("new-window", "-d", "-t", "t", "-n", "w", "-c", real)
            got = tmux("display", "-p", "-t", "t:w", fmt).stdout.strip()
            tmux("kill-window", "-t", "t:w")
            self.assertEqual(got, shown, path)
            self.assertEqual(plantui.short_path(real), shown, path)


if __name__ == "__main__":
    unittest.main()

"""<Left> in a plan session: exact where the pane runs tui/ (its `@plaude_left` pane
option), the stock interface's guess (cursor column, then the pane's text) only where
it does not."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import plantui  # noqa: E402


class LeftState(unittest.TestCase):
    def state(self, option, status=None, text_left=False):
        with mock.patch.object(plantui, "tmux", return_value=(0, option + "\n")) as tmux, \
                mock.patch.object(plantui, "pane_status", return_value=status) as ps, \
                mock.patch.object(plantui, "text_left_of_cursor", return_value=text_left) as tl:
            return plantui.left_state("%1"), tmux, ps, tl

    def test_tui_signal_is_used_and_the_guess_is_not(self):
        for option, claimed in (("home", False), ("text", True), ("dialog", True)):
            # The guess would say the opposite every time; it must not be asked.
            (state, got), tmux, ps, tl = self.state(option, status="needs", text_left=True)
            self.assertEqual((state, got), ("tui-" + option, claimed))
            tmux.assert_called_once_with("display-message", "-p", "-t", "%1", "#{@plaude_left}")
            ps.assert_not_called()
            tl.assert_not_called()

    def test_stock_pane_falls_back_to_the_guess(self):
        self.assertEqual(self.state("")[0], ("home", False))
        self.assertEqual(self.state("", text_left=True)[0], ("text", True))
        self.assertEqual(self.state("", status="needs")[0], ("needs", True))
        (_, _), _, ps, tl = self.state("")
        ps.assert_called_once()
        tl.assert_called_once()

    def test_unknown_or_unreadable_option_falls_back(self):
        self.assertEqual(self.state("bogus", text_left=True)[0], ("text", True))
        with mock.patch.object(plantui, "tmux", return_value=(1, "home\n")), \
                mock.patch.object(plantui, "pane_status", return_value=None), \
                mock.patch.object(plantui, "text_left_of_cursor", return_value=True):
            self.assertEqual(plantui.left_state("%1"), ("text", True))

    def test_option_name_matches_the_tui(self):
        with open(os.path.join(TOOLS, "tui", "src", "plaude.js"), encoding="utf-8") as handle:
            src = handle.read()
        self.assertIn("LEFT_OPTION = '{}'".format(plantui.TUI_LEFT_OPTION), src)
        for state in plantui.TUI_LEFT_STATES:
            self.assertIn("return '{}'".format(state), src)


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class Binding(unittest.TestCase):
    """The shipped binding, pressed for real by an attached client (`send-keys -K`):
    which presses reach plantui (here a recorder) and which go straight to the pane."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.sock = os.path.join(self.dir, "s")
        self.log = os.path.join(self.dir, "log")
        run = os.path.join(self.dir, "run.sh")
        with open(run, "w") as handle:
            handle.write('#!/bin/sh\necho "$@" >> {}\n'.format(self.log))
        os.chmod(run, 0o755)
        self.env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
        self.tmux("new-session", "-d", "-s", "plan-x", "-x", "80", "-y", "10", "cat")
        self.addCleanup(self.tmux, "kill-server")
        self.tmux("set", "-g", "@plaude_run", run)
        self.tmux("new-session", "-d", "-s", "outer", "-x", "80", "-y", "10",
                  "env -u TMUX tmux -S {} attach -t plan-x".format(self.sock))
        for _ in range(50):
            self.client = self.tmux("list-clients", "-t", "plan-x", "-F", "#{client_tty}").strip()
            if self.client:
                break
            time.sleep(0.05)
        self.assertTrue(self.client)
        self.pane = self.tmux("display", "-p", "-t", "plan-x", "#{pane_id}").strip()

    def tmux(self, *args):
        return subprocess.run(["tmux", "-S", self.sock, "-f", os.path.join(TOOLS, "plaude.tmux.conf")]
                              + list(args), env=self.env, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, universal_newlines=True).stdout

    def press(self, option=None, column=0):
        if option is None:
            self.tmux("set", "-p", "-u", "-t", self.pane, "@plaude_left")
        else:
            self.tmux("set", "-p", "-t", self.pane, "@plaude_left", option)
        self.tmux("send-keys", "-t", self.pane, "C-u")
        if column:
            self.tmux("send-keys", "-t", self.pane, "-l", "x" * column)
        open(self.log, "w").close()
        self.tmux("send-keys", "-K", "-c", self.client, "Left")
        time.sleep(0.3)
        with open(self.log) as handle:
            return handle.read()

    def test_tui_home_asks_plantui_wherever_the_cursor_is(self):
        self.assertIn("--key Left --pane " + self.pane, self.press("home", column=30))

    def test_tui_text_and_dialog_never_ask(self):
        self.assertEqual(self.press("text", column=0), "")
        self.assertEqual(self.press("dialog", column=0), "")

    def test_stock_pane_keeps_the_column_guess(self):
        self.assertIn("--key Left", self.press(None, column=0))
        self.assertEqual(self.press(None, column=30), "")


if __name__ == "__main__":
    unittest.main()

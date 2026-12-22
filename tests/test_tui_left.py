"""<Left> in a plan session: the shipped binding asks plantui only where the cursor column
leaves a doubt, and plantui sends the key on only for a dialog or text before the cursor."""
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


class LeftDecision(unittest.TestCase):
    def test_sent_for_a_dialog_or_text_else_steps_out(self):
        for status, text_left, call in (
                ("needs", False, ("send-keys", "-t", "%1", "Left")),
                (None, True, ("send-keys", "-t", "%1", "Left")),
                (None, False, ("switch-client", "-c", "tty", "-t",
                               plantui.EXACT + plantui.PLAUDE_SESSION))):
            with mock.patch.object(plantui, "tmux", return_value=(0, "")) as tmux, \
                    mock.patch.object(plantui, "pane_status", return_value=status), \
                    mock.patch.object(plantui, "text_left_of_cursor", return_value=text_left), \
                    mock.patch.object(plantui, "client_still_here", return_value=True), \
                    mock.patch.object(plantui, "stepping_out_again", return_value=False), \
                    mock.patch.object(plantui, "log"):
                plantui.dispatch_key("Left", "%1", "tty")
            tmux.assert_called_once_with(*call)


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

    def press(self, column=0):
        self.tmux("send-keys", "-t", self.pane, "C-u")
        if column:
            self.tmux("send-keys", "-t", self.pane, "-l", "x" * column)
        open(self.log, "w").close()
        self.tmux("send-keys", "-K", "-c", self.client, "Left")
        time.sleep(0.3)
        with open(self.log) as handle:
            return handle.read()

    def test_only_the_first_columns_ask_plantui(self):
        self.assertIn("--key Left --pane " + self.pane, self.press())
        self.assertEqual(self.press(column=30), "")


if __name__ == "__main__":
    unittest.main()

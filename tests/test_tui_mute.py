"""The TUI's mute key flips the same flag bin/plaude-mute does, and every toggle
updates the tmux status label (@plaude_mute) at once."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantui  # noqa: E402


class MuteKey(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.old = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = self.dir
        self.addCleanup(self.restore)

    def restore(self):
        if self.old is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = self.old

    def test_toggle_matches_plaude_mute(self):
        flag = os.path.join(self.dir, "plaude-muted")
        self.assertEqual(plantui.mute_label(), "[\u266a]")
        self.assertEqual(plantui.toggle_mute(), "[-]")
        self.assertTrue(os.path.exists(flag))
        icon = subprocess.run([os.path.join(TOOLS, "bin", "plaude-mute"), "--icon"],
                              capture_output=True, text=True).stdout.strip()
        self.assertEqual(icon, "[-]")
        self.assertEqual(plantui.toggle_mute(), "[\u266a]")
        self.assertFalse(os.path.exists(flag))

    def test_band_label_names_the_project(self):
        self.assertEqual(plantui.mute_label("demo"), "[demo]")
        self.assertEqual(plantui.project_name(os.path.join(self.dir, "plans", "demo")), "demo")
        self.assertEqual(plantui.project_name(plantui.plantree.PLANS_DIR), "plaude")

    def test_band_has_no_session_or_window_names(self):
        # tmux's defaults showed "[plan-00-e0:claude*": the session id and window command
        with open(os.path.join(TOOLS, "plaude.tmux.conf"), encoding="utf-8") as handle:
            conf = handle.read()
        for option in ("status-left", "window-status-format", "window-status-current-format"):
            self.assertIn("set-option -g {} ''\n".format(option), conf)
        self.assertIn("@plaude_project", conf)

    def test_bottom_hint_is_short_and_help_lists_key(self):
        self.assertEqual(plantui.hint_line(), "? for help")
        self.assertIn("u                  mute notifications", plantui.HELP)
        self.assertNotIn("  M  ", plantui.HELP)


    def test_u_key_sets_no_message(self):
        # The tmux label is the only feedback: no "notifications ..." flash.
        with open(plantui.__file__, encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn('"notifications " + toggle_mute()', source)
        self.assertEqual(len(re.findall(r'key == ord\("u"\):\n\s+toggle_mute\(\)', source)), 2)


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class MuteTmuxLabel(unittest.TestCase):
    """A toggle sets @plaude_mute on the plaude servers and status-right shows it
    straight away -- no wait for a #() job's status-interval."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.tmpdir = tempfile.mkdtemp()  # own socket dir: the user's servers are never seen
        self.addCleanup(shutil.rmtree, self.tmpdir, True)
        self.saved = {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "TMUX_TMPDIR", "TMUX")}
        self.addCleanup(self.restore)
        os.environ["CLAUDE_CONFIG_DIR"] = self.dir
        os.environ["TMUX_TMPDIR"] = self.tmpdir
        os.environ.pop("TMUX", None)
        self.socket = "plaude-test-" + uuid.uuid4().hex[:8]
        self.assertEqual(self.tmux("new-session", "-d", "-s", "t", "-x", "120", "-y", "5").returncode, 0)
        self.addCleanup(self.tmux, "kill-server")
        self.assertEqual(self.tmux("source-file", os.path.join(TOOLS, "plaude.tmux.conf")).returncode, 0)

    def restore(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def tmux(self, *args, socket=None):
        return subprocess.run(["tmux", "-L", socket or self.socket, "-f", "/dev/null"] + list(args),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True)

    def option(self, socket=None):
        return self.tmux("show", "-gqv", "@plaude_mute", socket=socket).stdout.strip()

    def label(self):
        return self.tmux("display", "-p", "-t", "t", "#{T:status-right}").stdout

    def test_tui_toggle_updates_server_and_status(self):
        self.assertEqual(self.option(), "")
        self.assertEqual(plantui.toggle_mute(), "[-]")
        self.assertEqual(self.option(), "[-]")
        self.assertIn("[-]", self.label())
        self.assertEqual(plantui.toggle_mute(), "[\u266a]")
        self.assertEqual(self.option(), "[\u266a]")
        self.assertIn("[\u266a]", self.label())
        self.assertNotIn("[-]", self.label())

    def test_cli_toggle_reaches_the_tmux_named_server_too(self):
        # A server not called plaude* is still updated when $TMUX names it (the
        # status-bar click runs plaude-mute inside the server).
        other = "test-" + uuid.uuid4().hex[:8]
        self.assertEqual(self.tmux("new-session", "-d", "-s", "o", socket=other).returncode, 0)
        self.addCleanup(self.tmux, "kill-server", socket=other)
        path = self.tmux("display", "-p", "#{socket_path}", socket=other).stdout.strip()
        env = dict(os.environ, TMUX=path + ",1,0")
        out = subprocess.run(["sh", plantui.MUTE_SCRIPT], env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, universal_newlines=True).stdout.strip()
        self.assertEqual(out, "muted")
        self.assertEqual(self.option(socket=other), "[-]")
        self.assertEqual(self.option(), "[-]")

    def test_startup_sets_label_from_the_flag(self):
        # What install_tmux_conf does as plaude starts, so the label is right at once.
        self.assertEqual(self.option(), "")
        open(os.path.join(self.dir, "plaude-muted"), "w").close()
        old = plantui._SOCKET
        plantui._SOCKET = self.socket
        try:
            plantui.tmux("set-option", "-g", "@plaude_mute", plantui.mute_label())
        finally:
            plantui._SOCKET = old
        self.assertEqual(self.option(), "[-]")
        self.assertIn("[-]", self.label())

    def test_no_tmux_still_toggles(self):
        env = dict(os.environ, PATH=tempfile.mkdtemp())  # no tmux on it
        self.addCleanup(shutil.rmtree, env["PATH"], True)
        for tool in ("rm", "mkdir", "dirname", "id"):
            os.symlink(shutil.which(tool), os.path.join(env["PATH"], tool))
        done = subprocess.run([shutil.which("sh"), plantui.MUTE_SCRIPT], env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual((done.returncode, done.stdout.strip(), done.stderr), (0, "muted", ""))
        self.assertTrue(os.path.exists(os.path.join(self.dir, "plaude-muted")))


if __name__ == "__main__":
    unittest.main()

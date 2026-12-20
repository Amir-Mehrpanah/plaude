"""A plaude run under another config dir or from another checkout never reaches a
server of another install: non-default config dirs get socket names of their own,
plantui refuses a socket marked as another install's, and `plaude-mute tick` on a
foreign server only stops the ticks of the server it runs in. Real tmux on a scratch
TMUX_TMPDIR; the user's servers are never seen."""

import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantree  # noqa: E402
import plantui  # noqa: E402


class Saved(unittest.TestCase):
    KEYS = ("CLAUDE_CONFIG_DIR", "TMUX_TMPDIR", "TMUX", "HOME")

    def setUp(self):
        self.saved = {k: os.environ.get(k) for k in self.KEYS}
        self.addCleanup(self.restore)

    def restore(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class SocketNames(Saved):
    """Names only: nothing is started or written."""

    def test_default_config_keeps_its_names(self):
        home = pwd.getpwuid(os.getuid()).pw_dir
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(home, ".claude")
        self.assertEqual(plantui.config_suffix(), "")
        self.assertEqual(plantui.instance_socket(plantree.PLANS_DIR), "plaude")
        self.assertEqual(plantui.instance_socket(os.path.join(plantree.PLANS_DIR, "demo")),
                         "plaude-demo")

    def test_other_config_dir_gets_its_own_names(self):
        one, two = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, one, True)
        self.addCleanup(shutil.rmtree, two, True)
        os.environ["CLAUDE_CONFIG_DIR"] = one
        first = plantui.instance_socket(os.path.join(plantree.PLANS_DIR, "demo"))
        os.environ["CLAUDE_CONFIG_DIR"] = two
        second = plantui.instance_socket(os.path.join(plantree.PLANS_DIR, "demo"))
        self.assertTrue(first.startswith("plaude-demo-c"), first)
        self.assertNotEqual(first, second)
        self.assertNotEqual(plantui.instance_socket(plantree.PLANS_DIR), "plaude")

    def test_temp_home_is_not_the_default(self):
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        os.environ["HOME"] = home
        self.assertNotEqual(plantui.config_suffix(), "")


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class ForeignServer(Saved):

    def setUp(self):
        super().setUp()
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.other = os.path.realpath(tempfile.mkdtemp())
        self.tmpdir = tempfile.mkdtemp()
        for path in (self.dir, self.other, self.tmpdir):
            self.addCleanup(shutil.rmtree, path, True)
        os.environ.update(CLAUDE_CONFIG_DIR=self.dir, TMUX_TMPDIR=self.tmpdir)
        os.environ.pop("TMUX", None)
        self.socket = "plaude-scope-" + uuid.uuid4().hex[:8]
        self.assertEqual(self.tmux("new-session", "-d", "-s", "t").returncode, 0)
        self.addCleanup(self.tmux, "kill-server")
        old = plantui._SOCKET
        plantui._SOCKET = self.socket
        self.addCleanup(setattr, plantui, "_SOCKET", old)

    def tmux(self, *args):
        return subprocess.run(["tmux", "-L", self.socket, "-f", "/dev/null"] + list(args),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True)

    def mark(self, config, tools):
        self.tmux("set-option", "-g", "@plaude_config_dir", config)
        self.tmux("set-option", "-g", "@plaude_tools_dir", tools)

    def option(self, name):
        return self.tmux("show-options", "-gqv", name).stdout.strip()

    def test_refuses_a_server_of_another_config_dir(self):
        self.mark(self.other, os.path.realpath(TOOLS))
        with self.assertRaises(SystemExit) as caught:
            plantui.refuse_foreign_server()
        self.assertIn("another plaude install", str(caught.exception))
        self.assertEqual(self.option("@plaude_config_dir"), self.other)

    def test_refuses_a_server_of_another_checkout(self):
        self.mark(self.dir, self.other)
        with self.assertRaises(SystemExit):
            plantui.refuse_foreign_server()

    def test_uses_its_own_or_a_bare_unmarked_server(self):
        plantui.refuse_foreign_server()  # unmarked, no plaude options: no exit
        self.mark(self.dir, os.path.realpath(TOOLS))
        plantui.refuse_foreign_server()  # its own: no exit

    def test_adopts_its_own_old_server(self):
        # The upgrade path: an unmarked server this checkout's plaude started for
        # this config dir is used (and install_tmux_conf then marks it).
        self.tmux("set-option", "-g", "@plaude_mute_bin", plantui.MUTE_SCRIPT)
        plantui.refuse_foreign_server()

    def test_refuses_an_unmarked_server_of_another_checkout(self):
        other_bin = os.path.join(self.other, "bin", "plaude-mute")
        self.tmux("set-option", "-g", "@plaude_mute_bin", other_bin)
        with self.assertRaises(SystemExit) as caught:
            plantui.refuse_foreign_server()
        self.assertIn("another plaude install", str(caught.exception))
        self.assertEqual(self.option("@plaude_config_dir"), "")
        self.assertEqual(self.option("@plaude_tools_dir"), "")
        self.assertEqual(self.option("@plaude_mute_bin"), other_bin)

    def test_refuses_an_unmarked_server_started_for_another_config_dir(self):
        self.tmux("set-option", "-g", "@plaude_mute_bin", plantui.MUTE_SCRIPT)
        self.tmux("set-environment", "-g", "CLAUDE_CONFIG_DIR", self.other)
        with self.assertRaises(SystemExit):
            plantui.refuse_foreign_server()
        self.assertEqual(self.option("@plaude_config_dir"), "")

    def test_unmarked_server_config_dir_falls_back_to_home(self):
        self.tmux("set-option", "-g", "@plaude_mute_bin", plantui.MUTE_SCRIPT)
        self.tmux("set-environment", "-g", "-r", "CLAUDE_CONFIG_DIR")
        self.tmux("set-environment", "-g", "HOME", self.other)
        with self.assertRaises(SystemExit):
            plantui.refuse_foreign_server()
        os.symlink(self.dir, os.path.join(self.other, ".claude"))
        self.tmux("set-environment", "-g", "HOME", self.other)
        plantui.refuse_foreign_server()  # HOME/.claude resolves to this config dir

    def test_no_server_is_not_started(self):
        plantui._SOCKET = "plaude-none-" + uuid.uuid4().hex[:8]
        plantui.refuse_foreign_server()
        listed = subprocess.run(["tmux", "-L", plantui._SOCKET, "list-sessions"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)
        self.assertNotEqual(listed.returncode, 0)

    def tick(self, env_tmux=None):
        path = self.tmux("display", "-p", "#{socket_path}").stdout.strip()
        env = dict(os.environ)
        env.pop("CLAUDE_CODE_SESSION_ID", None)
        if env_tmux:
            env["TMUX"] = path + ",1,0"
        subprocess.run(["sh", plantui.MUTE_SCRIPT, "tick", path], env=env,
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)

    def test_tick_on_a_foreign_server_it_runs_in_stops_the_ticks(self):
        self.mark(self.other, os.path.realpath(TOOLS))
        self.tmux("set-option", "-g", "@plaude_tick", "1")
        self.tmux("set-option", "-g", "@plaude_mute", "[theirs]")
        self.tick(env_tmux=True)
        self.assertEqual(self.option("@plaude_tick"), "")
        self.assertEqual(self.option("@plaude_mute"), "[theirs]")

    def test_tick_on_a_foreign_server_from_outside_changes_nothing(self):
        self.mark(self.other, os.path.realpath(TOOLS))
        self.tmux("set-option", "-g", "@plaude_tick", "1")
        self.tick(env_tmux=False)
        self.assertEqual(self.option("@plaude_tick"), "1")


if __name__ == "__main__":
    unittest.main()

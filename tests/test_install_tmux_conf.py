"""install.sh's ~/.tmux-plaude.conf: a user file that sources the checkout's
plaude.tmux.conf, an old full copy migrated to that, and re-sourcing that never grows.

    python3 -m unittest discover -s ~/.claude/tools/tests
"""

import glob
import os
import shutil
import subprocess
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIPPED = os.path.join(TOOLS, "plaude.tmux.conf")
SOURCE = 'source-file -q "{}"'.format(SHIPPED)
MINE = 'set-option -g status-style "bg=colour52"'


def oldest_default():
    """The first plaude.tmux.conf ever shipped, from git; None outside a clone."""
    try:
        revs = subprocess.run(["git", "-C", TOOLS, "log", "--format=%H", "--", "plaude.tmux.conf"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              universal_newlines=True).stdout.split()
    except OSError:
        return None
    if not revs:
        return None
    return subprocess.run(["git", "-C", TOOLS, "show", revs[-1] + ":plaude.tmux.conf"],
                          stdout=subprocess.PIPE, universal_newlines=True).stdout


class InstallTmuxConf(unittest.TestCase):

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        self.config = os.path.join(self.home, "cfg")
        os.makedirs(self.config)
        self.path = os.path.join(self.home, ".tmux-plaude.conf")

    def install(self):
        env = dict(os.environ, HOME=self.home, CLAUDE_CONFIG_DIR=self.config, PLAUDE_TOOLS=TOOLS)
        return subprocess.run(["sh", os.path.join(TOOLS, "install.sh")], env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True,
                              cwd=self.home).stdout

    def read(self):
        with open(self.path, encoding="utf-8") as handle:
            return handle.read()

    def body(self):
        """The file's non-comment, non-blank lines."""
        return [line for line in self.read().splitlines()
                if line.strip() and not line.startswith("#")]

    def test_fresh_install_sources_the_checkout(self):
        out = self.install()
        self.assertIn("wrote", out)
        self.assertEqual(self.body(), [SOURCE])
        self.assertEqual(glob.glob(self.path + ".before-plaude-*"), [])

    def test_old_copy_migrated_keeping_only_user_lines(self):
        old = oldest_default()
        if old is None:
            self.skipTest("not a git checkout")
        edited = old.replace("set-option -s escape-time 25", "set-option -s escape-time 10")
        self.assertNotEqual(edited, old)
        # plus the appending mute block an earlier install added, hand-fixed to -g
        edited += ('\nset-option -g status-right-length 80\n'
                   'set-option -g status-right " #[range=user|plaude_mute]#(plaude-mute --icon)'
                   '#[norange] "\n' + MINE + "\n")
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(edited)
        out = self.install()
        self.assertIn("migrated", out)
        self.assertEqual(self.body(), [SOURCE, "set-option -s escape-time 10", MINE])
        backups = glob.glob(self.path + ".before-plaude-*")
        self.assertEqual(len(backups), 1)
        with open(backups[0], encoding="utf-8") as handle:
            self.assertEqual(handle.read(), edited)

    def test_unchanged_copy_of_current_default_keeps_nothing(self):
        shutil.copy(SHIPPED, self.path)
        self.install()
        self.assertEqual(self.body(), [SOURCE])

    def test_second_install_leaves_the_file_alone(self):
        self.install()
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write(MINE + "\n")
        before = self.read()
        mtime = os.stat(self.path).st_mtime_ns
        out = self.install()
        self.assertIn("already        " + self.path, out)
        self.assertEqual(self.read(), before)
        self.assertEqual(os.stat(self.path).st_mtime_ns, mtime)
        self.assertEqual(glob.glob(self.path + ".before-plaude-*"), [])

    @unittest.skipUnless(shutil.which("tmux"), "no tmux")
    def test_resourcing_never_grows_and_user_override_wins(self):
        self.install()
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write(MINE + "\n")
        socket = "plaude-test-{}".format(os.getpid())
        env = dict(os.environ, HOME=self.home)
        env.pop("TMUX", None)

        def tmux(*args):
            return subprocess.run(["tmux", "-L", socket, "-f", self.path] + list(args), env=env,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, universal_newlines=True)

        self.assertEqual(tmux("new-session", "-d", "-s", "t").returncode, 0)
        self.addCleanup(tmux, "kill-server")
        first = tmux("show", "-gv", "status-right").stdout
        for _ in range(3):
            tmux("source-file", self.path)
        self.assertEqual(tmux("show", "-gv", "status-right").stdout, first)
        self.assertEqual(first.count("range=user|plaude_mute"), 1)
        self.assertEqual(tmux("show", "-gv", "status-style").stdout.strip(), "bg=colour52")


if __name__ == "__main__":
    unittest.main()

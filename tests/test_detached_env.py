"""Session-only variables never reach a process that outlives its starter.

PLAUDE_AUTOSYNC_CHILD (the plan autosync run's recursion guard) and
CLAUDE_ALLOW_DIRECT_EDITS belong to the one session they were set for. A tmux server
plaude starts, and the sessions on it, and a detached `plans watch` must not carry them,
or every later session would be silenced or exempt. Real tmux, on the suite's own
TMUX_TMPDIR (tests/hermetic.py) and a socket of this test's own.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import plantree  # noqa: E402
import plantui  # noqa: E402
import planwatch  # noqa: E402

LEAKY = {"PLAUDE_AUTOSYNC_CHILD": "1", "CLAUDE_ALLOW_DIRECT_EDITS": "1"}


class Leaky(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        saved = {k: os.environ.get(k) for k in LEAKY}
        os.environ.update(LEAKY)
        self.addCleanup(self.restore, saved)

    @staticmethod
    def restore(saved):
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_detached_env_drops_them_and_keeps_the_rest(self):
        env = plantree.detached_env({"PATH": "/bin", "PLANS_DIR": "/t", **LEAKY})
        self.assertEqual(env, {"PATH": "/bin", "PLANS_DIR": "/t"})
        self.assertEqual(set(plantree.SESSION_ONLY_ENV), set(LEAKY))


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class TmuxServer(Leaky):
    def setUp(self):
        super().setUp()
        self.socket = "plaude-test-env-{}".format(os.getpid())
        saved = plantui._SOCKET
        plantui._SOCKET = self.socket
        self.addCleanup(setattr, plantui, "_SOCKET", saved)
        self.addCleanup(subprocess.run, ["tmux", "-L", self.socket, "kill-server"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def session_env(self, name):
        out = os.path.join(self.tmp, name + ".env")
        started, problem = plantui.new_session(
            name, self.tmp, ["sh", "-c", "env > {0}.part && mv {0}.part {0}; sleep 30".format(out)])
        self.assertTrue(started, problem)
        deadline = time.time() + 10
        while not os.path.exists(out) and time.time() < deadline:
            time.sleep(0.05)
        with open(out) as handle:
            return dict(line.split("=", 1) for line in handle.read().splitlines() if "=" in line)

    def test_a_server_plaude_starts_carries_none_of_them(self):
        env = self.session_env("envcheck")
        for key in LEAKY:
            self.assertNotIn(key, env)
        # nor the server's global environment, which every later session inherits
        for key in LEAKY:
            shown = subprocess.run(["tmux", "-L", self.socket, "show-environment", "-g", key],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   universal_newlines=True)
            self.assertFalse(shown.returncode == 0 and shown.stdout.startswith(key + "="),
                             shown.stdout)
        # a second session on the same server: still clean
        self.assertFalse(set(LEAKY) & set(self.session_env("envcheck2")))


class Watcher(Leaky):
    def test_the_detached_watch_gets_none_of_them(self):
        plans = os.path.join(self.tmp, "plans")
        os.makedirs(os.path.join(plans, "demo"))
        started = []

        class Recorder:
            def __init__(self, argv, **kwargs):
                started.append((argv, kwargs))

            def poll(self):
                return 0

        saved = subprocess.Popen
        subprocess.Popen = Recorder
        try:
            planwatch.ensure(plans, "demo")
        finally:
            subprocess.Popen = saved
        self.assertEqual(len(started), 1)
        argv, kwargs = started[0]
        self.assertIn("--run", argv)
        env = kwargs.get("env")
        self.assertIsNotNone(env)
        for key in LEAKY:
            self.assertNotIn(key, env)
        self.assertEqual(env.get("PATH"), os.environ.get("PATH"))


if __name__ == "__main__":
    unittest.main()

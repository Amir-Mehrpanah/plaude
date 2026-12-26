"""plaude-land and plaude-ff, against temp repos: a bare origin, a main checkout
and two worktrees. Nothing here touches a real repository or remote."""
import fcntl
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_planrules import clean_environ  # noqa: E402

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAND = os.path.join(TOOLS, "bin", "plaude-land")
FF = os.path.join(TOOLS, "bin", "plaude-ff")


def flock_child(pid):
    """Whether a `flock` process whose parent is `pid` is running (Linux /proc)."""
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open("/proc/{}/stat".format(entry)) as handle:
                stat = handle.read()
        except OSError:
            continue
        name = stat[stat.find("(") + 1:stat.rfind(")")]
        fields = stat[stat.rfind(")") + 2:].split()
        if name == "flock" and fields and fields[1] == str(pid):
            return True
    return False


def run(cmd, cwd, env=None):
    e = clean_environ()
    e.update(env or {})
    r = subprocess.run(cmd, cwd=cwd, env=e, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    r.out = r.stdout.decode("utf-8")
    r.err = r.stderr.decode("utf-8")
    return r


class LandCase(unittest.TestCase):
    target = "main"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.origin = os.path.join(self.tmp, "origin.git")
        self.main = os.path.join(self.tmp, "main")
        run(["git", "init", "-q", "--bare", self.origin], self.tmp)
        run(["git", "init", "-q", self.main], self.tmp)
        for k, v in (("user.name", "t"), ("user.email", "t@example.com"),
                     ("commit.gpgsign", "false")):
            self.git(self.main, "config", k, v)
        self.git(self.main, "checkout", "-q", "-b", "main")
        self.git(self.main, "remote", "add", "origin", self.origin)
        self.write(self.main, "shared.txt", "base\n")
        self.commit(self.main, "base")
        self.git(self.main, "push", "-q", "origin", "main")
        if self.target != "main":
            self.git(self.main, "push", "-q", "origin", "main:" + self.target)
            self.git(self.main, "checkout", "-q", "-b", self.target)
            self.git(self.main, "branch", "-q", "--set-upstream-to=origin/" + self.target)
            self.git(self.main, "config", "plaude.land.target", self.target)
        self.git(self.main, "config", "plaude.land.test", "true")
        self.wt1 = self.worktree("one")
        self.wt2 = self.worktree("two")

    def worktree(self, name):
        path = os.path.join(self.tmp, name)
        self.git(self.main, "worktree", "add", "-q", "-b", name, path)
        return path

    def git(self, cwd, *args):
        r = run(["git"] + list(args), cwd)
        self.assertEqual(r.returncode, 0, r.err)
        return r.out.strip()

    def write(self, cwd, name, text):
        with open(os.path.join(cwd, name), "w") as handle:
            handle.write(text)

    def commit(self, cwd, msg, name=None, text=None):
        if name:
            self.write(cwd, name, text)
        self.git(cwd, "add", "-A")
        self.git(cwd, "commit", "-q", "-m", msg)

    def origin_sha(self, branch):
        r = run(["git", "rev-parse", "--verify", "-q", "refs/heads/" + branch], self.origin)
        return r.out.strip() if r.returncode == 0 else None

    def land(self, cwd, **env):
        return run(["sh", LAND], cwd, env)

    def ff(self, cwd, **env):
        return run(["sh", FF], cwd, env)


class LandTests(LandCase):
    def test_green_land_pushes_to_target(self):
        self.commit(self.wt1, "one", "a.txt", "a\n")
        r = self.land(self.wt1)
        self.assertEqual(r.returncode, 0, r.out + r.err)
        self.assertRegex(r.out.splitlines()[-1], r"^LANDED [0-9a-f]+ -> origin/main$")
        self.assertEqual(self.origin_sha("main"), self.git(self.wt1, "rev-parse", "HEAD"))
        self.assertIsNone(self.origin_sha("backup/one"))

    def test_test_command_gets_devnull_stdin(self):
        # A test command that reads stdin must see EOF, not the caller's open pipe.
        self.git(self.wt1, "config", "plaude.land.test", "cat >/dev/null")
        self.commit(self.wt1, "one", "a.txt", "a\n")
        proc = subprocess.Popen(["sh", LAND], cwd=self.wt1, env=clean_environ(),
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        self.addCleanup(proc.kill)
        self.addCleanup(proc.stdin.close)
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.fail("land blocked reading the caller's stdin")
        self.assertEqual(proc.returncode, 0)

    def test_second_land_rebases_on_the_first(self):
        self.commit(self.wt1, "one", "a.txt", "a\n")
        self.commit(self.wt2, "two", "b.txt", "b\n")
        self.assertEqual(self.land(self.wt1).returncode, 0)
        r = self.land(self.wt2)
        self.assertEqual(r.returncode, 0, r.out + r.err)
        files = run(["git", "ls-tree", "--name-only", "main"], self.origin).out.split()
        self.assertIn("a.txt", files)
        self.assertIn("b.txt", files)

    def test_red_test_pushes_backup_and_leaves_target(self):
        before = self.origin_sha("main")
        self.git(self.wt1, "config", "plaude.land.test", "false")
        self.commit(self.wt1, "one", "a.txt", "a\n")
        r = self.land(self.wt1)
        self.assertNotEqual(r.returncode, 0)
        self.assertRegex(r.out.splitlines()[-1], r"^LAND-FAIL .*; backup at backup/one$")
        self.assertEqual(self.origin_sha("main"), before)
        self.assertEqual(self.origin_sha("backup/one"), self.git(self.wt1, "rev-parse", "HEAD"))

    def test_rebase_conflict_pushes_backup(self):
        self.commit(self.wt1, "one", "shared.txt", "from one\n")
        self.commit(self.wt2, "two", "shared.txt", "from two\n")
        self.assertEqual(self.land(self.wt1).returncode, 0)
        landed = self.origin_sha("main")
        r = self.land(self.wt2)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("conflict", r.out)
        self.assertRegex(r.out.splitlines()[-1], r"backup at backup/two$")
        self.assertEqual(self.origin_sha("main"), landed)
        self.assertIsNotNone(self.origin_sha("backup/two"))
        # the rebase was aborted, the worktree is usable
        self.assertEqual(self.git(self.wt2, "status", "--porcelain", "--untracked-files=no"), "")

    def test_second_land_waits_on_the_lock(self):
        self.commit(self.wt1, "one", "a.txt", "a\n")
        common = os.path.join(self.main, ".git")
        handle = open(os.path.join(common, "plaude-land.lock"), "a")
        self.addCleanup(handle.close)
        fcntl.flock(handle, fcntl.LOCK_EX)
        env = clean_environ()
        proc = subprocess.Popen(["sh", LAND], cwd=self.wt1, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(proc.kill)
        # Not a fixed pause: wait until land sits in its `flock` on the held lock.
        deadline = time.monotonic() + 30
        while not flock_child(proc.pid) and proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIsNone(proc.poll(), "land did not wait for the lock")
        self.assertTrue(flock_child(proc.pid), "land never reached its flock")
        self.assertIsNone(self.origin_sha("backup/one"))
        fcntl.flock(handle, fcntl.LOCK_UN)
        out, _ = proc.communicate(timeout=60)
        self.assertEqual(proc.returncode, 0)
        self.assertIn(b"LANDED", out)

    def test_lock_timeout_fails_cleanly(self):
        self.commit(self.wt1, "one", "a.txt", "a\n")
        handle = open(os.path.join(self.main, ".git", "plaude-land.lock"), "a")
        self.addCleanup(handle.close)
        fcntl.flock(handle, fcntl.LOCK_EX)
        r = self.land(self.wt1, PLAUDE_LAND_LOCK_WAIT="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("LAND-FAIL", r.out)

    def test_unset_test_command_is_refused(self):
        self.git(self.main, "config", "--unset", "plaude.land.test")
        self.commit(self.wt1, "one", "a.txt", "a\n")
        before = self.origin_sha("main")
        r = self.land(self.wt1)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("plaude.land.test", r.err)
        self.assertIn("LAND-FAIL", r.out)
        self.assertEqual(self.origin_sha("main"), before)
        self.assertIsNone(self.origin_sha("backup/one"))

    def test_mode_none_leaves_the_work_uncommitted(self):
        self.git(self.main, "config", "plaude.land.mode", "none")
        self.git(self.main, "config", "plaude.land.test", "touch tested")
        self.write(self.wt1, "shared.txt", "dirty\n")
        self.write(self.wt1, "new.txt", "new\n")
        head, target = self.git(self.wt1, "rev-parse", "HEAD"), self.origin_sha("main")
        status = self.git(self.wt1, "status", "--porcelain")
        r = self.land(self.wt1)
        self.assertEqual(r.returncode, 0, r.out + r.err)
        self.assertEqual(r.out.splitlines()[-1], "UNCOMMITTED " + os.path.realpath(self.wt1))
        self.assertEqual(self.git(self.wt1, "status", "--porcelain"), status)
        self.assertEqual(self.git(self.wt1, "rev-parse", "HEAD"), head)
        self.assertEqual(self.origin_sha("main"), target)
        self.assertIsNone(self.origin_sha("backup/one"))

    def test_unknown_mode_is_refused(self):
        self.commit(self.wt1, "one", "a.txt", "a\n")
        before = self.origin_sha("main")
        for mode in ("nonee", ""):
            self.git(self.main, "config", "plaude.land.mode", mode)
            r = self.land(self.wt1)
            self.assertEqual(r.returncode, 1, r.out + r.err)
            self.assertRegex(r.out.splitlines()[-1], r"^LAND-FAIL unknown plaude.land.mode")
        self.assertEqual(self.origin_sha("main"), before)
        self.assertIsNone(self.origin_sha("backup/one"))

    def test_uncommitted_tracked_changes_refused(self):
        self.commit(self.wt1, "one", "a.txt", "a\n")
        self.write(self.wt1, "shared.txt", "dirty\n")
        r = self.land(self.wt1)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("uncommitted", r.out)
        self.assertEqual(self.origin_sha("main"), self.git(self.main, "rev-parse", "main"))

    def test_ignores_inherited_git_env(self):
        self.commit(self.wt1, "one", "a.txt", "a\n")
        # clean_environ strips GIT_*, so inject them past it via sh
        r = subprocess.run(["sh", "-c", 'GIT_DIR=/nonexistent GIT_WORK_TREE=/nonexistent sh "$0"', LAND],
                           cwd=self.wt1, env=clean_environ(),
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertIn(b"LANDED", r.stdout, r.stdout + r.stderr)


class DevTargetTests(LandCase):
    target = "dev"

    def test_custom_target_lands_on_dev(self):
        main_before = self.origin_sha("main")
        self.commit(self.wt1, "one", "a.txt", "a\n")
        r = self.land(self.wt1)
        self.assertEqual(r.returncode, 0, r.out + r.err)
        self.assertRegex(r.out.splitlines()[-1], r"^LANDED [0-9a-f]+ -> origin/dev$")
        self.assertEqual(self.origin_sha("dev"), self.git(self.wt1, "rev-parse", "HEAD"))
        self.assertEqual(self.origin_sha("main"), main_before)

    def test_ff_follows_custom_target(self):
        self.commit(self.wt1, "one", "a.txt", "a\n")
        self.assertEqual(self.land(self.wt1).returncode, 0)
        r = self.ff(self.wt2)
        self.assertEqual(r.returncode, 0, r.out + r.err)
        self.assertTrue(os.path.exists(os.path.join(self.main, "a.txt")))


class FfTests(LandCase):
    def land_one(self):
        self.commit(self.wt1, "one", "a.txt", "a\n")
        self.assertEqual(self.land(self.wt1).returncode, 0)

    def test_ff_fast_forwards_clean_checkout(self):
        self.land_one()
        os.makedirs(os.path.join(self.main, ".claude", "worktrees"), exist_ok=True)
        self.write(self.main, "untracked.txt", "x\n")
        r = self.ff(self.wt2)  # from another worktree
        self.assertEqual(r.returncode, 0, r.out + r.err)
        self.assertRegex(r.out.splitlines()[-1], r"^FF [0-9a-f]+\.\.[0-9a-f]+$")
        self.assertEqual(self.git(self.main, "rev-parse", "HEAD"), self.origin_sha("main"))

    def test_ff_from_main_checkout(self):
        self.land_one()
        r = self.ff(self.main)
        self.assertEqual(r.returncode, 0, r.out + r.err)
        self.assertTrue(os.path.exists(os.path.join(self.main, "a.txt")))

    def test_ff_skips_on_wrong_branch(self):
        self.land_one()
        self.git(self.main, "checkout", "-q", "-b", "other")
        r = self.ff(self.wt1)
        self.assertNotEqual(r.returncode, 0)
        self.assertRegex(r.out.splitlines()[-1], r"^FF-SKIP .*other")
        self.assertEqual(self.git(self.main, "rev-parse", "--abbrev-ref", "HEAD"), "other")

    def test_ff_skips_on_tracked_changes(self):
        self.land_one()
        before = self.git(self.main, "rev-parse", "HEAD")
        self.write(self.main, "shared.txt", "local edit\n")
        r = self.ff(self.wt1)
        self.assertNotEqual(r.returncode, 0)
        self.assertRegex(r.out.splitlines()[-1], r"^FF-SKIP .*tracked changes")
        self.assertEqual(self.git(self.main, "rev-parse", "HEAD"), before)

    def test_ff_skips_on_divergence(self):
        self.land_one()
        self.commit(self.main, "local only", "local.txt", "l\n")
        before = self.git(self.main, "rev-parse", "HEAD")
        r = self.ff(self.wt1)
        self.assertNotEqual(r.returncode, 0)
        self.assertRegex(r.out.splitlines()[-1], r"^FF-SKIP ")
        self.assertEqual(self.git(self.main, "rev-parse", "HEAD"), before)


if __name__ == "__main__":
    unittest.main()

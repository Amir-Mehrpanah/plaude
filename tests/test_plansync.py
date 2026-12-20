import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import planlock  # noqa: E402
import plansync  # noqa: E402
import plantree  # noqa: E402


def plan(pid, status="backlog", parent=None):
    lines = ["---", "plan: " + pid, "project: t"]
    if parent:
        lines.append("parent: " + parent)
    lines += ["status: " + status, "title: " + pid, "---", "", "body", ""]
    return "\n".join(lines)


def git(cwd, *args):
    return subprocess.run(("git", "-C", cwd) + args, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, universal_newlines=True, check=True).stdout


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class ShareWithoutIdentity(unittest.TestCase):
    """`share` with no git identity says so instead of failing at the push with
    "src refspec HEAD does not match any"."""

    def test_missing_identity_is_reported(self):
        root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        remote = os.path.join(root, "remote.git")
        git(root, "init", "-q", "--bare", "-b", "main", remote)
        tree = os.path.join(root, "t")
        os.makedirs(tree)
        with open(os.path.join(tree, "t.md"), "w") as handle:
            handle.write(plan("t", "live"))
        home = os.path.join(root, "home")
        os.makedirs(home)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(HOME=home, GIT_CONFIG_NOSYSTEM="1")
        env.pop("XDG_CONFIG_HOME", None)
        with mock.patch.dict(os.environ, env, clear=True):
            git(tree, "init", "-q", "-b", "main")
            # no guessing a name from the host: the identity must come from config
            git(tree, "config", "user.useConfigOnly", "true")
            with self.assertRaises(ValueError) as caught:
                plansync.share(tree, remote)
            message = str(caught.exception)
            self.assertIn("user.name", message)
            self.assertNotIn("refspec", message)
            self.assertEqual(git(remote, "branch", "--list"), "")
            # the advice holds: with an identity set, sharing again goes through
            git(tree, "config", "user.name", "x")
            git(tree, "config", "user.email", "x@x")
            self.assertTrue(plansync.share(tree, remote).startswith("shared "))
        self.assertIn("main", git(remote, "branch", "--list"))

    def test_failed_push_leaves_no_remote(self):
        root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        remote = os.path.join(root, "remote.git")
        git(root, "init", "-q", "--bare", "-b", "main", remote)
        hook = os.path.join(remote, "hooks", "pre-receive")
        with open(hook, "w") as handle:
            handle.write("#!/bin/sh\nexit 1\n")
        os.chmod(hook, 0o755)
        tree = os.path.join(root, "t")
        os.makedirs(tree)
        with open(os.path.join(tree, "t.md"), "w") as handle:
            handle.write(plan("t", "live"))
        git(tree, "init", "-q", "-b", "main")
        git(tree, "config", "user.name", "x")
        git(tree, "config", "user.email", "x@x")
        with self.assertRaises(ValueError) as caught:
            plansync.share(tree, remote)
        self.assertIn("push failed", str(caught.exception))
        self.assertFalse(plansync.shared(tree))
        os.remove(hook)
        self.assertTrue(plansync.share(tree, remote).startswith("shared "))
        self.assertIn("main", git(remote, "branch", "--list"))


class Team(unittest.TestCase):
    """Two people: `a` shares the tree, `b` joins it; the remote is a bare repo."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.remote = os.path.join(self.root, "remote.git")
        git(self.root, "init", "-q", "--bare", "-b", "main", self.remote)
        self.a = os.path.join(self.root, "a", "t")
        os.makedirs(os.path.join(self.a, ".plaude"))
        with open(os.path.join(self.a, "t.md"), "w") as handle:
            handle.write(plan("t", "live"))
        with open(os.path.join(self.a, "t-one.md"), "w") as handle:
            handle.write(plan("t-one", "backlog", "t"))
        with open(os.path.join(self.a, ".plaude", "queue.json"), "w") as handle:
            handle.write("[]")
        self.env = dict(os.environ)
        os.environ.update(GIT_AUTHOR_NAME="x", GIT_COMMITTER_NAME="x",
                          GIT_AUTHOR_EMAIL="x@x", GIT_COMMITTER_EMAIL="x@x")
        # each person's identity is their clone's own config, not the env above
        for name in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
            os.environ.pop(name)
        self.assertIn("shared", plansync.share(self.a, self.remote))
        git(self.a, "config", "user.name", "ana")
        self.b = os.path.join(self.root, "b", "t")
        os.makedirs(os.path.dirname(self.b))
        self.assertIn("joined", plansync.join(self.remote, self.b))
        git(self.b, "config", "user.name", "bo")
        # writes push in the background; most tests sync by hand, in a set order
        self.spawn = mock.patch.object(plansync, "spawn")
        self.spawn.start()

    def tearDown(self):
        mock.patch.stopall()
        os.environ.clear()
        os.environ.update(self.env)
        for tree in (self.a, self.b):
            if os.path.isdir(tree):
                planlock.set_writable(tree, True)
        shutil.rmtree(self.root)

    def test_share_commits_plans_not_state(self):
        files = git(self.remote, "ls-tree", "--name-only", "main").split()
        self.assertEqual(sorted(files), [".gitignore", "t-one.md", "t.md"])
        self.assertTrue(plansync.shared(self.a) and plansync.shared(self.b))
        self.assertIn(".plaude/", read(os.path.join(self.b, ".gitignore")))

    def test_share_refuses_a_remote_with_history(self):
        other = os.path.join(self.root, "c")
        os.makedirs(other)
        with self.assertRaises(ValueError):
            plansync.share(other, self.remote)

    def test_status_change_pushes_and_the_other_pulls(self):
        plans = plantree.load(self.a)[0]
        plantree.set_status(plans, plans["t-one"], "done")
        self.assertEqual(plansync.sync(self.a), "pushed")
        self.assertIn("t-one backlog -> done", git(self.remote, "log", "-1", "--format=%s"))
        self.assertEqual(plansync.sync(self.b), "pulled")
        self.assertIn("status: done", read(os.path.join(self.b, "t-one.md")))

    def test_both_write_different_nodes(self):
        with open(os.path.join(self.a, "t-a.md"), "w") as handle:
            handle.write(plan("t-a", "backlog", "t"))
        with open(os.path.join(self.b, "t-b.md"), "w") as handle:
            handle.write(plan("t-b", "backlog", "t"))
        self.assertEqual(plansync.sync(self.a), "pushed")
        self.assertEqual(plansync.sync(self.b), "pushed")
        self.assertEqual(plansync.sync(self.a), "pulled")
        for tree in (self.a, self.b):
            self.assertTrue(os.path.exists(os.path.join(tree, "t-a.md")))
            self.assertTrue(os.path.exists(os.path.join(tree, "t-b.md")))

    def test_same_line_conflict_is_reported_and_kept(self):
        plantree.set_field(os.path.join(self.a, "t-one.md"), "note", "ana says x")
        plantree.set_field(os.path.join(self.b, "t-one.md"), "note", "bo says y")
        self.assertEqual(plansync.sync(self.a), "pushed")
        outcome = plansync.sync(self.b)
        self.assertTrue(outcome.startswith("conflict"), outcome)
        self.assertIn("t-one.md", outcome)
        self.assertIn("bo says y", read(os.path.join(self.b, "t-one.md")))
        self.assertIn("t-one.md", "\n".join(plansync.problems(self.b)))
        self.assertIn("plans: t-one", git(self.b, "log", "-1", "--format=%s"))

    def test_guarded_tree_pulls_through_the_lock(self):
        planlock.lock(self.b)
        plantree.set_field(os.path.join(self.a, "t.md"), "note", "from ana")
        self.assertEqual(plansync.sync(self.a), "pushed")
        self.assertEqual(plansync.sync(self.b), "pulled")
        self.assertIn("from ana", read(os.path.join(self.b, "t.md")))
        mode = stat.S_IMODE(os.stat(os.path.join(self.b, "t.md")).st_mode)
        self.assertFalse(mode & stat.S_IWUSR)
        self.assertEqual(planlock.problems(self.b), [])

    def test_a_write_pushes_in_the_background(self):
        self.spawn.stop()
        plantree.set_field(os.path.join(self.a, "t.md"), "note", "background")
        deadline = time.time() + 30
        while time.time() < deadline:
            if "background" in git(self.remote, "show", "main:t.md"):
                break
            time.sleep(0.3)
        self.assertIn("background", git(self.remote, "show", "main:t.md"))

    def test_claim_taken_warned_and_dropped(self):
        plans = plantree.load(self.a)[0]
        plantree.set_status(plans, plans["t-one"], "live")
        self.assertIn("claim: ana", read(os.path.join(self.a, "t-one.md")))
        plansync.sync(self.a)
        plansync.sync(self.b)
        theirs = plantree.load(self.b)[0]["t-one"]
        self.assertIn("ana is working on t-one", plantree.claim_warning(theirs))
        self.assertIsNone(plantree.claim_warning(plantree.load(self.a)[0]["t-one"]))
        plans = plantree.load(self.a)[0]
        plantree.set_status(plans, plans["t-one"], "done")
        self.assertNotIn("claim:", read(os.path.join(self.a, "t-one.md")))
        self.assertEqual(plantree.check(*plantree.load(self.a), []), [])

    def test_unshared_tree_takes_no_claim(self):
        plain = os.path.join(self.root, "plain")
        os.makedirs(plain)
        with open(os.path.join(plain, "t.md"), "w") as handle:
            handle.write(plan("t", "backlog"))
        plans = plantree.load(plain)[0]
        plantree.set_status(plans, plans["t"], "live")
        self.assertNotIn("claim:", read(os.path.join(plain, "t.md")))
        self.assertEqual(plansync.sync(plain)[:10], "not shared")


if __name__ == "__main__":
    unittest.main()

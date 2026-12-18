"""The live-checkout guard install.sh puts into a throwaway clone at <config>/tools:
rebase refused there and allowed in a linked worktree, non-fast-forward merges
refused there only, a warning when a checkout leaves main, and a hook file that is
not plaude's left alone. No real repo or HOME is touched."""
import os
import shutil
import subprocess
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(cwd, *args, check=True):
    done = subprocess.run(["git", "-C", cwd] + list(args), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True,
                          env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"))
    if check and done.returncode:
        raise AssertionError("git {}: {}".format(" ".join(args), done.stderr))
    return done


class LiveGuard(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        self.config = os.path.join(self.home, "cfg")
        self.live = os.path.join(self.config, "tools")
        shutil.copytree(TOOLS, self.live, symlinks=True, ignore=shutil.ignore_patterns(
            ".git", "__pycache__", "node_modules", ".claude"))
        git(self.live, "init", "-q", "-b", "main")
        git(self.live, "add", "-A")
        git(self.live, "commit", "-qm", "base")
        git(self.live, "switch", "-qc", "side")
        with open(os.path.join(self.live, "side.txt"), "w") as handle:
            handle.write("side\n")
        git(self.live, "add", "side.txt")
        git(self.live, "commit", "-qm", "side")
        git(self.live, "switch", "-q", "main")
        with open(os.path.join(self.live, "main.txt"), "w") as handle:
            handle.write("main\n")
        git(self.live, "add", "main.txt")
        git(self.live, "commit", "-qm", "main")

    def install(self):
        env = dict(os.environ, HOME=self.home, CLAUDE_CONFIG_DIR=self.config,
                   PLAUDE_TOOLS=self.live)
        return subprocess.run(["sh", os.path.join(self.live, "install.sh")], env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True,
                              cwd=self.home).stdout

    def test_guard(self):
        out = self.install()
        self.assertIn("installed", out)
        self.assertIn("merge.ff=only", out)
        again = self.install()
        self.assertNotIn("installed      ", again)
        # rebase and pull --rebase refused in the live checkout
        refused = git(self.live, "rebase", "side", check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("worktree add", refused.stderr)
        self.assertEqual(git(self.live, "symbolic-ref", "HEAD").stdout.strip(), "refs/heads/main")
        pulled = git(self.live, "pull", "-q", "--rebase", ".", "side", check=False)
        self.assertIn("worktree add", pulled.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.live, "side.txt")))
        for n in range(3):
            git(self.live, "commit", "-q", "--allow-empty", "-m", "c{}".format(n))
        bisect = git(self.live, "bisect", "start", "main", "main~3", check=False)
        self.assertIn("off main", bisect.stderr)
        git(self.live, "bisect", "reset")
        # a non-fast-forward merge refused; a fast-forward one is fine
        merge = git(self.live, "merge", "--no-edit", "side", check=False)
        self.assertNotEqual(merge.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.live, "side.txt")))
        # in a linked worktree rebase and merge both work
        tree = os.path.join(self.home, "wt")
        git(self.live, "worktree", "add", "-q", tree, "-b", "work", "side")
        git(tree, "rebase", "main")
        git(self.live, "merge", "--ff-only", "work")
        self.assertTrue(os.path.exists(os.path.join(self.live, "side.txt")))
        git(tree, "switch", "-q", "--detach")
        git(tree, "merge", "--no-edit", "-q", "side")
        # a checkout off main warns, back on main is quiet
        off = git(self.live, "checkout", "-q", "side")
        self.assertIn("off main", off.stderr)
        back = git(self.live, "checkout", "-q", "main")
        self.assertEqual(back.stderr, "")

    def test_foreign_hook_kept(self):
        hooks = os.path.join(self.live, ".git", "hooks")
        with open(os.path.join(hooks, "pre-rebase"), "w") as handle:
            handle.write("#!/bin/sh\nexit 0\n")
        out = self.install()
        self.assertIn("not plaude's guard", out)
        with open(os.path.join(hooks, "pre-rebase")) as handle:
            self.assertEqual(handle.read(), "#!/bin/sh\nexit 0\n")

    def test_not_installed_outside_the_live_checkout(self):
        # the unit tests run install.sh on a checkout that is not <config>/tools
        other = os.path.join(self.home, "elsewhere")
        os.makedirs(other)
        env = dict(os.environ, HOME=other, CLAUDE_CONFIG_DIR=os.path.join(other, "cfg"),
                   PLAUDE_TOOLS=self.live)
        subprocess.run(["sh", os.path.join(self.live, "install.sh")], env=env,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, cwd=other)
        self.assertFalse(os.path.exists(os.path.join(self.live, ".git", "hooks", "pre-rebase")))


if __name__ == "__main__":
    unittest.main()

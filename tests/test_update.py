"""`plaude --update [beta | beta-<n>]`, answered by bin/plaude-shim before it looks for a Python.

Each test makes a throwaway bare "origin" with `main`, a base branch that betas grow from, and
betas, and clones it as the tools checkout. The checkout's install.sh is a stub that logs the
commit it ran on, and fails when the checkout holds a file named `broken`. The shim runs with a
PATH that holds no Python."""
import os
import shutil
import subprocess
import tempfile
import unittest
import hermetic  # noqa: F401
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIM = os.path.join(TOOLS, "bin", "plaude-shim")
GIT = shutil.which("git")

INSTALL = """#!/bin/sh
git -C "$(dirname "$0")" rev-parse HEAD >> "$PLAUDE_TEST_INSTALL_LOG"
[ -e "$(dirname "$0")/broken" ] && { echo 'stub install failed' >&2; exit 1; }
exit 0
"""


class Update(unittest.TestCase):

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.links = os.path.join(self.tmp, "links")
        os.mkdir(self.links)
        os.symlink(SHIM, os.path.join(self.links, "plaude"))
        # What the shim and the stub may use, and no python.
        self.path = os.path.join(self.tmp, "path")
        os.mkdir(self.path)
        for name in ("bash", "sh", "readlink", "git", "cut", "tr", "head", "grep", "sort",
                     "dirname", "cat"):
            if shutil.which(name):
                os.symlink(shutil.which(name), os.path.join(self.path, name))
        self.log = os.path.join(self.tmp, "install.log")
        # origin: main, a base branch the betas grow from, beta-7 and beta-12.
        self.origin = os.path.join(self.tmp, "origin.git")
        self.git("init", "-q", "--bare", "-b", "main", self.origin, cwd=self.tmp)
        self.work = os.path.join(self.tmp, "work")
        self.git("clone", "-q", self.origin, self.work, cwd=self.tmp)
        self.commit("plantui.py", "raise SystemExit('the TUI must not start')\n", "first")
        self.commit("install.sh", INSTALL, "the installer", mode=0o755)
        self.git("push", "-q", "origin", "main")
        self.tools = os.path.join(self.tmp, "tools")
        self.git("clone", "-q", self.origin, self.tools, cwd=self.tmp)

    # -- helpers --

    def git(self, *args, cwd=None):
        return subprocess.run([GIT, *args], cwd=cwd or self.work, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                              check=True).stdout.strip()

    def commit(self, name, text, subject, mode=None):
        path = os.path.join(self.work, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        if mode:
            os.chmod(path, mode)
        self.git("add", name)
        self.git("commit", "-q", "-m", subject)
        return self.git("rev-parse", "HEAD")

    def publish(self, name, text, subject, branch="main"):
        self.git("checkout", "-q", branch)
        sha = self.commit(name, text, subject)
        self.git("push", "-q", "origin", branch)
        return sha

    def make_betas(self):
        self.git("checkout", "-q", "-b", "base", "main")
        self.commit("base.txt", "base\n", "work on the base branch")
        self.git("push", "-q", "origin", "base")
        self.git("checkout", "-q", "-b", "beta-7", "base")
        self.commit("tree.txt", "fast\n", "Try a faster tree view")
        self.git("merge", "-q", "--no-ff", "-m", "Merge base", "base")
        self.commit("tree.txt", "faster\n", "fix a test")
        self.git("push", "-q", "origin", "beta-7")
        self.git("checkout", "-q", "-b", "beta-12", "main")
        self.commit("long.txt", "x\n", "A beta with a subject long enough that the list has to cut it short at "
                                        "the end of the line")
        self.git("push", "-q", "origin", "beta-12")
        self.git("checkout", "-q", "main")
        return self.git("rev-parse", "beta-7")

    def run_shim(self, *args, path=None):
        env = {k: v for k, v in os.environ.items() if k not in ("PLAUDE_PYTHON",)}
        env.update(PLAUDE_TOOLS=self.tools, PATH=path or self.path,
                   PLAUDE_TEST_INSTALL_LOG=self.log)
        return subprocess.run([shutil.which("bash"), os.path.join(self.links, "plaude"), *args],
                              env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, timeout=60)

    def state(self):
        """HEAD, the branch, the tracked changes and the recorded beta of the tools checkout."""
        def out(*args):
            result = subprocess.run([GIT, "-C", self.tools, *args], stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, text=True)
            return result.stdout.strip()
        return (out("rev-parse", "HEAD"), out("symbolic-ref", "-q", "HEAD"),
                out("status", "--porcelain", "--untracked-files=no"),
                out("config", "--get", "plaude.beta"))

    def installs(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as handle:
            return handle.read().split()

    def short(self, sha):
        return self.git("log", "-1", "--format=%h %cs", sha)

    def assertRefused(self, *args, says, status=1):
        before = self.state()
        result = self.run_shim("--update", *args)
        self.assertEqual(result.returncode, status, result.stderr)
        self.assertEqual(result.stdout, "")
        lines = result.stderr.splitlines()
        self.assertEqual(len(lines), 1, result.stderr)
        self.assertTrue(lines[0].startswith("plaude --update: "), lines[0])
        self.assertIn(says, lines[0])
        self.assertEqual(self.state(), before)
        self.assertEqual(self.installs(), [])
        return lines[0]

    # -- stable --

    def test_already_up_to_date(self):
        head = self.git("rev-parse", "HEAD")
        result = self.run_shim("--update")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout, "plaude is already up to date (%s).\n" % self.short(head))
        self.assertEqual(self.installs(), [])

    def test_an_update_installs_and_says_what_changed(self):
        old = self.git("rev-parse", "HEAD")
        self.publish("a.txt", "a\n", "Add the first thing")
        new = self.publish("b.txt", "b\n", "Add the second thing")
        result = self.run_shim("--update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("plaude updated: %s -> %s\n" % (self.short(old), self.short(new)), result.stdout)
        self.assertIn("New here (2):", result.stdout)
        self.assertIn("Add the first thing", result.stdout)
        self.assertIn("Add the second thing", result.stdout)
        self.assertEqual(self.state(), (new, "refs/heads/main", "", ""))
        self.assertEqual(self.installs(), [new])

    def test_a_missing_local_main_is_made_from_origin(self):
        new = self.publish("a.txt", "a\n", "Add a thing")
        subprocess.run([GIT, "-C", self.tools, "switch", "-q", "--detach"], check=True)
        subprocess.run([GIT, "-C", self.tools, "branch", "-q", "-D", "main"], check=True)
        result = self.run_shim("--update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.state(), (new, "refs/heads/main", "", ""))

    # -- betas --

    def test_beta_lists_each_beta_with_what_it_does(self):
        self.make_betas()
        before = self.state()
        result = self.run_shim("--update", "beta")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        lines = result.stdout.splitlines()
        self.assertIn("plaude --update beta-<number>", lines[0])
        self.assertEqual(lines[1].split(None, 1), ["beta-7", "Try a faster tree view"])
        name, about = lines[2].split(None, 1)
        self.assertEqual(name, "beta-12")
        self.assertTrue(about.startswith("A beta with a subject long enough"), about)
        self.assertTrue(about.endswith("…") and len(about) == 72, about)
        self.assertEqual(len(lines), 3)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.installs(), [])

    def test_beta_with_no_betas_says_so(self):
        result = self.run_shim("--update", "beta")
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, "No betas on origin to try.\n", ""))

    def test_a_beta_and_back_to_stable(self):
        beta = self.make_betas()
        main = self.git("rev-parse", "main")
        result = self.run_shim("--update", "beta-7")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("-> %s beta-7\n" % self.short(beta), result.stdout)
        self.assertIn("Try a faster tree view", result.stdout)
        self.assertIn("plaude --update goes back to stable", result.stdout)
        self.assertEqual(self.state(), (beta, "", "", "beta-7"))
        version = self.run_shim("--version")
        self.assertEqual(version.stdout, "plaude %s beta-7\n" % self.short(beta))

        result = self.run_shim("--update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("plaude updated: %s beta-7 -> %s\n" % (self.short(beta), self.short(main)),
                      result.stdout)
        self.assertNotIn("back to stable", result.stdout)
        self.assertEqual(self.state(), (main, "refs/heads/main", "", ""))
        self.assertEqual(self.run_shim("--version").stdout, "plaude %s\n" % self.short(main))
        self.assertEqual(self.installs(), [beta, main])

    def test_a_beta_switched_off_by_hand_is_not_named(self):
        beta = self.make_betas()
        self.assertEqual(self.run_shim("--update", "beta-7").returncode, 0)
        subprocess.run([GIT, "-C", self.tools, "switch", "-q", "main"], check=True,
                       stderr=subprocess.DEVNULL)
        self.assertNotIn("beta-7", self.run_shim("--version").stdout)
        self.assertNotEqual(beta, self.state()[0])

    # -- refusals: one line, exit 1, the checkout as it was --

    def test_refuses_without_git(self):
        os.remove(os.path.join(self.path, "git"))
        self.assertRefused(says="git is not installed")

    def test_refuses_a_folder_that_is_not_its_own_checkout(self):
        shutil.rmtree(os.path.join(self.tools, ".git"))
        self.assertRefused(says="not a git checkout")

    def test_refuses_local_changes_and_names_them(self):
        self.publish("a.txt", "a\n", "Add a thing")
        with open(os.path.join(self.tools, "plantui.py"), "a", encoding="utf-8") as handle:
            handle.write("# mine\n")
        line = self.assertRefused(says="local changes")
        self.assertIn("plantui.py", line)
        with open(os.path.join(self.tools, "plantui.py"), encoding="utf-8") as handle:
            self.assertTrue(handle.read().endswith("# mine\n"))

    def test_refuses_a_local_main_ahead_of_origin(self):
        self.publish("a.txt", "a\n", "Add a thing")
        with open(os.path.join(self.tools, "mine.txt"), "w", encoding="utf-8") as handle:
            handle.write("mine\n")
        subprocess.run([GIT, "-C", self.tools, "add", "mine.txt"], check=True)
        subprocess.run([GIT, "-C", self.tools, "commit", "-q", "-m", "mine"], check=True)
        self.assertRefused(says="cannot fast-forward")

    def test_refuses_when_the_fetch_fails(self):
        os.rename(self.origin, self.origin + ".gone")
        self.assertRefused(says="cannot fetch main from origin")
        self.assertRefused("beta", says="cannot fetch from origin")

    def test_refuses_a_beta_that_is_not_there(self):
        self.make_betas()
        self.assertRefused("beta-99", says="there is no beta-99 on origin")

    def test_refuses_a_malformed_name(self):
        for name in ("beta-x", "beta-0", "beta-7x", "main", "--force"):
            with self.subTest(name=name):
                self.assertRefused(name, says="no such beta name: " + name)

    def test_refuses_more_arguments(self):
        self.assertRefused("beta-7", "beta-12", says="usage", status=2)

    def test_untracked_file_in_the_way_leaves_it_as_it_was(self):
        self.make_betas()
        with open(os.path.join(self.tools, "tree.txt"), "w", encoding="utf-8") as handle:
            handle.write("mine\n")
        self.assertRefused("beta-7", says="cannot check out beta-7")

    # -- a failing install goes back --

    def test_a_failing_install_goes_back_and_reinstalls_the_old(self):
        old = self.git("rev-parse", "HEAD")
        new = self.publish("broken", "x\n", "Break the installer")
        result = self.run_shim("--update")
        self.assertEqual(result.returncode, 1)
        self.assertIn("plaude --update: install.sh failed on %s; back on %s"
                      % (new[:len(self.short(new).split()[0])], self.short(old)), result.stderr)
        self.assertEqual(self.state(), (old, "refs/heads/main", "", ""))
        self.assertEqual(self.installs(), [new, old])

    def test_a_failing_beta_install_goes_back_to_stable(self):
        self.make_betas()
        old = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "beta-7")
        beta = self.commit("broken", "x\n", "Break the installer")
        self.git("push", "-q", "origin", "beta-7")
        result = self.run_shim("--update", "beta-7")
        self.assertEqual(result.returncode, 1)
        self.assertIn("install.sh failed", result.stderr)
        self.assertEqual(self.state(), (old, "refs/heads/main", "", ""))
        self.assertEqual(self.installs(), [beta, old])


if __name__ == "__main__":
    unittest.main()

"""A session fenced by PLANS_DIR reads its own project only, enforced in code:
`--plans-dir` or `--project` reaching outside the fence is refused, and `--project`
limits `check` and the tree to that project in any session."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLANS = os.path.join(TOOLS, "plantree.py")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def plan(pid, project, parent=None):
    return "---\nplan: {}\nproject: {}\n{}status: live\ncwd: /\n---\n".format(
        pid, project, "parent: {}\n".format(parent) if parent else "")


class Base(unittest.TestCase):
    CONFIG = "cfg"

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        self.config = os.path.join(self.home, self.CONFIG)
        self.root = os.path.join(self.config, "plans")
        self.demo = os.path.join(self.root, "demo")
        self.other = os.path.join(self.root, "other")
        write(os.path.join(self.demo, "a.md"), plan("a", "demo"))
        write(os.path.join(self.demo, "b.md"), plan("b", "demo", "a"))
        write(os.path.join(self.other, "x.md"), plan("x", "other", "ghost-parent"))

    def run_plans(self, *argv, fence=None, script=PLANS):
        env = dict(os.environ, HOME=self.home, CLAUDE_CONFIG_DIR=self.config)
        env.pop("PLANS_DIR", None)
        if fence:
            env["PLANS_DIR"] = fence
        r = subprocess.run([sys.executable, script] + list(argv), env=env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, cwd=self.home)
        return r.returncode, r.stdout + r.stderr


class Fenced(Base):
    def test_plans_dir_above_fence_refused(self):
        code, out = self.run_plans("--plans-dir", self.root, "--project", "demo", "check",
                                   fence=self.demo)
        self.assertEqual(code, 2, out)
        self.assertIn("outside", out)
        self.assertNotIn("ghost-parent", out)

    def test_plans_dir_dotdot_and_symlink_refused(self):
        code, out = self.run_plans("--plans-dir", os.path.join(self.demo, "..", "other"),
                                   "check", fence=self.demo)
        self.assertEqual(code, 2, out)
        link = os.path.join(self.home, "link")
        os.symlink(self.other, link)
        code, out = self.run_plans("--plans-dir=" + link, "tree", fence=self.demo)
        self.assertEqual(code, 2, out)
        self.assertNotIn("ghost-parent", out)

    def test_project_of_another_project_refused(self):
        for project in ("other", "../other", ".."):
            code, out = self.run_plans("--project", project, "check", fence=self.demo)
            self.assertEqual(code, 2, (project, out))
            self.assertNotIn("ghost-parent", out)

    def test_own_project_and_bare_check_pass(self):
        self.assertEqual(self.run_plans("--project", "demo", "check", fence=self.demo),
                         (0, "plan tree is consistent\n"))
        self.assertEqual(self.run_plans("check", fence=self.demo),
                         (0, "plan tree is consistent\n"))
        code, out = self.run_plans("--plans-dir", self.demo, "path", "a", fence=self.demo)
        self.assertEqual((code, out.strip()), (0, os.path.join(self.demo, "a.md")))

    def test_dispatched_words_refused(self):
        for argv in (["--plans-dir", self.root, "round", "table", "a"],
                     ["round", "table", "a", "--plans-dir", self.root],
                     ["brief", "--plans-dir", self.root],
                     ["repo", "--plans-dir", self.root],
                     ["init", "--print", "--plans-dir", self.root],
                     ["--plans-dir", self.root, "probe", "scope"],
                     ["--plans-dir", self.root, "tui"],
                     ["--project", "other", "tree"]):
            code, out = self.run_plans(*argv, fence=self.demo)
            self.assertEqual(code, 2, (argv, out))
            self.assertIn("fence", out, argv)

    def test_path_cannot_reach_another_project(self):
        code, out = self.run_plans("path", "x", fence=self.demo)
        self.assertNotEqual(code, 0)
        self.assertNotIn(self.other, out)

    def test_plaude_refuses_outside_fence(self):
        script = os.path.join(TOOLS, "plantui.py")
        for argv in (["-l"], ["other"], ["--plans-dir", self.root]):
            code, out = self.run_plans(*argv, fence=self.demo, script=script)
            self.assertEqual(code, 2, (argv, out))
            self.assertNotIn("other/", out.replace(self.demo, ""))

    def test_gate_outside_fence_is_quiet_and_runs_nothing(self):
        marker = os.path.join(self.home, "ran")
        write(os.path.join(self.other, "g.md"),
              "---\nplan: g\nproject: other\nstatus: live\n"
              "cwd: {}\ncheck:\n  - 'Stop touch {}; echo leaked-output; exit 1'\n---\n"
              .format(self.home, marker))
        # unfenced, the same gate runs the check and blocks: the test can fail
        code, out = self.run_plans("gate", "Stop", "--plans-dir", self.other)
        self.assertNotEqual(code, 0, out)
        self.assertTrue(os.path.exists(marker))
        os.remove(marker)
        for tree in (self.other, self.root):
            code, out = self.run_plans("gate", "Stop", "--plans-dir", tree, fence=self.demo)
            self.assertEqual((code, out), (0, ""), tree)
        self.assertFalse(os.path.exists(marker))

    def test_gate_inside_fence_still_gates(self):
        code, out = self.run_plans("gate", "Stop", "--plans-dir", self.demo, fence=self.demo)
        self.assertEqual(code, 0, out)
        code, out = self.run_plans("gate", "NoSuchEvent", "--plans-dir", self.demo,
                                   fence=self.demo)
        self.assertEqual(code, 2, out)

    def test_symlink_inside_fence_out_of_it_skipped(self):
        os.symlink(os.path.join(self.other, "x.md"), os.path.join(self.demo, "link.md"))
        os.symlink(self.other, os.path.join(self.demo, "sub"))
        code, out = self.run_plans("check", fence=self.demo)
        self.assertEqual((code, out), (0, "plan tree is consistent\n"))
        code, out = self.run_plans("--color", "never", fence=self.demo)
        self.assertNotIn("ghost-parent", out)
        self.assertNotIn(" x", out)

    def test_parent_in_another_project_is_a_note_not_drift(self):
        # alpha's plan hangs under a plan of another project; the fenced session
        # cannot (and must not) look there, so it says so instead of "unknown parent"
        write(os.path.join(self.demo, "c.md"), plan("c", "demo", "x"))
        code, out = self.run_plans("check", fence=self.demo)
        self.assertEqual(code, 0, out)
        self.assertIn("parent outside this project: c.md -> x", out)
        self.assertNotIn("unknown parent", out)
        code, out = self.run_plans("--color", "never", fence=self.demo)
        self.assertEqual(code, 0, out)
        self.assertIn("parent outside this project: c.md -> x", out)
        self.assertNotIn("drift:", out)
        # unfenced, the whole tree still knows the parent
        code, out = self.run_plans("--plans-dir", self.root, "check")
        self.assertNotIn("c.md", out)


class NameRequired(Base):
    """Opening the TUI takes a project: without one nothing is opened, made or logged."""
    ASK = "plaude needs a project name: plaude <name>\n"

    def setUp(self):
        super().setUp()
        self.calls = os.path.join(self.home, "tmux-calls")
        stub = os.path.join(self.home, "tmux")
        write(stub, '#!/bin/sh\necho "$*" >> "{}"\nexit 1\n'.format(self.calls))
        os.chmod(stub, 0o755)
        patch = mock.patch.dict(os.environ, PLAUDE_TMUX=stub)
        patch.start()
        self.addCleanup(patch.stop)

    def everything(self):
        return sorted(os.path.join(at, name) for at, dirs, files in os.walk(self.home)
                      for name in dirs + files)

    def bare(self, want, fence=None):
        before = self.everything()
        for script, argv in (("plantui.py", []), ("plantui.py", [""]), ("plantree.py", ["tui"])):
            with self.subTest(script=script, argv=argv):
                self.assertEqual(self.run_plans(*argv, fence=fence,
                                                script=os.path.join(TOOLS, script)), (2, want))
                self.assertEqual(self.everything(), before)

    def test_unfenced_lists_the_projects(self):
        self.bare(self.ASK + "projects: demo, other\nto start one: plaude -n <name>\n")

    def test_fenced_names_no_project(self):
        self.bare(self.ASK, fence=self.demo)

    def test_no_projects(self):
        want = self.ASK + "no projects yet\nto start one: plaude -n <name>\n"
        shutil.rmtree(self.demo)
        shutil.rmtree(self.other)
        self.bare(want)
        os.rmdir(self.root)
        self.bare(want)

    def test_a_named_project_goes_on_to_tmux(self):
        for script, argv, fence in (
                ("plantui.py", ["demo"], None), ("plantui.py", ["demo"], self.demo),
                ("plantui.py", ["--project", "demo"], None),
                ("plantui.py", ["--plans-dir", self.root], None),
                ("plantui.py", ["-n", "fresh"], None),
                ("plantree.py", ["tui", "--project", "demo"], None),
                ("plantree.py", ["tui", "--plans-dir", self.demo], self.demo)):
            with self.subTest(script=script, argv=argv, fence=fence):
                _code, out = self.run_plans(*argv, fence=fence, script=os.path.join(TOOLS, script))
                self.assertNotIn("needs a project name", out)
                self.assertTrue(os.path.exists(self.calls), out)
                os.remove(self.calls)

    def test_the_tmux_callbacks_need_no_name(self):
        script = os.path.join(TOOLS, "plantui.py")
        for argv, want in ((["--kill-plaude-queue-check", "--session", "plaude"], 1),
                           (["--session-ended", "--session", "plan-a"], 0),
                           (["--key", "Left", "--pane", "%0", "--client", "/dev/null"], 0)):
            code, out = self.run_plans(*argv, script=script)
            self.assertNotIn("needs a project name", out)
            self.assertEqual(code, want, (argv, out))


class Unfenced(Base):
    def test_whole_tree_still_readable(self):
        code, out = self.run_plans("--plans-dir", self.root, "check")
        self.assertEqual(code, 1, out)
        self.assertIn("unknown parent: x.md -> ghost-parent", out)

    def test_project_limits_check(self):
        self.assertEqual(self.run_plans("--plans-dir", self.root, "--project", "demo", "check"),
                         (0, "plan tree is consistent\n"))
        code, out = self.run_plans("--plans-dir", self.root, "--project", "other", "check")
        self.assertEqual(code, 1)
        self.assertIn("ghost-parent", out)

    def test_project_limits_tree_drift(self):
        code, out = self.run_plans("--plans-dir", self.root, "--project", "demo",
                                   "--color", "never")
        self.assertEqual(code, 0, out)
        self.assertIn("demo", out)
        self.assertNotIn("ghost-parent", out)
        self.assertNotIn("other", out)

    def test_project_parent_in_another_project_is_not_drift(self):
        flat = os.path.join(self.home, "flat")
        write(os.path.join(flat, "r.md"), plan("r", "x"))
        write(os.path.join(flat, "c.md"), plan("c", "y", "r"))
        self.assertEqual(self.run_plans("--plans-dir", flat, "check"),
                         (0, "plan tree is consistent\n"))
        self.assertEqual(self.run_plans("--plans-dir", flat, "--project", "y", "check"),
                         (0, "plan tree is consistent\n"))
        code, out = self.run_plans("--plans-dir", flat, "--project", "y", "--color", "never")
        self.assertEqual(code, 0, out)
        self.assertNotIn("unknown parent", out)
        write(os.path.join(flat, "d.md"), plan("d", "y", "nowhere"))
        code, out = self.run_plans("--plans-dir", flat, "--project", "y", "check")
        self.assertEqual(code, 1, out)
        self.assertIn("unknown parent: d.md -> nowhere", out)
        self.assertNotIn("c.md", out)


class AncestorFence(Base):
    """A child cannot lift the fence: plans also takes it from the processes it
    runs under (/proc/<pid>/environ), which a child cannot change. Each command
    runs inside a `sh` started with PLANS_DIR=demo, so the sh is the ancestor.

    When the suite itself runs in a fenced session, that session's fence is an
    ancestor too, and one spelled with a literal $HOME resolves into this test's
    HOME. plans falls back to the longest ancestor fence, so the long directory
    name here makes that always the test's own."""
    CONFIG = "cfg-" + "x" * 200

    def under_fence(self, inner, script=PLANS):
        env = dict(os.environ, HOME=self.home, CLAUDE_CONFIG_DIR=self.config,
                   PLANS_DIR=self.demo)
        line = inner.replace("@P", sys.executable + " " + script) + "; exit $?"
        r = subprocess.run(["sh", "-c", line], env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, cwd=self.home)
        return r.returncode, r.stdout + r.stderr

    @unittest.skipUnless(os.path.isdir("/proc/self"), "ancestor fence needs /proc")
    def test_lifts_fail(self):
        for inner in ("env -u PLANS_DIR @P --plans-dir {o} check",
                      "unset PLANS_DIR; @P --plans-dir {o} check",
                      "PLANS_DIR= @P --project other check",
                      "env -i HOME={h} @P --plans-dir {o} check",
                      "env PLANS_DIR={r} @P --plans-dir {o} check",
                      "env -u PLANS_DIR HOME=/ @P --plans-dir {r} check"):
            cmd = inner.format(o=self.other, r=self.root, h=self.home)
            code, out = self.under_fence(cmd)
            self.assertEqual(code, 2, (cmd, out))
        for inner in ("env -u PLANS_DIR @P", "env PLANS_DIR={r} @P",
                      "env -u PLANS_DIR @P check"):
            cmd = inner.format(r=self.root)
            code, out = self.under_fence(cmd)
            self.assertNotIn("other", out, cmd)
        code, out = self.under_fence("env -u PLANS_DIR @P",)
        self.assertIn("demo", out)
        script = os.path.join(TOOLS, "plantui.py")
        code, out = self.under_fence("env -u PLANS_DIR @P -l", script=script)
        self.assertEqual(code, 2, out)

    @unittest.skipUnless(os.path.isdir("/proc/self"), "ancestor fence needs /proc")
    def test_local_fence_may_narrow_and_trees_elsewhere_stay_usable(self):
        inner = os.path.join(self.demo, "inner")
        write(os.path.join(inner, "i.md"), plan("i", "demo"))
        code, out = self.under_fence("env PLANS_DIR={} @P --plans-dir {} check"
                                     .format(inner, self.demo))
        self.assertEqual(code, 2, out)
        # a tree outside the fence's plans root (a test suite's temporary HOME)
        # is no other project's: usable, but a symlink from it into one is skipped
        scratch = os.path.join(self.home, "elsewhere")
        tree = os.path.join(scratch, "cfg", "plans")
        write(os.path.join(tree, "s.md"), plan("s", "scratch"))
        os.symlink(self.other, os.path.join(tree, "sneak"))
        code, out = self.under_fence("env -u PLANS_DIR HOME={0} CLAUDE_CONFIG_DIR={0}/cfg "
                                     "@P check".format(scratch))
        self.assertNotEqual(code, 2, out)
        code, out = self.under_fence("env -u PLANS_DIR HOME={0} CLAUDE_CONFIG_DIR={0}/cfg "
                                     "@P".format(scratch))
        self.assertIn("scratch", out)
        self.assertNotIn("other", out)
        code, out = self.under_fence("env -u PLANS_DIR HOME={0} CLAUDE_CONFIG_DIR={0}/cfg "
                                     "@P --plans-dir {1}".format(scratch, self.root))
        self.assertEqual(code, 2, out)

if __name__ == "__main__":
    unittest.main()

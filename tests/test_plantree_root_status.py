"""Tests for `plantree.root_status_problems`, its use by `check`, and the refusal
in `set_status` (the `f` key's write). Each test builds a temp plans tree.

    python3 -m unittest discover -s ~/.claude/tools/tests
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantree  # noqa: E402


class RootStatus(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        os.mkdir(os.path.join(self.dir, "p"))

    def plan(self, name, status, parent=None, **extra):
        lines = ["plan: " + name, "project: p", "status: " + status]
        if parent:
            lines.append("parent: " + parent)
        lines += ["{}: {}".format(k, v) for k, v in extra.items()]
        with open(os.path.join(self.dir, "p", name + ".md"), "w") as handle:
            handle.write("---\n" + "\n".join(lines) + "\n---\n\nbody\n")

    def load(self):
        return plantree.load(self.dir)

    def problems(self):
        return plantree.root_status_problems(self.load()[0])

    def test_each_unfinished_status_under_backlog_root_is_reported(self):
        self.plan("r", "backlog")
        for name, status in (("a", "live"), ("b", "trial"), ("c", "backlog")):
            self.plan(name, status, "r")
        (line,) = self.problems()
        self.assertIn("root backlog", line)
        for name in ("a (live)", "b (trial)", "c (backlog)"):
            self.assertIn(name, line)

    def test_done_root_over_live_grandchild(self):
        self.plan("r", "done")
        self.plan("a", "done", "r")
        self.plan("g", "live", "a")
        (line,) = self.problems()
        self.assertIn("root done", line)
        self.assertIn("g (live)", line)

    def test_finished_descendants_are_clean(self):
        self.plan("r", "done")
        for name, status in (("a", "done"), ("b", "stale"), ("c", "draft")):
            self.plan(name, status, "r")
        self.assertEqual(self.problems(), [])

    def test_live_root_over_backlog_child_is_clean(self):
        self.plan("r", "live")
        self.plan("a", "backlog", "r")
        self.assertEqual(self.problems(), [])

    def test_inner_backlog_node_is_not_covered(self):
        self.plan("r", "live")
        self.plan("m", "backlog", "r")
        self.plan("a", "live", "m")
        self.assertEqual(self.problems(), [])

    def test_progress_record_is_not_a_descendant(self):
        self.plan("r", "done")
        self.plan("rec", "live", progress_for="r")
        self.assertEqual(self.problems(), [])

    def test_check_exits_1_on_breaking_tree(self):
        self.plan("r", "done")
        self.plan("a", "live", "r")
        run = subprocess.run(
            [sys.executable, os.path.join(TOOLS, "plantree.py"), "check",
             "--plans-dir", self.dir],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True)
        self.assertEqual(run.returncode, 1)
        self.assertIn("root done above unfinished work", run.stdout)

    def status_of(self, name):
        return plantree.parse_frontmatter(
            os.path.join(self.dir, "p", name + ".md"))["status"]

    def test_set_status_refuses_root_done_over_live_child(self):
        self.plan("r", "live")
        self.plan("a", "live", "r")
        plans = self.load()[0]
        with self.assertRaises(ValueError) as caught:
            plantree.set_status(plans, plans["r"], "done")
        text = str(caught.exception)
        self.assertIn("r.md", text)
        self.assertIn("a (live)", text)
        self.assertIn("root done", text)
        self.assertEqual(self.status_of("r"), "live")

    def test_set_status_refuses_child_live_under_done_root(self):
        self.plan("r", "done")
        self.plan("a", "done", "r")
        plans = self.load()[0]
        with self.assertRaises(ValueError) as caught:
            plantree.set_status(plans, plans["a"], "live")
        self.assertIn("a (live)", str(caught.exception))
        self.assertEqual(self.status_of("a"), "done")

    def test_set_status_allows_clean_writes_and_repair(self):
        self.plan("r", "done")
        self.plan("a", "live", "r")      # already in breach
        plans = self.load()[0]
        plantree.set_status(plans, plans["a"], "done")   # fixes it
        self.assertEqual(self.status_of("a"), "done")
        plantree.set_status(plans, plans["r"], "live")   # root live is fine
        self.assertEqual(self.status_of("r"), "live")

    def test_set_status_on_inner_node_is_unrestricted(self):
        self.plan("r", "live")
        self.plan("m", "done", "r")
        self.plan("a", "done", "m")
        plans = self.load()[0]
        plantree.set_status(plans, plans["m"], "backlog")
        plantree.set_status(plans, plans["a"], "live")
        self.assertEqual(self.status_of("a"), "live")


if __name__ == "__main__":
    unittest.main()

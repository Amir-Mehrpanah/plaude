"""Tests for `plans check` on the `workflow: <name>` key. Each test builds a temp
plans tree, a temp project cwd and a temp config dir; the real ones are never read.

    python3 -m unittest discover -s ~/.claude/tools/tests
"""

import os
import shutil
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantree  # noqa: E402


class WorkflowKey(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.plans = os.path.join(self.dir, "plans")
        self.cwd = os.path.join(self.dir, "proj")
        self.config = os.path.join(self.dir, "config")
        os.makedirs(os.path.join(self.plans, "p"))
        os.makedirs(os.path.join(self.cwd, ".claude", "workflows"))
        os.makedirs(os.path.join(self.config, "workflows"))
        saved = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = self.config
        self.addCleanup(self.restore, saved)

    def restore(self, saved):
        if saved is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = saved

    def plan(self, name, status="backlog", parent=None, **extra):
        lines = ["plan: " + name, "project: p", "status: " + status]
        if parent:
            lines.append("parent: " + parent)
        lines += ["{}: {}".format(k, v) for k, v in extra.items()]
        with open(os.path.join(self.plans, "p", name + ".md"), "w") as handle:
            handle.write("---\n" + "\n".join(lines) + "\n---\n\nbody\n")

    def touch(self, *parts):
        with open(os.path.join(*parts), "w") as handle:
            handle.write("//\n")

    def problems(self):
        plans, progress, unmarked = plantree.load(self.plans)[:3]
        return [p for p in plantree.check(plans, progress, unmarked, []) if "workflow" in p]

    def parent(self, **extra):
        self.plan("r", "live", workflow="wf", cwd=self.cwd, **extra)

    def test_resolves_in_project(self):
        self.touch(self.cwd, ".claude", "workflows", "wf.js")
        self.parent()
        self.plan("a", parent="r")
        self.assertEqual(self.problems(), [])

    def test_resolves_in_config_dir(self):
        self.touch(self.config, "workflows", "wf.js")
        self.parent()
        self.plan("a", parent="r")
        self.assertEqual(self.problems(), [])

    def test_unresolved(self):
        self.parent()
        self.plan("a", parent="r")
        (line,) = self.problems()
        self.assertIn("unresolved workflow", line)
        self.assertIn("wf", line)

    def test_path_like_name_is_unknown(self):
        self.touch(self.config, "workflows", "wf.js")
        self.plan("r", "live", workflow="../workflows/wf", cwd=self.cwd)
        self.plan("a", parent="r")
        (line,) = self.problems()
        self.assertIn("unknown workflow", line)

    def test_no_runnable_children(self):
        self.touch(self.config, "workflows", "wf.js")
        self.parent()
        self.plan("a", "done", parent="r")
        self.plan("b", "backlog", parent="r", last_attempt="fail")
        (line,) = self.problems()
        self.assertIn("no runnable children", line)

    def test_all_children_done_is_a_finished_loop(self):
        self.touch(self.config, "workflows", "wf.js")
        self.parent()
        self.plan("a", "done", parent="r")
        self.plan("b", "done", parent="r")
        self.assertEqual(self.problems(), [])

    def test_no_children_is_still_reported(self):
        self.touch(self.config, "workflows", "wf.js")
        self.parent()
        (line,) = self.problems()
        self.assertIn("no runnable children", line)

    def test_held_remainder_is_still_reported(self):
        self.touch(self.config, "workflows", "wf.js")
        self.parent()
        self.plan("a", "done", parent="r")
        self.plan("b", "live", parent="r", last_attempt="fail")
        (line,) = self.problems()
        self.assertIn("no runnable children", line)

    def test_redo_child_is_runnable(self):
        self.touch(self.config, "workflows", "wf.js")
        self.parent()
        self.plan("a", "redo", parent="r")
        self.assertEqual(self.problems(), [])

    def test_no_key_no_drift(self):
        self.plan("r", "live")
        self.assertEqual(self.problems(), [])


if __name__ == "__main__":
    unittest.main()

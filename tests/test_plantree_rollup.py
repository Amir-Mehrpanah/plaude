"""Tests for the status roll-up: `plantree.rolled_up`, its writers (`plans status`,
`plans record`), `plans rollup` and the `rollup:` drift in `check`. Each test
builds a temp plans tree.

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


class Rollup(unittest.TestCase):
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

    def text(self, name):
        with open(os.path.join(self.dir, "p", name + ".md")) as handle:
            return handle.read()

    def plans(self):
        return plantree.load(self.dir)[0]

    def rolled(self):
        return plantree.rolled_up(self.plans())

    def cli(self, *args, stdin=""):
        return subprocess.run(
            [sys.executable, os.path.join(TOOLS, "plantree.py"), *args,
             "--plans-dir", self.dir, "--color", "never"],
            input=stdin, capture_output=True, text=True)

    def test_trial_propagates_up_two_levels(self):
        self.plan("r", "live")
        self.plan("a", "live", "r")
        self.plan("b", "live", "a")
        self.plan("c", "trial", "b")
        self.plan("d", "done", "b")
        rolled = self.rolled()
        self.assertEqual((rolled["b"], rolled["a"]), ("trial", "trial"))
        self.assertEqual(rolled["r"], "live")  # root untouched

    def test_all_done_is_done(self):
        self.plan("r", "live")
        self.plan("a", "live", "r")
        self.plan("x", "done", "a")
        self.plan("y", "done", "a")
        self.assertEqual(self.rolled()["a"], "done")

    def test_all_stale_is_stale(self):
        self.plan("r", "live")
        self.plan("a", "live", "r")
        self.plan("x", "stale", "a")
        self.plan("y", "stale", "a")
        self.assertEqual(self.rolled()["a"], "stale")

    def test_any_live_child_is_live(self):
        self.plan("r", "done")
        self.plan("a", "backlog", "r")
        self.plan("x", "live", "a")
        self.plan("y", "done", "a")
        self.assertEqual(self.rolled()["a"], "live")

    def test_live_beats_trial(self):
        self.plan("r", "live")
        self.plan("a", "done", "r")
        self.plan("b", "done", "a")
        self.plan("x", "live", "b")
        self.plan("y", "trial", "b")
        rolled = self.rolled()
        self.assertEqual((rolled["b"], rolled["a"]), ("live", "live"))

    def test_all_backlog_is_backlog(self):
        self.plan("r", "live")
        self.plan("a", "live", "r")
        self.plan("x", "backlog", "a")
        self.plan("y", "backlog", "a")
        self.assertEqual(self.rolled()["a"], "backlog")

    def test_trial_and_backlog_without_live_is_trial(self):
        self.plan("r", "live")
        self.plan("a", "backlog", "r")
        self.plan("x", "trial", "a")
        self.plan("y", "backlog", "a")
        self.assertEqual(self.rolled()["a"], "trial")

    def test_mixed_done_and_backlog_keeps_written(self):
        self.plan("r", "live")
        self.plan("a", "draft", "r")
        self.plan("x", "done", "a")
        self.plan("y", "backlog", "a")
        self.assertEqual(self.rolled()["a"], "draft")

    def test_mixed_done_and_stale_keeps_written(self):
        self.plan("r", "live")
        self.plan("a", "live", "r")
        self.plan("x", "done", "a")
        self.plan("y", "stale", "a")
        self.assertEqual(self.rolled()["a"], "live")

    def test_roots_untouched(self):
        self.plan("r", "live")
        self.plan("x", "done", "r")
        self.plan("o", "live", "missing")  # orphan: a root too
        self.plan("z", "trial", "o")
        rolled = self.rolled()
        self.assertEqual((rolled["r"], rolled["o"]), ("live", "live"))
        self.assertEqual(plantree.rollup_changes(self.plans()), [])

    def test_progress_record_is_not_a_child(self):
        self.plan("r", "live")
        self.plan("a", "live", "r")
        self.plan("x", "done", "a")
        self.plan("rep", "trial", progress_for="a")
        self.assertEqual(self.rolled()["a"], "done")

    def test_status_write_rolls_up_ancestors(self):
        self.plan("r", "live")
        self.plan("a", "live", "r", note="keep me")
        self.plan("b", "live", "a")
        self.plan("c", "live", "b")
        result = self.cli("status", "trial", "c")
        self.assertEqual(result.returncode, 0, result.stderr)
        plans = self.plans()
        self.assertEqual([plans[i]["status"] for i in "rabc"],
                         ["live", "trial", "trial", "trial"])
        self.assertEqual(self.text("a"),
                         "---\nplan: a\nproject: p\nstatus: trial\nparent: r\n"
                         "note: keep me\n---\n\nbody\n")
        self.assertEqual(self.cli("check").stdout.strip(), "plan tree is consistent")

    def test_status_batch_rolls_up_after_all_writes(self):
        self.plan("r", "live")
        self.plan("a", "live", "r")
        self.plan("x", "live", "a")
        self.plan("y", "live", "a")
        self.assertEqual(self.cli("status", "done", "x", "y").returncode, 0)
        self.assertEqual(self.plans()["a"]["status"], "done")

    def test_record_rolls_up_ancestors(self):
        import planrecord
        self.plan("r", "live")
        self.plan("a", "live", "r")
        self.plan("x", "live", "a")
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from test_planrecord import HANDOFF, VERDICT, payload
        planrecord.record(self.plans(), payload(dict(HANDOFF, plan="x"),
                                                dict(VERDICT, plan="x")),
                          True, False, False, today="2026-01-01")
        self.assertEqual(self.plans()["a"]["status"], "done")

    def test_rollup_command_and_idempotent(self):
        self.plan("r", "live")
        self.plan("a", "live", "r")
        self.plan("b", "live", "a")
        self.plan("c", "trial", "b")
        dry = self.cli("rollup", "--dry-run")
        self.assertEqual(dry.stdout, "a: live -> trial\nb: live -> trial\n")
        self.assertEqual(self.plans()["a"]["status"], "live")  # dry run wrote nothing
        first = self.cli("rollup")
        self.assertEqual(first.stdout, dry.stdout)
        self.assertEqual(self.plans()["a"]["status"], "trial")
        second = self.cli("rollup")
        self.assertEqual((second.returncode, second.stdout), (0, ""))

    def test_check_reports_drift(self):
        self.plan("r", "live")
        self.plan("a", "live", "r")
        self.plan("x", "done", "a")
        result = self.cli("check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("  rollup: a.md is live, children say done", result.stdout)
        self.assertEqual(self.plans()["a"]["status"], "live")  # check is read-only


if __name__ == "__main__":
    unittest.main()

"""Tests for `plans status <status> <id>...`: every id goes through
`plantree.set_status`, all are checked before any is written, and the root-status
invariant applies. The CLI runs as a subprocess with an explicit stdin."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Status(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        os.mkdir(os.path.join(self.dir, "p"))

    def plan(self, name, status, parent=None):
        lines = ["plan: " + name, "project: p", "status: " + status]
        if parent:
            lines.append("parent: " + parent)
        with open(os.path.join(self.dir, "p", name + ".md"), "w") as handle:
            handle.write("---\n" + "\n".join(lines) + "\n---\n\nbody\n")

    def status_of(self, name):
        with open(os.path.join(self.dir, "p", name + ".md")) as handle:
            return [l.split(": ")[1].strip() for l in handle if l.startswith("status:")][0]

    def run_plans(self, *args):
        env = {k: v for k, v in os.environ.items() if k != "PLANS_DIR"}
        return subprocess.run(
            [sys.executable, os.path.join(TOOLS, "plantree.py"), "--plans-dir", self.dir] + list(args),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=env, universal_newlines=True)

    def tree(self):
        self.plan("r", "live")
        for name in "abc":
            self.plan(name, "backlog", "r")

    def test_note_is_written_with_the_status(self):
        self.tree()
        done = self.run_plans("status", "live", "a", "--note", "waiting on review")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        with open(os.path.join(self.dir, "p", "a.md")) as handle:
            self.assertIn("note: waiting on review\n", handle.read())
        self.assertEqual(self.status_of("a"), "live")

    def test_an_empty_note_is_refused_and_nothing_written(self):
        self.tree()
        done = self.run_plans("status", "live", "a", "--note", "")
        self.assertEqual(done.returncode, 2)
        self.assertEqual(self.status_of("a"), "backlog")

    def test_sets_every_id(self):
        self.tree()
        done = self.run_plans("status", "live", "a", "b")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.assertEqual([self.status_of(n) for n in "abc"], ["live", "live", "backlog"])

    def test_unknown_id_or_status_writes_nothing(self):
        self.tree()
        for args in (("live", "a", "nope"), ("sleeping", "a"), ("live",)):
            done = self.run_plans("status", *args)
            self.assertEqual((done.returncode, done.stdout), (2, ""), args)
        self.assertEqual(self.run_plans("status").returncode, 2)
        self.assertEqual([self.status_of(n) for n in "abc"], ["backlog"] * 3)

    def test_root_invariant_refusal_writes_nothing(self):
        # a root left `backlog` above live work is refused; no id of the batch is written
        self.plan("r", "backlog")
        self.plan("a", "done", "r")
        self.plan("b", "done", "r")
        done = self.run_plans("status", "live", "a", "b")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("refused: setting", done.stderr)
        self.assertEqual([self.status_of(n) for n in "rab"], ["backlog", "done", "done"])

    def test_backlog_back_under_a_live_root_is_fine(self):
        self.tree()
        self.run_plans("status", "live", "a")
        done = self.run_plans("status", "backlog", "a")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.status_of("a"), "backlog")


if __name__ == "__main__":
    unittest.main()

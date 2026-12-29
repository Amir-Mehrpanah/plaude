"""Every claude plaude launches for a project carries PLANS_DIR=<project dir>."""
import os
import shutil
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import plantui  # noqa: E402


def launched(call, *args, **kwargs):
    """The argv tmux was given for the one `new-session` that `call` made."""
    sent = []
    with mock.patch.object(plantui, "session_exists", return_value=False), \
            mock.patch.object(plantui, "install_session_end_hook"), \
            mock.patch.object(plantui, "tmux",
                              side_effect=lambda *a, **k: (sent.append(a), (0, ""))[1]), \
            mock.patch.object(plantui.plantree, "take_claim"):
        call(*args, **kwargs)
    return [a for a in sent if "new-session" in a][0]


def fence_of(argv):
    """The PLANS_DIR a launched argv sets via `env`, or None."""
    i = argv.index("env") if "env" in argv else None
    if i is None:
        return None
    found = [word for word in argv[i + 1:argv.index("claude")] if word.startswith("PLANS_DIR=")]
    return found[0].partition("=")[2] if found else None


class Fence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.proj = os.path.join(self.tmp, "demo")
        os.makedirs(self.proj)

    def plan(self, project="demo", path=None):
        return {"plan": "p1", "project": project, "status": "live", "title": "t",
                "cwd": self.tmp,
                "path": path or os.path.join(self.proj, "p1.md")}

    def start(self, plan, plans=None):
        return launched(plantui.start_session, plan, plantui.SEED_MODIFY, "opus",
                        self.tmp, plans if plans is not None else {plan["plan"]: plan})

    def test_new_session_sets_fence_before_claude(self):
        argv = launched(plantui.new_session, "plan-x", self.tmp, ["claude", "hi"],
                        fence=self.proj)
        self.assertEqual(fence_of(list(argv)), self.proj)
        self.assertLess(argv.index("env"), argv.index("claude"))

    def test_new_session_without_fence_has_none(self):
        argv = launched(plantui.new_session, "plan-x", self.tmp, ["claude", "hi"])
        self.assertIsNone(fence_of(list(argv)))
        self.assertEqual(list(argv[-2:]), ["claude", "hi"])

    def test_plan_row_start(self):
        self.assertEqual(fence_of(list(self.start(self.plan()))), self.proj)

    def test_instance_tree_uses_the_tree_the_plan_was_read_from(self):
        other = os.path.join(self.tmp, "inst")
        os.makedirs(other)
        plan = self.plan(path=os.path.join(other, "p1.md"))
        self.assertEqual(fence_of(list(self.start(plan))), other)

    def test_report_host_is_fenced_by_its_owning_plan(self):
        owner = self.plan()
        report = {"plan": "p1-progress", "progress_for": "p1", "path": "x"}
        argv = launched(plantui.start_session, report, plantui.SEED_MODIFY, "opus",
                        self.tmp, {"p1": owner})
        self.assertEqual(fence_of(list(argv)), self.proj)

    def test_plan_without_project_is_unfenced(self):
        self.assertIsNone(fence_of(list(self.start(self.plan(project="")))))

    def create(self, project=None, parent=None):
        with mock.patch.object(plantui, "ask", return_value=True), \
                mock.patch.object(plantui, "choose_model", return_value=("opus", True)), \
                mock.patch.object(plantui, "attach_session"):
            return launched(plantui.create_plan, None, "opus", self.tmp,
                            project=project, parent=parent)

    def test_new_root_in_project(self):
        self.assertEqual(fence_of(list(self.create(project="demo"))), self.proj)

    def test_new_child(self):
        self.assertEqual(fence_of(list(self.create(project="demo", parent=self.plan()))),
                         self.proj)

    def test_new_project_is_unfenced(self):
        self.assertIsNone(fence_of(list(self.create())))


if __name__ == "__main__":
    unittest.main()

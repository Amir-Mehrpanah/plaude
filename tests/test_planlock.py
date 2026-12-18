import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import planlock  # noqa: E402
import plantree  # noqa: E402

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "planner-owns-plans.py")
spec = importlib.util.spec_from_file_location("planner_owns_plans_lock", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

PLAN = "---\nplan: a\nproject: p\nstatus: live\ntitle: A\n---\n\nbody\n"


def can_write(path):
    return bool(stat.S_IMODE(os.stat(path).st_mode) & stat.S_IWUSR)


class Base(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.tree = os.path.join(self.root, "p")
        os.makedirs(os.path.join(self.tree, ".trash"))
        self.plan = os.path.join(self.tree, "a.md")
        with open(self.plan, "w") as handle:
            handle.write(PLAN)

    def tearDown(self):
        for tree in (self.tree, os.path.join(self.root, "q")):
            if os.path.isdir(tree):
                planlock.set_writable(tree, True)
        shutil.rmtree(self.root)


class Lock(Base):
    def test_unguarded_tree_untouched(self):
        with planlock.writable(self.plan):
            pass
        self.assertTrue(can_write(self.plan) and can_write(self.tree))
        self.assertEqual(planlock.problems(self.tree), [])

    def test_lock_makes_tree_read_only_but_not_state(self):
        planlock.lock(self.tree)
        self.assertFalse(can_write(self.plan) or can_write(self.tree))
        self.assertTrue(can_write(os.path.join(self.tree, ".plaude")))
        self.assertTrue(can_write(os.path.join(self.tree, ".trash")))
        with self.assertRaises(PermissionError):
            open(self.plan, "w")
        with self.assertRaises(PermissionError):
            open(os.path.join(self.tree, "new.md"), "w")
        self.assertEqual(planlock.problems(self.tree), [])

    def test_shell_write_refused_by_the_os(self):
        planlock.lock(self.tree)
        for command in ["echo x >> a.md", "sed -i s/body/x/ a.md", "echo x > b.md"]:
            r = subprocess.run(["bash", "-c", command], cwd=self.tree,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertNotEqual(r.returncode, 0, command)
        with open(self.plan) as handle:
            self.assertEqual(handle.read(), PLAN)

    def test_writable_holds_then_relocks(self):
        planlock.lock(self.tree)
        with planlock.writable(self.plan):
            with open(self.plan, "a") as handle:
                handle.write("more\n")
        self.assertFalse(can_write(self.plan) or can_write(self.tree))
        self.assertEqual(planlock.holds(self.tree), [])

    def test_overlapping_holds_relock_after_the_last(self):
        planlock.lock(self.tree)
        planlock.hold(self.tree, "one")
        planlock.hold(self.tree, "two")
        planlock.release(self.tree, "one")
        self.assertTrue(can_write(self.plan))
        planlock.release(self.tree, "two")
        self.assertFalse(can_write(self.plan))

    def test_new_file_is_locked_on_release(self):
        planlock.lock(self.tree)
        new = os.path.join(self.tree, "b.md")
        with planlock.writable(new):
            with open(new, "w") as handle:
                handle.write(PLAN)
        self.assertFalse(can_write(new))

    def test_problems_report_loose_and_stale(self):
        planlock.lock(self.tree)
        os.chmod(self.plan, 0o644)
        self.assertIn("is writable", "\n".join(planlock.problems(self.tree)))
        planlock.lock(self.tree)
        planlock.hold(self.tree, "left")
        later = os.path.getmtime(os.path.join(self.tree, planlock.HELD, "left")) + 7200
        self.assertIn("left open", "\n".join(planlock.problems(self.tree, now=later)))
        planlock.lock(self.tree)
        self.assertEqual(planlock.holds(self.tree), [])
        self.assertFalse(can_write(self.plan))

    def test_unguard(self):
        planlock.lock(self.tree)
        planlock.unguard(self.tree)
        self.assertTrue(can_write(self.plan) and can_write(self.tree))
        self.assertFalse(planlock.guarded(self.tree))

    def test_set_field_writes_through_the_lock(self):
        planlock.lock(self.tree)
        plantree.set_field(self.plan, "status", "done")
        with open(self.plan) as handle:
            self.assertIn("status: done", handle.read())
        self.assertFalse(can_write(self.plan))


class Hook(Base):
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.root, "q"))
        planlock.lock(self.tree)
        self.patch = mock.patch.object(hook, "PLANS", self.root)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        super().tearDown()

    def run_hook(self, event, phase, env=None):
        event = dict(event, hook_event_name=phase, tool_use_id="toolu_1")
        with mock.patch.dict(os.environ, env or {}, clear=False):
            if not env:
                os.environ.pop("PLANS_DIR", None)
            out = []
            with mock.patch.object(sys, "stdin", mock.Mock(read=lambda: json.dumps(event))), \
                    mock.patch.object(json, "load", lambda _: event), \
                    mock.patch.object(json, "dump", lambda data, _: out.append(data)):
                hook.main()
        return out

    def write(self, agent=None, path=None, content="x"):
        ev = {"tool_name": "Write", "tool_input": {"file_path": path or self.plan,
                                                   "content": content}}
        if agent:
            ev["agent_type"] = agent
        return ev

    def test_planner_write_holds_and_releases(self):
        self.assertEqual(self.run_hook(self.write("planner"), "PreToolUse"), [])
        self.assertTrue(can_write(self.plan))
        self.run_hook(self.write("planner"), "PostToolUse")
        self.assertFalse(can_write(self.plan))

    def test_failure_event_releases_too(self):
        self.run_hook(self.write("planner"), "PreToolUse")
        self.run_hook(self.write("planner"), "PostToolUseFailure")
        self.assertFalse(can_write(self.plan))

    def test_other_agent_denied_and_never_unlocks(self):
        out = self.run_hook(self.write("implementer"), "PreToolUse")
        self.assertEqual(out[0]["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertFalse(can_write(self.plan))

    def test_other_agent_bash_never_unlocks(self):
        ev = {"tool_name": "Bash", "tool_input": {"command": "echo x >> a.md"},
              "agent_type": "implementer"}
        self.assertEqual(self.run_hook(ev, "PreToolUse", {"PLANS_DIR": self.tree}), [])
        self.assertFalse(can_write(self.plan))

    def test_planner_bash_holds_its_fenced_tree(self):
        ev = {"tool_name": "Bash", "tool_input": {"command": "sed -i s/x/y/ a.md"},
              "agent_type": "planner"}
        self.run_hook(ev, "PreToolUse", {"PLANS_DIR": self.tree})
        self.assertTrue(can_write(self.plan))
        self.run_hook(ev, "PostToolUse", {"PLANS_DIR": self.tree})
        self.assertFalse(can_write(self.plan))

    def test_fence_named_with_a_variable(self):
        ev = {"tool_name": "Bash", "tool_input": {"command": "true"}, "agent_type": "planner"}
        with mock.patch.dict(os.environ, {"PLANS_HOME_T": self.root}):
            self.run_hook(ev, "PreToolUse", {"PLANS_DIR": "$PLANS_HOME_T/p"})
            self.assertTrue(can_write(self.plan))
            self.run_hook(ev, "PostToolUse", {"PLANS_DIR": "$PLANS_HOME_T/p"})
        self.assertFalse(can_write(self.plan))

    def test_planner_refused_in_another_projects_tree(self):
        other = os.path.join(self.root, "q", "b.md")
        out = self.run_hook(self.write("planner", other), "PreToolUse",
                            {"PLANS_DIR": self.tree})
        self.assertEqual(out[0]["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_handoff_record_holds(self):
        record = os.path.join(self.tree, "a-progress.md")
        ev = dict(self.write(None, record, "---\nprogress_for: a\n---\n"), agent_id="a1")
        self.run_hook(ev, "PreToolUse")
        self.assertTrue(can_write(self.tree))
        self.run_hook(ev, "PostToolUse")
        self.assertFalse(can_write(self.tree))

    def test_main_session_handoff_record_takes_no_hold(self):
        # orchestrator-no-edits refuses it, and a refused call is never released
        record = os.path.join(self.tree, "a-progress.md")
        ev = self.write(None, record, "---\nprogress_for: a\n---\n")
        self.assertEqual(self.run_hook(ev, "PreToolUse", {"CLAUDE_ALLOW_DIRECT_EDITS": ""}), [])
        self.assertFalse(can_write(self.tree))
        self.assertEqual(planlock.holds(self.tree), [])


if __name__ == "__main__":
    unittest.main()

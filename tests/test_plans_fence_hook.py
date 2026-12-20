"""hooks/plans-fence.py: a fenced session's file tools and Bash cannot reach another
project's plans; an unfenced session is unchanged."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "plans-fence.py")
spec = importlib.util.spec_from_file_location("plans_fence", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


class Hook(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        self.config = os.path.join(self.home, "cfg")
        self.root = os.path.join(self.config, "plans")
        self.demo = os.path.join(self.root, "demo")
        self.other = os.path.join(self.root, "other")
        for d in (self.demo, self.other):
            os.makedirs(d)
            open(os.path.join(d, "x.md"), "w").close()
        open(os.path.join(self.root, "scratch-plan.md"), "w").close()
        self.env = {"HOME": self.home, "CLAUDE_CONFIG_DIR": self.config}

    def decide(self, tool, fence=True, cwd=None, agent=None, **tool_input):
        env = dict(self.env)
        if fence:
            env["PLANS_DIR"] = self.demo
        ev = {"tool_name": tool, "tool_input": tool_input, "cwd": cwd or self.home}
        if agent:
            ev["agent_type"] = agent
        with mock.patch.dict(os.environ, env):
            if not fence:
                os.environ.pop("PLANS_DIR", None)
            return hook.decide(ev)

    def test_read_of_other_project_denied(self):
        self.assertEqual(self.decide("Read", file_path=os.path.join(self.other, "x.md")), "deny")
        self.assertEqual(self.decide("Read", agent="planner",
                                     file_path=os.path.join(self.other, "x.md")), "deny")

    def test_read_via_dotdot_and_symlink_denied(self):
        self.assertEqual(self.decide("Read", file_path=os.path.join(
            self.demo, "..", "other", "x.md")), "deny")
        link = os.path.join(self.demo, "sneak")
        os.symlink(self.other, link)
        self.assertEqual(self.decide("Read", file_path=os.path.join(link, "x.md")), "deny")

    def test_grep_glob_on_root_or_other_denied(self):
        self.assertEqual(self.decide("Grep", pattern="x", path=self.root), "deny")
        self.assertEqual(self.decide("Grep", pattern="x", path=self.other), "deny")
        self.assertEqual(self.decide("Glob", pattern="*/x.md", path=self.root), "deny")
        self.assertEqual(self.decide("Glob", pattern=self.root + "/*/x.md"), "deny")
        self.assertEqual(self.decide("Grep", pattern="x", cwd=self.other), "deny")

    def test_bash_reaching_other_project_denied(self):
        for command in ("cat ~/cfg/plans/other/x.md",
                        "grep -r foo " + self.root,
                        "ls $HOME/cfg/plans/*",
                        "plans --plans-dir " + self.root + " --project demo check",
                        "plans --plans-dir=" + self.other + " check",
                        "cat ../other/x.md"):
            cwd = self.demo if command.startswith("cat ../") else None
            self.assertEqual(self.decide("Bash", command=command, cwd=cwd), "deny", command)

    def test_own_tree_and_elsewhere_pass(self):
        self.assertIsNone(self.decide("Read", file_path=os.path.join(self.demo, "x.md")))
        self.assertIsNone(self.decide("Grep", pattern="x", path=self.demo))
        self.assertIsNone(self.decide("Read", file_path="/etc/hostname"))
        self.assertIsNone(self.decide("Read", file_path=os.path.join(self.root, "scratch-plan.md")))
        self.assertIsNone(self.decide("Bash", command="plans check"))
        self.assertIsNone(self.decide("Bash", command="cat $PLANS_DIR/x.md && ls /tmp"))
        self.assertIsNone(self.decide("Edit", file_path=os.path.join(self.demo, "x.md")))

    def test_unfenced_session_unchanged(self):
        self.assertIsNone(self.decide("Read", fence=False,
                                      file_path=os.path.join(self.other, "x.md")))
        self.assertIsNone(self.decide("Bash", fence=False, command="grep -r x " + self.root))

    def test_cli_denies_and_fails_open_on_bad_input(self):
        env = dict(os.environ, PLANS_DIR=self.demo, **self.env)
        ev = {"tool_name": "Read", "tool_input": {"file_path": os.path.join(self.other, "x.md")}}
        r = subprocess.run([sys.executable, HOOK], input=json.dumps(ev).encode(),
                           stdout=subprocess.PIPE, env=env)
        out = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual((r.returncode, out["permissionDecision"]), (0, "deny"))
        r = subprocess.run([sys.executable, HOOK], input=b"not json",
                           stdout=subprocess.PIPE, env=env)
        self.assertEqual((r.returncode, r.stdout), (0, b""))


if __name__ == "__main__":
    unittest.main()

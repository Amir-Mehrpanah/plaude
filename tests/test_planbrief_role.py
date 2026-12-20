"""`plans brief` loads the orchestrator role and the relay in every session, and adds
the project briefing only in a plaude project's directory."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Role(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)

    def run_hook(self, skills=True):
        if skills:
            os.makedirs(os.path.join(self.root, "skills"))
            for name in ("orchestrator", "relay"):
                os.symlink(os.path.join(TOOLS, "skills", name),
                           os.path.join(self.root, "skills", name))
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.root)
        env.pop("PLANS_DIR", None)
        return subprocess.run([sys.executable, os.path.join(TOOLS, "plantree.py"), "brief",
                               "--hook"], input=json.dumps({"cwd": self.root}),
                              stdout=subprocess.PIPE, universal_newlines=True, env=env)

    def test_role_outside_a_project(self):
        done = self.run_hook()
        answer = json.loads(done.stdout)
        text = answer["hookSpecificOutput"]["additionalContext"]
        self.assertIn("The orchestrator role and the relay are loaded", text)
        self.assertIn("# Orchestrator", text)
        self.assertIn("relay manifest", text)
        self.assertNotIn("orchestrator of project", text)
        self.assertNotIn("name: orchestrator", text)  # front matter dropped
        self.assertTrue(answer["systemMessage"].startswith("Loaded the orchestrator role"))

    def test_no_skills_no_project_loads_only_the_thread_skill(self):
        # muted or not, the thread-sounds micro skill loads (test_threads Injection)
        open(os.path.join(self.root, "plaude-muted"), "w").close()
        done = self.run_hook(skills=False)
        answer = json.loads(done.stdout)
        self.assertEqual(answer["systemMessage"], "Loaded the thread sounds")
        self.assertNotIn("orchestrator role", answer["hookSpecificOutput"]["additionalContext"])


if __name__ == "__main__":
    unittest.main()

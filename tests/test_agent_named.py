"""Pipe tests for hooks/agent-named.py: each case runs the hook as Claude Code does."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "agent-named.py")


def agent(**tool_input):
    return {"tool_name": "Agent", "tool_input": dict(tool_input, prompt="do x")}


def workflow(script):
    return {"tool_name": "Workflow", "tool_input": {"script": script}}


CASES = [
    ("no subagent_type", agent(), "deny"),
    ("empty subagent_type", agent(subagent_type=""), "deny"),
    ("general-purpose", agent(subagent_type="general-purpose"), "deny"),
    ("claude", agent(subagent_type="claude"), "deny"),
    ("implementer", agent(subagent_type="implementer"), "allow"),
    ("fork", agent(subagent_type="fork"), "allow"),
    ("Explore", agent(subagent_type="Explore"), "allow"),
    ("workflow single-quoted gp", workflow("agent({ agentType: 'general-purpose' })"), "deny"),
    ("workflow double-quoted gp", workflow('agent({agentType:"general-purpose"})'), "deny"),
    ("workflow claude", workflow("agent({ agentType: 'claude', model: m })"), "deny"),
    ("workflow named", workflow("agent({ agentType: 'implementer' })"), "allow"),
    ("workflow no script", {"tool_name": "Workflow", "tool_input": {"name": "x"}}, "allow"),
    ("other tool", {"tool_name": "Bash", "tool_input": {"command": "ls"}}, "allow"),
    ("malformed input", "{not json", "allow"),  # unattended: tests/test_thread_queue.py has the rest
    ("non-object input", "[1, 2]", "allow"),
    ("missing scriptPath file", {"tool_name": "Workflow",
                                 "tool_input": {"scriptPath": "/nonexistent/x.js"}}, "allow"),
]


class AgentNamed(unittest.TestCase):

    def setUp(self):
        self.config = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.config)
        os.makedirs(os.path.join(self.config, "agents"))
        for name in ("implementer", "verifier"):
            open(os.path.join(self.config, "agents", name + ".md"), "w").close()

    def run_hook(self, payload):
        stdin = payload if isinstance(payload, str) else json.dumps(payload)
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.config,
                   CLAUDE_CODE_SESSION_ATTENDED="0")  # held to the type check only
        r = subprocess.run([sys.executable, HOOK], input=stdin.encode(), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        if not r.stdout.strip():
            return "allow", ""
        out = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertLess(len(out["permissionDecisionReason"]), 400)
        return out["permissionDecision"], out["permissionDecisionReason"]

    def test_cases(self):
        for name, payload, want in CASES:
            with self.subTest(name):
                self.assertEqual(self.run_hook(payload)[0], want)

    def test_reason_lists_named_types(self):
        for name in ("\u266a-implementer", "\u2801-verifier"):  # a thread's copies: never listed
            open(os.path.join(self.config, "agents", name + ".md"), "w").close()
        decision, why = self.run_hook(agent(subagent_type="general-purpose"))
        self.assertEqual(decision, "deny")
        self.assertIn("role: implementer, verifier, Explore or Plan.", why)

    def test_script_path_is_read(self):
        path = os.path.join(self.config, "wf.js")
        with open(path, "w") as f:
            f.write("await agent(p, { agentType: 'general-purpose' })\n")
        payload = {"tool_name": "Workflow", "tool_input": {"scriptPath": path}}
        self.assertEqual(self.run_hook(payload)[0], "deny")
        with open(path, "w") as f:
            f.write("await agent(p, { agentType: 'verifier' })\n")
        self.assertEqual(self.run_hook(payload)[0], "allow")


if __name__ == "__main__":
    unittest.main()

import importlib.util
import json
import os
import subprocess
import sys
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "planner-owns-plans.py")
spec = importlib.util.spec_from_file_location("planner_owns_plans", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

P = "~/.claude/plans/plaude"


def bash(command, agent=None):
    ev = {"tool_name": "Bash", "tool_input": {"command": command}}
    if agent:
        ev["agent_type"] = agent
    return hook.decide(ev)


class BashPasses(unittest.TestCase):
    def test_bash_naming_the_tree_passes(self):
        for c in ["grep -n 'check:' ~/.claude/plans/plaude/*.md", "cat %s/a.md" % P,
                  "echo x > %s/a.md" % P, "rm %s/a.md" % P, "mv %s/a.md /tmp" % P,
                  "cat > tests/t.py <<'EOF'\nopen('%s/a.md')\nEOF" % P,
                  "python3 -c 'open(1)' ~/.claude/plans/x"]:
            self.assertIsNone(bash(c), c)

    def test_bash_cli_prints_nothing(self):
        ev = {"tool_name": "Bash", "tool_input": {"command": "echo x > %s/a.md" % P}}
        r = subprocess.run([sys.executable, HOOK], input=json.dumps(ev).encode(),
                           stdout=subprocess.PIPE)
        self.assertEqual((r.returncode, r.stdout), (0, b""))


class FileTools(unittest.TestCase):
    def test_write_in_tree_denied(self):
        ev = {"tool_name": "Write",
              "tool_input": {"file_path": os.path.expanduser(P + "/a.md"), "content": "x"}}
        self.assertEqual(hook.decide(ev), "deny")
        ev["agent_type"] = "planner"
        self.assertIsNone(hook.decide(ev))
        for kind in ("\u266b\u266a-planner", "\u2807-planner"):  # a thread's copy, either form
            ev["agent_type"] = kind
            self.assertIsNone(hook.decide(ev), kind)


if __name__ == "__main__":
    unittest.main()

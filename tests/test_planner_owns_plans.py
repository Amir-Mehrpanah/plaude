import importlib.util
import json
import os
import subprocess
import sys
import unittest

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


class BashReads(unittest.TestCase):
    def test_measured_grep_passes(self):
        self.assertIsNone(bash("grep -n 'check:' ~/.claude/plans/plaude/*.md"))

    def test_reads_pass(self):
        for c in ["cat %s/a.md" % P, "head -5 %s/a.md | wc -l" % P, "ls %s" % P,
                  "find %s -name '*.md'" % P, "sed -n '1,5p' %s/a.md" % P,
                  "rg -e 'a|b' %s" % P, "plans path", "plans check", "plans",
                  "git log --oneline -- ~/.claude/plans/x",
                  "grep -c '->' %s/a.md 2>/dev/null" % P, "tail -n3 %s/a.md" % P,
                  "git diff ~/.claude/plans/x", "git show HEAD:.claude/plans/x"]:
            self.assertIsNone(bash(c), c)

    def test_writes_ask(self):
        for c in ["echo hi > %s/a.md" % P, "cat x >> %s/a.md" % P,
                  "echo hi | tee %s/a.md" % P, "sed -i s/a/b/ %s/a.md" % P,
                  "sed -ni s/a/b/p %s/a.md" % P, "mv %s/a.md /tmp" % P,
                  "cp x %s/a.md" % P, "rm %s/a.md" % P,
                  "python3 -c 'open(1)' ~/.claude/plans/x",
                  "awk '{print > \"f\"}' %s/a.md" % P,
                  "find %s -delete" % P, "find %s -exec rm {} +" % P,
                  "grep a %s/a.md; rm %s/a.md" % (P, P), "cat $(rm %s/a.md)" % P,
                  "mytool %s" % P, "plans record ~/.claude/plans/x", "git commit -am x ~/.claude/plans"]:
            self.assertEqual(bash(c), "ask", c)

    def test_other_cases_unchanged(self):
        self.assertIsNone(bash("rm /tmp/x"))
        self.assertIsNone(bash("echo hi > %s/a.md" % P, agent="planner"))
        ev = {"tool_name": "Write",
              "tool_input": {"file_path": os.path.expanduser(P + "/a.md"), "content": "x"}}
        self.assertEqual(hook.decide(ev), "deny")

    def test_cli_reason_names_heuristic(self):
        ev = {"tool_name": "Bash", "tool_input": {"command": "rm %s/a.md" % P}}
        out = subprocess.run([sys.executable, HOOK], input=json.dumps(ev).encode(),
                             stdout=subprocess.PIPE).stdout.decode()
        d = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(d["permissionDecision"], "ask")
        self.assertIn("heuristic", d["permissionDecisionReason"])


if __name__ == "__main__":
    unittest.main()

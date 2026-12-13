"""Tests for the settings.json merge in install.sh, run against temp dirs only.

Run from anywhere:

    python3 -m unittest discover -s ~/.claude/tools/tests
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES = ["Bash(plaude-land:*)", "Bash(plaude-ff:*)", "Workflow(plaude-step-loop)"]
HOOKS = ["planner-owns-plans.py", "orchestrator-no-edits.py"]


class InstallSettings(unittest.TestCase):

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        self.config = os.path.join(self.home, "cfg")
        os.makedirs(self.config)
        self.path = os.path.join(self.config, "settings.json")

    def install(self):
        env = dict(os.environ, HOME=self.home, CLAUDE_CONFIG_DIR=self.config,
                   PLAUDE_TOOLS=TOOLS)
        return subprocess.run(["sh", os.path.join(TOOLS, "install.sh")], env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True,
                              cwd=self.home).stdout

    def read(self):
        with open(self.path, encoding="utf-8") as handle:
            return handle.read()

    def test_rules_added_when_absent(self):
        out = self.install()
        for rule in RULES:
            self.assertIn("added          allow " + rule, out)
        self.assertEqual(json.loads(self.read())["permissions"]["allow"], RULES)

    def test_second_run_reports_already_and_does_not_rewrite(self):
        self.install()
        before = self.read()
        mtime = os.stat(self.path).st_mtime_ns
        out = self.install()
        for rule in RULES:
            self.assertIn("already        allow " + rule, out)
        self.assertEqual(self.read(), before)
        self.assertEqual(os.stat(self.path).st_mtime_ns, mtime)

    def commands(self):
        return [entry["command"] for group in json.loads(self.read())["hooks"]["PreToolUse"]
                for entry in group["hooks"]]

    def test_both_hooks_added_once(self):
        # HOME is a temp dir, so the checkout is outside it and the paths stay absolute.
        out = self.install()
        self.assertIn("added          the planner hook on PreToolUse", out)
        self.assertIn("added          hook orchestrator-no-edits.py", out)
        want = ["python3 " + os.path.join(TOOLS, "hooks", s) for s in HOOKS]
        self.assertEqual(self.commands(), want)
        out = self.install()
        self.assertIn("already        the planner hook on PreToolUse", out)
        self.assertIn("already        hook orchestrator-no-edits.py", out)
        self.assertEqual(self.commands(), want)

    def test_hook_entry_user_edited_is_kept_and_other_hooks_survive(self):
        original = {"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": "mine.sh"}]},
            {"matcher": "Edit", "hooks": [{"type": "command",
                                           "command": "python3.11 /elsewhere/orchestrator-no-edits.py"}]}],
            "SessionStart": [{"hooks": [{"type": "command", "command": "start.sh"}]}]}}
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(original, handle)
        out = self.install()
        self.assertIn("already        hook orchestrator-no-edits.py", out)
        self.assertIn("added          the planner hook on PreToolUse", out)
        data = json.loads(self.read())
        self.assertEqual(data["hooks"]["SessionStart"][:1], original["hooks"]["SessionStart"])
        self.assertEqual(self.commands(), [
            "mine.sh", "python3.11 /elsewhere/orchestrator-no-edits.py",
            "python3 " + os.path.join(TOOLS, "hooks", "planner-owns-plans.py")])

    def starts(self):
        return [entry["command"] for group in json.loads(self.read())["hooks"]["SessionStart"]
                for entry in group["hooks"]]

    def test_one_session_start_hook_added_once(self):
        out = self.install()
        self.assertIn("added          the orchestrator briefing on SessionStart", out)
        want = ["python3 " + os.path.join(TOOLS, "plantree.py") + " brief --hook"]
        self.assertEqual(self.starts(), want)
        out = self.install()
        self.assertIn("already        the orchestrator briefing on SessionStart", out)
        self.assertEqual(self.starts(), want)

    def test_old_orchestrator_session_start_is_replaced(self):
        # plaude's earlier role-only hook, as a script or an inline copy, gives way to
        # the briefing, which loads the role; a user's own entry stays.
        inline = 'python3 "$HOME"/.claude/skills/relay/scripts/relay.py resolve orchestrator step=fix'
        original = {"hooks": {"SessionStart": [
            {"hooks": [{"type": "command", "command": inline}]},
            {"hooks": [{"type": "command", "command": "start.sh"},
                       {"type": "command", "command": "sh ~/.claude/tools/hooks/orchestrator-session-start.sh"}]}]}}
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(original, handle)
        out = self.install()
        self.assertIn("removed        the old orchestrator SessionStart hook", out)
        self.assertEqual(self.starts(), [
            "start.sh", "python3 " + os.path.join(TOOLS, "plantree.py") + " brief --hook"])

    def test_existing_entries_and_non_ascii_are_preserved(self):
        original = ('{\n  "zeta": "a — b",\n  "permissions": {\n    "allow": [\n'
                    '      "Bash(zz:*)",\n      "Bash(aa:*)",\n      "Bash(plaude-ff:*)"\n'
                    '    ],\n    "deny": ["Bash(rm:*)"]\n  },\n  "alpha": 1\n}\n')
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(original)
        out = self.install()
        self.assertIn("already        allow Bash(plaude-ff:*)", out)
        self.assertIn("added          allow Bash(plaude-land:*)", out)
        text = self.read()
        self.assertIn("a — b", text)
        self.assertNotIn("\\u", text)
        data = json.loads(text)
        self.assertEqual(list(data)[:3], ["zeta", "permissions", "alpha"])
        self.assertEqual(data["permissions"]["allow"],
                         ["Bash(zz:*)", "Bash(aa:*)", "Bash(plaude-ff:*)", "Bash(plaude-land:*)",
                          "Workflow(plaude-step-loop)"])
        self.assertEqual(data["permissions"]["deny"], ["Bash(rm:*)"])
        with open(self.path + ".before-plaude-install", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), original)


if __name__ == "__main__":
    unittest.main()

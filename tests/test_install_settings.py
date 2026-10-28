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

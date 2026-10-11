"""Tests for templates/orchestrate-rules.md, the default orchestration rules.

Run from anywhere:

    python3 -m unittest discover -s ~/.claude/tools/tests
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import planprobes  # noqa: E402
import plantree  # noqa: E402

TEMPLATE = os.path.join(TOOLS, "templates", "orchestrate-rules.md")


def fill(text, quota_max="80", hold_secs="600"):
    return text.replace("{quota_max}", quota_max).replace("{hold_secs}", hold_secs)


class Template(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.plans = os.path.join(self.root, "plans")
        self.project = os.path.join(self.root, "project")
        os.makedirs(self.plans)
        os.makedirs(self.project)

    def raw(self):
        with open(TEMPLATE, encoding="utf-8") as handle:
            return handle.read()

    def fields(self):
        return plantree.parse_frontmatter(TEMPLATE)

    def test_placeholders_are_only_the_two_named(self):
        found = set(re.findall(r"\{[a-z_]+\}", self.raw()))
        self.assertEqual(found, {"{quota_max}", "{hold_secs}"})

    def test_no_selfmatch_and_strict_scope_everywhere(self):
        self.assertNotIn("selfmatch", self.raw())
        scopes = [c for c in self.fields()["check"] if " plans probe scope" in c]
        self.assertEqual(len(scopes), 4)
        for item in scopes:
            self.assertTrue(item.endswith("scope --strict"), item)

    def test_ignored_worktrees_on_both_spawn_events(self):
        checks = self.fields()["check"]
        for event in ("PreToolUse:Agent", "PreToolUse:Workflow"):
            self.assertIn(event + " plans probe ignored .claude/worktrees", checks)

    def test_watch_samples_both_spawn_gates_and_wakes_on_land_fail(self):
        self.assertEqual(self.fields()["watch"],
                         ["gate PreToolUse:Agent", "gate PreToolUse:Workflow",
                          "wake LAND_FAIL", "quiet LANDED"])

    def test_workflow_start_runs_the_round_lint_hook(self):
        self.assertIn("PreToolUse:Workflow plans round lint --hook",
                      self.fields()["check"])

    def test_every_prose_only_item_gives_its_reason(self):
        items = self.fields()["prose_only"]
        self.assertEqual(len(items), 6)
        for item in items:
            self.assertIn(" -- ", item)

    def test_every_named_probe_exists(self):
        names = set()
        for item in self.fields()["check"]:
            names.update(re.findall(r"plans probe (\w+)", item))
        self.assertTrue(names)
        for name in names:
            self.assertIn(name, planprobes.PROBES)

    def test_filled_template_has_only_unrouted_drift(self):
        path = os.path.join(self.plans, "orchestrate-rules.md")
        text = fill(self.raw()).replace("status: draft", "status: live")
        text = text.replace("cwd: .", "cwd: " + self.project)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("GIT_") and k != "PLANS_DIR"}
        result = subprocess.run(
            [sys.executable, os.path.join(TOOLS, "plantree.py"),
             "--plans-dir", self.plans, "check"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env, universal_newlines=True)
        lines = [l for l in result.stdout.splitlines() if l.strip()]
        bad = [l for l in lines if "unrouted check:" not in l]
        self.assertEqual(bad, [], result.stdout)
        self.assertTrue(lines, result.stdout)


if __name__ == "__main__":
    unittest.main()

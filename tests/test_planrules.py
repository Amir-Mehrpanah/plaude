"""Tests for the typed rule keys: `check:` / `prose_only:` parsing in `plantree`
and their validation in `planrules`.

Run from anywhere:

    python3 -m unittest discover -s ~/.claude/tools/tests

Every test builds a throwaway plans tree under `tempfile.mkdtemp()`. Parsing is
asserted on `plantree.parse_frontmatter` directly; drift is asserted by running
`plantree.py` as a subprocess, the way `plans check` is run, under the same
interpreter running the tests -- so `/usr/bin/python3 -m unittest ...` exercises
the 3.6 floor.
"""

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantree  # noqa: E402

KEYS = plantree.KEYS


def old_parse_frontmatter(path):
    """`plantree.parse_frontmatter` as it was before rule keys, verbatim: the
    reference the "ignored exactly as before" cases compare against."""
    fields = {}
    with open(path, encoding="utf-8", errors="replace") as handle:
        first = handle.readline()
        if first.strip() != "---":
            return None
        for line in handle:
            if line.strip() == "---":
                return fields
            key, separator, value = line.partition(":")
            if separator and key.strip() in KEYS:
                fields[key.strip()] = value.strip()
    return None


class Tree(unittest.TestCase):
    """A throwaway plans tree, plus a project directory plans can name as `cwd:`."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.plans = os.path.join(self.root, "plans")
        self.project = os.path.join(self.root, "project")
        os.makedirs(self.plans)
        os.makedirs(self.project)

    def write(self, name, frontmatter, cwd=True):
        """A plan file `name.md`; `cwd=True` points it at the project dir."""
        lines = ["---", "plan: " + name, "project: t", "status: live"]
        if cwd is True:
            lines.append("cwd: " + self.project)
        elif cwd:
            lines.append("cwd: " + cwd)
        lines.append(frontmatter.strip("\n"))
        lines += ["---", "", "# " + name, ""]
        path = os.path.join(self.plans, name + ".md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines))
        return path

    def script(self, relpath, executable=True):
        path = os.path.join(self.project, relpath)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write("#!/bin/sh\nexit 0\n")
        mode = 0o755 if executable else 0o644
        os.chmod(path, mode)
        return path

    def run_plans(self, *args):
        env = dict(os.environ)
        env.pop("PLANS_DIR", None)
        result = subprocess.run(
            [sys.executable, os.path.join(TOOLS, "plantree.py"), "--plans-dir", self.plans]
            + list(args),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, env=env)
        return result

    def drift(self):
        result = self.run_plans("check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout.rstrip("\n").split("\n")


class Parsing(Tree):

    def test_two_item_block_kept_in_order(self):
        path = self.write("a", "check:\n  - Stop first.sh\n  - manual second.sh")
        self.assertEqual(plantree.parse_frontmatter(path)["check"],
                         ["Stop first.sh", "manual second.sh"])

    def test_item_with_colon_is_an_item_not_a_key(self):
        path = self.write("a", "check:\n  - PreToolUse:Bash x.sh\n  - status: oops")
        fields = plantree.parse_frontmatter(path)
        self.assertEqual(fields["check"], ["PreToolUse:Bash x.sh", "status: oops"])
        self.assertEqual(fields["status"], "live")

    def test_tab_indent_and_trailing_whitespace(self):
        path = self.write("a", "prose_only:\n\t-\twhy -- rule   ")
        self.assertEqual(plantree.parse_frontmatter(path)["prose_only"], ["why -- rule"])

    def test_single_quoted_item_unquoted(self):
        path = self.write("a", "check:\n  - 'Stop say.sh it''s: here # yes'\n  - \"Stop x\"")
        self.assertEqual(plantree.parse_frontmatter(path)["check"],
                         ["Stop say.sh it's: here # yes", '"Stop x"'])

    def test_line_after_block_parsed_normally(self):
        path = self.write("a", "check:\n  - Stop x.sh\nnote: after the list")
        fields = plantree.parse_frontmatter(path)
        self.assertEqual(fields["check"], ["Stop x.sh"])
        self.assertEqual(fields["note"], "after the list")

    def test_block_ends_at_first_non_item_line(self):
        path = self.write("a", "check:\n  - Stop x.sh\n\n  - Stop y.sh")
        self.assertEqual(plantree.parse_frontmatter(path)["check"], ["Stop x.sh"])

    def test_second_block_appends(self):
        path = self.write("a", "check:\n  - Stop x.sh\nnote: n\ncheck:\n  - Stop y.sh")
        self.assertEqual(plantree.parse_frontmatter(path)["check"], ["Stop x.sh", "Stop y.sh"])

    def test_block_list_under_note_ignored_as_before(self):
        path = self.write("a", "note:\n  - PreToolUse:Bash x\n  - plain item")
        fields = plantree.parse_frontmatter(path)
        self.assertEqual(fields, old_parse_frontmatter(path))
        self.assertEqual(fields["note"], "")

    def test_block_list_under_unknown_key_ignored_as_before(self):
        path = self.write("a", "tags:\n  - PreToolUse:Bash x\n  - title: sneaky")
        fields = plantree.parse_frontmatter(path)
        self.assertEqual(fields, old_parse_frontmatter(path))
        self.assertNotIn("tags", fields)
        self.assertNotIn("title", fields)

    def test_inline_rule_key_adds_no_rule(self):
        path = self.write("a", "check: Stop foo.sh\n  - Stop bar.sh")
        fields = plantree.parse_frontmatter(path)
        self.assertNotIn("check", fields)
        self.assertEqual(fields["inline_rule_keys"], ["check"])

    def test_repeated_note_still_last_wins(self):
        path = self.write("a", "note: one\nnote: two")
        self.assertEqual(plantree.parse_frontmatter(path)["note"], "two")

    def test_set_field_leaves_list_alone(self):
        path = self.write("a", "check:\n  - Stop x.sh\n  - PreToolUse:Bash status: y")
        plantree.set_field(path, "status", "done")
        plantree.set_field(path, "order", 3)
        fields = plantree.parse_frontmatter(path)
        self.assertEqual(fields["check"], ["Stop x.sh", "PreToolUse:Bash status: y"])
        self.assertEqual((fields["status"], fields["order"]), ("done", "3"))


class Drift(Tree):

    def assertDrift(self, frontmatter, expected, cwd=True):
        self.write("a", frontmatter, cwd=cwd)
        lines = self.drift()
        if expected is None:
            self.assertEqual(lines, ["plan tree is consistent"])
        else:
            self.assertIn(expected, lines)

    def test_no_rule_keys_is_consistent(self):
        self.write("a", "note: plain")
        self.assertEqual(self.drift(), ["plan tree is consistent"])

    def test_good_rules_are_consistent(self):
        self.script("scripts/ok.sh")
        self.assertDrift(
            "check:\n"
            "  - PreToolUse:Bash scripts/ok.sh --flag\n"
            "  - PostToolUse:Edit sh -c 'exit 0'\n"
            "  - Stop ./scripts/ok.sh\n"
            "  - SubagentStop " + os.path.join(self.project, "scripts/ok.sh") + "\n"
            "  - git:pre-push true\n"
            "  - manual scripts/ok.sh\n"
            "prose_only:\n"
            "  - 'needs eyes -- the plot reads: as intended'", None)

    def test_unknown_event(self):
        for event in ("Bogus", "PreToolUse", "PreToolUse:", "pretooluse:Bash", "git:pre-commit"):
            with self.subTest(event=event):
                self.assertDrift("check:\n  - {} true".format(event),
                                 "  unknown check event: a.md -> {}".format(event))

    def test_known_event_is_not_unknown(self):
        self.write("a", "check:\n  - PreToolUse:Agent true")
        self.assertFalse([l for l in self.drift() if "unknown check event" in l])

    def test_check_without_command(self):
        self.assertDrift("check:\n  - Stop", "  check without command: a.md -> Stop")
        self.assertDrift("check:\n  - Stop true", None)

    def test_check_command_not_found(self):
        self.script("scripts/plain.sh", executable=False)
        for command, word in (("no-such-command-plaude x", "no-such-command-plaude"),
                              ("scripts/missing.sh", "scripts/missing.sh"),
                              ("scripts/plain.sh", "scripts/plain.sh"),
                              ("scripts", "scripts"),
                              ("'scripts/missing.sh' --x", "scripts/missing.sh")):
            with self.subTest(command=command):
                self.assertDrift("check:\n  - manual " + command,
                                 "  check command not found: a.md -> " + word)

    def test_check_command_found_relative_to_cwd_not_here(self):
        self.script("scripts/only-there.sh")
        self.assertDrift("check:\n  - manual scripts/only-there.sh", None)

    def test_check_without_cwd(self):
        self.assertDrift("check:\n  - manual true", "  check without cwd: a.md", cwd=False)
        self.assertDrift("check:\n  - manual true", None)

    def test_malformed_prose_only(self):
        for value in ("no separator here", " -- rule only", "reason only -- ", "a--b"):
            with self.subTest(value=value):
                self.assertDrift("prose_only:\n  - '{}'".format(value),
                                 "  malformed prose_only: a.md -> {}".format(value))
        self.assertDrift("prose_only:\n  - why -- rule", None)

    def test_inline_rule_key_needs_block_list(self):
        self.assertDrift("check: Stop true", "  rule key needs a block list: a.md -> check")
        self.assertDrift("prose_only: why -- rule",
                         "  rule key needs a block list: a.md -> prose_only")
        self.assertDrift("check:\n  - Stop true", None)

    def test_tree_view_renders_a_node_with_check(self):
        self.write("a", "title: Has a rule\ncheck:\n  - Stop true\nnote: n")
        result = self.run_plans("--color", "never")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout, "t\n" + "● Has a rule".ljust(58) + "  live · n\n")


if __name__ == "__main__":
    unittest.main()

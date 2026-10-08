"""Tests for the typed rule keys: `check:` / `prose_only:` parsing in `plantree`,
their validation in `planrules`, and `plans gate <event>` running them.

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
import time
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

    def run_plans(self, *args, **kwargs):
        """`plantree.py --plans-dir <tree> <args>` as a subprocess. `stdin` (bytes)
        is fed to it; without it stdin is /dev/null, as a hook test would have."""
        env = dict(os.environ)
        env.pop("PLANS_DIR", None)
        stdin = kwargs.get("stdin")
        feed = {"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}
        result = subprocess.run(
            [sys.executable, os.path.join(TOOLS, "plantree.py"), "--plans-dir", self.plans]
            + list(args),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, **feed)
        result.stdout = result.stdout.decode("utf-8")
        result.stderr = result.stderr.decode("utf-8")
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


class Gate(Tree):
    """`plans gate <event>`, run the way a hook runs it."""

    def check_script(self, relpath, body):
        """An executable `/bin/sh` script `body` at `relpath` in the project dir."""
        path = os.path.join(self.project, relpath)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write("#!/bin/sh\n" + body + "\n")
        os.chmod(path, 0o755)
        return path

    def set_status(self, name, status):
        plantree.set_field(os.path.join(self.plans, name + ".md"), "status", status)

    def gate(self, event, *args, **kwargs):
        return self.run_plans("gate", event, *args, **kwargs)

    def assertSilentPass(self, result):
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_pass_and_fail(self):
        self.check_script("ok.sh", "exit 0")
        self.check_script("bad.sh", "echo first reason\necho second reason >&2\nexit 3")
        self.write("a", "check:\n  - PreToolUse:Bash ./ok.sh\n  - PreToolUse:Bash ./bad.sh")
        result = self.gate("PreToolUse:Bash")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "GO a ./ok.sh\n")
        self.assertEqual(result.stderr,
                         "NO-GO a ./bad.sh\n  first reason\n  second reason\n")

    def test_failure_output_capped_at_five_lines(self):
        self.check_script("loud.sh", "for i in 1 2 3 4 5 6 7; do echo line $i; done; exit 1")
        self.write("a", "check:\n  - Stop ./loud.sh")
        result = self.gate("Stop")
        self.assertEqual(result.stderr.splitlines(),
                         ["NO-GO a ./loud.sh"] + ["  line {}".format(i) for i in range(1, 6)])

    def test_every_check_runs_after_a_failure(self):
        self.write("a", "check:\n  - Stop false\n  - Stop true\n  - Stop false")
        result = self.gate("Stop")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "GO a true\n")
        self.assertEqual(result.stderr, "NO-GO a false\nNO-GO a false\n")

    def test_stdin_reaches_every_check_unchanged(self):
        payload = b'{"tool_name": "Bash", "tool_input": {"command": "ls \\u00e9"}}\n\xff'
        self.write("a", "check:\n  - PreToolUse:Bash cat > one.json\n"
                        "  - PreToolUse:Bash cat > two.json")
        result = self.gate("PreToolUse:Bash", stdin=payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ("one.json", "two.json"):
            with open(os.path.join(self.project, name), "rb") as handle:
                self.assertEqual(handle.read(), payload)

    def test_only_active_plans_run(self):
        for status in ("done", "backlog", "stale", "draft"):
            self.write(status, "check:\n  - Stop touch ran-" + status)
            self.set_status(status, status)
        self.assertSilentPass(self.gate("Stop"))
        self.assertEqual([n for n in os.listdir(self.project) if n.startswith("ran")], [])
        for status in ("live", "trial", "redo"):
            self.write(status, "check:\n  - Stop true")
            self.set_status(status, status)
        self.assertEqual(sorted(self.gate("Stop").stdout.splitlines()),
                         ["GO live true", "GO redo true", "GO trial true"])

    def test_event_matches_exactly(self):
        self.write("a", "check:\n  - PreToolUse:Agent false\n  - PostToolUse:Bash false")
        self.assertSilentPass(self.gate("PreToolUse:Bash"))

    def test_timeout_is_no_go(self):
        self.write("a", "check:\n  - Stop echo started; sleep 30")
        start = time.time()
        result = self.gate("Stop", "--timeout", "1")
        self.assertLess(time.time() - start, 15)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr,
                         "NO-GO a echo started; sleep 30\n  timed out after 1s\n  started\n")

    def test_missing_executable_is_no_go(self):
        self.write("a", "check:\n  - Stop no-such-command-plaude --x\n  - Stop ./missing.sh")
        result = self.gate("Stop")
        self.assertEqual(result.returncode, 2)
        lines = result.stderr.splitlines()
        self.assertIn("NO-GO a no-such-command-plaude --x", lines)
        self.assertIn("NO-GO a ./missing.sh", lines)

    def test_missing_cwd_is_no_go(self):
        self.write("a", "check:\n  - Stop true", cwd=os.path.join(self.root, "gone"))
        self.write("b", "check:\n  - Stop true", cwd=False)
        result = self.gate("Stop")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("NO-GO a true", result.stderr)
        self.assertIn("NO-GO b true\n  no cwd: to run in\n", result.stderr)

    def test_no_matching_checks(self):
        self.write("a", "check:\n  - manual false")
        self.assertSilentPass(self.gate("Stop"))

    def test_rule_free_tree_passes_every_event(self):
        self.write("a", "note: no rules here")
        self.write("b", "parent: a", cwd=False)
        for event in ("PreToolUse:Bash", "PostToolUse:Edit", "PreToolUse:Agent", "Stop",
                      "SubagentStop", "git:pre-push", "manual"):
            with self.subTest(event=event):
                self.assertSilentPass(self.gate(event))
                self.assertSilentPass(self.gate(event, "--cwd", self.project))

    def test_cwd_narrows_to_one_directory(self):
        other = os.path.join(self.root, "other")
        os.makedirs(other)
        self.write("here", "check:\n  - Stop true")
        self.write("there", "check:\n  - Stop false", cwd=other)
        self.write("nowhere", "check:\n  - Stop false", cwd=False)
        link = os.path.join(self.root, "link")
        os.symlink(self.project, link)
        for cwd in (self.project, link, self.project + "/"):
            with self.subTest(cwd=cwd):
                result = self.gate("Stop", "--cwd", cwd)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (0, "GO here true\n", ""))

    def test_order_is_tree_then_declaration(self):
        self.write("root", "order: 0\ncheck:\n  - Stop echo root")
        self.write("late", "parent: root\norder: 2\ncheck:\n  - Stop echo late")
        self.write("early", "parent: root\norder: 1\ncheck:\n"
                            "  - Stop echo early-1\n  - Stop echo early-2")
        self.write("deep", "parent: early\ncheck:\n  - Stop echo deep")
        self.assertEqual(self.gate("Stop").stdout.splitlines(), [
            "GO root echo root", "GO early echo early-1", "GO early echo early-2",
            "GO deep echo deep", "GO late echo late"])

    def test_active_child_of_a_done_parent_runs(self):
        self.write("root", "check:\n  - Stop echo root")
        self.set_status("root", "done")
        self.write("kid", "parent: root\ncheck:\n  - Stop echo kid")
        self.assertEqual(self.gate("Stop").stdout, "GO kid echo kid\n")

    def test_manual_runs_manual_checks(self):
        self.write("a", "check:\n  - manual echo by hand\n  - Stop echo not now")
        result = self.gate("manual")
        self.assertEqual((result.returncode, result.stdout), (0, "GO a echo by hand\n"))

    def test_unknown_event_fails_closed(self):
        self.write("a", "note: n")
        for event in ("Bogus", "PreToolUse", "PreToolUse:", "stop"):
            with self.subTest(event=event):
                result = self.gate(event)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (2, "", "unknown event: {}\n".format(event)))

    def test_missing_event_or_tree_fails_closed(self):
        result = self.run_plans("gate")
        self.assertEqual((result.returncode, result.stderr), (2, "usage: plans gate <event>\n"))
        shutil.rmtree(self.plans)
        result = self.gate("Stop")
        self.assertEqual((result.returncode, result.stderr),
                         (2, "no plans directory: {}\n".format(self.plans)))


if __name__ == "__main__":
    unittest.main()

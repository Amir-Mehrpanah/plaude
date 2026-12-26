"""Tests for the typed rule keys: `check:` / `prose_only:` parsing in `plantree`,
their validation in `planrules`, `plans gate <event>` running them, and `plans
route` wiring them into the hooks that fire the gate.

Run from anywhere:

    python3 -m unittest discover -s ~/.claude/tools/tests

Every test builds a throwaway plans tree under `tempfile.mkdtemp()`. Parsing is
asserted on `plantree.parse_frontmatter` directly; drift is asserted by running
`plantree.py` as a subprocess, the way `plans check` is run, under the same
interpreter running the tests -- so `/usr/bin/python3 -m unittest ...` exercises
the 3.10 floor.
"""

import collections
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantree  # noqa: E402

KEYS = plantree.KEYS


def clean_environ():
    """The environment for a test's subprocess, without the GIT_* variables
    (GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE, ...). A suite run from a hook
    inherits them, and every scratch repo a test makes would then act on the
    hook's real repository instead of its own temp dir."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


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
        is fed to it; without it stdin is /dev/null, as a hook test would have.
        `env` (a dict) is laid over the environment."""
        env = clean_environ()
        env.pop("PLANS_DIR", None)
        env.update(kwargs.get("env") or {})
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
        consistent = result.stdout == "plan tree is consistent\n"
        self.assertEqual(result.returncode, 0 if consistent else 1, result.stderr)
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
        # What these cases assert is validation; whether a rule is routed yet is
        # `Route`'s to test, and none of these trees has been routed.
        lines = [line for line in self.drift() if not line.startswith("  unrouted check:")]
        lines = lines or ["plan tree is consistent"]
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
        self.assertEqual(self.run_plans("route").returncode, 0)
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

    def assertBareGo(self, result):
        """Nothing matched or only silent rules: exit 0 and the one verdict line."""
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "GATES GO\n", ""))

    def test_project_rule_refuses_a_browser_tool(self):
        # A per-project tool ban is a `check:` on that project's plan (no hook code):
        # here the browser's click tool, with the alternatives in the refusal.
        self.write("a", "check:\n  - PreToolUse:mcp__claude-in-chrome__computer "
                        "echo 'Use javascript_tool, get_page_text or navigate instead'; exit 1")
        result = self.gate("PreToolUse:mcp__claude-in-chrome__computer",
                           stdin=b'{"tool_name": "mcp__claude-in-chrome__computer"}')
        self.assertEqual(result.returncode, 2)
        self.assertIn("GATES NO-GO: Use javascript_tool, get_page_text or navigate instead",
                      result.stderr)
        self.assertBareGo(self.gate("PreToolUse:mcp__claude-in-chrome__navigate"))

    def test_pass_and_fail(self):
        self.check_script("ok.sh", "exit 0")
        self.check_script("bad.sh", "echo first reason\necho second reason >&2\nexit 3")
        self.write("a", "check:\n  - PreToolUse:Bash ./ok.sh\n  - PreToolUse:Bash ./bad.sh")
        result = self.gate("PreToolUse:Bash")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "GO a ./ok.sh\n")
        self.assertEqual(result.stderr,
                         "NO-GO a ./bad.sh\n  first reason\n  second reason\n"
                         "GATES NO-GO: first reason\n")

    def test_failure_output_capped_at_five_lines(self):
        self.check_script("loud.sh", "for i in 1 2 3 4 5 6 7; do echo line $i; done; exit 1")
        self.write("a", "check:\n  - Stop ./loud.sh")
        result = self.gate("Stop")
        self.assertEqual(result.stderr.splitlines(),
                         ["NO-GO a ./loud.sh"] + ["  line {}".format(i) for i in range(1, 6)]
                         + ["GATES NO-GO: line 1"])

    def test_every_check_runs_after_a_failure(self):
        self.write("a", "check:\n  - Stop false\n  - Stop true\n  - Stop false")
        result = self.gate("Stop")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "GO a true\n")
        self.assertEqual(result.stderr,
                         "NO-GO a false\nNO-GO a false\nGATES NO-GO: false; false\n")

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
        self.assertBareGo(self.gate("Stop"))
        self.assertEqual([n for n in os.listdir(self.project) if n.startswith("ran")], [])
        for status in ("live", "trial", "redo"):
            self.write(status, "check:\n  - Stop true")
            self.set_status(status, status)
        self.assertEqual(sorted(self.gate("Stop").stdout.splitlines()),
                         ["GATES GO", "GO live true", "GO redo true", "GO trial true"])

    def test_event_matches_exactly(self):
        self.write("a", "check:\n  - PreToolUse:Agent false\n  - PostToolUse:Bash false")
        self.assertBareGo(self.gate("PreToolUse:Bash"))

    def test_timeout_is_no_go(self):
        self.write("a", "check:\n  - Stop echo started; sleep 30")
        start = time.time()
        result = self.gate("Stop", "--timeout", "1")
        self.assertLess(time.time() - start, 15)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr,
                         "NO-GO a echo started; sleep 30\n  timed out after 1s\n  started\n"
                         "GATES NO-GO: echo started; sleep 30: timed out after 1s\n")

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
        last = result.stderr.splitlines()[-1]
        self.assertTrue(last.startswith("GATES NO-GO: true: "), last)
        self.assertTrue(last.endswith("; true: no cwd: to run in"), last)

    def test_several_failures_in_order_in_one_line(self):
        self.check_script("one.sh", "echo one broke\necho more\nexit 1")
        self.check_script("two.sh", "echo two broke; exit 1")
        self.write("a", "check:\n  - Stop ./one.sh\n  - Stop true\n  - Stop ./two.sh")
        result = self.gate("Stop")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "GO a true\n")
        self.assertEqual(result.stderr.splitlines()[-1], "GATES NO-GO: one broke; two broke")
        self.assertNotIn("GATES GO", result.stdout)

    def test_silent_failure_reason_is_the_command(self):
        self.write("a", "check:\n  - Stop exit 1")
        result = self.gate("Stop")
        self.assertEqual(result.stderr, "NO-GO a exit 1\nGATES NO-GO: exit 1\n")

    def test_no_matching_checks(self):
        self.write("a", "check:\n  - manual false")
        self.assertBareGo(self.gate("Stop"))

    def test_rule_free_tree_passes_every_event(self):
        self.write("a", "note: no rules here")
        self.write("b", "parent: a", cwd=False)
        for event in ("PreToolUse:Bash", "PostToolUse:Edit", "PreToolUse:Agent", "Stop",
                      "SubagentStop", "git:pre-push", "manual"):
            with self.subTest(event=event):
                self.assertBareGo(self.gate(event))
                self.assertBareGo(self.gate(event, "--cwd", self.project))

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
                                 (0, "GO here true\nGATES GO\n", ""))

    def test_order_is_tree_then_declaration(self):
        self.write("root", "order: 0\ncheck:\n  - Stop echo root")
        self.write("late", "parent: root\norder: 2\ncheck:\n  - Stop echo late")
        self.write("early", "parent: root\norder: 1\ncheck:\n"
                            "  - Stop echo early-1\n  - Stop echo early-2")
        self.write("deep", "parent: early\ncheck:\n  - Stop echo deep")
        self.assertEqual(self.gate("Stop").stdout.splitlines(), [
            "GO root echo root", "GO early echo early-1", "GO early echo early-2",
            "GO deep echo deep", "GO late echo late", "GATES GO"])

    def test_active_child_of_a_done_parent_runs(self):
        self.write("root", "check:\n  - Stop echo root")
        self.set_status("root", "done")
        self.write("kid", "parent: root\ncheck:\n  - Stop echo kid")
        self.assertEqual(self.gate("Stop").stdout, "GO kid echo kid\nGATES GO\n")

    def test_manual_runs_manual_checks(self):
        self.write("a", "check:\n  - manual echo by hand\n  - Stop echo not now")
        result = self.gate("manual")
        self.assertEqual((result.returncode, result.stdout), (0, "GO a echo by hand\nGATES GO\n"))

    def test_unknown_event_fails_closed(self):
        self.write("a", "note: n")
        for event in ("Bogus", "PreToolUse", "PreToolUse:", "stop"):
            with self.subTest(event=event):
                result = self.gate(event)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (2, "", "unknown event: {}\n".format(event)))

    def test_default_timeout_is_longer_for_git_events(self):
        import planrules
        self.assertEqual(planrules.default_timeout("Stop"), 20)
        self.assertEqual(planrules.default_timeout("PreToolUse:Bash"), 20)
        self.assertEqual(planrules.default_timeout("git:pre-push"), 300)
        self.assertLess(planrules.default_timeout("Stop"), planrules.HOOK_TIMEOUT)

    def test_gate_command_passes_the_event_default_unless_timeout_given(self):
        import planrules
        seen = []
        real = planrules.gate
        planrules.gate = lambda plans, event, cwd, timeout, *rest: seen.append(timeout) or 0
        old_argv, old_stdin = sys.argv, sys.stdin
        # gate reads the hook JSON from stdin; the suite's own may never close
        sys.stdin = io.TextIOWrapper(io.BytesIO(b""))
        try:
            for event, extra, want in (("git:pre-push", [], 300), ("Stop", [], 20),
                                       ("git:pre-push", ["--timeout", "7"], 7)):
                sys.argv = ["plans", "gate", event, "--plans-dir", self.plans] + extra
                with self.assertRaises(SystemExit):
                    plantree.main()
                self.assertEqual(seen.pop(), want, (event, extra))
        finally:
            planrules.gate = real
            sys.argv, sys.stdin = old_argv, old_stdin

    def test_missing_event_or_tree_fails_closed(self):
        result = self.run_plans("gate")
        self.assertEqual((result.returncode, result.stderr), (2, "usage: plans gate <event>\n"))
        shutil.rmtree(self.plans)
        result = self.gate("Stop")
        self.assertEqual((result.returncode, result.stderr),
                         (2, "no plans directory: {}\n".format(self.plans)))


FOREIGN = collections.OrderedDict((
    ("env", collections.OrderedDict((("PLANS_DIR", "$HOME/plans"), ("Z", "é")))),
    ("hooks", collections.OrderedDict((
        ("SessionStart", [{"hooks": [{"type": "command", "command": "echo hi", "timeout": 5}]}]),
        ("PreToolUse", [collections.OrderedDict((
            ("matcher", "Bash"),
            ("hooks", [{"type": "command", "command": "python3 guard.py"}])))]),
    ))),
    ("model", "opus"),
))


class Route(Tree):
    """`plans route`, and the `unrouted check` drift, under a throwaway `HOME` --
    the tree and the project both live in it, so what route writes is spelt
    `"$HOME"/...`, and `$HOME/.local/bin/plans` runs this checkout."""

    def setUp(self):
        super(Route, self).setUp()
        self.home = os.path.realpath(self.root)
        self.project = os.path.join(self.home, "project")
        self.plans = os.path.join(self.home, "plans")
        shim = os.path.join(self.home, ".local", "bin", "plans")
        os.makedirs(os.path.dirname(shim))
        with open(shim, "w") as handle:
            handle.write('#!/bin/sh\nexec {} {} "$@"\n'.format(
                sys.executable, os.path.join(TOOLS, "plantree.py")))
        os.chmod(shim, 0o755)
        self.settings = os.path.join(self.project, ".claude", "settings.json")
        self.env = {"HOME": self.home, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

    def route(self):
        return self.run_plans("route", env=self.env)

    def git(self, *args):
        env = clean_environ()
        env.update(self.env)
        return subprocess.run(["git"] + list(args), cwd=self.project,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)

    def git_init(self):
        self.assertEqual(self.git("init", "-q").returncode, 0)
        return os.path.join(self.project, ".git", "hooks")

    def put_settings(self, settings=FOREIGN, text=None):
        os.makedirs(os.path.dirname(self.settings), exist_ok=True)
        if text is None:
            text = json.dumps(settings, indent=2, ensure_ascii=False) + "\n"
        with open(self.settings, "w", encoding="utf-8") as handle:
            handle.write(text)
        return text.encode("utf-8")

    def read_bytes(self, path):
        with open(path, "rb") as handle:
            return handle.read()

    def read_settings(self):
        with open(self.settings, encoding="utf-8") as handle:
            return json.load(handle, object_pairs_hook=collections.OrderedDict)

    def foreign(self):
        """A fresh, mutable copy of `FOREIGN`."""
        return json.loads(json.dumps(FOREIGN), object_pairs_hook=collections.OrderedDict)

    def command(self, event):
        return ('"$HOME"/.local/bin/plans gate {} --plans-dir "$HOME"/plans '
                '--cwd "$HOME"/project'.format(event))

    def group(self, event, matcher=None):
        group = collections.OrderedDict()
        if matcher:
            group["matcher"] = matcher
        group["hooks"] = [collections.OrderedDict((
            ("type", "command"), ("command", self.command(event)), ("timeout", 60)))]
        return group

    def snapshot(self, top):
        """Every path under `top`, with its mode and, for a file, its bytes."""
        out = {}
        for here, dirs, files in os.walk(top):
            for name in dirs + files:
                path = os.path.join(here, name)
                info = os.lstat(path)
                data = self.read_bytes(path) if stat.S_ISREG(info.st_mode) else None
                out[os.path.relpath(path, top)] = (info.st_mode, data)
        return out

    def test_foreign_content_kept_own_group_added(self):
        original = self.put_settings()
        self.write("a", "check:\n  - PreToolUse:Bash true\n  - PreToolUse:Agent true")
        result = self.route()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout.splitlines(), [
            "  added          PreToolUse:Bash in " + self.settings,
            "  added          PreToolUse:Agent in " + self.settings,
            "  kept a copy    " + self.settings + ".before-plans-route"])
        expected = self.foreign()
        expected["hooks"]["PreToolUse"] += [self.group("PreToolUse:Bash", "Bash"),
                                            self.group("PreToolUse:Agent", "Agent")]
        self.assertEqual(json.dumps(self.read_settings()), json.dumps(expected))
        self.assertEqual(self.read_bytes(self.settings + ".before-plans-route"), original)

    def test_second_run_is_already_and_changes_nothing(self):
        self.put_settings()
        self.write("a", "check:\n  - Stop true")
        self.assertEqual(self.route().returncode, 0)
        after = self.read_bytes(self.settings)
        backup = self.read_bytes(self.settings + ".before-plans-route")
        listing = sorted(os.listdir(os.path.dirname(self.settings)))
        result = self.route()
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, "  already        Stop in " + self.settings + "\n", ""))
        self.assertEqual(self.read_bytes(self.settings), after)
        self.assertEqual(self.read_bytes(self.settings + ".before-plans-route"), backup)
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.settings))), listing)

    def test_removing_the_check_removes_only_the_own_group(self):
        original = self.put_settings()
        self.write("a", "check:\n  - PreToolUse:Bash true\n  - Stop true")
        self.assertEqual(self.route().returncode, 0)
        self.write("a", "note: no rules any more")
        result = self.route()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout.splitlines(), [
            "  removed        PreToolUse:Bash in " + self.settings,
            "  removed        Stop in " + self.settings])
        # The Stop list was route's and goes with its group; the PreToolUse list
        # was there before and keeps its foreign group.
        self.assertEqual(self.read_bytes(self.settings), original)

    def test_one_event_removed_others_kept(self):
        self.put_settings()
        self.write("a", "check:\n  - Stop true\n  - SubagentStop true")
        self.route()
        self.write("a", "check:\n  - SubagentStop true")
        result = self.route()
        self.assertEqual(result.stdout.splitlines(), [
            "  removed        Stop in " + self.settings,
            "  already        SubagentStop in " + self.settings])
        hooks = self.read_settings()["hooks"]
        self.assertNotIn("Stop", hooks)
        self.assertEqual(hooks["SubagentStop"], [self.group("SubagentStop")])

    def test_matchers(self):
        self.put_settings()
        self.write("a", "check:\n  - Stop true\n  - SubagentStop true\n"
                        "  - PostToolUse:Edit true\n  - manual true")
        self.assertEqual(self.route().returncode, 0)
        hooks = self.read_settings()["hooks"]
        self.assertEqual(hooks["Stop"], [self.group("Stop")])
        self.assertNotIn("matcher", hooks["Stop"][0])
        self.assertEqual(hooks["SubagentStop"], [self.group("SubagentStop")])
        self.assertEqual(hooks["PostToolUse"], [self.group("PostToolUse:Edit", "Edit")])
        self.assertNotIn("manual", json.dumps(hooks))

    def test_any_status_routed_and_each_event_once(self):
        self.write("a", "check:\n  - Stop true\n  - Stop false")
        self.write("b", "status: done\ncheck:\n  - Stop true\n  - PostToolUse:Bash true")
        self.write("c", "check:\n  - Bogus true\n  - PreToolUse: true")
        self.assertEqual(self.route().returncode, 0)
        self.assertEqual(json.dumps(self.read_settings()), json.dumps({"hooks": {
            "Stop": [self.group("Stop")],
            "PostToolUse": [self.group("PostToolUse:Bash", "Bash")]}}))

    def test_absent_settings_created_without_a_copy(self):
        self.write("a", "check:\n  - Stop true")
        result = self.route()
        self.assertEqual(result.stdout, "  added          Stop in " + self.settings + "\n")
        self.assertEqual(json.dumps(self.read_settings()),
                         json.dumps({"hooks": {"Stop": [self.group("Stop")]}}))
        self.assertEqual(os.listdir(os.path.dirname(self.settings)), ["settings.json"])
        self.write("a", "note: none")
        self.route()
        self.assertEqual(self.read_settings(), {})

    def test_own_group_naming_another_tree_is_replaced_in_place(self):
        stale = self.group("Stop")
        stale["hooks"][0]["command"] = stale["hooks"][0]["command"].replace(
            '"$HOME"/plans', '"$HOME"/elsewhere')
        theirs = {"hooks": [{"type": "command", "command": "x"}]}
        settings = self.foreign()
        settings["hooks"]["Stop"] = [stale, theirs]
        self.put_settings(settings)
        self.write("a", "check:\n  - Stop true")
        result = self.route()
        self.assertEqual(result.stdout.splitlines()[:2], [
            "  removed        Stop in " + self.settings,
            "  added          Stop in " + self.settings])
        self.assertEqual(self.read_settings()["hooks"]["Stop"], [self.group("Stop"), theirs])

    def test_mixed_group_is_not_ours(self):
        settings = self.foreign()
        settings["hooks"]["Stop"] = [{"hooks": [
            {"type": "command", "command": "plans gate Stop"},
            {"type": "command", "command": "echo mine"}]}]
        original = self.put_settings(settings)
        self.write("a", "note: none")
        result = self.route()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(self.read_bytes(self.settings), original)

    def test_invalid_json_left_alone(self):
        original = self.put_settings(text='{"env": {,}\n')
        self.write("a", "check:\n  - Stop true")
        result = self.route()
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertTrue(result.stderr.startswith(self.settings + ": not valid JSON"))
        self.assertTrue(result.stderr.endswith(", left alone\n"))
        self.assertEqual(self.read_bytes(self.settings), original)
        self.assertEqual(os.listdir(os.path.dirname(self.settings)), ["settings.json"])

    def test_wrong_shape_left_alone(self):
        self.write("a", "check:\n  - Stop true")
        for text in ('[]\n', '{"hooks": []}\n', '{"hooks": {"Stop": {}}}\n'):
            with self.subTest(text=text):
                original = self.put_settings(text=text)
                result = self.route()
                self.assertEqual(result.returncode, 1)
                self.assertIn("not the shape of a settings file", result.stderr)
                self.assertEqual(self.read_bytes(self.settings), original)

    def test_rule_free_tree_writes_nothing(self):
        hooks = self.git_init()
        self.put_settings()
        with open(os.path.join(self.project, "file.txt"), "w") as handle:
            handle.write("x\n")
        bare = os.path.join(self.home, "bare")
        os.makedirs(bare)
        self.write("a", "note: no rules")
        self.write("b", "parent: a")
        self.write("c", "parent: a", cwd=bare)
        self.write("d", "parent: a", cwd=os.path.join(self.home, "gone"))
        self.write("e", "parent: a", cwd=False)
        before = self.snapshot(self.home)
        result = self.route()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(self.snapshot(self.home), before)
        self.assertFalse(os.path.exists(os.path.join(bare, ".claude")))
        self.assertFalse(os.path.exists(os.path.join(hooks, "pre-push")))

    def test_pre_push_written_kept_and_removed(self):
        hooks = self.git_init()
        self.write("a", "check:\n  - git:pre-push true")
        result = self.route()
        path = os.path.join(hooks, "pre-push")
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, "  added          git:pre-push in " + path + "\n", ""))
        self.assertEqual(self.read_bytes(path).decode(), (
            "#!/bin/sh\n"
            "# written by plans route -- do not edit, rerun plans route\n"
            "exec " + self.command("git:pre-push") + ' "$@"\n'))
        self.assertTrue(os.access(path, os.X_OK))
        self.assertFalse(os.path.exists(os.path.dirname(self.settings)))
        before = self.snapshot(hooks)
        result = self.route()
        self.assertEqual(result.stdout, "  already        git:pre-push in " + path + "\n")
        self.assertEqual(self.snapshot(hooks), before)
        self.write("a", "note: none")
        result = self.route()
        self.assertEqual(result.stdout.splitlines(), [
            "  removed        git:pre-push in " + path,
            "  kept a copy    " + path + ".before-plans-route"])
        self.assertFalse(os.path.exists(path))

    def test_foreign_pre_push_refused(self):
        hooks = self.git_init()
        path = os.path.join(hooks, "pre-push")
        with open(path, "w") as handle:
            handle.write("#!/bin/sh\nexit 0\n")
        os.chmod(path, 0o755)
        before = self.snapshot(hooks)
        self.write("a", "check:\n  - git:pre-push true\n  - Stop true")
        result = self.route()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "pre-push exists and is not ours: " + path + "\n")
        self.assertEqual(self.snapshot(hooks), before)
        # The rest is still routed; only the refused file is left as it was.
        self.assertEqual(result.stdout, "  added          Stop in " + self.settings + "\n")
        self.write("a", "note: none")
        result = self.route()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(self.snapshot(hooks), before)

    def test_pre_push_outside_a_repository_refused(self):
        self.write("a", "check:\n  - git:pre-push true")
        result = self.route()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "not a git repository, git:pre-push not routed: {}\n"
                         .format(self.project))

    def test_push_blocked_then_allowed_end_to_end(self):
        self.git_init()
        remote = os.path.join(self.home, "remote.git")
        self.assertEqual(self.git("init", "-q", "--bare", remote).returncode, 0)
        with open(os.path.join(self.project, "f"), "w") as handle:
            handle.write("1\n")
        self.git("add", "f")
        self.assertEqual(self.git("commit", "-qm", "one").returncode, 0)
        self.git("remote", "add", "origin", remote)
        check = os.path.join(self.project, "check.sh")
        with open(check, "w") as handle:
            handle.write("#!/bin/sh\ncat > pushed.txt\ntest -e allow || "
                         "{ echo not allowed; exit 1; }\n")
        os.chmod(check, 0o755)
        self.write("a", "check:\n  - git:pre-push ./check.sh")
        self.assertEqual(self.route().returncode, 0)

        def pushed():
            return self.git("--git-dir", remote, "rev-parse", "-q", "--verify",
                            "refs/heads/main").returncode == 0

        blocked = self.git("push", "-q", "origin", "HEAD:refs/heads/main")
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn(b"NO-GO a ./check.sh\n  not allowed\n", blocked.stderr)
        self.assertFalse(pushed())
        open(os.path.join(self.project, "allow"), "w").close()
        allowed = self.git("push", "-q", "origin", "HEAD:refs/heads/main")
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertTrue(pushed())
        # git's own line on the hook's stdin reached the check unchanged.
        self.assertIn(b" refs/heads/main ", self.read_bytes(
            os.path.join(self.project, "pushed.txt")))

    def test_settings_command_runs_the_gate(self):
        self.write("a", "check:\n  - PreToolUse:Bash cat > seen.json\n  - Stop false")
        self.route()
        command = self.read_settings()["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        env = clean_environ()
        env.update(self.env)
        # The hook names its tree, so a session's own PLANS_DIR cannot redirect it.
        env["PLANS_DIR"] = os.path.join(self.home, "nowhere")
        result = subprocess.run(["/bin/sh", "-c", command], input=b'{"tool_name": "Bash"}',
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                cwd="/")
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, b"GO a cat > seen.json\nGATES GO\n", b""))
        self.assertEqual(self.read_bytes(os.path.join(self.project, "seen.json")),
                         b'{"tool_name": "Bash"}')

    def test_check_sees_plans_dir(self):
        self.write("a", "check:\n  - PreToolUse:Bash printenv PLANS_DIR")
        env = {"PLANS_DIR": os.path.join(self.root, "elsewhere")}
        result = self.run_plans("gate", "PreToolUse:Bash", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "GO a printenv PLANS_DIR\nGATES GO\n")
        self.write("b", "check:\n  - PreToolUse:Edit test \"$PLANS_DIR\" = %s" % self.plans)
        result = self.run_plans("gate", "PreToolUse:Edit")
        self.assertEqual((result.returncode, result.stderr), (0, ""))

    def test_unrouted_drift(self):
        self.git_init()
        self.write("a", "check:\n  - Stop true\n  - Stop true\n  - git:pre-push true\n"
                        "  - manual true")
        self.write("b", "status: done\ncheck:\n  - PostToolUse:Bash true")
        self.write("c", "status: backlog\ncheck:\n  - PostToolUse:Edit true")
        result = self.run_plans("check", env=self.env)
        self.assertEqual(result.stdout.splitlines(), [
            "  unrouted check: a.md -> Stop (run plans route)",
            "  unrouted check: a.md -> git:pre-push (run plans route)"])
        self.assertEqual(self.route().returncode, 0)
        result = self.run_plans("check", env=self.env)
        self.assertEqual(result.stdout, "plan tree is consistent\n")

    def test_check_exit_code(self):
        self.write("a", "")
        result = self.run_plans("check")
        self.assertEqual((result.returncode, result.stdout),
                         (0, "plan tree is consistent\n"))
        self.write("b", "parent: nosuch")
        result = self.run_plans("check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("nosuch", result.stdout)
        self.assertEqual(self.run_plans("--color", "never").returncode, 0)

    def test_unrouted_reads_only(self):
        self.git_init()
        self.write("a", "check:\n  - Stop true\n  - git:pre-push true")
        before = self.snapshot(self.home)
        self.run_plans("check", env=self.env)
        self.run_plans("--color", "never", env=self.env)
        self.assertEqual(self.snapshot(self.home), before)

    def test_unrouted_ignores_which_tree(self):
        stale = self.group("Stop")
        stale["hooks"][0]["command"] = stale["hooks"][0]["command"].replace(
            '"$HOME"/plans', '"$HOME"/elsewhere')
        self.put_settings({"hooks": {"Stop": [stale]}})
        self.write("a", "check:\n  - Stop true")
        self.assertEqual(self.run_plans("check", env=self.env).stdout,
                         "plan tree is consistent\n")

    def test_trailing_arguments_only_for_gate(self):
        self.write("a", "check:\n  - git:pre-push true")
        result = self.run_plans("gate", "git:pre-push", "origin", "/some/url")
        self.assertEqual((result.returncode, result.stdout), (0, "GO a true\nGATES GO\n"))
        result = self.run_plans("check", "x", "extra")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unrecognized arguments: extra", result.stderr)

    def test_shell_path(self):
        import planrules
        old = os.environ.get("HOME")
        os.environ["HOME"] = "/h/me"
        try:
            self.assertEqual(planrules.shell_path("/h/me/a b/c"), "\"$HOME\"/'a b/c'")
            self.assertEqual(planrules.shell_path("/h/me/.claude/plans"),
                             '"$HOME"/.claude/plans')
            self.assertEqual(planrules.shell_path("/h/me"), '"$HOME"')
            self.assertEqual(planrules.shell_path("/h/mine/x"), "/h/mine/x")
            self.assertEqual(planrules.shell_path("/srv/a b"), "'/srv/a b'")
        finally:
            os.environ["HOME"] = old


class HookEnvironment(unittest.TestCase):
    def test_inherited_git_variables_do_not_reach_another_repo(self):
        """The suite run the way a pre-push hook runs it, with GIT_DIR (and
        friends) naming some other repository: that repository is left as it was."""
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        other = os.path.join(root, "other")
        env = clean_environ()
        env.update({"HOME": root, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_AUTHOR_NAME": "x", "GIT_AUTHOR_EMAIL": "x@x",
                    "GIT_COMMITTER_NAME": "x", "GIT_COMMITTER_EMAIL": "x@x"})

        def run(*args, **extra):
            full = dict(env, **extra)
            return subprocess.run(["git"] + list(args), cwd=root, env=full,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        self.assertEqual(run("init", "-q", other).returncode, 0)
        self.assertEqual(run("-C", other, "commit", "-q", "--allow-empty", "-m", "base")
                         .returncode, 0)
        hooks = os.path.join(other, ".git", "hooks")
        os.makedirs(hooks, exist_ok=True)
        hook = os.path.join(hooks, "pre-push")
        with open(hook, "w") as handle:
            handle.write("#!/bin/sh\nexit 0\n")
        os.chmod(hook, 0o755)

        def state():
            with open(os.path.join(other, ".git", "config")) as handle:
                config = handle.read()
            log = run("-C", other, "log", "--all", "--format=%H").stdout
            return config, log, sorted(os.listdir(hooks))

        before = state()
        leaky = dict(env, GIT_DIR=os.path.join(other, ".git"), GIT_WORK_TREE=other,
                     GIT_INDEX_FILE=os.path.join(other, ".git", "index"))
        result = subprocess.run(
            [sys.executable, "-m", "unittest", "-q", "test_planrules.Route"],
            cwd=os.path.dirname(os.path.abspath(__file__)), env=leaky,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8"))
        self.assertEqual(state(), before)

    def test_route_and_the_init_tests_leave_the_pushing_repos_hook_intact(self):
        """The hook that vanished on 2026-10-19: under GIT_DIR naming a repo whose
        pre-push is route's own, an in-process route of a tree declaring no
        git:pre-push (planinit.finish does this) must not delete it, and neither
        may the test module that routes."""
        import planrules
        root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        pusher = os.path.join(root, "pusher")
        scratch = os.path.join(root, "scratch")
        for path in (pusher, scratch):
            self.assertEqual(subprocess.run(
                ["git", "init", "-q", path], env=clean_environ(), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE).returncode, 0)
        hook = os.path.join(pusher, ".git", "hooks", "pre-push")
        with open(hook, "w") as handle:
            handle.write("#!/bin/sh\n" + planrules.OWN_MARKER + "\nexit 0\n")
        os.chmod(hook, 0o755)
        with open(hook) as handle:
            before = handle.read()
        leaky = dict(clean_environ(), GIT_DIR=os.path.join(pusher, ".git"),
                     GIT_WORK_TREE=pusher)
        probe = ("import sys; sys.path.insert(0, %r); import planrules; "
                 "sys.exit(0 if planrules.route_git(%r, 'git:pre-push', False, %r) else 1)"
                 % (TOOLS, scratch, root))
        result = subprocess.run([sys.executable, "-c", probe], env=leaky,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8"))
        with open(hook) as handle:
            self.assertEqual(handle.read(), before)
        result = subprocess.run(
            [sys.executable, "-m", "unittest", "-q", "test_planinit_effects"],
            cwd=os.path.dirname(os.path.abspath(__file__)), env=leaky,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8"))
        with open(hook) as handle:
            self.assertEqual(handle.read(), before)


if __name__ == "__main__":
    unittest.main()

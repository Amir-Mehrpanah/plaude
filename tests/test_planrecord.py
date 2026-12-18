"""Tests for `plans record` (`planrecord.py`) and the `last_attempt:` drift rules
in `plans check`.

Run from anywhere:

    python3 -m unittest discover -s ~/.claude/tools/tests

Every test writes into a throwaway plans tree (`test_planrules.Tree`, under
`tempfile.mkdtemp()`) and runs `plantree.py --plans-dir <tree> record` as a
subprocess; the real ~/.claude/plans is never named.
"""

import copy
import datetime
import json
import os
import sys
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_planrules  # noqa: E402
import planrecord  # noqa: E402

HANDOFF = {
    "plan": "a", "finished": True, "commit": "abc1234", "files": ["x.py", "tests/t.py"],
    "measured": [{"claim": "suite passes", "command": "tests/run.sh", "cwd": "/repo",
                  "exit": 0, "output": "OK"}],
    "decided": [{"decision": "refuse", "why": "no guess", "alternatives": ["ignore"]}],
    "unverified": [{"claim": "py3.6", "basis": "inferred", "where": "README"}],
}
VERDICT = {"plan": "a", "verdict": "pass",
           "ran": [{"command": "tests/run.sh", "exit": 0, "output": "OK"}],
           "disagreements": []}
FAIL = dict(VERDICT, verdict="fail",
            disagreements=[{"field": "files", "item": "x.py", "observed": "absent"}])

OUTCOME = """
## Outcome {date}

- commit: `abc1234`
- finished: yes
- verdict: pass

files:
- `x.py`
- `tests/t.py`

measured:
- suite passes
  - command: `tests/run.sh` (cwd `/repo`)
  - exit: 0
  - output:
    ```
    OK
    ```

decided:
- refuse -- no guess
  - alternative: ignore

unverified:
- py3.6 (inferred, README)

verifier ran:
- `tests/run.sh`
  - exit: 0
  - output:
    ```
    OK
    ```

disagreements:
- none
"""


def payload(handoff=HANDOFF, verdict=None):
    body = {"handoff": handoff}
    if verdict is not None:
        body["verdict"] = verdict
    return json.dumps(body).encode("utf-8")


class Record(test_planrules.Tree):

    def setUp(self):
        super().setUp()
        self.path = self.write("a", "", cwd=False)

    def text(self):
        with open(self.path, encoding="utf-8") as handle:
            return handle.read()

    def record(self, handoff=HANDOFF, verdict=None, *flags):
        return self.run_plans("record", *flags, stdin=payload(handoff, verdict))

    def refused(self, result, message=""):
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(message, result.stderr)
        self.assertEqual(result.stdout, "")

    def assertUntouched(self, before):
        self.assertEqual(self.text(), before)

    def frontmatter(self):
        return test_planrules.plantree.parse_frontmatter(self.path)


class Status(Record):

    def test_unfinished_is_live(self):
        result = self.record(dict(HANDOFF, finished=False))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.frontmatter()["status"], "live")

    def test_fail_is_live_even_when_finished(self):
        self.record(HANDOFF, FAIL)
        self.assertEqual(self.frontmatter()["status"], "live")

    def test_pass_with_done_or_trial(self):
        for flag, status in (("--done", "done"), ("--trial", "trial")):
            self.write("a", "", cwd=False)
            result = self.record(HANDOFF, VERDICT, flag)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "recorded a: status {}\n".format(status))
            self.assertEqual(self.frontmatter()["status"], status)

    def test_finished_pass_without_a_flag_is_refused(self):
        before = self.text()
        self.refused(self.record(HANDOFF, VERDICT), "--done, --trial or --live")
        self.assertUntouched(before)

    def test_finished_without_verdict_needs_a_flag(self):
        self.refused(self.record(HANDOFF), "--done, --trial or --live")
        self.assertEqual(self.record(HANDOFF, None, "--done").returncode, 0)
        self.assertEqual(self.frontmatter()["status"], "done")

    def test_flag_contradicting_the_fields_is_refused(self):
        before = self.text()
        self.refused(self.record(dict(HANDOFF, finished=False), None, "--done"), "not finished")
        self.refused(self.record(HANDOFF, FAIL, "--trial"), "not finished")
        self.refused(self.record(HANDOFF, VERDICT, "--done", "--trial"), "exclusive")
        self.assertUntouched(before)

    def test_note_is_not_touched(self):
        self.write("a", "note: keep me", cwd=False)
        self.record(HANDOFF, VERDICT, "--done")
        self.assertEqual(self.frontmatter()["note"], "keep me")


class Live(Record):

    def test_live_on_a_finished_pass_keeps_live_and_removes_the_hold(self):
        self.record(HANDOFF, FAIL)
        result = self.record(dict(HANDOFF, commit="def5678"), VERDICT, "--live")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "recorded a: status live\n")
        self.assertEqual(self.frontmatter()["status"], "live")
        self.assertNotIn("last_attempt", self.frontmatter())
        self.assertEqual(self.text().count("## Outcome"), 2)

    def test_live_with_no_verdict_leaves_the_hold(self):
        self.record(HANDOFF, FAIL)
        result = self.record(dict(HANDOFF, commit="def5678"), None, "--live")
        self.assertEqual(result.returncode, 0, result.stderr)
        fields = self.frontmatter()
        self.assertEqual((fields["status"], fields["last_attempt"]), ("live", "fail"))
        self.assertEqual(self.text().count("## Outcome"), 2)

    def test_live_with_done_or_trial_is_refused(self):
        before = self.text()
        for other in ("--done", "--trial"):
            self.refused(self.record(HANDOFF, VERDICT, "--live", other), "exclusive")
        self.assertUntouched(before)

    def test_live_on_an_unfinished_or_failed_step_is_refused(self):
        before = self.text()
        self.refused(self.record(dict(HANDOFF, finished=False), None, "--live"), "not finished")
        self.refused(self.record(HANDOFF, FAIL, "--live"), "not finished")
        self.assertUntouched(before)

    def test_live_with_note_writes_it_in_the_same_write(self):
        self.write("a", "note: old", cwd=False)
        result = self.record(HANDOFF, VERDICT, "--live", "--note", "step 2 landed abc1234")
        self.assertEqual(result.returncode, 0, result.stderr)
        fields = self.frontmatter()
        self.assertEqual((fields["status"], fields["note"]), ("live", "step 2 landed abc1234"))
        self.assertIn("## Outcome", self.text())


class Note(Record):

    def test_note_is_set_in_the_same_write(self):
        self.write("a", "note: old", cwd=False)
        result = self.record(HANDOFF, VERDICT, "--done", "--note", "landed abc1234 2026-10-15: unverified")
        self.assertEqual(result.returncode, 0, result.stderr)
        fm = self.frontmatter()
        self.assertEqual((fm["status"], fm["note"]), ("done", "landed abc1234 2026-10-15: unverified"))
        self.assertEqual(self.text().count("note:"), 1)

    def test_note_is_added_when_the_node_has_none(self):
        self.record(HANDOFF, None, "--trial", "--note", "n")
        self.assertEqual(self.frontmatter()["note"], "n")

    def test_a_refused_record_writes_no_note(self):
        before = self.text()
        self.refused(self.record(HANDOFF, VERDICT, "--note", "n"), "needs --done, --trial or --live")
        self.assertUntouched(before)

    def test_empty_or_multiline_note_is_refused(self):
        before = self.text()
        for bad in ("", "  ", "a\nb"):
            self.refused(self.record(HANDOFF, VERDICT, "--done", "--note", bad), "--note")
        self.assertUntouched(before)


class Refusals(Record):

    def refuses_nothing_written(self, data, message):
        before = self.text()
        self.refused(self.run_plans("record", "--done", stdin=data), message)
        self.assertUntouched(before)

    def test_not_json(self):
        self.refuses_nothing_written(b"{nope", "not JSON")

    def test_no_stdin(self):
        before = self.text()
        self.refused(self.run_plans("record"), "not JSON")
        self.assertUntouched(before)

    def test_missing_handoff(self):
        self.refuses_nothing_written(b"{}", "missing handoff")

    def test_unknown_plan(self):
        self.refuses_nothing_written(payload(dict(HANDOFF, plan="nope")), "not a known plan")

    def test_missing_required_field(self):
        handoff = copy.deepcopy(HANDOFF)
        del handoff["unverified"]
        self.refuses_nothing_written(payload(handoff), "missing unverified")

    def test_wrong_types(self):
        for key, value in (("finished", "yes"), ("files", "x.py"), ("commit", "XYZ"),
                           ("plan", 3), ("commit", 1234567)):
            self.refuses_nothing_written(payload(dict(HANDOFF, **{key: value})), key)

    def test_unknown_key_in_handoff(self):
        self.refuses_nothing_written(payload(dict(HANDOFF, extra=1)), "unknown key extra")

    def test_exit_must_be_an_integer_not_a_bool(self):
        handoff = copy.deepcopy(HANDOFF)
        handoff["measured"][0]["exit"] = True
        self.refuses_nothing_written(payload(handoff), "exit")

    def test_output_over_the_limit(self):
        handoff = copy.deepcopy(HANDOFF)
        handoff["measured"][0]["output"] = "x" * 2001
        self.refuses_nothing_written(payload(handoff), "over 2000")

    def test_unverified_basis_is_an_enum(self):
        handoff = copy.deepcopy(HANDOFF)
        handoff["unverified"][0]["basis"] = "guessed"
        self.refuses_nothing_written(payload(handoff), "basis")

    def test_verdict_landed_null_is_accepted(self):
        result = self.record(HANDOFF, dict(VERDICT, landed=None), "--live")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_verdict_landed_sha_is_accepted(self):
        result = self.record(HANDOFF, dict(VERDICT, landed="def5678"), "--live")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_verdict_landed_must_be_a_sha_or_null(self):
        for landed in ("nothing", 7):
            self.refuses_nothing_written(payload(HANDOFF, dict(VERDICT, landed=landed)), "landed")

    def test_verdict_shape_and_plan(self):
        self.refuses_nothing_written(payload(HANDOFF, dict(VERDICT, verdict="maybe")), "verdict")
        self.refuses_nothing_written(payload(HANDOFF, dict(VERDICT, plan="b")), "verdict.plan")
        bad = dict(VERDICT)
        del bad["ran"]
        self.refuses_nothing_written(payload(HANDOFF, bad), "missing ran")

    def test_status_that_breaks_the_root_invariant_is_refused(self):
        self.write("r", "status: backlog", cwd=False)
        self.write("a", "parent: r\nstatus: done", cwd=False)
        before = self.text()
        self.refused(self.record(dict(HANDOFF, finished=False)),
                     "root backlog above unfinished work")
        self.assertUntouched(before)

    def test_missing_plans_dir(self):
        self.plans = os.path.join(self.root, "absent")
        self.refused(self.run_plans("record", stdin=payload()), "no plans directory")

    def test_second_record_of_a_commit_is_refused(self):
        self.assertEqual(self.record(HANDOFF, VERDICT, "--done").returncode, 0)
        before = self.text()
        self.refused(self.record(HANDOFF, VERDICT, "--done"), "already records commit abc1234")
        self.assertUntouched(before)

    def test_a_new_commit_appends_a_second_block(self):
        self.record(HANDOFF, FAIL)
        self.assertEqual(self.record(dict(HANDOFF, commit="def5678"), VERDICT,
                                     "--done").returncode, 0)
        self.assertEqual(self.text().count("## Outcome"), 2)

    def test_null_commit_is_never_a_duplicate(self):
        handoff = dict(HANDOFF, commit=None, finished=False)
        self.assertEqual(self.record(handoff).returncode, 0)
        self.assertEqual(self.record(handoff).returncode, 0)
        self.assertEqual(self.text().count("- commit: none"), 2)


class Outcome(Record):

    def test_block_is_byte_for_byte(self):
        before = self.text()
        today = datetime.date.today().isoformat()
        self.record(HANDOFF, VERDICT, "--done")
        self.assertEqual(self.text(), before.replace("status: live", "status: done")
                         + OUTCOME.format(date=today))

    def test_block_without_verdict_and_with_empty_lists(self):
        handoff = dict(HANDOFF, commit=None, finished=False, files=[], measured=[],
                       decided=[], unverified=[])
        block = planrecord.render(handoff, None, "2026-10-11")
        self.assertEqual(block, "\n## Outcome 2026-10-11\n\n- commit: none\n- finished: no\n"
                         "\nfiles:\n- none\n\nmeasured:\n- none\n\ndecided:\n- none\n"
                         "\nunverified:\n- none\n")

    def test_output_with_backticks_gets_a_longer_fence(self):
        lines = planrecord.output_lines("a ``` b\nc")
        self.assertEqual(lines[1], "    ````")
        self.assertEqual(lines[-1], "    ````")
        self.assertEqual(lines[2:-1], ["    a ``` b", "    c"])

    def test_prose_is_never_read(self):
        # A body that already holds a commit line in prose is not a duplicate; only
        # a block's own `- commit:` line is.
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write("\nlanded as abc1234, see below\n")
        self.assertEqual(self.record(HANDOFF, VERDICT, "--done").returncode, 0)


class Hold(Record):

    def test_fail_sets_the_hold(self):
        self.record(HANDOFF, FAIL)
        fields = self.frontmatter()
        self.assertEqual((fields["status"], fields["last_attempt"]), ("live", "fail"))
        self.assertEqual(self.record(HANDOFF, FAIL).returncode, 2)

    def test_hold_is_in_the_same_write_as_the_outcome(self):
        result = self.record(HANDOFF, FAIL)
        self.assertEqual(result.stdout, "recorded a: status live (held)\n")
        self.assertIn("- verdict: fail", self.text())

    def test_no_hold_suppresses_it(self):
        self.record(HANDOFF, FAIL, "--no-hold")
        self.assertNotIn("last_attempt", self.frontmatter())
        self.assertIn("- verdict: fail", self.text())

    def test_no_hold_clears_an_earlier_hold(self):
        self.record(HANDOFF, FAIL)
        self.record(dict(HANDOFF, commit="def5678"), FAIL, "--no-hold")
        self.assertNotIn("last_attempt", self.frontmatter())

    def test_pass_removes_it(self):
        self.record(HANDOFF, FAIL)
        self.record(dict(HANDOFF, commit="def5678"), VERDICT, "--done")
        self.assertNotIn("last_attempt", self.frontmatter())

    def test_a_record_without_a_verdict_leaves_it(self):
        self.record(HANDOFF, FAIL)
        self.record(dict(HANDOFF, commit="def5678", finished=False))
        self.assertEqual(self.frontmatter()["last_attempt"], "fail")

    def test_the_key_keeps_one_line(self):
        self.record(HANDOFF, FAIL)
        self.record(dict(HANDOFF, commit="def5678"), FAIL)
        self.assertEqual(self.text().count("last_attempt:"), 1)


class Drift(Record):

    def test_fail_on_a_live_node_is_consistent(self):
        self.write("a", "last_attempt: fail", cwd=False)
        self.assertEqual(self.drift(), ["plan tree is consistent"])

    def test_other_value_is_drift(self):
        self.write("a", "last_attempt: retry", cwd=False)
        self.assertEqual(self.drift(), ["  unknown last_attempt: a.md -> 'retry'"])

    def test_empty_value_is_drift(self):
        self.write("a", "last_attempt:", cwd=False)
        self.assertEqual(self.drift(), ["  unknown last_attempt: a.md -> ''"])

    def test_closed_nodes_cannot_be_held(self):
        for status in ("done", "stale"):
            self.write("a", "last_attempt: fail", cwd=False)
            self.record(HANDOFF, None, "--done")  # leaves the key; status set by hand next
            with open(self.path, encoding="utf-8") as handle:
                text = handle.read().replace("status: done", "status: " + status)
            with open(self.path, "w", encoding="utf-8") as handle:
                handle.write(text)
            self.assertEqual(self.drift(),
                             ["  last_attempt on a {} node: a.md".format(status)])


if __name__ == "__main__":
    unittest.main()

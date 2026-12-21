import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import tuidrift  # noqa: E402

BASE = {"claudeCode": "2.1.353", "agentSdk": "0.3.353"}
SAME = {"claude": "2.1.353", "npm_claude_code": "2.1.353", "npm_agent_sdk": "0.3.353",
        "sdk_installed": "0.3.353", "sdk_claude_code": "2.1.353"}

CHANGELOG = """# Changelog

## 2.1.360

- Footer now shows the agent count
- Fixed a crash in MCP reconnect

## 2.1.354

* New keybinding: ctrl+g opens the editor

## 2.1.353

- Old entry, already in the baseline
"""


class Isolated(unittest.TestCase):
    def setUp(self):
        self.config = tempfile.mkdtemp(prefix="tuidrift-")
        patch = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.config})
        patch.start()
        self.addCleanup(patch.stop)


class StampGate(Isolated):
    def test_due_without_stamp_then_not_within_a_day(self):
        self.assertTrue(tuidrift.due(now=1000.0))
        tuidrift.stamp(now=1000.0)
        self.assertFalse(tuidrift.due(now=1000.0 + tuidrift.DAY - 1))
        self.assertTrue(tuidrift.due(now=1000.0 + tuidrift.DAY))

    def test_stamp_from_the_future_is_stale(self):
        tuidrift.stamp(now=5000.0)
        self.assertTrue(tuidrift.due(now=10.0))

    def test_kick_forks_once_a_day(self):
        with mock.patch.object(tuidrift, "disabled", return_value=None), \
                mock.patch.object(tuidrift.subprocess, "Popen") as popen:
            self.assertTrue(tuidrift.kick(now=1000.0))
            self.assertFalse(tuidrift.kick(now=2000.0))
            self.assertTrue(tuidrift.kick(now=1000.0 + tuidrift.DAY))
        self.assertEqual(popen.call_count, 2)
        self.assertTrue(popen.call_args.kwargs["start_new_session"])

    def test_kick_is_off_in_a_sandbox_and_with_the_switch(self):
        # the suite's temp HOME is a sandbox
        self.assertTrue(tuidrift.disabled().startswith("sandbox"))
        with mock.patch.object(tuidrift.subprocess, "Popen") as popen:
            self.assertFalse(tuidrift.kick())
        popen.assert_not_called()
        with mock.patch.dict(os.environ, {"PLAUDE_TUIDRIFT": "0"}):
            self.assertEqual(tuidrift.disabled(), "PLAUDE_TUIDRIFT=0")

    def test_kick_never_raises(self):
        with mock.patch.object(tuidrift, "disabled", return_value=None), \
                mock.patch.object(tuidrift.subprocess, "Popen", side_effect=OSError("no")):
            self.assertFalse(tuidrift.kick(now=1.0))


class Versions(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(tuidrift.parse_version("2.1.353 (Claude Code)\n"), (2, 1, 353))
        self.assertIsNone(tuidrift.parse_version("command not found"))
        self.assertIsNone(tuidrift.parse_version(None))

    def test_numeric_not_lexical(self):
        self.assertGreater(tuidrift.parse_version("2.1.1000"), tuidrift.parse_version("2.1.353"))

    def test_same_is_no_drift(self):
        self.assertEqual(tuidrift.compare(BASE, SAME), [])

    def test_newer_and_older(self):
        found = dict(SAME, claude="2.1.360", npm_agent_sdk="0.3.300")
        drift = {d["what"]: d for d in tuidrift.compare(BASE, found)}
        self.assertEqual(drift["installed claude"]["direction"], "newer")
        self.assertEqual(drift["npm @anthropic-ai/claude-agent-sdk"]["direction"], "older")
        self.assertEqual(len(drift), 2)

    def test_unknown_is_not_drift(self):
        self.assertEqual(tuidrift.compare(BASE, dict.fromkeys(SAME)), [])

    def test_baseline_file_is_the_record(self):
        base = tuidrift.baseline()
        self.assertIsNotNone(tuidrift.parse_version(base["claudeCode"]))
        self.assertIsNotNone(tuidrift.parse_version(base["agentSdk"]))

    def test_gather_reads_installed_sdk(self):
        tools = tempfile.mkdtemp()
        sdk = os.path.join(tools, "tui", "node_modules", "@anthropic-ai", "claude-agent-sdk")
        os.makedirs(sdk)
        with open(os.path.join(sdk, "package.json"), "w") as handle:
            json.dump({"version": "0.3.353", "claudeCodeVersion": "2.1.353"}, handle)
        answers = {"claude": "2.1.353 (Claude Code)\n"}
        found = tuidrift.gather(tools, runner=lambda argv, t: answers.get(argv[0]))
        self.assertEqual(found, dict(SAME, npm_claude_code=None, npm_agent_sdk=None))


class Changelog(unittest.TestCase):
    def test_between_and_ui_flags(self):
        lines = tuidrift.changelog_between(CHANGELOG, "2.1.353", "2.1.360")
        self.assertEqual([e["version"] for e in lines], ["2.1.360", "2.1.360", "2.1.354"])
        self.assertEqual([e["ui"] for e in lines], [True, False, True])

    def test_capture_diff_masks_numbers(self):
        kept, fresh = tempfile.mkdtemp(), tempfile.mkdtemp()
        for d, a, b in ((kept, "Sleeper 1  12s", "footer"), (fresh, "Sleeper 1  40s", "footer!")):
            with open(os.path.join(d, "real-1-agents.txt"), "w") as handle:
                handle.write(a + "\n")
            with open(os.path.join(d, "real-2-agents-later.txt"), "w") as handle:
                handle.write(b + "\n")
        self.assertEqual(tuidrift.diff_captures(fresh, kept),
                         [{"file": "real-2-agents-later.txt", "changed": 1}])


class OfflineAndTimeout(Isolated):
    def test_run_times_out_to_none(self):
        start = time.time()
        self.assertIsNone(tuidrift.run(["sleep", "5"], timeout=0.3))
        self.assertLess(time.time() - start, 3)

    def test_run_missing_command_is_none(self):
        self.assertIsNone(tuidrift.run(["no-such-command-tuidrift"]))

    def test_fetch_unreachable_is_none(self):
        self.assertIsNone(tuidrift.fetch("http://127.0.0.1:9/none", timeout=1))

    def test_offline_check_reports_no_drift(self):
        found = dict(SAME, npm_claude_code=None, npm_agent_sdk=None)
        report = tuidrift.check(gatherer=lambda tools: found, fetcher=lambda: None,
                                captures=None, notify=None, now=time.time())
        self.assertEqual(report["drift"], [])
        line = tuidrift.summary(report)
        self.assertTrue(line.startswith("no drift"))
        self.assertIn("not learned: npm @anthropic-ai/claude-code", line)

    def test_changelog_unreachable_is_recorded(self):
        found = dict(SAME, npm_claude_code="2.1.360")
        report = tuidrift.check(gatherer=lambda tools: found, fetcher=lambda: None,
                                captures=None, notify=None)
        self.assertEqual(report["changelog_error"], "unreachable")
        self.assertIsNone(report["changelog"])


class Report(Isolated):
    def test_drift_pops_up_and_reaches_doctor(self):
        found = dict(SAME, claude="2.1.360", npm_claude_code="2.1.360")
        said, ran = [], []
        report = tuidrift.check(gatherer=lambda tools: found, fetcher=lambda: CHANGELOG,
                                captures=lambda tools: ran.append(1) or
                                [{"file": "real-1-agents.txt", "changed": 3}],
                                notify=lambda title, body: said.append(body))
        self.assertEqual(ran, [1])  # installed claude moved: the harness reruns
        self.assertEqual(len(said), 1)
        self.assertIn("installed claude 2.1.360 (baseline 2.1.353)", said[0])
        self.assertIn("2 UI-relevant changelog lines", said[0])
        self.assertIn("captures differ: real-1-agents.txt", said[0])
        drifted, detail = tuidrift.doctor_finding()
        self.assertTrue(drifted)
        self.assertEqual(detail, tuidrift.summary(report))

    def test_published_only_skips_the_harness(self):
        found = dict(SAME, npm_claude_code="2.1.360")
        ran = []
        tuidrift.check(gatherer=lambda tools: found, fetcher=lambda: CHANGELOG,
                       captures=lambda tools: ran.append(1), notify=None)
        self.assertEqual(ran, [])

    def test_no_drift_no_popup(self):
        said = []
        tuidrift.check(gatherer=lambda tools: SAME, fetcher=lambda: self.fail("fetched"),
                       captures=lambda tools: self.fail("captured"),
                       notify=lambda *a: said.append(a))
        self.assertEqual(said, [])
        self.assertEqual(tuidrift.doctor_finding()[0], False)

    def test_doctor_before_any_check(self):
        self.assertEqual(tuidrift.doctor_finding(),
                         (False, "not checked yet (runs once a day from the SessionStart hook)"))

    def test_doctor_line(self):
        import plandoctor
        tuidrift.check(gatherer=lambda tools: SAME, notify=None, captures=None)
        [(verdict, name, detail)] = plandoctor.check_tuidrift()
        self.assertEqual((verdict, name), (plandoctor.OK, "tui drift"))
        self.assertIn("no drift: Claude Code 2.1.353", detail)

    def test_hook_does_not_fork_in_sandbox(self):
        # planbrief's SessionStart hook calls kick(); in the suite's sandbox it starts nothing
        tools = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        subprocess.run([sys.executable, os.path.join(tools, "plantree.py"), "brief", "--hook"],
                       input="{}", universal_newlines=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=60)
        self.assertFalse(os.path.exists(tuidrift.state("last-check")))


if __name__ == "__main__":
    unittest.main()

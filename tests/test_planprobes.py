"""Tests for `plans probe quota`, run through the real entry point under a
temporary CLAUDE_CONFIG_DIR."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import planprobes  # noqa: E402


class QuotaTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.sl = os.path.join(self.dir, "statusline")
        os.makedirs(self.sl)
        self.bin = tempfile.mkdtemp()
        self.calls = os.path.join(self.bin, "calls")
        self.fake("fail")

    def tearDown(self):
        shutil.rmtree(self.dir)
        shutil.rmtree(self.bin)

    def fake(self, mode, util=0.63):
        """A fake `claude`, first on PATH: logs each call (cwd and argv), then
        acts per mode. The real one is never run."""
        def event(obj):
            return "echo '%s'" % json.dumps(obj, separators=(",", ":"))

        def limit(value):
            return event({"type": "rate_limit_event", "rate_limit_info": {
                "unifiedWindows": {"seven_day": {"utilization": value}}}})

        done = event({"type": "result", "is_error": False})
        body = {
            "ok": "\n".join([event({"type": "system"}), limit(util), done]),
            "fail": "exit 3",
            "slow": "sleep 30",
            "logged_out": event({"type": "result", "is_error": True}),
            "noevent": done,
            "badvalue": limit("x"),
        }[mode]
        path = os.path.join(self.bin, "claude")
        with open(path, "w") as fh:
            fh.write('#!/bin/sh\necho "$PWD $*" >> %s\n%s\n' % (self.calls, body))
        os.chmod(path, 0o755)

    def refreshes(self):
        try:
            with open(self.calls) as fh:
                return fh.read().splitlines()
        except OSError:
            return []

    def put(self, sid, used, age, raw=None):
        path = os.path.join(self.sl, sid + ".json")
        with open(path, "w") as fh:
            fh.write(raw if raw is not None else json.dumps(
                {"rate_limits": {"seven_day": {"used_percentage": used}}}))
        t = time.time() - age
        os.utime(path, (t, t))

    def run_probe(self, *args, **kw):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.dir,
                   PATH=self.bin + os.pathsep + os.environ["PATH"])
        p = subprocess.Popen([sys.executable, os.path.join(TOOLS, "plantree.py"),
                              "probe", "quota"] + list(args), env=env,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, universal_newlines=True)
        out, _ = p.communicate(kw.get("stdin", ""))
        return p.returncode, out

    def hook(self, sid):
        return json.dumps({"session_id": sid})

    def test_own_fresh_beats_other_fresh(self):
        self.put("me", 62, 10)
        self.put("other", 99, 1)
        self.assertEqual(self.run_probe("--max", "80", "--if-unknown", "no-go",
                                        stdin=self.hook("me")),
                         (0, "7d quota 62% (need <=80)\n"))

    def test_over_max_is_no_go(self):
        self.put("me", 90, 10)
        self.assertEqual(self.run_probe("--max", "80", "--if-unknown", "go",
                                        stdin=self.hook("me")),
                         (1, "7d quota 90% (need <=80)\n"))

    def test_own_stale_other_fresh(self):
        self.put("me", 10, 1000)
        self.put("other", 70, 20)
        self.assertEqual(self.run_probe("--max", "80", "--max-age", "300", "--if-unknown", "no-go",
                                        stdin=self.hook("me")),
                         (0, "7d quota 70% (need <=80)\n"))

    def test_no_stdin_uses_freshest(self):
        self.put("a", 40, 100)
        self.put("b", 50, 5)
        self.assertEqual(self.run_probe("--max", "80", "--if-unknown", "no-go"),
                         (0, "7d quota 50% (need <=80)\n"))

    def test_all_stale_both_flags(self):
        self.put("a", 10, 4000)
        self.put("b", 10, 9000)
        for flag, code in (("go", 0), ("no-go", 1)):
            rc, out = self.run_probe("--max", "80", "--if-unknown", flag,
                                     stdin="not json")
            self.assertEqual((rc, out),
                             (code, "7d quota unknown (refresh exited 3)\n"))

    def test_if_unknown_defaults_to_no_go(self):
        self.assertEqual(self.run_probe("--max", "80")[0], 1)

    def test_max_age_flag(self):
        self.put("a", 10, 400)
        self.assertEqual(self.run_probe("--max", "80", "--max-age", "500")[0], 0)
        self.assertEqual(self.refreshes(), [])
        self.assertEqual(self.run_probe("--max", "80", "--max-age", "300")[0], 1)
        self.assertEqual(len(self.refreshes()), 1)

    def test_default_max_age_is_an_hour(self):
        self.put("a", 10, 3000)
        self.assertEqual(self.run_probe("--max", "80"),
                         (0, "7d quota 10% (need <=80)\n"))
        self.assertEqual(self.refreshes(), [])

    def test_no_files_refreshes(self):
        self.fake("ok")
        self.assertEqual(self.run_probe("--max", "80"),
                         (0, "7d quota 63% (need <=80, refreshed)\n"))

    def test_malformed_and_missing_rate_limits_skipped(self):
        self.put("bad", 0, 1, raw="{not json")
        self.put("norl", 0, 2, raw="{}")
        self.put("good", 33, 50)
        self.assertEqual(self.run_probe("--max", "80"),
                         (0, "7d quota 33% (need <=80)\n"))
        self.assertEqual(self.refreshes(), [])

    def test_only_unreadable_falls_to_refresh(self):
        self.put("bad", 0, 1, raw="{not json")
        self.put("norl", 0, 2, raw='{"rate_limits": {}}')
        rc, out = self.run_probe("--max", "80", "--if-unknown", "go")
        self.assertEqual((rc, out), (0, "7d quota unknown (refresh exited 3)\n"))
        self.assertEqual(len(self.refreshes()), 1)

    def test_fresh_statusline_skips_refresh(self):
        self.fake("ok")
        self.put("me", 62, 10)
        self.run_probe("--max", "80", stdin=self.hook("me"))
        self.assertEqual(self.refreshes(), [])

    def test_refresh_writes_cache_and_second_call_reads_it(self):
        self.fake("ok", util=0.5)
        self.assertEqual(self.run_probe("--max", "80"),
                         (0, "7d quota 50% (need <=80, refreshed)\n"))
        with open(os.path.join(self.dir, "gates", "quota-refresh.json")) as fh:
            cache = json.load(fh)
        self.assertEqual(cache["used_percentage"], 50)
        self.assertLess(abs(cache["at"] - time.time()), 30)
        self.fake("fail")
        self.assertEqual(self.run_probe("--max", "80"),
                         (0, "7d quota 50% (need <=80, cache)\n"))
        self.assertEqual(len(self.refreshes()), 1)

    def test_stale_cache_refreshes_again(self):
        os.makedirs(os.path.join(self.dir, "gates"))
        with open(os.path.join(self.dir, "gates", "quota-refresh.json"), "w") as fh:
            json.dump({"used_percentage": 1, "at": time.time() - 4000}, fh)
        self.fake("ok", util=0.9)
        self.assertEqual(self.run_probe("--max", "80"),
                         (1, "7d quota 90% (need <=80, refreshed)\n"))

    def test_fraction_scaling(self):
        self.fake("ok", util=0.805)
        self.assertEqual(self.run_probe("--max", "80"),
                         (1, "7d quota 80.5% (need <=80, refreshed)\n"))

    def test_refresh_command_and_cwd(self):
        self.fake("ok")
        self.run_probe("--max", "80")
        (call,) = self.refreshes()
        cwd, args = call.split(" ", 1)
        self.assertNotEqual(os.path.realpath(cwd), os.path.realpath(os.getcwd()))
        self.assertEqual(args, '-p . --model haiku --tools  --system-prompt x '
                               '--setting-sources  --disable-slash-commands '
                               '--output-format stream-json --verbose --max-turns 1')

    def test_timeout_is_no_go(self):
        self.fake("slow")
        start = time.time()
        with mock.patch.dict(os.environ, PLANS_PROBE_REFRESH_TIMEOUT="0.5"):
            rc, out = self.run_probe("--max", "80")
        self.assertEqual((rc, out),
                         (1, "7d quota unknown (refresh timed out after 0.5s)\n"))
        self.assertLess(time.time() - start, 10)

    def test_refresh_timeout_default_and_override(self):
        for value, want in ((None, 10), ("", 10), ("x", 10), ("0", 10), ("-1", 10), ("2.5", 2.5)):
            env = {} if value is None else {"PLANS_PROBE_REFRESH_TIMEOUT": value}
            with self.subTest(value=value), mock.patch.dict(os.environ, env):
                if value is None:
                    os.environ.pop("PLANS_PROBE_REFRESH_TIMEOUT", None)
                self.assertEqual(planprobes.refresh_timeout(), want)

    def test_logged_out(self):
        self.fake("logged_out")
        self.assertEqual(self.run_probe("--max", "80"),
                         (1, "7d quota unknown (refresh returned an error (logged out?))\n"))

    def test_missing_event(self):
        self.fake("noevent")
        self.assertEqual(self.run_probe("--max", "80"),
                         (1, "7d quota unknown (refresh carried no 7d reading)\n"))

    def test_unparsable_value(self):
        self.fake("badvalue")
        self.assertEqual(self.run_probe("--max", "80"),
                         (1, "7d quota unknown (refresh 7d value unparsable)\n"))

    def test_unwritable_cache_carries_on(self):
        self.fake("ok")
        with open(os.path.join(self.dir, "gates"), "w") as fh:
            fh.write("a file, not a directory")
        self.assertEqual(self.run_probe("--max", "80"),
                         (0, "7d quota 63% (need <=80, refreshed)\n"))

    def test_max_required(self):
        self.assertEqual(self.run_probe("--if-unknown", "go")[0], 2)


class HoldTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.verdict = os.path.join(self.dir, "verdict")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def inner(self, name="v"):
        return "echo %s reading; test \"$(cat %s)\" = go" % (name, self.verdict)

    def run_hold(self, now, *args, **kw):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.dir,
                   PLANS_PROBE_NOW=str(now))
        cmd = kw.get("cmd", self.inner())
        p = subprocess.Popen([sys.executable, os.path.join(TOOLS, "plantree.py"),
                              "probe", "hold"] + list(args) + ["--", cmd],
                             env=env, cwd=kw.get("cwd", self.dir),
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, universal_newlines=True)
        out, _ = p.communicate(kw.get("stdin", ""))
        return p.returncode, out

    def set(self, v):
        with open(self.verdict, "w") as fh:
            fh.write(v)

    def test_first_reading_takes_effect_at_once(self):
        self.set("stop")
        self.assertEqual(self.run_hold(1000, "--for", "600"),
                         (1, "v reading\n"))

    def test_flap_suppressed_then_sustained_flip(self):
        self.set("go")
        self.assertEqual(self.run_hold(1000, "--for", "600"), (0, "v reading\n"))
        self.set("stop")
        # NO-GO first seen at 1100: window is 600 for both directions by default
        self.assertEqual(self.run_hold(1100, "--for", "600"),
                         (0, "v reading (held GO, NO-GO for 0s of 600s)\n"))
        self.assertEqual(self.run_hold(1140, "--for", "600"),
                         (0, "v reading (held GO, NO-GO for 40s of 600s)\n"))
        # an agreeing reading clears the pending flip
        self.set("go")
        self.assertEqual(self.run_hold(1200, "--for", "600"), (0, "v reading\n"))
        self.set("stop")
        self.assertEqual(self.run_hold(1300, "--for", "600")[0], 0)
        self.assertEqual(self.run_hold(1899, "--for", "600")[0], 0)
        self.assertEqual(self.run_hold(1900, "--for", "600"),
                         (1, "v reading\n"))
        # and back: GO must now stay opposite for the window too
        self.set("go")
        rc, out = self.run_hold(2000, "--for", "600")
        self.assertEqual(rc, 1)
        self.assertIn("(held NO-GO, GO for 0s of 600s)", out)
        self.assertEqual(self.run_hold(2600, "--for", "600"), (0, "v reading\n"))

    def test_no_go_after_zero_flips_at_once(self):
        self.set("go")
        self.run_hold(1000, "--for", "600", "--no-go-after", "0")
        self.set("stop")
        self.assertEqual(self.run_hold(1001, "--for", "600", "--no-go-after", "0"),
                         (1, "v reading\n"))
        self.set("go")
        self.assertEqual(self.run_hold(1002, "--for", "600", "--no-go-after", "0")[0], 1)

    def test_state_per_command(self):
        self.set("go")
        self.run_hold(1000, "--for", "600")
        self.set("stop")
        # a different command has no state: its first reading is immediate
        self.assertEqual(self.run_hold(1001, "--for", "600",
                                       cmd=self.inner("w")), (1, "w reading\n"))
        self.assertEqual(self.run_hold(1001, "--for", "600")[0], 0)

    def test_corrupt_state_is_no_state(self):
        self.set("go")
        self.run_hold(1000, "--for", "600")
        gates = os.path.join(self.dir, "gates")
        self.assertEqual(len(os.listdir(gates)), 1)
        with open(os.path.join(gates, os.listdir(gates)[0]), "w") as fh:
            fh.write("{broken")
        self.set("stop")
        self.assertEqual(self.run_hold(1001, "--for", "600"), (1, "v reading\n"))

    def test_stdin_passes_through(self):
        rc, out = self.run_hold(1000, "--for", "1", stdin="hello",
                                cmd="cat; echo; exit 0")
        self.assertEqual((rc, out), (0, "hello\n"))

    def test_usage_errors(self):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.dir)
        for argv in (["--for", "5"], ["--for", "5", "--"], ["--", "true"]):
            p = subprocess.Popen([sys.executable, os.path.join(TOOLS, "plantree.py"),
                                  "probe", "hold"] + argv, env=env,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE)
            p.communicate()
            self.assertEqual(p.returncode, 2, argv)


class ExemptTest(unittest.TestCase):
    AGENT = {"session_id": "s", "hook_event_name": "PreToolUse",
             "tool_name": "Agent",
             "tool_input": {"description": "Run echo probe",
                            "prompt": "Run `echo probe`",
                            "subagent_type": "planner",
                            "run_in_background": False}}
    WF_FRESH = {"tool_name": "Workflow", "tool_input": {"name": "plaude-probe"}}
    WF_RESUME = {"tool_name": "Workflow",
                 "tool_input": {"name": "plaude-probe",
                                "resumeFromRunId": "wf_e74c3078-83b"}}

    def run_exempt(self, stdin, *args, **kw):
        cmd = kw.get("cmd", "echo inner reading; exit 1")
        p = subprocess.Popen([sys.executable, os.path.join(TOOLS, "plantree.py"),
                              "probe", "exempt"] + list(args) + ["--", cmd],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, universal_newlines=True)
        out, _ = p.communicate(stdin if isinstance(stdin, str)
                               else json.dumps(stdin))
        return p.returncode, out

    def test_named_agent_type_is_exempt(self):
        self.assertEqual(self.run_exempt(self.AGENT, "--agent-type", "planner"),
                         (0, "exempt: agent type planner\n"))

    def test_second_agent_type_flag(self):
        self.assertEqual(self.run_exempt(self.AGENT, "--agent-type", "x",
                                         "--agent-type", "planner")[0], 0)

    def test_other_agent_type_runs_command(self):
        self.assertEqual(self.run_exempt(self.AGENT, "--agent-type", "Explore"),
                         (1, "inner reading\n"))

    def test_caller_agent_type_is_not_matched(self):
        data = dict(self.AGENT, agent_type="planner")
        data["tool_input"] = dict(self.AGENT["tool_input"],
                                  subagent_type="implementer")
        self.assertEqual(self.run_exempt(data, "--agent-type", "planner"),
                         (1, "inner reading\n"))

    def test_workflow_start_is_never_exempt_by_type(self):
        data = dict(self.WF_FRESH, agent_type="workflow-subagent")
        self.assertEqual(self.run_exempt(data, "--agent-type",
                                         "workflow-subagent", "--resume"),
                         (1, "inner reading\n"))

    def test_resume(self):
        self.assertEqual(self.run_exempt(self.WF_RESUME, "--resume"),
                         (0, "exempt: workflow resume of wf_e74c3078-83b\n"))

    def test_resume_needs_the_flag(self):
        self.assertEqual(self.run_exempt(self.WF_RESUME)[0], 1)

    def test_empty_or_bad_resume_id_is_not_a_resume(self):
        for rid in ("", None, 5):
            data = {"tool_input": {"name": "n", "resumeFromRunId": rid}}
            self.assertEqual(self.run_exempt(data, "--resume")[0], 1, rid)

    def test_fresh_workflow_runs_command(self):
        self.assertEqual(self.run_exempt(self.WF_FRESH, "--resume"),
                         (1, "inner reading\n"))

    def test_empty_and_non_json_stdin_is_an_ordinary_spawn(self):
        for raw in ("", "not json", "{broken", "null", "[1]", "\"planner\""):
            self.assertEqual(self.run_exempt(raw, "--agent-type", "planner",
                                             "--resume"),
                             (1, "inner reading\n"), raw)
        self.assertEqual(self.run_exempt("", "--resume", cmd="echo ok"),
                         (0, "ok\n"))

    def test_stdin_passes_through_and_go_is_kept(self):
        rc, out = self.run_exempt("hello", cmd="cat; echo; exit 0")
        self.assertEqual((rc, out), (0, "hello\n"))

    def test_usage_errors(self):
        for argv in (["--resume"], ["--resume", "--"], ["--"]):
            p = subprocess.Popen([sys.executable, os.path.join(TOOLS, "plantree.py"),
                                  "probe", "exempt"] + argv,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE)
            p.communicate()
            self.assertEqual(p.returncode, 2, argv)


sys.path.insert(0, TOOLS)
import test_planrules as base  # noqa: E402

PLANTREE = os.path.join(TOOLS, "plantree.py")


class ScopeTest(base.Tree):
    """`plans probe scope`, with stdin fixtures built from the measured fields:
    a subagent's call carries top-level agent_id and agent_type, the main
    session's neither (A6); a workflow agent without agentType is
    `workflow-subagent`."""

    ROLES = ("roles:\n"
             "  - impl agent=implementer edit=cwd,src/*.py,plans\n"
             "  - twin agent=implementer edit=docs/*.md\n"
             "  - reader agent=Explore edit=none\n"
             "  - loose agent=Plan model=haiku\n")

    def setUp(self):
        base.Tree.setUp(self)
        self.write("a", self.ROLES)
        self.wt = os.path.join(self.root, "wt")
        os.makedirs(self.wt)

    def probe(self, raw, env=True, strict=False):
        e = base.clean_environ()
        e.pop("PLANS_DIR", None)
        if env:
            e["PLANS_DIR"] = self.plans
        p = subprocess.run([sys.executable, PLANTREE, "probe", "scope"] +
                           (["--strict"] if strict else []), input=b"" if raw is None else raw,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=e,
                           cwd=self.project)
        return p.returncode, p.stdout.decode().strip()

    def call(self, tool="Write", agent="implementer", path=None, key="file_path",
             env=True, strict=False):
        data = {"session_id": "s", "cwd": self.wt, "hook_event_name": "PreToolUse",
                "tool_name": tool, "tool_input": {} if path is None else {key: path}}
        if agent:
            data.update(agent_id="ae836cc918007c839", agent_type=agent)
        return self.probe(json.dumps(data).encode(), env, strict)

    def test_strict_refuses_unidentified_agents(self):
        self.assertEqual(self.call(agent="workflow-subagent", path="/x", strict=True),
                         (1, "scope: workflow agent spawned without agentType -- its role "
                             "cannot be identified, so set agentType on every agent()"))
        self.assertEqual(self.call(agent="planner", path="/x", strict=True),
                         (1, "scope: planner has no role in this project -- add one to "
                             "roles: or spawn a role's agent type"))
        # without --strict both stay GO, byte for byte
        self.assertEqual(self.call(agent="workflow-subagent", path="/x")[0], 0)
        self.assertEqual(self.call(agent="planner", path="/x")[0], 0)

    def test_strict_keeps_the_other_gos(self):
        out = (0, "scope: not a scoped call")
        self.assertEqual(self.call(agent=None, path="/etc/x", strict=True), out)
        self.assertEqual(self.call(tool="Bash", path="/etc/x", strict=True), out)
        self.assertEqual(self.call(agent="workflow-subagent", path=None, strict=True), out)
        self.assertEqual(self.probe(b"not json", strict=True), out)
        self.assertEqual(self.probe(b"", strict=True), out)
        self.assertEqual(self.call(agent="Plan", path="/x", strict=True),
                         (0, "scope: loose has no edit scope"))
        self.assertEqual(self.call(path=os.path.join(self.wt, "f"), strict=True)[0], 0)

    def test_strict_through_the_gate(self):
        self.write("g", "check:\n  - PreToolUse:Write plans probe scope --strict")
        bin_dir = os.path.join(self.root, "bin")
        os.makedirs(bin_dir)
        with open(os.path.join(bin_dir, "plans"), "w") as fh:
            fh.write('#!/bin/sh\nexec %s %s "$@"\n' % (sys.executable, PLANTREE))
        os.chmod(os.path.join(bin_dir, "plans"), 0o755)
        env = base.clean_environ()
        env["PATH"] = bin_dir + os.pathsep + env["PATH"]
        env.pop("PLANS_DIR", None)

        def gate(agent):
            data = {"tool_name": "Write", "tool_input": {"file_path": "/x/f"}, "cwd": self.wt,
                    "agent_id": "x", "agent_type": agent}
            return subprocess.run(
                [sys.executable, PLANTREE, "--plans-dir", self.plans, "gate", "PreToolUse:Write"],
                input=json.dumps(data).encode(), stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, env=env)
        no = gate("workflow-subagent")
        self.assertEqual(no.returncode, 2)
        self.assertIn("GATES NO-GO: scope: workflow agent spawned without agentType",
                      no.stderr.decode())
        self.assertEqual(gate("planner").returncode, 2)

    def test_not_scoped_calls(self):
        out = (0, "scope: not a scoped call")
        self.assertEqual(self.call(agent=None, path="/etc/x"), out)
        self.assertEqual(self.call(tool="Bash", path="/etc/x"), out)
        self.assertEqual(self.call(path=None), out)
        self.assertEqual(self.probe(b"not json"), out)
        self.assertEqual(self.probe(b""), out)

    def test_unknown_type_and_workflow_agent(self):
        self.assertEqual(self.call(agent="planner", path="/x"),
                         (0, "scope: planner has no role"))
        self.assertEqual(self.call(agent="workflow-subagent", path="/x"),
                         (0, "scope: workflow agent, role not identifiable"))

    def test_shared_type_takes_the_union(self):
        rc, out = self.call(path=os.path.join(self.project, "src", "a.py"))
        self.assertEqual((rc, out.split(" may")[0]), (0, "scope: impl,twin"))
        rc, out = self.call(path=os.path.join(self.project, "docs", "n.md"))
        self.assertEqual(rc, 0, out)
        other = os.path.join(self.project, "other.txt")
        self.assertEqual(self.call(path=other), (1, "role impl,twin may not edit %s (edit=cwd,%s,plans,%s)" % (
            other, os.path.join(self.project, "src/*.py"),
            os.path.join(self.project, "docs/*.md"))))

    def test_plans_and_cwd_tokens(self):
        self.assertEqual(self.call(path=os.path.join(self.plans, "a.md"))[0], 0)
        self.assertEqual(self.call(path=os.path.join(self.wt, "deep", "f"))[0], 0)
        self.assertEqual(self.call(path="rel.txt")[0], 0)  # against the stdin cwd
        self.assertEqual(self.call(path=self.wt + "-sibling/f")[0], 1)
        self.assertEqual(self.call(path=os.path.join(self.wt, "..", "x"))[0], 1)

    def test_none_and_no_edit_scope(self):
        rc, out = self.call(agent="Explore", path=os.path.join(self.wt, "f"))
        self.assertEqual(rc, 1)
        self.assertTrue(out.endswith("(edit=none)"), out)
        self.assertEqual(self.call(agent="Plan", path="/x"),
                         (0, "scope: loose has no edit scope"))

    def test_every_tool_and_the_notebook_path(self):
        out = os.path.join(self.root, "nope")
        for tool in ("Edit", "Write", "MultiEdit"):
            self.assertEqual(self.call(tool=tool, path=out)[0], 1, tool)
        self.assertEqual(self.call(tool="NotebookEdit", path=out, key="notebook_path")[0], 1)
        self.assertEqual(self.call(tool="NotebookEdit", path=out)[1],
                         "scope: not a scoped call")

    def test_fails_closed(self):
        self.assertEqual(self.call(path="/x", env=False), (1, "scope: PLANS_DIR is not set"))
        # a second project, and this check's cwd matches only a's: still resolved
        with open(os.path.join(self.plans, "d.md"), "w") as fh:
            fh.write("---\nplan: d\nproject: other\nstatus: live\n---\n")
        self.assertEqual(self.call(path=os.path.join(self.wt, "f"))[0], 0)
        # a check run elsewhere matches no project: unresolved
        e = dict(base.clean_environ(), PLANS_DIR=self.plans)
        p = subprocess.run([sys.executable, PLANTREE, "probe", "scope"], cwd=self.root,
                           input=json.dumps({"tool_name": "Write", "agent_type": "implementer",
                                             "tool_input": {"file_path": "/x"}}).encode(),
                           stdout=subprocess.PIPE, env=e)
        self.assertEqual((p.returncode, p.stdout.decode().strip()),
                         (1, "scope: no single project here"))

    def test_end_to_end_through_the_gate(self):
        self.write("g", "check:\n  - PreToolUse:Edit plans probe scope")
        bin_dir = os.path.join(self.root, "bin")
        os.makedirs(bin_dir)
        with open(os.path.join(bin_dir, "plans"), "w") as fh:
            fh.write('#!/bin/sh\nexec %s %s "$@"\n' % (sys.executable, PLANTREE))
        os.chmod(os.path.join(bin_dir, "plans"), 0o755)
        env = base.clean_environ()
        env["PATH"] = bin_dir + os.pathsep + env["PATH"]
        env.pop("PLANS_DIR", None)

        def gate(path):
            data = {"tool_name": "Edit", "tool_input": {"file_path": path}, "cwd": self.wt,
                    "agent_id": "x", "agent_type": "implementer"}
            return subprocess.run(
                [sys.executable, PLANTREE, "--plans-dir", self.plans, "gate", "PreToolUse:Edit"],
                input=json.dumps(data).encode(), stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, env=env)
        ok = gate(os.path.join(self.wt, "f"))
        self.assertEqual((ok.returncode, ok.stdout.decode().splitlines()[-1]), (0, "GATES GO"))
        no = gate("/nowhere/f")
        self.assertEqual(no.returncode, 2)
        self.assertIn("GATES NO-GO: role impl,twin may not edit /nowhere/f", no.stderr.decode())


class SpawnTest(base.Tree):
    """`plans probe spawn` and `exempt --roles`; stdin built from the measured
    PreToolUse:Agent tool_input (A5, O-c): `model` is present only when asked."""

    ROLES = ("roles:\n"
             "  - impl agent=implementer model=sonnet\n"
             "  - helper agent=Explore model=haiku gate=no\n"
             "  - mixed1 agent=Plan gate=no\n"
             "  - mixed2 agent=Plan\n"
             "  - a1 agent=planner model=sonnet\n"
             "  - a2 agent=planner model=haiku\n"
             "  - nomodel agent=claude\n")

    def setUp(self):
        base.Tree.setUp(self)
        self.write("a", self.ROLES)

    def run_probe(self, argv, raw, env=True):
        e = base.clean_environ()
        e.pop("PLANS_DIR", None)
        if env:
            e["PLANS_DIR"] = self.plans
        p = subprocess.run([sys.executable, PLANTREE, "probe"] + argv, input=b"" if raw is None else raw,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=e,
                           cwd=self.project)
        return p.returncode, p.stdout.decode().strip()

    def spawn(self, kind="implementer", model=None, env=True):
        ti = {"description": "d", "prompt": "p", "subagent_type": kind,
              "run_in_background": False}
        if model:
            ti["model"] = model
        raw = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Agent",
                          "tool_input": ti}).encode()
        return self.run_probe(["spawn"], raw, env)

    def test_matching_model_and_inherited_model_are_go(self):
        self.assertEqual(self.spawn(model="sonnet"), (0, "spawn: impl on sonnet"))
        self.assertEqual(self.spawn(), (0, "spawn: impl inherits the session model"))

    def test_other_model_is_no_go(self):
        self.assertEqual(self.spawn(model="haiku"),
                         (1, "role impl runs on sonnet, spawn asks haiku"))

    def test_no_role_no_model_and_disagreeing_roles_are_go(self):
        self.assertEqual(self.spawn("Other", "haiku"), (0, "spawn: Other has no role"))
        self.assertEqual(self.spawn("claude", "haiku"), (0, "spawn: nomodel names no model"))
        self.assertEqual(self.spawn("planner", "opus"),
                         (0, "spawn: roles a1,a2 disagree on a model"))

    def test_not_a_spawn_and_fails_closed(self):
        for raw in (b"", b"nope", b"[]", b'{"tool_input": {}}'):
            self.assertEqual(self.run_probe(["spawn"], raw), (0, "spawn: not a typed spawn"))
        self.assertEqual(self.spawn(env=False), (1, "spawn: PLANS_DIR is not set"))

    def run_exempt(self, kind, *args, **kw):
        raw = json.dumps({"tool_input": {"subagent_type": kind}}).encode()
        return self.run_probe(["exempt"] + list(args) + ["--", "echo gated; exit 1"],
                              raw, kw.get("env", True))

    def test_exempt_roles_takes_only_wholly_ungated_types(self):
        self.assertEqual(self.run_exempt("Explore", "--roles"),
                         (0, "exempt: agent type Explore"))
        self.assertEqual(self.run_exempt("Plan", "--roles"), (1, "gated"))
        self.assertEqual(self.run_exempt("implementer", "--roles"), (1, "gated"))
        self.assertEqual(self.run_exempt("Explore"), (1, "gated"))  # without --roles

    def test_exempt_roles_adds_to_the_agent_type_list_and_tolerates_no_tree(self):
        self.assertEqual(self.run_exempt("planner", "--roles", "--agent-type", "planner"),
                         (0, "exempt: agent type planner"))
        self.assertEqual(self.run_exempt("Explore", "--roles", env=False), (1, "gated"))


class IgnoredTest(unittest.TestCase):
    """`plans probe ignored`, against temp git repos, GIT_* scrubbed."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def repo(self, ignore=None):
        subprocess.check_call(["git", "init", "-q", self.dir], env=base.clean_environ(),
                              stdin=subprocess.DEVNULL)
        if ignore is not None:
            with open(os.path.join(self.dir, ".gitignore"), "w") as fh:
                fh.write(ignore)
        return self.dir

    def probe(self, *paths, **kw):
        env = base.clean_environ()
        env.update(kw.get("env", {}))
        p = subprocess.run([sys.executable, PLANTREE, "probe", "ignored"] + list(paths),
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                           cwd=kw.get("cwd", self.dir))
        return p.returncode, p.stdout.decode().strip()

    def test_not_a_repo(self):
        self.assertEqual(self.probe(".claude/worktrees"), (0, "ignored: not a git repo"))

    def test_each_pattern_ignores(self):
        for pattern in (".claude/worktrees/", ".claude/", "/.claude/worktrees"):
            shutil.rmtree(self.dir)
            self.dir = tempfile.mkdtemp()
            self.repo(pattern + "\n")
            self.assertEqual(self.probe(".claude/worktrees"),
                             (0, "ignored: .claude/worktrees git-ignored"), pattern)

    def test_existing_directory_ignored(self):
        self.repo(".claude/worktrees/\n")
        os.makedirs(os.path.join(self.dir, ".claude", "worktrees"))
        self.assertEqual(self.probe(".claude/worktrees")[0], 0)

    def test_not_ignored_names_the_line(self):
        self.repo("other\n")
        code, line = self.probe(".claude/worktrees")
        self.assertEqual(code, 1)
        self.assertIn(".claude/worktrees is not git-ignored in ", line)
        self.assertIn("add it to .gitignore", line)
        self.assertIn("heuristic", line)

    def test_no_gitignore_at_all(self):
        self.repo()
        self.assertEqual(self.probe(".claude/worktrees")[0], 1)

    def test_several_paths_first_unignored_named(self):
        self.repo("a/\nc/\n")
        code, line = self.probe("a", "b", "c")
        self.assertEqual(code, 1)
        self.assertTrue(line.startswith("b is not git-ignored"), line)
        self.assertEqual(self.probe("a", "c"), (0, "ignored: a c git-ignored"))

    def test_relative_to_toplevel_from_subdir(self):
        self.repo("/.claude/worktrees\n")
        sub = os.path.join(self.dir, "sub")
        os.makedirs(sub)
        self.assertEqual(self.probe(".claude/worktrees", cwd=sub)[0], 0)

    def test_git_dir_in_environment_not_obeyed(self):
        self.repo(".claude/\n")
        other = tempfile.mkdtemp()
        try:
            subprocess.check_call(["git", "init", "-q", other], env=base.clean_environ(),
                                  stdin=subprocess.DEVNULL)
            env = {"GIT_DIR": os.path.join(other, ".git"), "GIT_WORK_TREE": other}
            self.assertEqual(self.probe(".claude/worktrees", env=env)[0], 0)
        finally:
            shutil.rmtree(other)

    def test_no_path_is_a_usage_error(self):
        self.repo()
        self.assertEqual(self.probe()[0], 2)


if __name__ == "__main__":
    unittest.main()

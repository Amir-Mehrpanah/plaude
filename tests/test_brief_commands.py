"""Every `plans ...` command the two workflow scripts put in a brief, run for real.

The briefs are generated under node with a stubbed `agent` (the harness of
tests/test_workflow_isolation.py); each backticked `plans` command is then executed through a
`plans` wrapper against a fixture tree that declares NO roles, with and without `plansDir`, and
its exit code and output are checked. A brief whose command does not parse or is refused fails
here, not in a live run.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_planrules as base  # noqa: E402
import test_workflow_isolation as iso  # noqa: E402

HANDOFF = {"plan": "a", "finished": True, "commit": "abc1234", "files": ["x.py"],
           "measured": [{"claim": "ok", "command": "tests/run.sh", "cwd": "/repo", "exit": 0, "output": "OK"}],
           "decided": [], "unverified": []}


def verdict(landed):
    return {"plan": "a", "verdict": "pass", "landed": landed,
            "ran": [{"command": "tests/run.sh", "exit": 0, "output": "OK"}], "disagreements": []}


@unittest.skipUnless(iso.NODE, "no node")
class BriefCommands(base.Tree):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.driver = os.path.join(cls.tmp, "driver.js")
        with open(cls.driver, "w", encoding="utf-8") as handle:
            handle.write(iso.DRIVER)
        cls.bin = os.path.join(cls.tmp, "bin")
        os.makedirs(cls.bin)
        wrapper = os.path.join(cls.bin, "plans")
        with open(wrapper, "w") as handle:
            handle.write('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (
                sys.executable, os.path.join(base.TOOLS, "plantree.py")))
        os.chmod(wrapper, 0o755)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self.write("par", "watch:\n  - quiet LANDED\n  - quiet LAND_FAIL")  # no roles, no round items
        for name in ("a", "b"):
            self.write(name, "parent: par\nstatus: live" if name == "a" else "parent: par\nstatus: backlog")

    def briefs(self, script, args, **scenario):
        scenario["args"] = args
        done = subprocess.run([iso.NODE, self.driver, script, json.dumps(scenario)], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return [c["prompt"] for c in json.loads(done.stdout)["calls"]]

    def commands(self, prompts):
        found = []
        for prompt in prompts:
            for command in re.findall(r"`(plans[^`]*)`", prompt):
                command = command.replace("<sha>", "abc1234").replace("<why>", "why")
                if "<" in command.replace("</dev/null", ""):
                    continue  # a placeholder only the agent can fill
                if command not in found:
                    found.append(command)
        return found

    def execute(self, command, stdin=None):
        env = base.clean_environ()
        env["PATH"] = self.bin + os.pathsep + env["PATH"]
        env.pop("PLANS_DIR", None)
        if " --plans-dir " not in command:
            env["PLANS_DIR"] = self.plans
        feed = {"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}
        return subprocess.run(["sh", "-c", command], cwd=self.project, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True, timeout=60, **feed)

    def run_all(self, commands):
        kinds = set()
        for command in commands:
            word = re.match(r'plans(?: --plans-dir "[^"]*")? (\S+)', command)
            word = word.group(1) if word else "tree"
            kinds.add(word)
            if word == "record":
                for landed in (None, "abc1234"):
                    got = self.execute(command, json.dumps({"handoff": HANDOFF, "verdict": verdict(landed)}))
                    self.assertEqual(got.returncode, 0, "%s landed=%s: %s" % (command, landed, got.stderr + got.stdout))
                    self.write("a", "parent: par\nstatus: live")
                continue
            got = self.execute(command)
            if word == "gate":
                self.assertEqual(got.returncode, 0, command + got.stdout + got.stderr)
                self.assertEqual(got.stdout.strip().splitlines()[-1], "GATES GO", command)
            elif word == "round":
                self.assertEqual(got.returncode, 0, command + got.stderr)
                table = json.loads(got.stdout)
                self.assertEqual([t["id"] for t in table["tasks"]], ["a", "b"])
                self.assertEqual(table["held"], [])
                self.assertIsInstance(table["tasks"][0]["tests"], bool)
            elif word == "path":
                self.assertEqual(got.returncode, 0, command + got.stderr)
                self.assertTrue(got.stdout.strip().endswith(".md"), command)
            else:
                self.assertEqual(got.returncode, 0, command + got.stderr + got.stdout)
        return kinds

    def loop_prompts(self, **extra):
        args = {"parent": "par", "maxAgents": 10}
        args.update(extra)
        return self.briefs(iso.LOOP, args)

    def test_loop_commands_run_with_and_without_plans_dir(self):
        for extra in ({}, {"plansDir": None}):
            if "plansDir" in extra:
                extra = {"plansDir": self.plans}
            commands = self.commands(self.loop_prompts(**extra))
            kinds = self.run_all(commands)
            self.assertTrue({"record", "status", "gate", "round", "path"} <= kinds, kinds)
            self.assertEqual(any("--plans-dir" in c for c in commands), bool(extra))

    def round_args(self, extra):
        stages = {s: {"role": "r", "agentType": "t", "model": "m", "effort": "low"}
                  for s in ("implement", "verify")}
        table = json.loads(self.execute("plans round table par --json").stdout)
        args = {"project": "t", "parents": ["par"], "held": [], "drafts": [], "stages": stages,
                "events": table["events"], "land": "plaude-land", "afterLand": "plaude-ff", "roundId": "t-1",
                "baseAgents": 2,
                "tasks": [{"id": "a", "cwd": self.project, "after": [], "landed": [], "locks": [], "tests": True}]}
        args.update(extra)
        return args

    def test_round_commands_run_with_and_without_plans_dir(self):
        for extra in ({}, {"plansDir": self.plans}):
            prompts = self.briefs(iso.ROUND, self.round_args(extra), round=True)
            kinds = self.run_all(self.commands(prompts))
            self.assertTrue({"path", "gate", "event"} <= kinds, kinds)

    def test_a_tree_without_watch_declarations_gets_no_event_commands(self):
        self.write("par", "")  # no watch:, so `plans event LANDED` would exit 2
        self.assertEqual(self.execute("plans event LANDED a abc1234").returncode, 2)
        table = json.loads(self.execute("plans round table par --json").stdout)
        self.assertEqual(table["events"], [])
        for extra in ({}, {"plansDir": self.plans}):
            for tests in (True, False):
                args = self.round_args(extra)
                args["tasks"][0]["tests"] = tests
                prompts = self.briefs(iso.ROUND, args, round=True)
                for prompt in prompts:
                    self.assertNotIn(" event ", prompt)
                kinds = self.run_all(self.commands(prompts))
                self.assertTrue({"path"} <= kinds and "event" not in kinds, kinds)

    def test_only_the_declared_kinds_are_emitted(self):
        self.write("par", "watch:\n  - quiet LANDED")
        args = self.round_args({})
        self.assertEqual(args["events"], ["LANDED"])
        prompts = self.briefs(iso.ROUND, args, round=True)
        self.assertTrue(any("event LANDED" in p for p in prompts))
        self.assertFalse(any("LAND_FAIL " in p and "event LAND_FAIL" in p for p in prompts))
        self.run_all(self.commands(prompts))

    def test_global_option_before_the_subcommand(self):
        for sub in (["round", "table", "par", "--json"], ["probe", "quota"], ["init", "--help"]):
            got = self.execute('plans --plans-dir "%s" %s </dev/null' % (self.plans, " ".join(sub)))
            self.assertNotIn("invalid choice", got.stderr, sub)

    def test_table_without_roles_has_null_stages_and_the_round_refuses_it(self):
        got = self.execute('plans round table par --json')
        body = json.loads(got.stdout)
        self.assertIsNone(body["stages"])
        out = subprocess.run([iso.NODE, self.driver, iso.ROUND, json.dumps(
            {"args": dict(body, plansDir=self.plans), "round": True})], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, universal_newlines=True, timeout=60)
        result = json.loads(out.stdout)["result"]
        self.assertNotEqual(result.get("stoppedBecause"), None)
        self.assertEqual(len(json.loads(out.stdout)["calls"]), 0)


if __name__ == "__main__":
    unittest.main()

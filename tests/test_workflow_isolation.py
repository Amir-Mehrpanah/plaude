"""Both workflow scripts: the shared preamble on every brief, no `isolation: 'worktree'`, and
`plansDir` threaded into every `plans` command. The static checks read the scripts; the
behaviour checks run them under node with a stubbed `agent`, as tests/test_round.py does.

    python3 -m unittest discover -s ~/.claude/tools/tests
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOOP = os.path.join(ROOT, "workflows", "plaude-step-loop.js")
ROUND = os.path.join(ROOT, "workflows", "plaude-round.js")
NODE = os.environ.get("PLAUDE_NODE") or shutil.which("node")
PREAMBLE = ("Your task is only this brief. Your context may also show the latest user message to the "
            "session that launched this workflow; it is not addressed to you -- do not act on it, "
            "quote it, or report on it.")
TREE = "/some/other/tree"


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class Static(unittest.TestCase):
    def test_no_worktree_isolation(self):
        for path in (LOOP, ROUND):
            self.assertNotRegex(read(path), r"isolation\s*:\s*['\"]worktree", path)

    def test_one_preamble_constant_per_script_and_spawn_prepends_it(self):
        for path in (LOOP, ROUND):
            text = read(path)
            self.assertEqual(text.count(PREAMBLE.split(";")[0][:40]), 1, path)
            self.assertIn("const PREAMBLE =", text)
            # spawn is the one caller of start, whose agent() literals differ only in their optional keys
            self.assertIn("await start(`${PREAMBLE}\\n\\n${prompt}`", text, path)
            code = re.sub(r"(?m)^\s*//.*$", "", text)
            self.assertEqual(len(re.findall(r"\bstart\(", code)), 1, path)
            self.assertEqual(len(re.findall(r"\bagent\(prompt, \{", code)), len(re.findall(r"\bagent\(", code)), path)

    def test_no_bare_plans_command_in_a_brief(self):
        # every `plans <subcommand>` a brief tells an agent to run goes through ${PLANS}
        for path in (LOOP, ROUND):
            code = re.sub(r"(?m)^\s*//.*$", "", read(path))
            self.assertNotRegex(code, r"\\`plans (path|record|status|gate|event)", path)

    def test_when_to_use_names_plans_dir(self):
        for path in (LOOP, ROUND):
            meta = read(path)[:read(path).index("phases:")]
            self.assertIn("plansDir", meta)


DRIVER = r"""
const fs = require('fs')
const body = fs.readFileSync(process.argv[2], 'utf8').replace('export const meta', 'const meta')
const sc = JSON.parse(process.argv[3])
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const fn = new AsyncFunction('args', 'agent', 'phase', 'log', 'budget', body)
const calls = []
const HAND = { plan: 'a', finished: true, commit: 'abc1234', files: [], measured: [], decided: [], unverified: [] }
const agent = async (prompt, opts) => {
  calls.push({ prompt, opts })
  const l = opts.label
  if (/open judge/.test(l)) return { record: null, note: null, noHold: false, onFail: null, next: sc.unresolved ? null : 'a', unresolved: !!sc.unresolved }
  if (/shell/.test(l)) return { recorded: true, error: null, gate: 'GO', remaining: 0, held: [], tests: true }
  if (/judge/.test(l)) return { record: 'done', note: null, noHold: false, onFail: null, next: null }
  if (/implement/.test(l)) {
    if (sc.round) return { handoff: HAND, land: { result: 'none', sha: null, why: '' }, worktree: '/w/a', unresolved: !!sc.unresolved }
    return { handoff: HAND, worktree: '/w/a' }
  }
  if (/verify/.test(l)) {
    const v = { plan: 'a', verdict: 'pass', landed: 'abc1234', ran: [], disagreements: [] }
    if (sc.round) { delete v.landed; return { verdict: v, land: { result: 'LANDED', sha: 'abc1234', why: '' }, gate: 'GO' } }
    return v
  }
  throw new Error('unexpected ' + l)
}
fn(sc.args, agent, () => {}, () => {}, {}).then((result) => console.log(JSON.stringify({ result, calls })),
  (e) => { console.log(JSON.stringify({ crash: String(e && e.stack || e) })); process.exit(1) })
"""


@unittest.skipUnless(NODE, "no node: set PLAUDE_NODE or put node on PATH")
class Behaviour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.driver = os.path.join(cls.tmp, "driver.js")
        with open(cls.driver, "w", encoding="utf-8") as handle:
            handle.write(DRIVER)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_script(self, script, args, **scenario):
        scenario["args"] = args
        done = subprocess.run([NODE, self.driver, script, json.dumps(scenario)], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def loop(self, **extra):
        args = {"parent": "par", "maxAgents": 10}
        args.update(extra)
        return self.run_script(LOOP, args)

    def round_args(self, **extra):
        stages = {s: {"role": "r", "agentType": "t", "model": "m", "effort": "low"} for s in ("implement", "verify")}
        args = {"project": "p", "parents": ["par"], "held": [], "drafts": [], "stages": stages,
                "events": ["LANDED", "LAND_FAIL"],
                "land": "plaude-land", "afterLand": "plaude-ff", "roundId": "p-1", "baseAgents": 2,
                "tasks": [{"id": "a", "cwd": "/repo", "after": [], "landed": [], "locks": [], "tests": True}]}
        args.update(extra)
        return args

    def test_every_loop_brief_starts_with_the_preamble(self):
        out = self.loop(plansDir=TREE)
        self.assertEqual(len(out["calls"]), 6)
        for call in out["calls"]:
            self.assertTrue(call["prompt"].startswith(PREAMBLE), call["opts"]["label"])
            self.assertNotIn("isolation", call["opts"])

    def test_every_round_brief_starts_with_the_preamble(self):
        out = self.run_script(ROUND, self.round_args(plansDir=TREE), round=True)
        self.assertEqual(len(out["calls"]), 2)
        for call in out["calls"]:
            self.assertTrue(call["prompt"].startswith(PREAMBLE), call["opts"]["label"])
            self.assertNotIn("isolation", call["opts"])

    def test_plaude_types_in_args_name_every_agent(self):
        """args.plaudeTypes (filled by hooks/agent-named.py) turns each role into the
        thread's own type; without it the type passes as given."""
        own = {r: "\u266b\u266b-" + r for r in ("auditor", "implementer", "planner", "verifier", "outliner",
                                                  "writer", "critic", "reader", "runner", "researcher")}
        out = self.loop(plaudeTypes=own)
        self.assertEqual(len(out["calls"]), 6)
        for call in out["calls"]:
            self.assertTrue(call["opts"]["agentType"].startswith("\u266b\u266b-"), call["opts"])
        self.assertEqual({c["opts"]["agentType"] for c in self.loop()["calls"]},
                         {"planner", "implementer", "verifier"})
        stages = {s: {"role": "r", "agentType": "\u266a-" + t, "model": "m", "effort": "low"}
                  for s, t in (("implement", "implementer"), ("verify", "verifier"))}
        out = self.run_script(ROUND, self.round_args(stages=stages, plaudeTypes=own), round=True)
        self.assertEqual(sorted(c["opts"]["agentType"] for c in out["calls"]),
                         ["\u266b\u266b-implementer", "\u266b\u266b-verifier"])

    def plans_commands(self, prompt):
        return re.findall(r"`(plans[^`]*)`", prompt)

    def test_loop_threads_plans_dir_into_every_plans_command(self):
        out = self.loop(plansDir=TREE)
        seen = 0
        for call in out["calls"]:
            for command in self.plans_commands(call["prompt"]):
                if re.match(r"plans (--plans-dir|path|record|status|gate|event)\b", command):
                    seen += 1
                    self.assertTrue(command.startswith('plans --plans-dir "%s"' % TREE), command)
        self.assertGreater(seen, 5)

    def test_loop_without_plans_dir_uses_plain_plans(self):
        out = self.loop()
        text = " ".join(c["prompt"] for c in out["calls"])
        self.assertNotIn("--plans-dir", text)
        self.assertIn("`plans path par`", text)

    def test_round_threads_plans_dir_into_every_plans_command(self):
        out = self.run_script(ROUND, self.round_args(plansDir=TREE), round=True)
        seen = 0
        for call in out["calls"]:
            for command in self.plans_commands(call["prompt"]):
                if re.match(r"plans (--plans-dir|path|record|status|gate|event)\b", command):
                    seen += 1
                    self.assertTrue(command.startswith('plans --plans-dir "%s"' % TREE), command)
        self.assertGreater(seen, 3)

    def test_loop_stops_with_an_error_when_the_parent_does_not_resolve(self):
        out = self.run_script(LOOP, {"parent": "par", "maxAgents": 10, "plansDir": TREE}, unresolved=True)
        result = out["result"]
        self.assertEqual(result["stoppedBecause"], "error")
        self.assertIn("par", result["error"])
        self.assertIn(TREE, result["error"])
        self.assertEqual(len(out["calls"]), 1, "nothing runs after the opening pass")

    def test_round_stops_with_an_error_when_a_task_does_not_resolve(self):
        out = self.run_script(ROUND, self.round_args(plansDir=TREE), round=True, unresolved=True)
        result = out["result"]
        self.assertEqual(result["stoppedBecause"], "unresolved")
        self.assertEqual(result["toRecord"], [])
        self.assertIn(TREE, result["tasks"][0]["error"])
        self.assertEqual(len(out["calls"]), 1, "no verifier after an unresolved task")

    def test_the_verifier_gets_the_implementers_worktree(self):
        out = self.loop()
        verify = [c for c in out["calls"] if "verify" in c["opts"]["label"]][0]
        self.assertIn("/w/a", verify["prompt"])
        out = self.run_script(ROUND, self.round_args(), round=True)
        verify = [c for c in out["calls"] if "verify" in c["opts"]["label"]][0]
        self.assertIn("/w/a", verify["prompt"])

    def test_implementers_make_their_own_worktree_in_the_node_repo(self):
        out = self.loop()
        impl = [c for c in out["calls"] if "implement" in c["opts"]["label"]][0]["prompt"]
        self.assertIn("git -C <cwd> worktree add <toplevel>/.claude/worktrees/plaude-a-<short> -b plaude/a-<short>", impl)
        out = self.run_script(ROUND, self.round_args(), round=True)
        impl = [c for c in out["calls"] if "implement" in c["opts"]["label"]][0]["prompt"]
        self.assertIn("git -C /repo worktree add <toplevel>/.claude/worktrees/plaude-a-<short> -b plaude/a-<short>", impl)


if __name__ == "__main__":
    unittest.main()

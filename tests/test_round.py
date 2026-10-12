"""plaude-round.js and its install. Structural checks always run (lint, the script rules we can
read from text, the two schemas byte-equal to the step loop's, install.sh). The behavioural
tests run the script under node with a stubbed agent, phase, log and args, when $PLAUDE_NODE or
a `node` on PATH exists, and are skipped with a stated reason otherwise (R8). Even then they
show the scheduling logic, not that the Workflow tool runs it: plain promises and
Promise.race inside a real Workflow script are step 5's to measure."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "workflows", "plaude-round.js")
STEP_LOOP = os.path.join(ROOT, "workflows", "plaude-step-loop.js")
PLANS = os.path.join(ROOT, "plantree.py")
NODE = os.environ.get("PLAUDE_NODE") or shutil.which("node")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def strip_comments(text):
    return re.sub(r"(?m)^\s*//.*$", "", text)


def const_text(text, name):
    """The source of `const NAME = {...}` at top level, by brace matching."""
    start = text.index("const {} = ".format(name))
    i = text.index("{", start)
    depth, quote = 0, None
    while True:
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "'\"`":
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
        i += 1


def meta_literal(text):
    match = re.match(r"\s*export const meta = \{", text)
    if not match:
        return None
    depth, i, quote = 0, match.end() - 1, None
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "'\"`":
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[match.end() - 1:i + 1]
        i += 1
    return None


class Structure(unittest.TestCase):
    def test_meta_is_first_statement_and_pure(self):
        literal = meta_literal(read(SCRIPT))
        self.assertIsNotNone(literal)
        bare = re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", "''", literal)
        for needle in ("`", "...", "("):
            self.assertNotIn(needle, bare)
        self.assertIsNone(re.search(r"[:\[,]\s*[A-Za-z_$][\w$]*\s*[,}\]]", bare))

    def test_phases_match_phase_calls(self):
        text = read(SCRIPT)
        titles = re.findall(r"title: '([^']+)'", meta_literal(text))
        used = set(re.findall(r"phase\('([^']+)'\)", text))
        self.assertEqual(set(titles), used)

    def test_no_forbidden_apis(self):
        code = strip_comments(read(SCRIPT))
        for needle in ("Date.now", "Math.random", "new Date()", "require(", "process.", "from 'fs'"):
            self.assertNotIn(needle, code)
        self.assertIsNone(re.search(r"^\s*import\s", code, re.M))

    def test_one_agent_call_and_it_sets_agent_type(self):
        code = strip_comments(read(SCRIPT))
        self.assertEqual(len(re.findall(r"\bagent\(", code)), 1, "all spawns go through one counting helper")
        self.assertIn("agentType: st.agentType", code)

    def test_no_literal_model_or_effort(self):
        code = strip_comments(read(SCRIPT))
        self.assertIsNone(re.search(r"\b(?:model|effort)\s*:\s*['\"`]", code))

    def test_schemas_byte_equal_to_step_loop(self):
        for name in ("HANDOFF", "VERDICT"):
            self.assertEqual(const_text(read(SCRIPT), name), const_text(read(STEP_LOOP), name), name)

    def test_lint_is_clean(self):
        done = subprocess.run([sys.executable, PLANS, "round", "lint", SCRIPT], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        self.assertEqual((done.returncode, done.stdout), (0, ""))


@unittest.skipUnless(NODE, "no node: set PLAUDE_NODE or put node on PATH (R8)")
class NodeSyntax(unittest.TestCase):
    def test_parses_as_async_function_body(self):
        body = read(SCRIPT).replace("export const meta", "const meta", 1)
        wrapped = "(async function (args, agent, phase, log, budget) {\n" + body + "\n})"
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "wrapped.js")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(wrapped + ";\n")
            done = subprocess.run([NODE, "--check", path], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, universal_newlines=True)
        self.assertEqual(done.returncode, 0, done.stdout)


class Install(unittest.TestCase):
    def test_install_links_the_round_idempotently(self):
        with tempfile.TemporaryDirectory() as home:
            env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
            env.update(HOME=home, PLAUDE_TOOLS=ROOT)

            def run():
                return subprocess.run(["bash", os.path.join(ROOT, "install.sh")], env=env,
                                      stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, universal_newlines=True)
            link = os.path.join(home, ".claude", "workflows", "plaude-round.js")
            first = run()
            self.assertTrue(os.path.islink(link), first.stdout)
            self.assertEqual(os.readlink(link), SCRIPT)
            second = run()
            self.assertEqual(os.readlink(link), SCRIPT)
            self.assertRegex(second.stdout, r"already\s+" + re.escape(link))


# A driver that runs the script as an async function body with a stubbed `agent`. The scenario
# (JSON on argv[3]) says how each stub answers; every call is logged with start and end sequence
# numbers, so "at once" and "never overlapping" are statements about order, not wall time.
DRIVER = r"""
const fs = require('fs')
const body = fs.readFileSync(process.argv[2], 'utf8').replace('export const meta', 'const meta')
const sc = JSON.parse(process.argv[3])
const args = sc.args
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const fn = new AsyncFunction('args', 'agent', 'phase', 'log', 'budget', body)
let seq = 0
const calls = []
const verdicts = {}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const attempt = {}
let waits = 0
const agent = async (prompt, opts) => {
  const label = opts.label
  const stage = label.split(' ')[0]
  const call = { label, stage, opts, prompt, start: ++seq }
  calls.push(call)
  const id = label.split(' ')[1]
  const delay = (sc.delay && (sc.delay[label] !== undefined ? sc.delay[label] : sc.delay[stage])) || 1
  await sleep(delay)
  let out
  if (stage === 'open') {
    out = { gate: sc.openGate || 'GO', live: args && args.tasks ? args.tasks.map((t) => t.id) : [] }
  } else if (stage === 'implement') {
    attempt[id] = (attempt[id] || 0) + 1
    out = (sc.implNull || []).indexOf(id) >= 0 ? null : { plan: id, finished: true, commit: 'abc1234', files: [], measured: [], decided: [], unverified: [] }
  } else if (stage === 'verify') {
    const fails = (sc.verifyFail || {})[id] || []
    const fail = !!fails[attempt[id] - 1]
    verdicts[id] = fail ? 'fail' : 'pass'
    const landFail = (sc.landFail || []).indexOf(id) >= 0
    const g = (sc.verifyGate || {})[id] || 'GO'
    out = { verdict: { plan: id, verdict: fail ? 'fail' : 'pass', ran: [], disagreements: [] },
            land: { result: fail ? 'none' : landFail ? 'LAND_FAIL' : 'LANDED', sha: 'abc1234', why: '' }, gate: g }
  } else if (stage === 'record') {
    if (id === 'backlog') {
      out = { results: [], gate: 'GO' }
      call.size = 0
    } else {
      const plans = id.split(',')
      const g = plans.some((p) => (sc.recordGate || []).indexOf(p) >= 0) ? 'NO-GO' : 'GO'
      out = { results: plans.map((p) => {
        let onFail = null
        if (verdicts[p] === 'fail') {
          const list = (sc.onFail || {})[p] || ['skip']
          onFail = list[Math.min(attempt[p] - 1, list.length - 1)]
          onFail = onFail === null ? null : { action: onFail, reason: 'x' }
        }
        return { plan: p, recorded: true, onFail }
      }), gate: g }
      call.size = plans.length
    }
  } else if (stage === 'wait') {
    waits += 1
    out = waits <= (sc.waiterNull || 0) ? null : { gate: 'GO' }
  }
  call.end = ++seq
  if (out === null) throw new Error('stub failure')
  return out
}
fn(args, agent, () => {}, () => {}, {}).then((result) => {
  console.log(JSON.stringify({ result, calls: calls.map((c) => ({ label: c.label, stage: c.stage, start: c.start, end: c.end, opts: c.opts, prompt: c.prompt, size: c.size })) }))
}, (e) => { console.log(JSON.stringify({ crash: String(e && e.stack || e) })); process.exit(1) })
"""

STAGES = {s: {"role": "r-" + s, "agentType": "type-" + s, "model": "model-" + s, "effort": "low"}
          for s in ("open", "implement", "verify", "record", "wait")}


def task(name, after=(), landed=(), locks=(), tests=True):
    return {"id": name, "cwd": "/repo", "after": list(after), "landed": list(landed),
            "locks": list(locks), "tests": tests}


def table(tasks, batch=3, max_agents=None, **over):
    body = {"project": "p", "parents": ["par"], "tasks": tasks, "held": [], "drafts": [],
            "stages": STAGES, "land": "plaude-land", "afterLand": "plaude-ff", "batch": batch,
            "baseAgents": 3 * len(tasks) + 1}
    if max_agents is not None:
        body["maxAgents"] = max_agents
    body.update(over)
    return body


@unittest.skipUnless(NODE, "no node: set PLAUDE_NODE or put node on PATH (R8)")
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

    def run_round(self, args, **scenario):
        scenario["args"] = args
        done = subprocess.run([NODE, self.driver, SCRIPT, json.dumps(scenario)], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                              timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        out = json.loads(done.stdout)
        calls = out["calls"]
        out["by"] = lambda stage: [x for x in calls if x["stage"] == stage]
        return out

    def row(self, out, plan):
        return [t for t in out["result"]["tasks"] if t["plan"] == plan][0]

    def test_bad_args_refuse_before_any_spawn(self):
        cases = [table([task("a")], batch=0), table([task("a")], batch=2.5),
                 table([task("a"), task("a")]), table([task("a")], stages={}),
                 table([task("a")], max_agents=0), table([task("a")], land=""),
                 table([task("a")], baseAgents="x")]
        for args in cases:
            out = self.run_round(args)
            self.assertEqual(out["result"]["stoppedBecause"], "bad-args", args)
            self.assertEqual((out["result"]["agents"], out["calls"]), (0, []))
        out = self.run_round(None)
        self.assertEqual(out["result"]["stoppedBecause"], "bad-args")

    def test_independent_tasks_start_together(self):
        out = self.run_round(table([task("a"), task("b"), task("c")]), delay={"implement": 5})
        impl = out["by"]("implement")
        self.assertEqual(len(impl), 3)
        self.assertLess(max(c["start"] for c in impl), min(c["end"] for c in impl))
        self.assertEqual(out["result"]["stoppedBecause"], "done")
        self.assertEqual(out["result"]["unstarted"], [])

    def test_after_waits_for_the_record(self):
        out = self.run_round(table([task("a"), task("b", after=["a"])]))
        rec_a = [c for c in out["by"]("record") if c["label"] == "record a"][0]
        impl_b = [c for c in out["by"]("implement") if c["label"] == "implement b"][0]
        self.assertGreater(impl_b["start"], rec_a["end"])
        self.assertEqual(self.row(out, "b")["attempts"][0]["land"]["result"], "LANDED")

    def test_after_proceeds_whatever_a_landed_as(self):
        out = self.run_round(table([task("a"), task("b", after=["a"])]), landFail=["a"])
        self.assertEqual(len(self.row(out, "b")["attempts"]), 1)

    def test_landed_dependent_gets_prereq_and_goes_back_to_backlog(self):
        out = self.run_round(table([task("a"), task("b", landed=["a"]), task("c", landed=["b"])]),
                             landFail=["a"])
        self.assertEqual(self.row(out, "b")["prereq"], "a")
        self.assertEqual(self.row(out, "b")["attempts"], [])
        self.assertEqual(self.row(out, "c")["prereq"], "b")
        self.assertEqual(out["result"]["unstarted"], ["b", "c"])
        self.assertEqual(out["result"]["stoppedBecause"], "done")
        backlog = [c for c in out["by"]("record") if c["label"] == "record backlog"]
        self.assertEqual(len(backlog), 1)
        self.assertIn("b, c", backlog[0]["prompt"])
        self.assertTrue(out["result"]["backlogged"])
        self.assertEqual([c["label"] for c in out["by"]("implement")], ["implement a"])

    def test_landed_target_outside_table_is_satisfied(self):
        out = self.run_round(table([task("b", landed=["old"])]))
        self.assertEqual(len(self.row(out, "b")["attempts"]), 1)

    def test_lock_serialises_two_tasks(self):
        out = self.run_round(table([task("a", locks=["db"]), task("b", locks=["db"]), task("c")]),
                             delay={"implement": 4, "verify": 4})

        def span(name):
            mine = [c for c in out["calls"] if c["label"] in ("implement " + name, "verify " + name)]
            return min(c["start"] for c in mine), max(c["end"] for c in mine)
        a, b = span("a"), span("b")
        self.assertTrue(a[1] < b[0] or b[1] < a[0], (a, b))
        c_impl = [c for c in out["calls"] if c["label"] == "implement c"][0]
        self.assertLess(c_impl["start"], min(a[1], b[1]), "an unlocked task is not held back")

    def test_one_waiter_is_shared_and_no_task_is_skipped(self):
        out = self.run_round(table([task("a"), task("b"), task("c")]), openGate="NO-GO")
        self.assertEqual(len(out["by"]("wait")), 1)
        self.assertEqual(out["result"]["waits"], 1)
        self.assertEqual(out["result"]["agents"], len(out["calls"]) - 1, "the waiter is not charged to the budget")
        wait = out["by"]("wait")[0]
        for c in out["by"]("implement"):
            self.assertGreater(c["start"], wait["end"])
        self.assertEqual(len(out["by"]("implement")), 3)
        self.assertEqual(out["result"]["stoppedBecause"], "done")

    def test_no_waiter_while_the_gate_reads_go(self):
        out = self.run_round(table([task("a"), task("b", after=["a"])]))
        self.assertEqual(out["by"]("wait"), [])

    def test_a_no_go_mid_round_does_not_stop_running_work_or_the_round(self):
        out = self.run_round(table([task("a"), task("b", after=["a"]), task("c")], ),
                             recordGate=["a"], delay={"implement c": 30})
        self.assertEqual(len(out["by"]("wait")), 1)
        self.assertEqual(len(self.row(out, "b")["attempts"]), 1)
        self.assertEqual(len(self.row(out, "c")["attempts"]), 1)
        self.assertEqual(out["result"]["stoppedBecause"], "done")

    def test_a_waiter_that_fails_is_replaced_never_abandoned(self):
        out = self.run_round(table([task("a")]), openGate="NO-GO", waiterNull=5)
        self.assertEqual(len(out["by"]("wait")), 6)
        self.assertEqual(out["result"]["stoppedBecause"], "done")
        self.assertEqual(len(self.row(out, "a")["attempts"]), 1)

    def test_many_waiters_never_cost_a_task_its_start(self):
        out = self.run_round(table([task("a"), task("b"), task("c")]), openGate="NO-GO", waiterNull=10)
        r = out["result"]
        self.assertEqual(len(out["by"]("wait")), 11)
        self.assertEqual(r["waits"], 11)
        self.assertEqual(r["stoppedBecause"], "done")
        self.assertEqual(r["unstarted"], [])
        self.assertLessEqual(r["agents"], r["maxAgents"])
        self.assertEqual(r["agentsByRole"]["r-wait"], 11)
        for name in "abc":
            self.assertEqual(len(self.row(out, name)["attempts"]), 1)

    def test_cap_reserves_the_record_pass(self):
        out = self.run_round(table([task("a"), task("b"), task("c")], max_agents=5))
        r = out["result"]
        self.assertEqual(r["stoppedBecause"], "cap")
        self.assertEqual(len(self.row(out, "a")["attempts"]), 1)
        self.assertEqual(r["unstarted"], ["b", "c"])
        self.assertLessEqual(r["agents"], 5)
        self.assertEqual(r["agents"], len(out["calls"]))
        self.assertTrue(any(c["label"] == "record a" for c in out["calls"]))

    def test_cap_before_any_task_starts(self):
        out = self.run_round(table([task("a")], max_agents=1))
        self.assertEqual(out["result"]["stoppedBecause"], "cap")
        self.assertEqual([c["stage"] for c in out["calls"]], ["open"])

    def test_max_agents_defaults_to_the_base_count(self):
        out = self.run_round(table([task("a"), task("b")]))
        self.assertEqual(out["result"]["maxAgents"], 7)
        self.assertEqual(out["result"]["agents"], 6)  # open, 2 x (implement, verify), one record of two

    def test_retry_runs_the_task_again_with_the_failed_verdict(self):
        out = self.run_round(table([task("a")], max_agents=12), verifyFail={"a": [True, False]},
                             onFail={"a": ["retry"]})
        self.assertEqual(len(out["by"]("implement")), 2)
        self.assertIn('"verdict":"fail"', out["by"]("implement")[1]["prompt"])
        self.assertEqual([x["verdict"] for x in self.row(out, "a")["attempts"]], ["fail", "pass"])
        self.assertEqual(out["result"]["stoppedBecause"], "done")

    def test_retry_denied_by_the_budget_is_cap(self):
        out = self.run_round(table([task("a")]), verifyFail={"a": [True]}, onFail={"a": ["retry"]})
        self.assertEqual(out["result"]["stoppedBecause"], "cap")
        self.assertEqual(len(out["by"]("implement")), 1)
        self.assertEqual(out["result"]["unstarted"], [], "a task with an attempt is not sent back to backlog")

    def test_skip_lets_the_round_go_on_and_landed_dependents_get_prereq(self):
        out = self.run_round(table([task("a"), task("b", landed=["a"]), task("c")]),
                             verifyFail={"a": [True]}, onFail={"a": ["skip"]})
        self.assertEqual(self.row(out, "b")["prereq"], "a")
        self.assertEqual(len(self.row(out, "c")["attempts"]), 1)
        self.assertEqual(out["result"]["stoppedBecause"], "done")

    def test_investigate_behaves_like_skip_for_the_round(self):
        out = self.run_round(table([task("a"), task("b", after=["a"])]),
                             verifyFail={"a": [True]}, onFail={"a": ["investigate"]})
        self.assertEqual(len(self.row(out, "b")["attempts"]), 1)
        self.assertEqual(self.row(out, "a")["attempts"][0]["onFail"]["action"], "investigate")

    def test_stop_starts_nothing_new_and_lets_running_work_finish(self):
        out = self.run_round(table([task("a"), task("b", after=["a"]), task("c")]),
                             verifyFail={"a": [True]}, onFail={"a": ["stop"]}, delay={"implement c": 40})
        self.assertEqual(out["result"]["stoppedBecause"], "fail")
        self.assertEqual(self.row(out, "b")["attempts"], [])
        self.assertEqual(len(self.row(out, "c")["attempts"]), 1)
        self.assertEqual(out["result"]["unstarted"], ["b"])

    def test_fail_without_on_fail_is_inconsistent(self):
        out = self.run_round(table([task("a"), task("b", after=["a"])]), verifyFail={"a": [True]},
                             onFail={"a": [None]})
        self.assertEqual(out["result"]["stoppedBecause"], "inconsistent")

    def test_batching_flushes_at_batch_size_and_when_idle(self):
        out = self.run_round(table([task("a"), task("b"), task("c"), task("d")], batch=3),
                             delay={"implement d": 40})
        self.assertEqual([c["size"] for c in out["by"]("record")], [3, 1])

    def test_batch_one_records_each_task_alone(self):
        out = self.run_round(table([task("a"), task("b"), task("c")], batch=1),
                             delay={"implement c": 40})
        self.assertEqual([c["size"] for c in out["by"]("record")], [1, 1, 1])

    def test_early_flush_for_a_waiting_dependent(self):
        out = self.run_round(table([task("a"), task("b", after=["a"]), task("c")], batch=3),
                             delay={"implement c": 60})
        rec_a = [c for c in out["by"]("record") if c["label"] == "record a"]
        self.assertEqual(len(rec_a), 1, [c["label"] for c in out["by"]("record")])
        verify_c = [c for c in out["calls"] if c["label"] == "verify c"][0]
        self.assertLess(rec_a[0]["start"], verify_c["start"])

    def test_every_agent_gets_type_model_effort_from_the_role_map(self):
        out = self.run_round(table([task("a")]))
        for c in out["calls"]:
            st = STAGES[c["stage"]]
            self.assertEqual((c["opts"]["agentType"], c["opts"]["model"], c["opts"]["effort"]),
                             (st["agentType"], st["model"], st["effort"]), c["label"])
        self.assertEqual(out["by"]("implement")[0]["opts"]["isolation"], "worktree")

    def test_agents_by_role_counts_the_spawns(self):
        out = self.run_round(table([task("a"), task("b")], batch=1))
        by_role = out["result"]["agentsByRole"]
        self.assertEqual(by_role, {"r-open": 1, "r-implement": 2, "r-verify": 2, "r-record": 2})
        self.assertEqual(sum(by_role.values()), out["result"]["agents"])

    def test_no_tests_task_brief_names_the_land_command(self):
        out = self.run_round(table([task("a", tests=False)], land="my-land", afterLand="my-ff"))
        self.assertIn("my-land", out["by"]("implement")[0]["prompt"])
        self.assertIn("my-ff", out["by"]("implement")[0]["prompt"])
        tested = self.run_round(table([task("a")]))
        self.assertIn("verifier lands", tested["by"]("implement")[0]["prompt"])
        self.assertIn("plaude-land", tested["by"]("verify")[0]["prompt"])

    def test_an_implementer_that_returns_nothing_leaves_the_node_live_and_the_round_goes_on(self):
        out = self.run_round(table([task("a"), task("b", landed=["a"]), task("c")]), implNull=["a"])
        self.assertEqual(self.row(out, "a")["error"], "implementer returned nothing")
        self.assertEqual(self.row(out, "b")["prereq"], "a")
        self.assertEqual(len(self.row(out, "c")["attempts"]), 1)
        self.assertEqual(out["result"]["stoppedBecause"], "error")

    def test_empty_table_is_done_without_a_spawn(self):
        out = self.run_round(table([]))
        self.assertEqual((out["result"]["stoppedBecause"], out["calls"]), ("done", []))


if __name__ == "__main__":
    unittest.main()

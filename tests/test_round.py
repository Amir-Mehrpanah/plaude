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
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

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

    def test_every_spawn_names_implement_or_verify(self):
        code = strip_comments(read(SCRIPT))
        stages = re.findall(r"\bspawn\(\s*'([^']*)'", code)
        self.assertEqual(sorted(set(stages)), ["implement", "verify"])
        self.assertEqual(len(re.findall(r"\bspawn\(", code)), len(stages), "no spawn( call without a literal stage")
        for word in ("'open'", "'wait'", "waiter", "RECORDED", "WAITED", "OPEN ="):
            self.assertNotIn(word, code)

    def test_no_schema_requires_only_a_gate(self):
        code = strip_comments(read(SCRIPT))
        self.assertIsNone(re.search(r"required:\s*\[\s*'gate'\s*\]", code))

    def test_no_prompt_is_built_from_a_reading_a_time_or_a_pause(self):
        code = strip_comments(read(SCRIPT))
        for name in ("implementBrief", "verifyBrief"):
            start = code.index("const {} = ".format(name))
            end = code.index("\n\n", start)
            body = code[start:end]
            for hole in re.findall(r"\$\{([^}]*)\}", body):
                self.assertIsNone(re.search(r"\b(gate|answers|pauseN|why|pause|done|race|Date)\b", hole), (name, hole))
        spawns = re.findall(r"spawn\('(?:implement|verify)',\s*(\w+Brief)\(", code)
        self.assertEqual(sorted(spawns), ["implementBrief", "verifyBrief"], "every prompt is a Brief function's")

    def test_labels_are_round_id_stage_task(self):
        code = strip_comments(read(SCRIPT))
        labels = re.findall(r"label: `([^`]*)`", code)
        self.assertEqual(sorted(labels), ["${roundId} implement ${t.id}", "${roundId} verify ${t.id}"])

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
        # one literal per combination of the stage's optional model and effort
        self.assertEqual(len(re.findall(r"\bagent\(", code)), 4)
        self.assertEqual(code.count("agentType: plaudeType(st.agentType) })"), 4)
        self.assertEqual(len(re.findall(r"\bstart\(", code)), 1, "all spawns go through one counting helper")

    def test_no_literal_model_or_effort(self):
        code = strip_comments(read(SCRIPT))
        self.assertIsNone(re.search(r"\b(?:model|effort)\s*:\s*['\"`]", code))

    def test_schemas_byte_equal_to_step_loop(self):
        for name in ("HANDOFF", "VERDICT"):
            self.assertEqual(const_text(read(SCRIPT), name), const_text(read(STEP_LOOP), name), name)

    def test_no_git_text_byte_equal_to_step_loop(self):
        def shared(path):
            text = read(path)
            start = text.index("const NO_GIT =")
            return text[start:text.index("\n\n", start)]
        self.assertEqual(shared(SCRIPT), shared(STEP_LOOP))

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
# numbers, so "at once" and "never overlapping" are statements about order, not wall time. Labels are
# `<roundId> <stage> <task>`.
DRIVER = r"""
const fs = require('fs')
const body = fs.readFileSync(process.argv[2], 'utf8').replace('export const meta', 'const meta')
const sc = JSON.parse(process.argv[3])
const args = sc.args
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const fn = new AsyncFunction('args', 'agent', 'phase', 'log', 'budget', body)
let seq = 0
const calls = []
const logs = []
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const attempt = {}
const runs = {}
const agent = async (prompt, opts) => {
  const label = opts.label
  const [, stage, id] = label.split(' ')
  const call = { label, stage, opts, prompt, start: ++seq, undef: Object.keys(opts).filter((k) => opts[k] === undefined) }
  calls.push(call)
  const delay = (sc.delay && (sc.delay[label] !== undefined ? sc.delay[label] : sc.delay[stage + ' ' + id] !== undefined ? sc.delay[stage + ' ' + id] : sc.delay[stage])) || 1
  await sleep(delay)
  const landFail = (sc.landFail || []).indexOf(id) >= 0
  let out
  if (stage === 'implement') {
    attempt[id] = (attempt[id] || 0) + 1
    const tested = args.tasks.find((t) => t.id === id).tests
    const land = tested ? { result: 'none', sha: null, why: '' }
      : landFail ? { result: 'LAND_FAIL', sha: null, why: 'x' } : { result: 'LANDED', sha: 'abc1234', why: '' }
    out = (sc.implNull || []).indexOf(id) >= 0 ? null
      : { handoff: { plan: sc.prosePlan ? 'I implemented the thing' : id, finished: true, commit: 'abc1234', files: [], measured: [], decided: [], unverified: [] }, land }
    if (out && (sc.uncommitted || []).indexOf(id) >= 0) Object.assign(out, { uncommitted: true, worktree: '/wt/' + id })
    // sc.partial[id]: how many of the task's first implementers run out of time
    runs[id] = (runs[id] || 0) + 1
    if (out && runs[id] <= ((sc.partial || {})[id] || 0)) {
      attempt[id] -= 1
      Object.assign(out, { land: { result: 'none', sha: null, why: '' }, worktree: '/wt/' + id, left: 'rest ' + runs[id] })
      Object.assign(out.handoff, { finished: false, files: ['f' + runs[id]] })
    }
  } else if (stage === 'verify') {
    const fails = (sc.verifyFail || {})[id] || []
    const fail = !!fails[attempt[id] - 1]
    const g = (sc.verifyGate || {})[id] || 'GO'
    out = (sc.verifyNull || []).indexOf(id) >= 0 ? null
      : { verdict: { plan: sc.prosePlan ? 'verified OK' : id, verdict: fail ? 'fail' : 'pass', ran: [], disagreements: [] },
          land: { result: fail ? 'none' : landFail ? 'LAND_FAIL' : 'LANDED', sha: 'abc1234', why: '' }, gate: g }
  }
  call.end = ++seq
  if (out === null) throw new Error('stub failure')
  return out
}
fn(args, agent, () => {}, (m) => logs.push(m), {}).then((result) => {
  console.log(JSON.stringify({ result, logs, calls: calls.map((c) => ({ label: c.label, stage: c.stage, start: c.start, end: c.end, opts: c.opts, undef: c.undef, prompt: c.prompt })) }))
}, (e) => { console.log(JSON.stringify({ crash: String(e && e.stack || e) })); process.exit(1) })
"""

STAGES = {s: {"role": "r-" + s, "agentType": "type-" + s, "model": "model-" + s, "effort": "low"}
          for s in ("implement", "verify")}
GO = {"gate": "GO", "records": {}}


def task(name, after=(), landed=(), locks=(), tests=True):
    return {"id": name, "cwd": "/repo", "after": list(after), "landed": list(landed),
            "locks": list(locks), "tests": tests}


def table(tasks, max_agents=None, **over):
    body = {"project": "p", "parents": ["par"], "tasks": tasks, "held": [], "drafts": [],
            "events": [], "stages": STAGES, "land": "plaude-land", "afterLand": "plaude-ff", "roundId": "p-1",
            "baseAgents": len(tasks) + sum(1 for t in tasks if t["tests"])}
    if max_agents is not None:
        body["maxAgents"] = max_agents
    body.update(over)
    return body


def rec(*names, **fail):
    """An answer to a pause: every named task recorded, onFail from `fail` (a task -> action)."""
    return {"gate": "GO", "records": {n: {"recorded": True, "onFail": (
        {"action": fail[n], "reason": "x"} if n in fail else None)} for n in names}}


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
        out["labels"] = [c["label"] for c in calls]
        return out

    def row(self, out, plan):
        return [t for t in out["result"]["tasks"] if t["plan"] == plan][0]

    def recorded(self, out):
        return sorted(r["plan"] for r in out["result"]["toRecord"])

    def test_bad_args_refuse_before_any_spawn(self):
        cases = [table([task("a")], roundId="two words"), table([task("a")], roundId=""),
                 table([task("a")], batch=3), table([task("a"), task("a")]),
                 table([task("a")], stages={}), table([task("a")], stages={"implement": STAGES["implement"]}),
                 table([task("a")], max_agents=0), table([task("a")], land=""),
                 table([task("a")], baseAgents="x"), table([task("a")], gate="MAYBE"),
                 table([task("a")], answers={}), table([task("a")], events="LANDED"), table([task("a")], answers=[{"gate": "GO"}]),
                 table([task("a")], answers=[{"gate": "GO", "records": {"a": {"recorded": 1}}}]),
                 table([task("a")], answers=[{"gate": "GO", "records": {"a": {"recorded": True,
                                                                              "onFail": {"action": "fix"}}}}])]
        for args in cases:
            out = self.run_round(args)
            self.assertEqual(out["result"]["stoppedBecause"], "bad-args", args)
            self.assertEqual((out["result"]["agents"], out["calls"], out["result"]["toRecord"]), (0, [], []))
        self.assertEqual(self.run_round(None)["result"]["stoppedBecause"], "bad-args")

    def test_verify_stage_is_needed_only_when_a_task_has_tests(self):
        only_impl = {"implement": STAGES["implement"]}
        out = self.run_round(table([task("a", tests=False)], stages=only_impl))
        self.assertEqual(out["result"]["stoppedBecause"], "done")

    def test_independent_tasks_start_together_and_come_back_in_one_to_record(self):
        out = self.run_round(table([task("a"), task("b"), task("c")]), delay={"implement": 5})
        impl = out["by"]("implement")
        self.assertEqual(len(impl), 3)
        self.assertLess(max(c["start"] for c in impl), min(c["end"] for c in impl))
        r = out["result"]
        self.assertEqual((r["stoppedBecause"], r["pause"], r["unstarted"]), ("done", None, []))
        self.assertEqual(self.recorded(out), ["a", "b", "c"], "three independent finished tasks cause no record pause")

    def test_unfinished_implementer_is_continued_on_its_worktree_before_verification(self):
        out = self.run_round(table([task("a")]), partial={"a": 2})
        self.assertEqual([c["stage"] for c in out["calls"]], ["implement"] * 3 + ["verify"])
        first, second, third = (c["prompt"] for c in out["by"]("implement"))
        self.assertIn("git -C /repo worktree add", first)
        self.assertIn("10 minutes", first)
        for prompt, n in ((second, 1), (third, 2)):
            self.assertIn("continue in /wt/a", prompt)
            self.assertIn('"rest %d"' % n, prompt)
            self.assertNotIn("worktree add", prompt)
        entry = out["result"]["toRecord"][0]
        self.assertEqual((entry["handoff"]["finished"], entry["handoff"]["files"]), (True, ["f1", "f2"]))
        self.assertEqual(out["result"]["agents"], 4)

    def test_continuations_are_bounded_by_four_outside_max_agents(self):
        # max_agents None: maxAgents omitted, so it is baseAgents
        for max_agents in (None, 2, 20):
            out = self.run_round(table([task("a")], max_agents=max_agents), partial={"a": 99})
            self.assertEqual(len(out["by"]("implement")), 5, max_agents)
            self.assertEqual((out["result"]["agents"], out["result"]["continuations"]), (5, 4))

    def test_task_still_unfinished_is_not_verified_and_reports_what_is_left(self):
        out = self.run_round(table([task("a"), task("b", landed=["a"])]), partial={"a": 99})
        self.assertEqual((out["by"]("verify"), self.recorded(out)), ([], []))
        row = self.row(out, "a")
        self.assertEqual((row["error"], row["left"], row["worktree"]), ("not finished", "rest 5", "/wt/a"))
        self.assertEqual(self.row(out, "b")["prereq"], "a")
        self.assertEqual(out["result"]["stoppedBecause"], "error")

    def test_continuations_leave_the_other_tasks_their_budget(self):
        out = self.run_round(table([task("a"), task("b")]), partial={"a": 2})
        self.assertEqual(self.recorded(out), ["a", "b"])
        self.assertEqual((out["result"]["stoppedBecause"], out["result"]["agents"]), ("done", 6))

    def test_uncommitted_is_recorded_with_its_worktree_and_does_not_count_as_landed(self):
        for tests in (True, False):
            args = table([task("a", tests=tests), task("b", landed=["a"]), task("c", after=["a"])], answers=[rec("a")])
            paused = self.run_round(dict(args, answers=[]), uncommitted=["a"])
            (entry,) = paused["result"]["toRecord"]
            self.assertEqual((entry["land"]["result"], entry["land"]["worktree"]), ("UNCOMMITTED", "/wt/a"))
            self.assertIsNone(entry["handoff"]["commit"])
            self.assertEqual(entry["handoff"]["unverified"][-1]["where"], "/wt/a")
            out = self.run_round(args, uncommitted=["a"])
            self.assertEqual(self.row(out, "b")["prereq"], "a")
            self.assertEqual(self.recorded(out), ["c"])
            self.assertEqual((out["result"]["stoppedBecause"], out["result"]["commitFirst"]),
                             ("uncommitted", [{"plan": "a", "worktree": "/wt/a"}]), "not a failure")

    def test_retry_continues_in_the_uncommitted_worktree(self):
        for uncommitted in ([], ["a"]):
            out = self.run_round(table([task("a"), task("b", after=["a"])], max_agents=8, answers=[rec("a", a="retry"), rec("a")]),
                                 uncommitted=uncommitted, verifyFail={"a": [True]})
            second = [c["prompt"] for c in out["by"]("implement") if c["label"].endswith(" a")][1]
            self.assertEqual("uncommitted in /wt/a." in second, bool(uncommitted))
            self.assertEqual("worktree add" in second, not uncommitted)
            self.assertEqual(out["result"]["stoppedBecause"], "done")
            self.assertNotIn("commitFirst", out["result"])

    def test_a_new_round_continues_in_the_worktree_the_table_names(self):
        out = self.run_round(table([dict(task("a"), worktree="/old")]), uncommitted=["a"])
        prompt = out["by"]("implement")[0]["prompt"]
        self.assertIn("uncommitted in /old.", prompt)
        self.assertNotIn("worktree add", prompt)

    def test_only_waiting_children_left_ends_with_what_to_commit_first(self):
        waiting = [{"id": "b", "on": "a", "worktree": "/wt/a"}]
        for extra in ({}, {"maxAgents": 0}):  # 0 is this table's baseAgents
            out = self.run_round(dict(table([], waiting=waiting), **extra))
            self.assertEqual((out["result"]["stoppedBecause"], out["result"]["commitFirst"], out["calls"]),
                             ("uncommitted", [{"plan": "a", "worktree": "/wt/a"}], []))
        self.assertEqual(self.run_round(dict(table([]), maxAgents=0))["result"]["stoppedBecause"], "bad-args")

    def test_uncommitted_continuation_and_verifier_read_the_diff(self):
        out = self.run_round(table([task("a")]), uncommitted=["a"], partial={"a": 1})
        self.assertIn("plaude.land.mode", out["by"]("implement")[0]["prompt"])
        self.assertIn("where its uncommitted changes are", out["by"]("implement")[1]["prompt"])
        verify = out["by"]("verify")[0]["prompt"]
        self.assertIn("git -C /wt/a diff HEAD", verify)
        for word in ("git show", "git log", "plaude-land"):
            self.assertNotIn(word, verify)

    def test_no_go_in_args_spawns_nothing_and_pauses(self):
        out = self.run_round(table([task("a"), task("b")], gate="NO-GO"))
        r = out["result"]
        self.assertEqual((out["calls"], r["agents"], r["stoppedBecause"]), ([], 0, None))
        self.assertEqual(r["pause"], {"n": 0, "why": "gate"})
        self.assertEqual(r["unstarted"], [])

    def test_no_go_in_args_with_nothing_pending_does_not_pause(self):
        out = self.run_round(table([], gate="NO-GO"))
        self.assertEqual((out["result"]["stoppedBecause"], out["result"]["pause"]), ("done", None))

    def locked(self, **over):
        # a and c share a lock; b is slow and untested (it reads no gate). a's verifier returns NO-GO, so
        # c is a start pending on NO-GO while b still runs.
        return table([task("a", locks=["db"]), task("c", locks=["db"]), task("b", tests=False)], **over)

    def test_a_verifiers_no_go_stops_new_starts_running_tasks_finish_then_the_pause(self):
        out = self.run_round(self.locked(), verifyGate={"a": "NO-GO"}, delay={"implement b": 40})
        r = out["result"]
        self.assertEqual(r["pause"], {"n": 0, "why": "gate"})
        self.assertNotIn("p-1 implement c", out["labels"])
        self.assertEqual(self.recorded(out), ["a", "b"], "b was running and finished")
        self.assertEqual(r["unstarted"], [])

    def test_answer_go_continues_the_same_round(self):
        out = self.run_round(self.locked(answers=[rec("a", "b")]), verifyGate={"a": "NO-GO"},
                             delay={"implement b": 40})
        r = out["result"]
        self.assertIn("p-1 implement c", out["labels"])
        self.assertEqual((r["stoppedBecause"], r["pause"]), ("done", None))
        self.assertEqual(self.recorded(out), ["c"], "a and b were recorded by the answer")
        self.assertEqual(self.row(out, "a")["attempts"][0]["land"]["result"], "LANDED")

    def test_an_answer_that_reads_no_go_pauses_again_with_the_next_number(self):
        answer = dict(rec("a", "b"), gate="NO-GO")
        out = self.run_round(self.locked(answers=[answer]), verifyGate={"a": "NO-GO"}, delay={"implement b": 40})
        self.assertEqual(out["result"]["pause"], {"n": 1, "why": "gate"})
        self.assertNotIn("p-1 implement c", out["labels"])

    def test_a_go_arriving_while_it_drains_cancels_the_gate_pause(self):
        # a's verifier reads NO-GO early; b (tested, slower) reads GO later: the latest reading wins
        tasks = [task("a", locks=["db"]), task("c", locks=["db"]), task("b")]
        out = self.run_round(table(tasks), verifyGate={"a": "NO-GO"}, delay={"implement b": 30})
        self.assertIn("p-1 implement c", out["labels"])
        self.assertEqual((out["result"]["stoppedBecause"], out["result"]["pause"]), ("done", None))

    def test_a_replay_with_the_same_results_reaches_the_same_pause_and_prompts(self):
        first = self.run_round(self.locked(), verifyGate={"a": "NO-GO"}, delay={"implement b": 40})
        again = self.run_round(self.locked(), verifyGate={"a": "NO-GO"}, delay={"implement b": 40})
        self.assertEqual(first["result"], again["result"])
        self.assertEqual([c["prompt"] for c in first["calls"]], [c["prompt"] for c in again["calls"]])

    def test_prompts_do_not_depend_on_the_gate_the_answers_or_the_pause(self):
        plain = self.run_round(self.locked(), delay={"implement b": 40})
        paused = self.run_round(self.locked(gate="NO-GO", answers=[rec(), rec("a", "b")]),
                                verifyGate={"a": "NO-GO"}, delay={"implement b": 40})
        self.assertEqual((paused["result"]["pause"], paused["result"]["stoppedBecause"]), (None, "done"))
        key = lambda out: sorted((c["label"], c["prompt"]) for c in out["calls"])
        self.assertEqual(key(plain), key(paused), "a pause, a reading and an answer add no prompt text")
        for out in (plain, paused):
            for c in out["calls"]:
                self.assertNotIn("NO-GO", c["prompt"])
                self.assertNotRegex(c["prompt"], r"\b20\d\d-\d\d-\d\d\b")

    def test_record_pause_only_for_a_waiting_dependent(self):
        out = self.run_round(table([task("a"), task("b", after=["a"]), task("c")]),
                             delay={"implement c": 30})
        r = out["result"]
        self.assertEqual(r["pause"], {"n": 0, "why": "record"})
        self.assertNotIn("p-1 implement b", out["labels"])
        self.assertEqual(self.recorded(out), ["a", "c"], "c ran on while a waited")

    def test_after_proceeds_whatever_a_landed_as_once_recorded(self):
        out = self.run_round(table([task("a"), task("b", after=["a"])], answers=[rec("a")]), landFail=["a"])
        self.assertEqual(self.recorded(out), ["b"])
        self.assertEqual(len(self.row(out, "b")["attempts"]), 1)

    def test_landed_dependent_gets_prereq_when_a_did_not_land(self):
        args = table([task("a"), task("b", landed=["a"]), task("c", landed=["b"])], answers=[rec("a")])
        out = self.run_round(args, landFail=["a"])
        r = out["result"]
        self.assertEqual((self.row(out, "b")["prereq"], self.row(out, "c")["prereq"]), ("a", "b"))
        self.assertEqual(r["unstarted"], ["b", "c"])
        self.assertEqual((r["stoppedBecause"], r["pause"]), ("done", None))
        self.assertEqual(self.recorded(out), [])
        self.assertEqual(out["by"]("implement")[0]["label"], "p-1 implement a")

    def test_landed_target_outside_table_is_satisfied(self):
        out = self.run_round(table([task("b", landed=["old"])]))
        self.assertEqual(len(self.row(out, "b")["attempts"]), 1)

    def test_lock_serialises_two_tasks(self):
        out = self.run_round(table([task("a", locks=["db"]), task("b", locks=["db"]), task("c")]),
                             delay={"implement": 4, "verify": 4})

        def span(name):
            mine = [c for c in out["calls"] if c["label"] in ("p-1 implement " + name, "p-1 verify " + name)]
            return min(c["start"] for c in mine), max(c["end"] for c in mine)
        a, b = span("a"), span("b")
        self.assertTrue(a[1] < b[0] or b[1] < a[0], (a, b))
        c_impl = [c for c in out["calls"] if c["label"] == "p-1 implement c"][0]
        self.assertLess(c_impl["start"], min(a[1], b[1]), "an unlocked task is not held back")

    def test_an_untested_task_spawns_one_agent_and_returns_no_verdict(self):
        bare = self.run_round(table([task("a", tests=False)], land="my-land", afterLand="my-ff"))
        self.assertNotIn("plans event", bare["calls"][0]["prompt"])
        self.assertEqual(bare["result"]["toRecord"][0]["land"]["result"], "LANDED")
        out = self.run_round(table([task("a", tests=False)], land="my-land", afterLand="my-ff",
                                   events=["LANDED", "LAND_FAIL"]))
        self.assertEqual(out["labels"], ["p-1 implement a"])
        (entry,) = out["result"]["toRecord"]
        self.assertEqual((entry["plan"], entry["verdict"], entry["land"]["result"]), ("a", None, "LANDED"))
        self.assertEqual(entry["handoff"]["plan"], "a")
        self.assertEqual(out["result"]["agents"], 1)
        prompt = out["calls"][0]["prompt"]
        for word in ("my-land", "my-ff", "plans event LANDED a", "plans event LAND_FAIL a", "LAND-FAIL"):
            self.assertIn(word, prompt)
        tested = self.run_round(table([task("a")]))
        self.assertNotIn("plans event", tested["by"]("verify")[0]["prompt"])
        tested = self.run_round(table([task("a")], events=["LANDED", "LAND_FAIL"]))
        self.assertIn("plans event LANDED a", tested["by"]("verify")[0]["prompt"])
        self.assertIn("verifier lands", tested["by"]("implement")[0]["prompt"])
        self.assertIn("plaude-land", tested["by"]("verify")[0]["prompt"])
        self.assertEqual(tested["result"]["toRecord"][0]["verdict"]["verdict"], "pass")

    def test_prose_in_a_plan_field_is_replaced_by_the_task_id_and_recorded(self):
        out = self.run_round(table([task("a"), task("b", tests=False)]), prosePlan=True)
        entries = {e["plan"]: e for e in out["result"]["toRecord"]}
        self.assertEqual(sorted(entries), ["a", "b"])
        for name, entry in entries.items():
            self.assertEqual(entry["handoff"]["plan"], name)
            self.assertEqual(entry["planFieldWas"]["handoff"], "I implemented the thing")
        self.assertEqual(entries["a"]["verdict"]["plan"], "a")
        self.assertEqual(entries["a"]["planFieldWas"]["verdict"], "verified OK")
        self.assertIsNone(entries["b"]["verdict"])
        sys.path.insert(0, ROOT)
        try:
            import planrecord
        finally:
            sys.path.remove(ROOT)
        data = json.dumps({"handoff": entries["a"]["handoff"], "verdict": entries["a"]["verdict"]})
        handoff, verdict = planrecord.parse(data.encode("utf-8"))
        self.assertEqual(handoff["plan"], verdict["plan"])
        planrecord.parse(json.dumps({"handoff": entries["b"]["handoff"]}).encode("utf-8"))

    def test_a_correct_plan_field_leaves_no_note(self):
        out = self.run_round(table([task("a")]))
        self.assertNotIn("planFieldWas", out["result"]["toRecord"][0])

    def test_labels_match_the_grammar(self):
        out = self.run_round(table([task("a"), task("b", tests=False)], roundId="proj-20261015T010203Z"))
        self.assertEqual(len(out["calls"]), 3)
        for c in out["calls"]:
            self.assertRegex(c["label"], r"^proj-20261015T010203Z (implement|verify) \S+$")

    def test_the_table_is_logged_once_and_returned(self):
        args = table([task("a"), task("b")])
        out = self.run_round(args)
        tables = [m for m in out["logs"] if m.startswith("round p-1 table ")]
        self.assertEqual(len(tables), 1)
        self.assertEqual(json.loads(tables[0][len("round p-1 table "):])["tasks"], args["tasks"])
        self.assertEqual(out["result"]["table"]["tasks"], args["tasks"])
        self.assertEqual(out["result"]["roundId"], "p-1")
        self.assertNotIn("gate", out["result"]["table"])
        self.assertNotIn("answers", out["result"]["table"])

    def test_only_implement_and_verify_agents_run(self):
        out = self.run_round(table([task("a"), task("b", after=["a"]), task("c", tests=False)],
                                   answers=[rec("a")]), delay={"implement c": 30})
        self.assertEqual({c["stage"] for c in out["calls"]}, {"implement", "verify"})
        self.assertEqual(set(out["result"]["agentsByRole"]), {"r-implement", "r-verify"})

    def test_budget_is_n_plus_t_and_a_round_over_it_caps(self):
        out = self.run_round(table([task("a"), task("b", tests=False)]))
        self.assertEqual((out["result"]["maxAgents"], out["result"]["agents"]), (3, 3))
        out = self.run_round(table([task("a"), task("b"), task("c")], max_agents=5))
        r = out["result"]
        self.assertEqual(r["stoppedBecause"], "cap")
        self.assertEqual(r["unstarted"], ["c"])
        self.assertLessEqual(r["agents"], 5)
        self.assertEqual(r["agents"], len(out["calls"]), "maxAgents bounds every agent: nothing is reserved for records")
        self.assertEqual(self.recorded(out), ["a", "b"])

    def test_cap_before_any_task_starts(self):
        out = self.run_round(table([task("a")], max_agents=1))
        self.assertEqual((out["result"]["stoppedBecause"], out["calls"]), ("cap", []))
        self.assertEqual(out["result"]["unstarted"], ["a"])

    def test_retry_from_an_answer_requeues_with_the_failed_verdict(self):
        args = table([task("a"), task("b", after=["a"])], max_agents=8,
                     answers=[rec("a", a="retry"), rec("a")])
        out = self.run_round(args, verifyFail={"a": [True, False]})
        impl_a = [c for c in out["calls"] if c["label"] == "p-1 implement a"]
        self.assertEqual(len(impl_a), 2)
        self.assertIn('"verdict":"fail"', impl_a[1]["prompt"])
        self.assertNotIn('"verdict":"fail"', impl_a[0]["prompt"])
        self.assertEqual([x["verdict"] for x in self.row(out, "a")["attempts"]], ["fail", "pass"])
        self.assertEqual(self.row(out, "a")["attempts"][0]["onFail"]["action"], "retry")
        r = out["result"]
        self.assertEqual((r["stoppedBecause"], r["pause"]), ("done", None))
        self.assertEqual(self.recorded(out), ["b"])

    def test_retry_denied_by_the_budget_is_cap(self):
        args = table([task("a"), task("b", after=["a"])], max_agents=3, answers=[rec("a", a="retry")])
        out = self.run_round(args, verifyFail={"a": [True]})
        self.assertEqual(out["result"]["stoppedBecause"], "cap")
        self.assertEqual(len(out["by"]("implement")), 1)
        self.assertIn("budget", self.row(out, "a")["error"])

    def test_skip_and_investigate_let_the_round_go_on(self):
        for action in ("skip", "investigate"):
            args = table([task("a"), task("b", landed=["a"]), task("c")], answers=[rec("a", a=action)])
            out = self.run_round(args, verifyFail={"a": [True]}, delay={"implement c": 5})
            self.assertEqual(self.row(out, "b")["prereq"], "a", action)
            self.assertEqual(len(self.row(out, "c")["attempts"]), 1)
            self.assertEqual(out["result"]["stoppedBecause"], "done", action)
            self.assertEqual(self.row(out, "a")["attempts"][0]["onFail"]["action"], action)

    def test_stop_starts_nothing_new_and_lets_running_work_finish(self):
        args = table([task("a"), task("b", after=["a"]), task("c")], answers=[rec("a", a="stop")])
        out = self.run_round(args, verifyFail={"a": [True]}, delay={"implement c": 40})
        r = out["result"]
        self.assertEqual(r["stoppedBecause"], "fail")
        self.assertEqual(self.row(out, "b")["attempts"], [])
        self.assertEqual(len(self.row(out, "c")["attempts"]), 1)
        self.assertEqual(r["unstarted"], ["b"])
        self.assertEqual(self.recorded(out), ["c"])

    def test_fail_without_on_fail_is_inconsistent(self):
        args = table([task("a"), task("b", after=["a"])], answers=[rec("a")])
        out = self.run_round(args, verifyFail={"a": [True]})
        self.assertEqual(out["result"]["stoppedBecause"], "inconsistent")

    def test_a_task_the_answer_leaves_unrecorded_stays_in_to_record(self):
        args = table([task("a"), task("b", after=["a"])], answers=[rec()])
        out = self.run_round(args)
        self.assertEqual(out["result"]["pause"], {"n": 1, "why": "record"})
        self.assertEqual(self.recorded(out), ["a"])

    def test_not_recorded_is_an_error_and_the_dependent_goes_on(self):
        answer = {"gate": "GO", "records": {"a": {"recorded": False, "onFail": None}}}
        out = self.run_round(table([task("a"), task("b", after=["a"])], answers=[answer]))
        self.assertEqual(self.row(out, "a")["error"], "not recorded")
        self.assertEqual(out["result"]["stoppedBecause"], "error")
        self.assertEqual(len(self.row(out, "b")["attempts"]), 1)

    def test_every_agent_gets_type_model_effort_from_the_role_map(self):
        out = self.run_round(table([task("a")]))
        for c in out["calls"]:
            st = STAGES[c["stage"]]
            self.assertEqual((c["opts"]["agentType"], c["opts"]["model"], c["opts"]["effort"]),
                             (st["agentType"], st["model"], st["effort"]), c["label"])
        self.assertNotIn("isolation", out["by"]("implement")[0]["opts"])
        self.assertEqual(out["result"]["agentsByRole"], {"r-implement": 1, "r-verify": 1})

    def test_an_unset_model_or_effort_is_omitted_never_undefined(self):
        stages = {"implement": {"role": "r-implement", "agentType": "type-implement", "model": "m"},
                  "verify": {"role": "r-verify", "agentType": "type-verify", "effort": "low", "model": None}}
        out = self.run_round(table([task("a")], stages=stages))
        self.assertEqual(len(out["calls"]), 2)
        for c in out["calls"]:
            self.assertEqual(c["undef"], [], c["label"])
        implement, verify = out["by"]("implement")[0]["opts"], out["by"]("verify")[0]["opts"]
        self.assertEqual((implement["model"], "effort" in implement), ("m", False))
        self.assertEqual(("model" in verify, verify["effort"]), (False, "low"))

    def test_an_implementer_that_returns_nothing_leaves_the_node_live_and_the_round_goes_on(self):
        out = self.run_round(table([task("a"), task("b", landed=["a"]), task("c")]), implNull=["a"])
        self.assertEqual(self.row(out, "a")["error"], "implementer returned nothing")
        self.assertEqual(self.row(out, "b")["prereq"], "a")
        self.assertEqual(len(self.row(out, "c")["attempts"]), 1)
        self.assertEqual(out["result"]["stoppedBecause"], "error")
        self.assertEqual(self.recorded(out), ["c"])
        self.assertEqual(out["result"]["agents"], 3, "a's verifier was never spawned")

    def test_a_verifier_that_returns_nothing_leaves_the_node_live(self):
        out = self.run_round(table([task("a")]), verifyNull=["a"])
        self.assertEqual(self.row(out, "a")["error"], "verifier returned nothing")
        self.assertEqual((out["result"]["stoppedBecause"], out["result"]["toRecord"]), ("error", []))

    def test_empty_table_is_done_without_a_spawn(self):
        out = self.run_round(table([]))
        self.assertEqual((out["result"]["stoppedBecause"], out["calls"]), ("done", []))


if __name__ == "__main__":
    unittest.main()

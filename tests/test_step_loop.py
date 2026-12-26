"""plaude-step-loop.js and its install. Structural checks only: nothing here runs the
workflow, so none of it shows the loop behaves -- only that the script obeys the
Workflow tool's script rules we can check from text, and that install.sh links it."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "workflows", "plaude-step-loop.js")


def source():
    with open(SCRIPT, encoding="utf-8") as handle:
        return handle.read()


def strip_comments(text):
    return re.sub(r"(?m)^\s*//.*$", "", text)


def meta_literal(text):
    """The text of the `export const meta = {...}` literal, by brace matching, or None."""
    match = re.match(r"\s*export const meta = \{", text)
    if not match:
        return None
    depth, i = 0, match.end() - 1
    quote = None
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


class ScriptRules(unittest.TestCase):
    def test_meta_is_first_statement(self):
        self.assertIsNotNone(meta_literal(source()), "meta must be the first statement")

    def test_meta_is_a_pure_literal(self):
        literal = meta_literal(source())
        self.assertIsNotNone(literal)
        # Drop string contents, then nothing but literal punctuation may remain.
        bare = re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", "''", literal)
        self.assertNotIn("`", bare)
        self.assertNotIn("...", bare)
        self.assertNotIn("(", bare)
        self.assertIsNone(re.search(r"[:\[,]\s*[A-Za-z_$][\w$]*\s*[,}\]]", bare),
                          "bare identifier inside meta")

    def test_phases_match_phase_calls(self):
        text = source()
        titles = re.findall(r"title: '([^']+)'", meta_literal(text))
        used = set(re.findall(r"phase\('([^']+)'\)", text))
        self.assertEqual(set(titles), used)

    def test_no_forbidden_apis(self):
        code = strip_comments(source())
        for needle in ("Date.now", "Math.random", "new Date()", "require(", "process.", "from 'fs'"):
            self.assertNotIn(needle, code)
        self.assertIsNone(re.search(r"^\s*import\s", code, re.M))

    def test_every_agent_call_sets_agent_type(self):
        code = strip_comments(source())
        calls = len(re.findall(r"\bagent\(", code))
        # one literal with a model, one without (a judge keeps the planner's own)
        self.assertEqual(calls, 2)
        self.assertEqual(len(re.findall(r"\bstart\(", code)), 1, "all spawns go through one counting helper")
        spawns = re.findall(r"spawn\(\s*(?:`|shellBrief)", code)
        types = re.findall(r"agentType: '", code)
        self.assertEqual(len(spawns), 6)
        self.assertEqual(len(spawns), len(types))

    def test_phase_titles(self):
        titles = re.findall(r"title: '([^']+)'", meta_literal(source()))
        self.assertEqual(titles, ["plan", "implement", "verify", "judge", "shell"])

    def test_models_are_args_with_defaults(self):
        code = strip_comments(source())
        for name, default in (("implementModel", "sonnet"), ("verifyModel", "haiku"),
                              ("shellModel", "haiku")):
            self.assertIn("args." + name, code)
            self.assertRegex(code, r"const %s = .*: '%s'" % (name, default))
        implement = re.search(r"\{ agentType: 'implementer', model: implementModel[^\n]*", code).group(0)
        verify = re.search(r"\{ agentType: 'verifier', model: verifyModel[^\n]*", code).group(0)
        self.assertIn("model: implementModel", implement)
        self.assertIn("model: verifyModel", verify)
        shells = re.findall(r"\{ agentType: 'implementer', model: shellModel[^\n]*", code)
        self.assertEqual(len(shells), 2, "opening and per-step shell passes")
        self.assertNotRegex(code, r"model:\s*['\"]", "no literal model strings")
        planners = re.findall(r"\{ agentType: 'planner'[^\n]*", code)
        self.assertEqual(len(planners), 2, "opening and per-step judge passes")
        for planner in planners:
            self.assertNotIn("model", planner)

    def test_budget_is_4n_plus_2(self):
        code = strip_comments(source())
        self.assertRegex(code, r"Number\.isInteger\(args\.maxAgents\) \? args\.maxAgents : 6")
        self.assertIn("if (!covers(2)) return result('cap')", code)
        self.assertIn("if (!covers(4)) return result('cap')", code)
        self.assertNotIn("covers(3)", code)
        # the 4 are reserved before the implementer spawn, retry or not
        self.assertLess(code.index("covers(4)"), code.index("label: `implement"))

    def test_shell_pass_runs_record_status_gate_and_stops_on_refusal(self):
        code = strip_comments(source())
        brief = code[code.index("const shellBrief"):code.index("const fold")]
        for needle in ("${PLANS} record", "${PLANS} status live", "${PLANS} gate PreToolUse:Workflow",
                       "--${decision.record}", "--no-hold", "--note"):
            self.assertIn(needle, brief)
        self.assertRegex(code, r"if \(!shell\.recorded\) return result\('error'")
        shell = code[code.index("const SHELL = {"):]
        required = re.search(r"required: \[([^\]]*)\]", shell).group(1)
        self.assertGreater(len(re.findall(r"'", required)) // 2, 1, "more than gate required")
        for key in ("recorded", "error", "gate", "remaining", "held", "tests", "worktree", "waiting"):
            self.assertIn("'%s'" % key, required)

    def test_shell_brief_cannot_judge_and_reads_precise_sources(self):
        code = strip_comments(source())
        brief = code[code.index("const shellBrief"):code.index("const fold")]
        for needle in ("already verified every claim", "do not check, re-run or second-guess",
                       "only failure is", "exiting non-zero", "Run exactly", "last output line",
                       "GATES GO", "GATES NO-GO", "exit 2", "${PLANS} round table ${parent} --json"):
            self.assertIn(needle, brief)

    def test_verdict_keeps_landed_for_record(self):
        code = strip_comments(source())
        self.assertNotIn("delete verdict.landed", code)

    def test_judge_schema_fields_and_no_status_writes(self):
        code = strip_comments(source())
        judge = code[code.index("const JUDGE = {"):code.index("const SHELL = {")]
        match = re.search(r"required: \[([^\]]*)\]", judge)
        self.assertEqual(re.findall(r"'(\w+)'", match.group(1)),
                         ["record", "note", "noHold", "onFail", "next"])
        self.assertIn("You write no status", code)

    def test_lands_through_plaude_land_never_merge(self):
        code = strip_comments(source())
        self.assertNotIn("merge --ff-only", code)
        self.assertIn("plaude-land", code)
        self.assertIn("plaude-ff", code)

    def test_plan_is_overwritten_before_the_shell_pipes_it(self):
        code = strip_comments(source())
        self.assertIn("Object.assign({}, hand, { plan: node })", code)
        self.assertIn("Object.assign({}, verdictRaw, { plan: node })", code)
        # verifier, judge and shell are all given the overwritten copies
        self.assertIn("JSON.stringify(handoff)", code)
        self.assertIn("shellBrief(decision, handoff, verdict, ", code)
        self.assertNotIn("JSON.stringify(hand)", code)
        self.assertEqual(code.count("the script overwrites it with the id it knows"), 2)


@unittest.skipUnless(shutil.which("node"), "node not on PATH")
class NodeSyntax(unittest.TestCase):
    def test_parses_as_async_function_body(self):
        # `export const meta` is not valid inside a function; swap to a plain const.
        body = source().replace("export const meta", "const meta", 1)
        wrapped = "(async function (args, agent, phase, log, budget) {\n" + body + "\n})"
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "wrapped.js")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(wrapped + ";\n")
            done = subprocess.run(["node", "--check", path], stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, universal_newlines=True)
        self.assertEqual(done.returncode, 0, done.stdout)


# Runs the script with a stubbed agent: the first `partial` implementers run out of time.
DRIVER = r"""
const fs = require('fs')
const body = fs.readFileSync(process.argv[1], 'utf8').replace('export const meta', 'const meta')
const sc = JSON.parse(process.argv[2])
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const calls = []
let runs = 0
const agent = async (prompt, opts) => {
  calls.push({ label: opts.label, prompt })
  const stage = opts.label.split(' ')[0]
  // sc.shells / sc.judges: what each such pass returns, in order, on top of the default
  const extra = (sc[stage + 's'] || []).shift()
  if (extra) return Object.assign(stage === 'judge' ? { note: null, noHold: false, onFail: null, next: null } : { recorded: true, error: null, gate: 'GO', remaining: 0, held: [], tests: true, worktree: null, waiting: [] }, extra)
  if (opts.label === 'open shell' && sc.openShell) return Object.assign({ recorded: true, gate: 'GO', remaining: 0, held: [], tests: true }, sc.openShell)
  if (stage === 'open' || stage === 'judge') {
    return opts.label === 'open judge' ? { next: 'n' } : stage === 'open'
      ? { recorded: true, gate: 'GO', remaining: 1, held: [], tests: !sc.untested }
      : { record: 'done', note: null, noHold: false, onFail: null, next: null }
  }
  if (stage === 'shell') return { recorded: true, gate: 'GO', remaining: 0, held: [], tests: false }
  if (stage === 'verify') return { plan: 'n', verdict: 'pass', landed: 'def5678', ran: [], disagreements: [] }
  runs += 1
  const finished = runs > sc.partial
  return { worktree: '/wt', uncommitted: !!sc.uncommitted, left: finished ? null : 'rest ' + runs,
    handoff: { plan: 'n', finished, commit: finished ? null : 'abc1234', files: ['f' + runs], measured: [], decided: [], unverified: [] } }
}
new AsyncFunction('args', 'agent', 'phase', 'log', body)({ parent: 'p', maxAgents: sc.maxAgents === null ? undefined : sc.maxAgents, plansDir: sc.plansDir }, agent, () => {}, () => {})
  .then((result) => console.log(JSON.stringify({ result, calls })))
"""


@unittest.skipUnless(shutil.which("node"), "node not on PATH")
class Continuations(unittest.TestCase):
    def run_loop(self, partial, max_agents, plans_dir=None, **scenario):
        done = subprocess.run(["node", "-e", DRIVER, SCRIPT,
                               json.dumps(dict(scenario, partial=partial, maxAgents=max_agents, plansDir=plans_dir))],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        out["implement"] = [c["prompt"] for c in out["calls"] if c["label"] == "implement n"]
        out["verify"] = [c["prompt"] for c in out["calls"] if c["label"] == "verify n"]
        return out

    def test_unfinished_step_is_continued_on_its_worktree_before_verification(self):
        out = self.run_loop(1, 6)
        first, second = out["implement"]
        self.assertIn("worktree add", first)
        self.assertIn("continue in /wt,", second)
        self.assertIn('"rest 1"', second)
        self.assertNotIn("worktree add", second)
        self.assertIn('"files":["f1","f2"]', out["verify"][0])
        self.assertIn('"commit":"abc1234"', out["verify"][0])
        self.assertEqual((out["result"]["stoppedBecause"], out["result"]["agents"]), ("done", 7))
        self.assertEqual(out["result"]["continuations"], 1)
        for prompt in (first, second, out["calls"][0]["prompt"]):
            self.assertIn("10 minutes", prompt)

    def test_continuation_still_names_the_plan_to_read_and_how_to_land(self):
        first, second = self.run_loop(1, 6, "/other/plans")["implement"]
        for prompt in (first, second):
            self.assertIn('`plans --plans-dir "/other/plans" path n`', prompt)
            self.assertIn("take its cwd:", prompt)
            self.assertIn("return worktree null", prompt)

    def test_continuations_are_bounded_by_four_outside_max_agents(self):
        # 6 is the default and the 4N + 2 plantui passes for one step
        for max_agents in (None, 6, 30):
            out = self.run_loop(99, max_agents)
            self.assertEqual(len(out["implement"]), 5, max_agents)
            self.assertEqual(out["result"]["stoppedBecause"], "finished-false")
            self.assertEqual((out["result"]["agents"], out["result"]["continuations"]), (7, 4))

    def test_uncommitted_step_is_read_from_its_diff_and_recorded_as_trial_with_its_worktree(self):
        for untested in (False, True):
            out = self.run_loop(1, 6, uncommitted=True, untested=untested)
            self.assertIn("plaude.land.mode", out["implement"][0])
            self.assertIn("where its uncommitted changes are", out["implement"][1])
            verify = out["verify"][0]
            self.assertIn("git -C /wt diff HEAD", verify)
            self.assertEqual("git:pre-push" in verify, not untested)
            for word in ("git show", "git log", "plaude-land"):
                self.assertNotIn(word, verify)
            shell = [c["prompt"] for c in out["calls"] if c["label"] == "shell n"][0]
            self.assertIn("record --trial`", shell)
            self.assertIn('"where":"/wt"', shell)
            self.assertIn('"commit":null', shell)
            self.assertIn('"landed":null', shell)
            (step,) = out["result"]["steps"]
            self.assertEqual((step["uncommitted"], step["commit"]), ("/wt", None))
            self.assertEqual(out["result"]["stoppedBecause"], "done")

    RETRY = {"record": None, "noHold": True, "onFail": {"action": "retry", "reason": "x"}, "next": "n"}

    def test_retry_and_later_step_continue_in_the_uncommitted_worktree(self):
        for first in (self.RETRY, {"record": "live", "next": "n"}):
            for uncommitted in (True, False):
                verdict = "fail" if first is self.RETRY else "pass"
                out = self.run_loop(0, 10, uncommitted=uncommitted, judges=[first], shells=[{"remaining": 1}],
                                    verifys=[{"plan": "n", "verdict": verdict, "ran": [], "disagreements": []}])
                self.assertIn("worktree add", out["implement"][0])
                self.assertEqual("uncommitted in /wt." in out["implement"][1], uncommitted)
                self.assertEqual("worktree add" in out["implement"][1], not uncommitted)

    def test_a_new_run_continues_in_the_worktree_the_table_names(self):
        (first,) = self.run_loop(0, 6, uncommitted=True, openShell={"worktree": "/old"})["implement"]
        self.assertIn("uncommitted in /old.", first)
        self.assertNotIn("worktree add", first)

    def test_only_waiting_children_left_ends_with_what_to_commit_first(self):
        waiting = [{"id": "b", "on": "n", "worktree": "/wt"}, {"id": "c", "on": "n", "worktree": "/wt"}]
        for named in (None, "b"):
            out = self.run_loop(0, 10, uncommitted=True, judges=[{"record": "trial", "next": named}],
                                shells=[{"waiting": waiting}])
            result = out["result"]
            self.assertEqual((result["stoppedBecause"], result["commitFirst"]),
                             ("uncommitted", [{"plan": "n", "worktree": "/wt"}]))
            self.assertEqual(len(out["implement"]), 1)
            self.assertNotIn("implement b", [c["label"] for c in out["calls"]])

    def test_a_waiting_child_is_not_set_live_and_a_runnable_one_runs_instead(self):
        waiting = [{"id": "b", "on": "n", "worktree": "/wt"}]
        out = self.run_loop(0, 10, uncommitted=True, judges=[{"record": "trial", "next": "b"}, {"record": "trial"}],
                            shells=[{"waiting": waiting, "next": "c", "remaining": 1}, {"waiting": waiting}])
        labels = [c["label"] for c in out["calls"]]
        self.assertIn("implement c", labels)
        self.assertNotIn("implement b", labels)
        self.assertEqual(out["result"]["stoppedBecause"], "uncommitted")
        prompts = {c["label"]: c["prompt"] for c in out["calls"]}
        shell = prompts["shell n"]
        self.assertIn("waiting array has the id b, use in place of b", shell)
        self.assertLess(shell.index("round table p"), shell.index("status live b"))
        self.assertIn("`waiting`", prompts["judge c"])

    def test_committed_work_leaves_the_judge_and_the_flip_as_they_were(self):
        out = self.run_loop(0, 10, judges=[{"record": "done", "next": "b"}], shells=[{"remaining": 1}])
        prompts = {c["label"]: c["prompt"] for c in out["calls"]}
        self.assertNotIn("waiting", prompts["judge n"])
        self.assertIn("status live b`", prompts["shell n"])
        self.assertNotIn("in place of", prompts["shell n"])

    def test_committed_step_is_recorded_as_judged_at_the_landed_sha(self):
        out = self.run_loop(0, 6)
        shell = [c["prompt"] for c in out["calls"] if c["label"] == "shell n"][0]
        self.assertIn("record --done`", shell)
        self.assertEqual(out["result"]["steps"][0]["commit"], "def5678")

    def test_last_left_is_returned_with_the_worktree(self):
        result = self.run_loop(99, 6)["result"]
        self.assertEqual((result["node"], result["left"], result["worktree"]), ("n", "rest 5", "/wt"))

    def test_step_still_unfinished_is_not_verified_or_landed(self):
        out = self.run_loop(99, 6)
        self.assertEqual([c["label"] for c in out["calls"]][2:], ["implement n"] * 5)
        self.assertEqual((out["result"]["steps"], out["result"]["lastRecorded"]), ([], None))


class Install(unittest.TestCase):
    def run_install(self, home):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        env.update(HOME=home, PLAUDE_TOOLS=ROOT)
        return subprocess.run(["bash", os.path.join(ROOT, "install.sh")], env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True)

    def test_install_links_the_workflow_idempotently(self):
        with tempfile.TemporaryDirectory() as home:
            link = os.path.join(home, ".claude", "workflows", "plaude-step-loop.js")
            first = self.run_install(home)
            self.assertTrue(os.path.islink(link), first.stdout)
            self.assertEqual(os.readlink(link), SCRIPT)
            second = self.run_install(home)
            self.assertEqual(os.readlink(link), SCRIPT)
            self.assertRegex(second.stdout, r"already\s+" + re.escape(link))


if __name__ == "__main__":
    unittest.main()

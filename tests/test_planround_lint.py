"""Tests for `plans round lint` (planround.py, step 3).

Run from anywhere:

    python3 -m unittest discover -s ~/.claude/tools/tests
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import planround  # noqa: E402

PLANS = os.path.join(TOOLS, "plantree.py")

CLEAN = """\
export const meta = { name: 'x', phases: ['open', 'run'], nested: { n: 3, ok: true } }
// Date.now() and model: 'opus' in a comment are ignored
const note = "Date.now() in a string is ignored";
const re = /agent\\(/;
export default async function run({ agent, args }) {
  const role = args.stages.open;
  const a = await agent(`brief ${args.id}`, { agentType: role.agentType, model: role.model, effort: role.effort });
  const t = new Date(args.at);
  return a;
}
"""

CASES = {
    "bash-c-single-quote": (
        "const c = \"bash -c 'cd $dir && ls'\";\n",
        "const c = \"bash -c \\\"cd $dir && ls\\\"\";\nconst d = `bash -c 'echo ${x}'`;\n"),
    "nondeterminism": (
        "const t = Date.now();\n",
        "const t = args.now;\nconst u = new Date(args.at);\n"),
    "meta-not-literal": (
        "export const meta = { name: NAME };\n",
        "export const meta = { name: 'a', n: 1, flag: false };\n"),
    "literal-model": (
        "agent(p, { agentType: t, model: 'opus' });\n",
        "agent(p, { agentType: t, model: role.model });\n"),
    "agent-without-type": (
        "agent(p, { model: role.model });\n",
        "agent(p, { agentType: t, model: role.model });\nasync function agent(a, b) {}\n"),
    "gate-agent": (
        "for (const t of tasks) {\n"
        "  await agent('run plans gate PreToolUse:Agent', "
        "{ agentType: w, schema: { required: ['gate'] } });\n}\n",
        "for (const t of tasks) { await agent('do it', { agentType: w }); }\n"
        "await agent('verify; then run plans gate', "
        "{ agentType: w, schema: { required: ['gate', 'verdict'] } });\n"),
}


def names(findings):
    return [f.split(":")[0].split()[1] for f in findings]


class Heuristics(unittest.TestCase):

    def test_clean_fixture_has_no_finding(self):
        self.assertEqual(planround.lint_source(CLEAN), [])

    def test_each_heuristic_fires_on_its_positive_fixture(self):
        for name, (bad, _) in CASES.items():
            found = names(planround.lint_source(bad))
            self.assertIn(name, found, name)

    def test_each_heuristic_stays_quiet_on_its_negative_fixture(self):
        for name, (_, good) in CASES.items():
            found = planround.lint_source(good)
            self.assertNotIn(name, names(found), "{}: {}".format(name, found))

    def test_finding_format_names_heuristic_and_line(self):
        found = planround.lint_source("\n\nconst t = Date.now();\n", "s.js")
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("heuristic nondeterminism: s.js:3 "), found[0])
        self.assertIn("heuristic", found[0].split(" ", 3)[3])

    def test_meta_template_interpolation_and_spread(self):
        for meta in ("export const meta = { name: `a${b}` };\n",
                     "export const meta = { ...base };\n",
                     "export const meta = make();\n"):
            self.assertEqual(names(planround.lint_source(meta)), ["meta-not-literal"], meta)

    def test_template_text_is_not_code(self):
        src = "const s = `agent(1) Date.now() ${args.x} model: 'a'`;\nconst t = Date.now();\n"
        found = planround.lint_source(src)
        self.assertEqual(names(found), ["nondeterminism"])
        self.assertIn(":2 ", found[0])

    def test_gate_agent_in_map_callback(self):
        src = ("tasks.map(t => agent('plans gate PreToolUse:Agent', "
               "{ agentType: w, schema: { required: ['gate'] } }));\n")
        self.assertEqual(names(planround.lint_source(src)), ["gate-agent"])

    def test_gate_agent_outside_any_loop_is_refused_too(self):
        src = ("async function waiter() {\n  return agent('run plans gate PreToolUse:Agent', "
               "{ agentType: w, schema: { required: ['gate'] } });\n}\n")
        self.assertEqual(names(planround.lint_source(src)), ["gate-agent"])

    def test_non_gate_only_agent_in_loop_passes(self):
        src = ("for (const t of ts) { await agent('plans gate PreToolUse:Agent', "
               "{ agentType: w, schema: { required: ['gate', 'verdict'] } }); }\n")
        self.assertEqual(planround.lint_source(src), [])


def run(argv, stdin=""):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run([sys.executable, PLANS, "round"] + argv, input=stdin,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=env, universal_newlines=True)


class Cli(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.wf = os.path.join(self.root, ".claude", "workflows")
        os.makedirs(self.wf)

    def write(self, name, text):
        path = os.path.join(self.wf, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_exit_codes(self):
        clean = self.write("clean.js", CLEAN)
        bad = self.write("bad.js", "const t = Date.now();\n")
        self.assertEqual(run(["lint", clean]).returncode, 0)
        result = run(["lint", bad])
        self.assertEqual(result.returncode, 1)
        self.assertIn("heuristic nondeterminism: ", result.stdout)
        self.assertEqual(run(["lint", os.path.join(self.root, "none.js")]).returncode, 2)

    def hook_input(self, **tool_input):
        return json.dumps({"cwd": self.root, "tool_input": tool_input})

    def test_hook_blocks_a_bad_script_by_name(self):
        self.write("bad.js", "const t = Math.random();\n")
        result = run(["lint", "--hook"], self.hook_input(name="bad"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("heuristic nondeterminism", result.stderr)
        self.assertIn("NO-GO", result.stderr)

    def test_hook_passes_a_clean_script(self):
        self.write("ok.js", CLEAN)
        result = run(["lint", "--hook"], self.hook_input(name="ok"))
        self.assertEqual(result.returncode, 0)
        self.assertIn("GO", result.stdout)

    def test_hook_resume_is_go_with_a_reason(self):
        self.write("bad.js", "const t = Math.random();\n")
        result = run(["lint", "--hook"], self.hook_input(name="bad", resumeFromRunId="wf_1"))
        self.assertEqual(result.returncode, 0)
        self.assertIn("resume of wf_1", result.stdout)

    def test_hook_unresolvable_name_or_stdin_is_go_with_a_reason(self):
        for stdin in (self.hook_input(name="ghost"), self.hook_input(name="../x"),
                      self.hook_input(), "", "not json"):
            result = run(["lint", "--hook"], stdin)
            self.assertEqual(result.returncode, 0, stdin)
            self.assertIn("GO (", result.stdout)

    def test_step_loop_lints_clean_when_present(self):
        path = os.path.join(TOOLS, "workflows", "plaude-step-loop.js")
        if not os.path.exists(path):
            self.skipTest("workflows/plaude-step-loop.js is not on this branch yet")
        self.assertEqual(planround.lint(path), [])


if __name__ == "__main__":
    unittest.main()

"""No refusal without its rule in the session briefing (hooks/rules.py), and no example of
the briefing or of a declaration that a hook refuses or rewrites."""
import ast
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
HOOKS = os.path.join(ROOT, "hooks")
sys.path[:0] = [ROOT, HOOKS]
import hooktable  # noqa: E402
import plantree  # noqa: E402
import plantui  # noqa: E402
import rules  # noqa: E402
import test_planbrief_role  # noqa: E402
import test_thread_turns  # noqa: E402

# not launch, message, turn-end, no-edits or fence rules
EXEMPT = ("memory-gate.py", "agent-time-limit.py", "rules.py")
WRITERS = ("deny", "block")
KEYS = ("permissionDecision", "decision")


def called(node):
    """`tied` for a call of rules.tied(...), `reason` for reason(...), else None."""
    if not isinstance(node, ast.Call):
        return None
    if isinstance(node.func, ast.Attribute):
        return node.func.attr if getattr(node.func.value, "id", "") == "rules" else None
    return getattr(node.func, "id", None)


class Source:
    """The refusals of one hook's source: `ids` they name, `problems` (untied ones)."""

    def __init__(self, text):
        self.tree = ast.parse(text)
        self.functions = {n.name: n for n in ast.walk(self.tree)
                          if isinstance(n, ast.FunctionDef)}
        self.ids, self.problems, self.seen = set(), [], set()
        self.visit(self.tree, None)

    def untied(self, node, what):
        self.problems.append("line {}: {}".format(getattr(node, "lineno", "?"), what))

    def visit(self, node, function):
        if isinstance(node, ast.FunctionDef):
            function = node
        if isinstance(node, ast.Constant) and node.value in KEYS or (
                isinstance(node, ast.keyword) and node.arg in KEYS):
            self.untied(node, "a decision written without rules.deny() or rules.block()")
        if called(node) in WRITERS and isinstance(node.func, ast.Attribute):
            self.rule(node.args[0] if node.args else node, function)
        elif called(node) == "tied":
            self.rule(node.args[0], function)
        for child in ast.iter_child_nodes(node):
            self.visit(child, function)

    def rule(self, node, function):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            self.ids.add(node.value)
        elif isinstance(node, ast.Attribute) and node.attr == "rules":
            self.text(node.value, function)
        else:
            self.untied(node, "no rule id")

    def text(self, node, function, slot=0):
        """`node`, a refusal or None in `function`, is tied wherever it comes from."""
        if isinstance(node, ast.Tuple):
            node = node.elts[slot]
        if isinstance(node, ast.Constant) and node.value is None:
            return
        if isinstance(node, ast.IfExp):
            self.text(node.body, function)
            self.text(node.orelse, function)
        elif called(node) == "tied":
            pass  # visit() reads its id
        elif called(node) == "joined":
            self.name(node.args[0].id, function, listed=True)
        elif called(node) in self.functions:
            self.returns(self.functions[called(node)])
        elif isinstance(node, ast.Name) and function is not None:
            self.name(node.id, function)
        else:
            self.untied(node, "a refusal without a rule id")

    def returns(self, function):
        if function.name in self.seen:
            return
        self.seen.add(function.name)
        for node in ast.walk(function):
            if isinstance(node, ast.Return) and node.value is not None:
                self.text(node.value, function)

    def name(self, name, function, listed=False):
        key = (function.name, name)
        if key in self.seen:
            return
        self.seen.add(key)
        found = False
        for node in ast.walk(function):
            if listed:
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "append"
                        and getattr(node.func.value, "id", "") == name):
                    found = True
                    self.text(node.args[0], function)
            elif isinstance(node, ast.Assign):
                target = node.targets[0]
                names = target.elts if isinstance(target, ast.Tuple) else [target]
                for slot, item in enumerate(names):
                    if getattr(item, "id", "") == name:
                        found = True
                        if slot:
                            self.untied(node, "a refusal that is not the first value")
                        self.text(node.value, function)
        if not found:
            self.untied(function, "{} has no source".format(name))


def problems(sources):
    """What breaks the tie in {file: source text}."""
    out, used = [], set()
    for name, text in sorted(sources.items()):
        source = Source(text)
        used |= source.ids
        out += ["{} {}".format(name, p) for p in source.problems]
        out += ["{}: unknown id {}".format(name, i) for i in sorted(source.ids - set(rules.RULES))]
    return out + ["unused id " + i for i in sorted(set(rules.RULES) - used)]


def hook_sources():
    out = {}
    for name in sorted(os.listdir(HOOKS)):
        if name.endswith(".py") and name not in EXEMPT:
            with open(os.path.join(HOOKS, name), encoding="utf-8") as handle:
                out[name] = handle.read()
    return out


class Refusals(unittest.TestCase):
    def test_every_refusal_names_a_rule(self):
        self.assertEqual(problems(hook_sources()), [])

    def test_an_untied_refusal_fails(self):
        for text, want in (
                ('print({"permissionDecision": "deny"})', "decision written without"),
                ('out.update(permissionDecision="deny")', "decision written without"),
                ('rules.block(rule, "no")', "no rule id"),
                ('rules.deny("made-up", "no")', "unknown id made-up"),
                ('def why():\n    return "no"\ndef main():\n    w = why()\n'
                 '    rules.deny(w.rules, w)', "without a rule id"),
                ('def main():\n    p = []\n    p.append("no")\n    w = rules.joined(p)\n'
                 '    rules.deny(w.rules, w)', "without a rule id")):
            with self.subTest(text):
                found = problems(dict(hook_sources(), **{"fixture.py": text}))
                self.assertEqual(len(found), 1, found)
                self.assertIn(want, found[0])

    def test_a_hook_command_that_blocks_says_the_tied_line(self):
        self.assertEqual(hooktable.BROKEN.rules, "hook")
        self.assertIn("broken hook", hooktable.BROKEN)
        closed = []
        for hook in hooktable.HOOKS:
            command = hooktable.entry("/t", hook)["hooks"][0]["command"]
            if "exit 2" in command or ">&2" in command:
                closed.append((hook.event, hook.script, hook.args))
                self.assertIn('echo "{}" >&2; exit 2'.format(hooktable.BROKEN), command)
                self.assertEqual(command.count("echo"), 1)
        self.assertEqual(closed, [("PreToolUse", "hooks/agent-named.py", "")])

    def test_an_unused_id_fails(self):
        sources = hook_sources()
        del sources["orchestrator-no-edits.py"]
        self.assertEqual(problems(sources), ["unused id files"])


class Briefing(test_planbrief_role.Size):
    """Each phrase is in the briefing of the sessions its hook refuses in."""

    def test_every_phrase_is_in_the_briefing(self):
        work, tree = self.project(), os.path.join(self.root, "plans", "p")
        outside = self.context(self.run_hook())
        shutil.rmtree(os.path.join(self.root, "skills"))
        project = self.context(self.run_hook(cwd=work))
        shutil.rmtree(os.path.join(self.root, "skills"))
        fenced = self.context(self.run_hook(cwd=work, PLANS_DIR=tree))
        for rule, phrase in rules.RULES.items():
            with self.subTest(rule):
                self.assertIn(phrase, fenced)
                if rule != "fence":
                    self.assertIn(phrase, project)
                if rule not in ("fence", "planner"):
                    self.assertIn(phrase, outside)

    @staticmethod
    def context(done):
        return json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]


for _name in [n for n in dir(Briefing) if n.startswith("test_")]:
    if _name != "test_every_phrase_is_in_the_briefing":
        setattr(Briefing, _name, None)  # the parents' own tests run in their module


class Examples(test_thread_turns.Session):
    """The briefing's examples, filled in from a declaration's real output, pass at the
    first call with their input unchanged."""

    def setUp(self):
        super().setUp()
        self.work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.work, True)
        agents = os.path.join(self.config, "agents")
        os.makedirs(os.path.join(self.config, "workflows"))
        shutil.copytree(os.path.join(ROOT, "agents"), agents)
        shutil.copy(os.path.join(ROOT, "workflows", "plaude-step-loop.js"),
                    os.path.join(self.config, "workflows"))
        subprocess.run([sys.executable, os.path.join(HOOKS, "threadagents.py"), agents],
                       check=True, stdout=subprocess.DEVNULL, env=self.env)
        with open(os.path.join(ROOT, "templates", "launch-rules.md"), encoding="utf-8") as f:
            self.rules = f.read()

    def shell_line(self, line):
        """Run a briefing's `plaude-thread` command as the Bash call it is; its output."""
        self.assertTrue(line.startswith("plaude-thread "), line)
        tool = self.call("Bash")
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_use_id": tool,
                   "tool_input": {"command": line}}
        self.assertEqual(self.hook(os.path.join(HOOKS, "orchestrator-no-edits.py"), payload), {})
        done = subprocess.run(["bash", "-c", '"$PY" "$TOOL" ' + line.split(" ", 1)[1]],
                              env=dict(self.env, PY=sys.executable, TOOL=test_thread_turns.THREAD),
                              cwd=self.work, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""), line)
        self.result(tool)
        return done.stdout

    def example(self, start, text=None):
        """The one `...` example of the briefing that starts so."""
        found = {m for m in re.findall(r"`([^`]+)`", text or self.rules) if m.startswith(start)}
        self.assertEqual(len(found), 1, (start, found))
        return found.pop()

    def declared(self, n):
        """Declare thread n as the briefing says: (glyph, its types, its workflow command)."""
        line = self.example('plaude-thread N "').replace("N", str(n), 1).replace("<label>", "docs")
        out = self.shell_line(line).splitlines()
        self.assertEqual(len(out), 4, out)
        self.assertEqual(out[0], str(n))
        types = json.loads(out[2])
        for role, kind in types["plaudeTypes"].items():
            self.assertEqual(kind, test_thread_turns.threadagents.variant(n, role))
        return out[1], types, out[3]

    def passes(self, tool_name, tool_input, reply):
        tool = self.call(tool_name)
        call = {"tool_name": tool_name, "tool_use_id": tool, "tool_input": tool_input}
        out = self.hook(test_thread_turns.NAMED, dict(call, hook_event_name="PreToolUse"))
        self.assertNotIn("permissionDecision", out, out)
        self.assertEqual(out.get("updatedInput", tool_input), tool_input)
        self.hook(test_thread_turns.NAMED, dict(call, hook_event_name="PostToolUse",
                                                tool_response=reply))
        self.result(tool, **reply)

    def workflow(self, tool_input, task):
        self.passes("Workflow", tool_input, {"status": "async_launched", "taskId": task})
        self.stop_task(task)

    def printed(self, line, source, own=None):
        """The Workflow input the filled-in workflow command prints, `own` args merged in."""
        line = line.replace("<saved name | path | run id>", source).replace("<task-name>", "check")
        given = json.loads(self.shell_line(line))
        return {"scriptPath": given["scriptPath"], "args": dict(own or {}, **given["args"])}

    def both(self, check):
        for muted in (False, True):
            with self.subTest(muted=muted):
                if muted:
                    open(os.path.join(self.config, "plaude-muted"), "w").close()
                self.user("do it")
                check(5 if muted else 1)

    def test_agent_message_and_endings(self):
        def check(n):
            _, types, _ = self.declared(n)
            agent = "a%016x" % n
            kind = types["plaudeTypes"]["implementer"]
            self.passes("Agent", {"subagent_type": kind, "model": "opus", "prompt": "x",
                                  "description": "fix it"},
                        {"status": "async_launched", "agentId": agent})
            message = {"to": agent, "message": "go on", "summary": "go on"}
            self.passes("SendMessage", message, {"success": True})
            self.hook(test_thread_turns.NOTIFY, {"hook_event_name": "SubagentStop",
                                                 "agent_id": agent, "background_tasks": []})
            self.passes("SendMessage", message, {"success": True, "resumedAgentId": agent})
            self.hook(test_thread_turns.NOTIFY, {"hook_event_name": "SubagentStop",
                                                 "agent_id": agent, "background_tasks": []})
            self.shell_line(self.example("plaude-thread N --done").replace("N", str(n), 1))
            self.assertNotIn("decision", self.stop())
            self.user("next")
            self.declared(n + 1)
            wait = self.example("--wait").replace("<what you need>", "an answer")
            self.shell_line("plaude-thread {} {}".format(n + 1, wait))
            self.assertNotIn("decision", self.stop())
        self.both(check)

    def test_workflows(self):
        def check(n):
            glyph, types, command = self.declared(n)
            self.assertEqual(command, self.example("plaude-thread workflow N").replace(
                "N", str(n), 1))
            saved = self.printed(command, "plaude-step-loop", {"parent": "r"})
            self.workflow(saved, "w%d1" % n)
            self.workflow(self.printed(command, saved["scriptPath"]), "w%d2" % n)
            name = self.example("<glyph>-<task-name>").replace("<glyph>", glyph).replace(
                "<task-name>", "docs")
            script = ("export const meta = { name: '%s', description: 'd' }\n"
                      "return await agent('x', { agentType: '%s' })\n"
                      % (name, types["plaudeTypes"]["verifier"]))
            self.workflow({"script": script, "args": types}, "w%d3" % n)
            run = "wf_%d" % n  # a re-run or resume, from the script Claude Code kept
            kept = os.path.join(self.config, "projects", "p", test_thread_turns.S, "workflows",
                                "scripts")
            os.makedirs(kept, exist_ok=True)
            with open(os.path.join(kept, "docs-" + run + ".js"), "w", encoding="utf-8") as f:
                f.write(script)
            self.workflow(dict(self.printed(command, run), resumeFromRunId=run), "w%d4" % n)
        self.both(check)

    def test_the_seeded_session_launch(self):
        tree = os.path.join(self.config, "plans", "p")
        os.makedirs(tree)
        for name, more in (("r", "status: live\nworkflow: plaude-step-loop\n"),
                           ("a", "status: backlog\nparent: r\n")):
            with open(os.path.join(tree, name + ".md"), "w", encoding="utf-8") as handle:
                handle.write("---\nplan: {}\nproject: p\n{}---\n\nbody\n".format(name, more))
        plans = plantree.load(tree)[0]
        seed, fields = plantui.workflow_seed(plans["r"], plans, tree)
        self.assertIs(seed, plantui.SEED_SESSION_WORKFLOW)
        text = plantui.claude_argv(plans["r"], seed, None, **fields)[-1]

        def check(n):
            self.assertEqual(self.example('plaude-thread N "', text),
                             self.example('plaude-thread N "'))
            self.declared(n)
            command = self.example("plaude-thread workflow N", text).replace("N", str(n), 1)
            own = json.loads(fields["args"])
            given = self.printed(command, "", own)
            self.assertEqual({k: given["args"][k] for k in own}, own)
            self.workflow(given, "w%d" % n)
        self.both(check)


if __name__ == "__main__":
    unittest.main()

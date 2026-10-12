"""plaude-step-loop.js and its install. Structural checks only: nothing here runs the
workflow, so none of it shows the loop behaves -- only that the script obeys the
Workflow tool's script rules we can check from text, and that install.sh links it."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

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
        self.assertEqual(calls, 1, "all spawns go through one counting helper")
        spawns = re.findall(r"spawn\(\s*`", code)
        types = re.findall(r"agentType: '", code)
        self.assertEqual(len(spawns), len(types))

    def test_implementer_and_verifier_models_are_args_with_defaults(self):
        code = strip_comments(source())
        self.assertIn("args.implementModel", code)
        self.assertRegex(code, r"const implementModel = .*: 'sonnet'")
        self.assertIn("args.verifyModel", code)
        self.assertRegex(code, r"const verifyModel = .*: 'haiku'")
        implement = re.search(r"\{ agentType: 'general-purpose', isolation[^\n]*", code).group(0)
        verify = re.search(r"\{ agentType: 'general-purpose', model[^\n]*", code).group(0)
        self.assertIn("model: implementModel", implement)
        self.assertIn("model: verifyModel", verify)
        for planner in re.findall(r"\{ agentType: 'planner'[^\n]*", code):
            self.assertNotIn("model", planner)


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

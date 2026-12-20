"""Shipped workflow scripts: every agent() call passes one options literal the type check
accepts (hooks/agent-named.py agent_types_in) and no option that can be undefined.

Claude Code's Workflow agent() is not known to accept a key whose value is undefined
(it checks opts.model is a string), so an unset option is left out, never passed as
undefined: one literal per combination of the optional keys."""
import glob
import importlib.util
import os
import re
import sys
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "hooks"))
import planround  # noqa: E402
import threadagents  # noqa: E402

_spec = importlib.util.spec_from_file_location("agent_named", os.path.join(ROOT, "hooks", "agent-named.py"))
named = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(named)

SHIPPED = sorted(glob.glob(os.path.join(ROOT, "workflows", "*.js"))
                 + glob.glob(os.path.join(ROOT, "skills", "orchestrator", "workflows", "*.js"))
                 + [os.path.join(ROOT, "skills", "orchestrator", "workflows", "src", "engine", "01-agent.js")])
# A value that is, or may be, undefined: the word itself (`x || undefined`, `undefined`),
# `void 0`, or optional chaining.
MAYBE_UNDEFINED = re.compile(r"(?<![A-Za-z0-9_$])undefined(?![A-Za-z0-9_$])|\bvoid\b|\?\.")


def option_literals(src):
    """[(line, code of the options literal, string contents blanked)] for every agent() call."""
    _, code, _ = planround.scan(src)
    found = []
    for m in re.finditer(r"(?<![A-Za-z0-9_$.])agent\s*\(", code):
        open_ = m.end() - 1
        close = planround.match_close(code, open_, "(", ")")
        parts = named._split_top(code, open_ + 1, close)
        a, b = named._strip(code, *parts[-1])
        found.append((planround.line_of(src, m.start()), code[a:b]))
    return found


class ShippedAgentOptions(unittest.TestCase):
    def setUp(self):
        self.assertTrue(len(SHIPPED) >= 8, SHIPPED)
        self.types = {r: "\u266b\u266b-" + r for r in threadagents.ROLES}

    def test_the_type_check_accepts_every_shipped_script(self):
        for path in SHIPPED:
            with open(path, encoding="utf-8") as h:
                src = h.read()
            reason, _ = named.agent_types_in(src, self.types)
            self.assertIsNone(reason, path)

    def test_no_option_can_be_undefined(self):
        for path in SHIPPED:
            with open(path, encoding="utf-8") as h:
                src = h.read()
            literals = option_literals(src)
            self.assertTrue(literals, path)
            for line, text in literals:
                self.assertTrue(text.startswith("{"), "%s:%d" % (path, line))
                self.assertIsNone(MAYBE_UNDEFINED.search(text), "%s:%d %s" % (path, line, text))

    def test_the_check_sees_an_undefined_option(self):
        for bad in ("{ model: m || undefined, agentType: 'x' }", "{ model: undefined, agentType: 'x' }",
                    "{ model: void 0, agentType: 'x' }", "{ model: st?.model, agentType: 'x' }"):
            [(_, text)] = option_literals("await agent('p', %s)\n" % bad)
            self.assertIsNotNone(MAYBE_UNDEFINED.search(text), bad)
        [(_, text)] = option_literals("await agent('undefined', { label: 'undefined', agentType: 'x' })\n")
        self.assertIsNone(MAYBE_UNDEFINED.search(text))  # text in a string is not code


if __name__ == "__main__":
    unittest.main()

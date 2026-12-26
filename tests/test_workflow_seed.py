"""Tests for the session seed of a node with `workflow:`, on temp trees only.

    python3 -m unittest discover -s ~/.claude/tools/tests
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantree  # noqa: E402
import plantui  # noqa: E402


class WorkflowSeed(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        os.makedirs(os.path.join(self.dir, "p"))

    def plan(self, name, status="backlog", parent=None, **extra):
        lines = ["plan: " + name, "project: p", "status: " + status]
        if parent:
            lines.append("parent: " + parent)
        lines += ["{}: {}".format(k, v) for k, v in extra.items()]
        with open(os.path.join(self.dir, "p", name + ".md"), "w") as handle:
            handle.write("---\n" + "\n".join(lines) + "\n---\n\nbody\n")

    def plans(self):
        return plantree.load(self.dir)[0]

    def test_counts_runnable_children_and_passes_args(self):
        self.plan("r", "live", workflow="plaude-step-loop")
        self.plan("a", parent="r")
        self.plan("b", "redo", parent="r")
        self.plan("c", "done", parent="r")
        self.plan("d", parent="r", last_attempt="fail")
        plans = self.plans()
        seed, fields = plantui.workflow_seed(plans["r"], plans, self.dir)
        self.assertEqual(fields["steps"], 2)
        self.assertEqual(fields["max_agents"], 10)
        self.assertEqual(json.loads(fields["args"]), {"parent": "r", "maxAgents": 10,
                          "plansDir": os.path.abspath(self.dir)})
        text = plantui.claude_argv(plans["r"], seed, None, **fields)[-1]
        self.assertIn('`plaude-thread N "<label>"`', text)
        self.assertIn("`plaude-thread workflow N plaude-step-loop <task-name>`", text)
        self.assertIn("launch the `scriptPath` it prints", text)
        self.assertIn("merging its `args` into {", text)
        self.assertIn("10 agents base (4N + 2, N = 2)", text)
        self.assertIn('{"parent": "r", "maxAgents": 10, "plansDir": "%s"}' % os.path.abspath(self.dir), text)

    def test_no_workflow_key_keeps_plain_seed(self):
        self.plan("r", "live")
        self.plan("a", parent="r")
        plans = self.plans()
        self.assertEqual(plantui.workflow_seed(plans["r"], plans),
                         (plantui.SEED_ORCHESTRATOR, {}))
        self.assertEqual(plantui.workflow_seed(plans["a"], plans), (plantui.SEED_SESSION, {}))


if __name__ == "__main__":
    unittest.main()

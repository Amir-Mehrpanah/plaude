"""`plans brief` loads the orchestrator role and the relay in every session, and adds
the project briefing only in a plaude project's directory. The whole stays under Claude
Code's inline limit for hook context, with the launch rules in its first 2 KB."""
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
import planbrief  # noqa: E402

LAUNCH_RULES = ('plaude-thread N "<label>"', "One agent per thread", "`model`",
                "never general-purpose", "--task", "SendMessage")


class Role(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)

    def run_hook(self, skills=True, cwd=None):
        if skills:
            os.makedirs(os.path.join(self.root, "skills"))
            for name in ("orchestrator", "relay"):
                os.symlink(os.path.join(TOOLS, "skills", name),
                           os.path.join(self.root, "skills", name))
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.root)
        env.pop("PLANS_DIR", None)
        return subprocess.run([sys.executable, os.path.join(TOOLS, "plantree.py"), "brief",
                               "--hook"], input=json.dumps({"cwd": cwd or self.root}),
                              stdout=subprocess.PIPE, universal_newlines=True, env=env)

    def test_role_outside_a_project(self):
        done = self.run_hook()
        answer = json.loads(done.stdout)
        text = answer["hookSpecificOutput"]["additionalContext"]
        self.assertIn("The orchestrator role and the relay are loaded", text)
        self.assertIn("# Subagents", text)  # the standing rules, inlined
        self.assertIn("relay manifest", text)
        # the skills and the fix step are named by path, not inlined
        self.assertIn(os.path.join(self.root, "skills", "orchestrator", "SKILL.md"), text)
        self.assertIn("step=fix", text)
        self.assertNotIn("# Fix: an error", text)
        self.assertNotIn("orchestrator of project", text)
        self.assertNotIn("name: orchestrator", text)  # front matter dropped
        self.assertTrue(answer["systemMessage"].startswith("Loaded the orchestrator role"))

    def test_no_skills_no_project_loads_only_the_thread_skill(self):
        # muted or not, the thread-sounds micro skill loads (test_threads Injection)
        open(os.path.join(self.root, "plaude-muted"), "w").close()
        done = self.run_hook(skills=False)
        answer = json.loads(done.stdout)
        self.assertEqual(answer["systemMessage"], "Loaded the thread sounds")
        self.assertNotIn("orchestrator role", answer["hookSpecificOutput"]["additionalContext"])


class Size(Role):
    """A typical project's briefing fits Claude Code's inline limit with margin."""

    def project(self, nodes=40, shared_roles=True):
        work = os.path.join(self.root, "work")
        tree = os.path.join(self.root, "plans", "p")
        os.makedirs(work)
        os.makedirs(tree)
        roles = ("roles:\n" + "".join("  - '{} model=sonnet agent={} edit=cwd'\n".format(r, r)
                                      for r in ("planner", "implementer", "verifier", "auditor"))
                 if shared_roles else "")
        for i in range(nodes):
            lines = ["---", "plan: p-{}".format(i) if i else "plan: p", "project: p"]
            if i:
                lines.append("parent: p" if i < 10 else "parent: p-{}".format(i % 10 or 1))
            lines += ["status: live", "title: a node title of an ordinary length number {}"
                      .format(i), "note: in progress, some words of what happened", "cwd: " + work]
            text = "\n".join(lines) + "\n" + (roles if not i else "") + "---\n\nbody\n"
            with open(os.path.join(tree, "p-{}.md".format(i)), "w", encoding="utf-8") as h:
                h.write(text)
        return work

    def test_typical_project_fits_under_the_inline_limit(self):
        done = self.run_hook(cwd=self.project())
        answer = json.loads(done.stdout)
        text = answer["hookSpecificOutput"]["additionalContext"]
        self.assertIn("orchestrator of project `p`", text)
        self.assertIn("Live plan tree for p", text)
        self.assertIn("Read when needed", text)
        self.assertIn("every workflow step must finish within 10 minutes", text)
        self.assertLessEqual(len(text), planbrief.BUDGET)
        self.assertLess(planbrief.BUDGET, planbrief.INLINE_LIMIT)
        self.assertLess(len(text.encode("utf-8")), planbrief.INLINE_LIMIT)
        self.assertFalse(text.startswith("WARNING"))
        # what the orchestrator needs before its first action is in the 2 KB preview
        # Claude Code shows even when the context is persisted to a file
        for rule in LAUNCH_RULES:
            self.assertIn(rule, text[:2000])

    def test_over_budget_warns_first_and_saves_the_full_text(self):
        saved = []

        def save(text):
            saved.append(text)
            return "/x/full.md"
        parts = ["a" * 100, "b" * 100, "c" * 100]
        out = planbrief.fit(parts, budget=300, save=save)
        self.assertTrue(out.startswith("WARNING: the plaude briefing is 302 characters"))
        self.assertIn("/x/full.md", out.splitlines()[0])
        self.assertEqual(saved, ["\n".join(parts)])
        self.assertLessEqual(len(out), 300)
        self.assertEqual(planbrief.fit(parts, budget=302), "\n".join(parts))

    def test_long_tree_is_cut_not_the_rules(self):
        text = planbrief.cut_lines("\n".join("line {}".format(i) for i in range(500)), 400)
        self.assertLessEqual(len(text), 400)
        self.assertTrue(text.endswith("more lines: run `plans`"))


if __name__ == "__main__":
    unittest.main()

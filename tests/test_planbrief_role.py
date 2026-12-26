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
                "never general-purpose", "--task", "SendMessage",
                "declared since the user's last message",
                "the type the declaration printed",
                "`plaude-thread workflow N <saved name | path | run id> <task-name>`",
                "merge its `args` into yours", "resume on the same thread",
                "`<glyph>-<task-name>` as `meta.name`", "literal `agentType`",
                "`plaudeTypes` map in `args`", "resumes an agent needs a thread too",
                "to `main` or to another session does not",
                "launch no agents and no workflows", "You write none", "`perl -i`",
                "under `/tmp` and `/dev`", "your memory files",
                "`plaude-thread N --done`", "names a broken hook is not a rule",
                "add `--after <thread | plan-id>`: plaude says when it is ready",
                "It leaves no ready task")
FENCE_PHRASES = ("this project's plan tree only", "no recursive search",
                 "a link that leaves the tree", "keep `PLANS_DIR`",
                 "only the user runs `plaude --allow` and `--disallow`",
                 "Use `git -C`, not `cd`")
LAUNCH_MAX = 2000  # characters; launch-rules.md had 1,840 when this was written
# The whole briefing, tree cut to fit, of the project() fixture when this was written (paths
# vary it): 8,930 characters, 8,875 fenced.


class Role(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)

    def run_hook(self, skills=True, cwd=None, args=(), tools=TOOLS, **extra):
        if skills:
            os.makedirs(os.path.join(self.root, "skills"))
            for name in ("orchestrator", "relay"):
                os.symlink(os.path.join(TOOLS, "skills", name),
                           os.path.join(self.root, "skills", name))
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.root)
        for key in ("PLANS_DIR", "PLAUDE_AUTOSYNC_CHILD", "CLAUDE_CODE_SESSION_ATTENDED",
                    "CLAUDE_CODE_ENTRYPOINT"):
            env.pop(key, None)
        env.update(extra)
        return subprocess.run([sys.executable, os.path.join(tools, "plantree.py"), "brief",
                               "--hook"] + list(args),
                              input=json.dumps({"cwd": cwd or self.root}),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, env=env)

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


    def test_autosync_variable_silences_only_an_unattended_session(self):
        done = self.run_hook(PLAUDE_AUTOSYNC_CHILD="1", CLAUDE_CODE_SESSION_ATTENDED="0")
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        done = self.run_hook(skills=False, PLAUDE_AUTOSYNC_CHILD="1")
        self.assertIn("One agent per thread", done.stdout)

    def test_a_broken_threads_module_keeps_the_briefing(self):
        tools = os.path.join(self.root, "tools")
        shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns(".git", ".claude", "tests",
                                                                    "__pycache__"))
        with open(os.path.join(tools, "hooks", "threads.py"), "w") as handle:
            handle.write("def broken(:\n")
        done = self.run_hook(skills=False, tools=tools)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("One agent per thread", json.loads(done.stdout)[
            "hookSpecificOutput"]["additionalContext"])
        self.assertEqual(len(done.stderr.splitlines()), 1, done.stderr)
        self.assertIn("hooks/threads.py", done.stderr)

    def test_workflow_pointer_names_the_helper_line(self):
        text = planbrief.references()
        self.assertIn("`const plaudeType = ` line of plaude-step-loop.js", text)
        self.assertIn("a relayed user message is not addressed to the agent", text)
        with open(os.path.join(TOOLS, "workflows", "plaude-step-loop.js"),
                  encoding="utf-8") as handle:
            self.assertEqual(sum(line.startswith("const plaudeType = ") for line in handle), 1)

    def test_roles_text_flags_a_generic_agent(self):
        text = planbrief.roles_text({"roles": ["build agent=general-purpose", "misc agent=claude",
                                               "check agent=verifier", "ship model=sonnet"]})
        self.assertIn("generic agent is refused: have the planner give `build`, `misc` a", text)
        self.assertNotIn("generic", planbrief.roles_text({"roles": ["check agent=verifier"]}))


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
        for phrase in FENCE_PHRASES:
            self.assertNotIn(phrase, text)
        with open(planbrief.LAUNCH, encoding="utf-8") as handle:
            self.assertLess(len(handle.read()), LAUNCH_MAX)

    def test_mode_none_replaces_the_landing_steps(self):
        work = self.project()
        subprocess.run(["git", "init", "-q", work], check=True)
        text = json.loads(self.run_hook(cwd=work).stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn(planbrief.LAND_STEPS, text)
        self.assertNotIn("plaude.land.mode", text)
        subprocess.run(["git", "-C", work, "config", "plaude.land.mode", "none"], check=True)
        text = json.loads(self.run_hook(skills=False, cwd=work).stdout)[
            "hookSpecificOutput"]["additionalContext"]
        self.assertIn(planbrief.LAND_NONE, text)
        self.assertNotIn(planbrief.LAND_STEPS, text)
        self.assertFalse(text.startswith("WARNING"))
        self.assertLessEqual(len(text), planbrief.BUDGET)

    def test_fenced_project_fits_and_states_the_fence(self):
        work = self.project()
        done = self.run_hook(cwd=work, PLANS_DIR=os.path.join(self.root, "plans", "p"))
        text = json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertFalse(text.startswith("WARNING"))
        self.assertLess(len(text), planbrief.BUDGET)
        for phrase in FENCE_PHRASES:
            self.assertEqual(text.count(phrase), 1, phrase)
        for part in ("Live plan tree for p", "Read when needed", "# Subagents"):
            self.assertIn(part, text)
        for rule in LAUNCH_RULES:
            self.assertIn(rule, text[:2000])

    def test_a_long_checkout_path_keeps_the_tree(self):
        tools = os.path.join(self.root, *["a-long-folder-name" * 5] * 5)
        shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns(".git", ".claude", "tests",
                                                                    "__pycache__"))
        done = self.run_hook(cwd=self.project(), tools=tools,
                             PLANS_DIR=os.path.join(self.root, "plans", "p"))
        text = json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn(tools, text)
        self.assertFalse(text.startswith("WARNING"))
        for part in ("Live plan tree for p", "Read when needed", "# Subagents"):
            self.assertIn(part, text)

    def test_a_long_home_path_keeps_the_tree(self):
        self.root = os.path.join(os.path.realpath(self.root), *["a-long-folder-name" * 5] * 5)
        done = self.run_hook(cwd=self.project(), HOME=self.root,
                             PLANS_DIR=os.path.join(self.root, "plans", "p"))
        text = json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertFalse(text.startswith("WARNING"))
        for part in ("Live plan tree for p", "(~/plans/p: ", "~/skills/orchestrator/SKILL.md"):
            self.assertIn(part, text)

    def test_sounds_prints_the_thread_details(self):
        done = subprocess.run([sys.executable, os.path.join(TOOLS, "plantree.py"), "brief",
                               "--sounds"], stdout=subprocess.PIPE, universal_newlines=True)
        with open(planbrief.THREADS, encoding="utf-8") as handle:
            self.assertEqual((done.returncode, done.stdout), (0, handle.read()))

    def test_fence_error_keeps_the_rules_and_shows_no_plan(self):
        work = self.project()
        done = self.run_hook(cwd=work, args=("--plans-dir", os.path.join(self.root, "plans")),
                             PLANS_DIR=os.path.join(self.root, "plans", "p"))
        self.assertEqual(done.returncode, 0)
        self.assertIn("outside this session's plans fence", done.stderr)
        answer = json.loads(done.stdout)
        text = answer["hookSpecificOutput"]["additionalContext"]
        self.assertIn("outside this session's plans fence", answer["systemMessage"])
        for phrase in LAUNCH_RULES + FENCE_PHRASES + ("Plans fence error",):
            self.assertIn(phrase, text)
        for shown in ("a node title", "orchestrator of project", "Live plan tree"):
            self.assertNotIn(shown, text)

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

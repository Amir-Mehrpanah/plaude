import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import planbrief  # noqa: E402
import planinit  # noqa: E402
import planrepos  # noqa: E402
import plansync  # noqa: E402
import plantree  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def node(pid, cwd, parent=None, extra=""):
    lines = ["---", "plan: " + pid, "project: p"]
    if parent:
        lines.append("parent: " + parent)
    lines += ["status: live", "title: " + pid, "cwd: " + cwd]
    return "\n".join(lines) + "\n" + extra + "---\n\nbody\n"


def git(cwd, *args):
    return subprocess.run(("git", "-C", cwd) + args, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, universal_newlines=True, check=True).stdout


class Base(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.tree = os.path.join(self.root, "plans", "p")
        os.makedirs(self.tree)
        self.env = mock.patch.dict(os.environ, {"GIT_AUTHOR_NAME": "x", "GIT_AUTHOR_EMAIL": "x@x",
                                                "GIT_COMMITTER_NAME": "x",
                                                "GIT_COMMITTER_EMAIL": "x@x"})
        self.env.start()
        self.addCleanup(self.env.stop)
        mock.patch.object(plansync, "spawn").start()
        self.addCleanup(mock.patch.stopall)

    def code_repo(self, name):
        """A checkout with an origin, as a teammate's code repo would be."""
        bare = os.path.join(self.root, "remotes", name + ".git")
        git(self.root, "init", "-q", "--bare", "-b", "main", bare)
        checkout = os.path.join(self.root, "a", name)
        git(self.root, "clone", "-q", bare, checkout)
        write(os.path.join(checkout, "README"), "x\n")
        git(checkout, "add", "-A")
        git(checkout, "commit", "-q", "-m", "init")
        git(checkout, "push", "-q", "origin", "HEAD:main")
        return checkout, bare


class Resolve(Base):
    def test_paths_expand_and_names_go_through_the_map(self):
        write(os.path.join(self.tree, "p.md"), node("p", "code/sub", extra="repos:\n  - code u\n"))
        plan = plantree.load(self.tree)[0]["p"]
        self.assertEqual(plantree.plan_cwd(plan), "")
        planrepos.set_path(self.tree, "code", self.root)
        self.assertEqual(plantree.plan_cwd(plan), os.path.join(self.root, "sub"))
        self.assertEqual(planrepos.resolve("~/x", self.tree),
                         os.path.realpath(os.path.expanduser("~/x")))

    def test_problems(self):
        write(os.path.join(self.tree, "p.md"), node("p", "code", extra="repos:\n  - code u\n"))
        write(os.path.join(self.tree, "p-a.md"), node("p-a", "other", parent="p"))
        write(os.path.join(self.tree, "p-b.md"), node("p-b", "~/x", parent="p"))
        plans = plantree.load(self.tree)[0]
        text = "\n".join(planrepos.problems(plans, self.tree, shared=True))
        self.assertIn("repo no root declares: p-a.md -> other", text)
        self.assertIn("repo code has no checkout here: p.md", text)
        self.assertIn("one machine's path in a shared tree: p-b.md", text)
        personal = "\n".join(planrepos.problems(plans, self.tree, shared=False))
        self.assertNotIn("p-b.md", personal)

    def test_the_map_is_not_committed(self):
        self.assertIn(".plaude/", plansync.IGNORE)


class Init(Base):
    def test_share_names_repos_then_join_maps_them(self):
        checkout, bare = self.code_repo("code")
        os.makedirs(os.path.join(checkout, "scripts"))
        write(os.path.join(self.tree, "p.md"), node("p", checkout))
        write(os.path.join(self.tree, "p-a.md"), node("p-a", checkout + "/scripts", parent="p"))
        out = []
        with mock.patch.object(planinit, "say", out.append):
            lines = planinit.name_repos(self.tree, tty=False, yes=True)
        self.assertIn("cwd: now names repos (code)", "\n".join(lines))
        self.assertIn("cwd: code\n", read(os.path.join(self.tree, "p.md")))
        self.assertIn("cwd: code/scripts\n", read(os.path.join(self.tree, "p-a.md")))
        self.assertEqual(plantree.load(self.tree)[0]["p"]["repos"], ["code " + bare])
        self.assertEqual(plantree.plan_cwd(plantree.load(self.tree)[0]["p-a"]),
                         os.path.join(checkout, "scripts"))
        # a teammate's clone of the tree has no map: join asks, here clones from the url
        other = os.path.join(self.root, "b", "p")
        shutil.copytree(self.tree, other, ignore=shutil.ignore_patterns(".plaude"))
        theirs = os.path.join(self.root, "b", "work")
        os.makedirs(theirs)
        lines = planinit.map_repos(other, theirs, tty=False, yes=True)
        cloned = os.path.join(self.root, "b", "code")
        self.assertIn("code: cloned", "\n".join(lines))
        self.assertTrue(os.path.isfile(os.path.join(cloned, "README")))
        self.assertEqual(plantree.plan_cwd(plantree.load(other)[0]["p-a"]),
                         os.path.join(cloned, "scripts"))


class Brief(Base):
    def test_a_session_in_a_roots_directory_is_briefed(self):
        work = os.path.join(self.root, "work")
        os.makedirs(os.path.join(work, "deep"))
        write(os.path.join(self.tree, "p.md"),
              node("p", work, extra="roles:\n  - implementer model=sonnet agent=Explore edit=cwd\n"))
        with mock.patch.object(plantree, "claude_dir", lambda: self.root):
            text = planbrief.brief(os.path.join(work, "deep"))
            nothing = planbrief.brief(self.root)
        self.assertIn("orchestrator of project `p`", text)
        self.assertIn("planner agent", text)
        self.assertIn("worktree add", text)
        self.assertIn("implementer model=sonnet", text)
        self.assertIn("Live plan tree for p", text)
        self.assertEqual(nothing, "")

    def test_hook_answers_json(self):
        work = os.path.join(self.root, "work")
        os.makedirs(work)
        write(os.path.join(self.tree, "p.md"), node("p", work))
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.root)
        env.pop("PLANS_DIR", None)
        done = subprocess.run([sys.executable, os.path.join(os.path.dirname(
            os.path.abspath(__file__)), "..", "plantree.py"), "brief", "--hook"],
            input=json.dumps({"cwd": work}), stdout=subprocess.PIPE,
            universal_newlines=True, env=env)
        answer = json.loads(done.stdout)["hookSpecificOutput"]
        self.assertEqual(answer["hookEventName"], "SessionStart")
        self.assertIn("orchestrator of project `p`", answer["additionalContext"])


if __name__ == "__main__":
    unittest.main()

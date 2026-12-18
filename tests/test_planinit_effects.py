"""Tests for planinit.py's side effects: the .gitignore offer, plaude.land.*, finish.

Every test runs in temp git repos, a temp plans dir and a temp CLAUDE_CONFIG_DIR;
nothing reads the network, the real repo's config or ~/.claude.
"""

import contextlib
import io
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

import planinit  # noqa: E402
import plantree  # noqa: E402

ROOT = """---
plan: demo
project: demo
status: live
order: 1
title: Demo
cwd: {cwd}
{extra}---

# Demo
"""


def run_git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git"] + list(args), cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True)


class Base(unittest.TestCase):

    def setUp(self):
        self.base = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base)
        self.repo = self.make_repo("repo")
        self.plans = os.path.join(self.base, "plans")
        os.makedirs(self.plans)
        self.config = os.path.join(self.base, "config")
        os.makedirs(os.path.join(self.config, "agents"))
        shutil.copy(os.path.join(TOOLS, "agents", "planner.md"),
                    os.path.join(self.config, "agents", "planner.md"))
        old = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = self.config
        self.addCleanup(self.restore, old)

    def restore(self, old):
        if old is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = old

    def make_repo(self, name):
        path = os.path.join(self.base, name)
        os.makedirs(path)
        self.assertEqual(run_git(path, "init", "-q").returncode, 0)
        return path

    def gitignore(self):
        return os.path.join(self.repo, ".gitignore")

    def read(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()


class Gitignore(Base):

    def test_already_ignored_asks_nothing(self):
        with open(self.gitignore(), "w") as handle:
            handle.write("build/\n.claude/worktrees/\n")
        asked = []
        result = planinit.offer_gitignore(
            self.repo, lambda line, path: asked.append(line) or True)
        self.assertEqual(result["state"], "ignored")
        self.assertEqual(asked, [])
        self.assertEqual(self.read(self.gitignore()), "build/\n.claude/worktrees/\n")

    def test_accepted_appends_and_keeps_other_lines(self):
        with open(self.gitignore(), "w") as handle:
            handle.write("build/\n*.pyc")  # no trailing newline
        asked = []
        result = planinit.offer_gitignore(
            self.repo, lambda line, path: asked.append((line, path)) or True)
        self.assertEqual(result["state"], "written")
        self.assertEqual(asked, [(".claude/worktrees/", self.gitignore())])
        self.assertEqual(self.read(self.gitignore()),
                         "build/\n*.pyc\n.claude/worktrees/\n")
        self.assertTrue(planinit.ignore_state(self.repo)[0])

    def test_declined_leaves_the_file_and_says_no_go(self):
        with open(self.gitignore(), "w") as handle:
            handle.write("build/\n")
        result = planinit.offer_gitignore(self.repo, lambda line, path: False)
        self.assertEqual(result["state"], "declined")
        self.assertIn("NO-GO", result["message"])
        self.assertEqual(self.read(self.gitignore()), "build/\n")
        self.assertFalse(planinit.ignore_state(self.repo)[0])

    def test_no_gitignore_yet_is_created_on_yes_only(self):
        planinit.offer_gitignore(self.repo, lambda line, path: False)
        self.assertFalse(os.path.exists(self.gitignore()))
        planinit.offer_gitignore(self.repo, lambda line, path: True)
        self.assertEqual(self.read(self.gitignore()), ".claude/worktrees/\n")

    def test_subdirectory_writes_the_repo_top(self):
        sub = os.path.join(self.repo, "pkg")
        os.makedirs(sub)
        planinit.offer_gitignore(sub, lambda line, path: True)
        self.assertEqual(self.read(self.gitignore()), ".claude/worktrees/\n")
        self.assertFalse(os.path.exists(os.path.join(sub, ".gitignore")))

    def test_not_a_repo_asks_nothing(self):
        plain = os.path.join(self.base, "plain")
        os.makedirs(plain)
        asked = []
        result = planinit.offer_gitignore(
            plain, lambda line, path: asked.append(line) or True)
        self.assertEqual((result["state"], asked), ("no-repo", []))
        self.assertEqual(os.listdir(plain), [])

    def test_cwd_is_restored(self):
        here = os.getcwd()
        planinit.offer_gitignore(self.repo, lambda line, path: False)
        self.assertEqual(os.getcwd(), here)

    def test_git_dir_in_the_environment_is_not_obeyed(self):
        other = self.make_repo("other")
        old = os.environ.get("GIT_DIR")
        os.environ["GIT_DIR"] = os.path.join(other, ".git")
        self.addCleanup(lambda: os.environ.pop("GIT_DIR", None) if old is None
                        else os.environ.__setitem__("GIT_DIR", old))
        planinit.offer_gitignore(self.repo, lambda line, path: True)
        self.assertEqual(self.read(self.gitignore()), ".claude/worktrees/\n")
        self.assertFalse(os.path.exists(os.path.join(other, ".gitignore")))


class LandConfig(Base):

    def get(self, repo, key):
        result = run_git(repo, "config", "--local", "--get", "plaude.land." + key)
        return result.stdout.strip() or None

    def test_unset_writes_all_three_locally(self):
        done = planinit.apply_land_config(
            self.repo, {"test": "true", "target": "main", "remote": "origin"})
        self.assertEqual([d[2] for d in done], ["set", "set", "set"])
        self.assertEqual([self.get(self.repo, k) for k in ("test", "target", "remote")],
                         ["true", "main", "origin"])
        self.assertIn("plaude", self.read(os.path.join(self.repo, ".git", "config")))

    def test_partly_set_keeps_those_and_writes_the_rest(self):
        run_git(self.repo, "config", "--local", "plaude.land.target", "trunk")
        done = planinit.apply_land_config(self.repo, {"test": "true", "remote": "up"})
        self.assertEqual(dict((k, a) for k, v, a in done),
                         {"test": "set", "target": "kept", "remote": "set"})
        self.assertEqual(self.get(self.repo, "target"), "trunk")

    def test_fully_set_is_kept_unless_a_new_one_is_given(self):
        for key, value in (("test", "true"), ("target", "main"), ("remote", "origin")):
            run_git(self.repo, "config", "--local", "plaude.land." + key, value)
        done = planinit.apply_land_config(self.repo, {})
        self.assertEqual([d[2] for d in done], ["kept"] * 3)
        done = planinit.apply_land_config(self.repo, {"target": "trunk", "remote": "origin"})
        self.assertEqual(dict((k, a) for k, v, a in done),
                         {"test": "kept", "target": "changed", "remote": "kept"})
        self.assertEqual(self.get(self.repo, "target"), "trunk")

    def test_test_command_is_asked_never_guessed(self):
        with self.assertRaises(planinit.InitError) as caught:
            planinit.apply_land_config(self.repo, {"target": "main", "remote": "origin"})
        self.assertIn("plaude.land.test", str(caught.exception))
        self.assertEqual(self.get(self.repo, "target"), None)  # nothing half-written

    def test_a_test_command_that_does_not_resolve_is_refused(self):
        with self.assertRaises(planinit.InitError):
            planinit.apply_land_config(
                self.repo, {"test": "no-such-command-xyz", "target": "main",
                            "remote": "origin"})
        self.assertEqual(self.get(self.repo, "remote"), None)

    def test_unknown_key_and_blank_value_are_refused(self):
        for answers in ({"test": "true", "target": " ", "remote": "o"},
                        {"test": "true", "target": "main", "remote": "o", "bogus": "x"},
                        {"test": "true", "target": "a b", "remote": "o"}):
            with self.assertRaises(planinit.InitError):
                planinit.apply_land_config(self.repo, answers)

    def test_not_a_repo_is_refused(self):
        plain = os.path.join(self.base, "plain")
        os.makedirs(plain)
        with self.assertRaises(planinit.InitError):
            planinit.apply_land_config(plain, {"test": "true", "target": "m", "remote": "o"})

    def test_git_dir_in_the_environment_is_not_obeyed(self):
        other = self.make_repo("other")
        old = os.environ.get("GIT_DIR")
        os.environ["GIT_DIR"] = os.path.join(other, ".git")
        self.addCleanup(lambda: os.environ.pop("GIT_DIR", None) if old is None
                        else os.environ.__setitem__("GIT_DIR", old))
        planinit.apply_land_config(
            self.repo, {"test": "true", "target": "main", "remote": "origin"})
        self.assertEqual(self.get(self.repo, "test"), "true")
        self.assertEqual(self.get(other, "test"), None)

    def test_questions_suggest_the_prepush_command_and_conventions(self):
        with open(os.path.join(self.plans, "demo.md"), "w") as handle:
            handle.write(ROOT.format(
                cwd=self.repo, extra="check:\n  - git:pre-push tests/run.sh\n"))
        plans = plantree.load(self.plans)[0]
        asked = dict((q["key"], q) for q in planinit.land_questions(plans, self.repo))
        self.assertEqual(asked["test"]["suggest"], "tests/run.sh")
        self.assertEqual((asked["target"]["suggest"], asked["remote"]["suggest"]),
                         ("main", "origin"))
        self.assertTrue(all(q["current"] is None for q in asked.values()))
        run_git(self.repo, "config", "--local", "plaude.land.remote", "up")
        asked = dict((q["key"], q) for q in planinit.land_questions(plans, self.repo))
        self.assertEqual(asked["remote"]["current"], "up")

    def test_questions_follow_an_edited_sidecar(self):
        spec = planinit.default_spec()
        spec["entries"] = [e for e in spec["entries"]
                           if e.get("config") != "plaude.land.target"]
        spec["entries"].append({"name": "land_mirror", "type": "word", "suggest": "backup",
                                "config": "plaude.land.mirror", "question": "q"})
        asked = planinit.land_questions(None, self.repo, spec)
        self.assertEqual([(q["key"], q["suggest"]) for q in asked],
                         [("test", None), ("remote", "origin"), ("mirror", "backup")])
        planinit.apply_land_config(
            self.repo, {"test": "true", "remote": "o", "mirror": "m"}, spec)
        self.assertEqual(run_git(self.repo, "config", "--local", "--get",
                                 "plaude.land.mirror").stdout.strip(), "m")
        with self.assertRaises(planinit.InitError):
            planinit.apply_land_config(self.repo, {"test": "true", "remote": "o",
                                                   "mirror": "m", "target": "main"}, spec)

    def test_no_prepush_check_suggests_no_test(self):
        with open(os.path.join(self.plans, "demo.md"), "w") as handle:
            handle.write(ROOT.format(cwd=self.repo, extra=""))
        plans = plantree.load(self.plans)[0]
        asked = dict((q["key"], q) for q in planinit.land_questions(plans, self.repo))
        self.assertIsNone(asked["test"]["suggest"])


class Finish(Base):

    def test_route_writes_only_inside_the_temp_dirs_and_check_passes(self):
        with open(os.path.join(self.plans, "demo.md"), "w") as handle:
            handle.write(ROOT.format(cwd=self.repo, extra="check:\n  - Stop true\n"))
        before = self.read(os.path.join(self.repo, ".git", "config"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            route_code, check_code, problems = planinit.finish(self.plans)
        self.assertEqual((route_code, check_code, problems), (0, 0, []), out.getvalue())
        settings = os.path.join(self.repo, ".claude", "settings.json")
        self.assertTrue(os.path.exists(settings))
        self.assertIn("Stop", json.loads(self.read(settings))["hooks"])
        self.assertEqual(self.read(os.path.join(self.repo, ".git", "config")), before)
        self.assertEqual(sorted(os.listdir(self.base)),
                         ["config", "plans", "repo"])

    def test_check_drift_is_reported_with_status_one(self):
        with open(os.path.join(self.plans, "demo.md"), "w") as handle:
            handle.write(ROOT.format(cwd=self.repo, extra="").replace(
                "status: live", "status: sideways"))
        with contextlib.redirect_stdout(io.StringIO()):
            route_code, check_code, problems = planinit.finish(self.plans)
        self.assertEqual(check_code, 1)
        self.assertTrue(any("unknown status" in p for p in problems))

    def test_no_prepush_project_still_gets_a_land_test_key(self):
        # A `prepush=no` project has no git:pre-push check; the key is still
        # written, from the answer, so plaude-land has what it refuses without.
        with open(os.path.join(self.plans, "demo.md"), "w") as handle:
            handle.write(ROOT.format(cwd=self.repo, extra=""))
        planinit.apply_land_config(
            self.repo, {"test": "true", "target": "main", "remote": "origin"})
        self.assertEqual(planinit.land_config(self.repo)["test"], "true")


if __name__ == "__main__":
    unittest.main()

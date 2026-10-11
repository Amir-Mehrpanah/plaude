"""Tests for `plans round table`: the runnable rule, the `tests` signal, the
refusals, and the pinned JSON."""

import json
import os
import subprocess
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantree  # noqa: E402
import planround  # noqa: E402
import test_planrules as base  # noqa: E402

ROLES = ("roles:\n  - opener model=haiku effort=low agent=general-purpose\n"
         "  - impl model=sonnet agent=general-purpose\n"
         "  - ver agent=Explore\n  - rec agent=Plan effort=medium\n"
         "  - waiter agent=general-purpose\n")
STAGES = ("  - stage open opener\n  - stage implement impl\n"
          "  - stage verify ver\n  - stage record rec\n  - stage wait waiter\n")


class Table(base.Tree):

    def tree(self):
        return plantree.load(self.plans)[0]

    def table(self, *args):
        """`plans round table <args>` as a subprocess with an explicit stdin."""
        env = base.clean_environ()
        env.pop("PLANS_DIR", None)
        result = subprocess.run(
            [sys.executable, os.path.join(TOOLS, "plantree.py"), "round", "table",
             "--plans-dir", self.plans] + list(args),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=env)
        result.stdout = result.stdout.decode("utf-8")
        result.stderr = result.stderr.decode("utf-8")
        return result

    def parent(self, more_round="", status="live"):
        """The parent `p`: roles, all five stage bindings and a pre-push check, so
        its cwd has tests. `more_round` adds round items (`land` ...)."""
        self.script("bin/t")
        self.write("p", ROLES + "check:\n  - git:pre-push bin/t\nround:\n" + STAGES
                   + more_round + "status: " + status)

    def child(self, name, extra="", cwd=True):
        return self.write(name, "parent: p\nstatus: backlog\n" + extra, cwd=cwd)

    def other_dir(self):
        path = os.path.join(self.root, "other")
        os.makedirs(path, exist_ok=True)
        return path


def ids(plans):
    return [p["plan"] for p in plans]


class Runnable(Table):

    def test_every_branch(self):
        self.write("p", "")
        self.child("a", "order: 5")
        self.child("b", "order: 1")
        self.child("c", "status: live\norder: 9")
        self.child("d", "status: redo\norder: 2")
        self.child("e", "last_attempt: fail\norder: 3")
        self.child("f", "status: live\nlast_attempt: fail\norder: 4")
        self.child("g", "status: draft")
        for status in ("done", "trial", "stale"):
            self.child("s-" + status, "status: " + status)
        self.write("other", "status: backlog")
        tasks, held, drafts = planround.runnable(self.tree(), "p")
        self.assertEqual(ids(tasks), ["c", "b", "d", "a"])
        self.assertEqual(ids(held), ["e", "f"])
        self.assertEqual(ids(drafts), ["g"])

    def test_only_direct_children(self):
        self.write("p", "")
        self.child("a")
        self.write("grand", "parent: a\nstatus: backlog")
        self.assertEqual(ids(planround.runnable(self.tree(), "p")[0]), ["a"])

    def test_last_attempt_is_parsed(self):
        path = self.child("a", "last_attempt: fail")
        self.assertEqual(plantree.parse_frontmatter(path)["last_attempt"], "fail")


class Signal(Table):

    def test_tests_true_and_false(self):
        self.parent()
        other = self.other_dir()
        plans = self.tree()
        self.assertTrue(planround.has_tests(plans, self.project))
        self.assertFalse(planround.has_tests(plans, other))
        self.assertFalse(planround.has_tests(plans, ""))

    def test_done_plan_check_does_not_count(self):
        self.parent(status="done")
        self.assertFalse(planround.has_tests(self.tree(), self.project))


class Output(Table):

    def three(self):
        self.parent()
        self.child("a", "order: 1")
        self.child("b", "order: 2\nround:\n  - after a\n  - lock gpu")
        self.child("c", "order: 3\nround:\n  - landed a\n  - lock gpu\n  - lock gpu")

    def test_json_pinned(self):
        self.three()
        result = self.table("p", "--json")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        want = {
            "project": "t", "parents": ["p"], "batch": 3, "baseAgents": 10,
            "land": "plaude-land", "afterLand": "plaude-ff",
            "held": [], "drafts": [],
            "tasks": [
                {"id": "a", "cwd": self.project, "after": [], "landed": [],
                 "locks": [], "tests": True},
                {"id": "b", "cwd": self.project, "after": ["a"], "landed": [],
                 "locks": ["gpu"], "tests": True},
                {"id": "c", "cwd": self.project, "after": [], "landed": ["a"],
                 "locks": ["gpu"], "tests": True}],
            "stages": {
                "open": {"role": "opener", "agentType": "general-purpose",
                         "model": "haiku", "effort": "low"},
                "implement": {"role": "impl", "agentType": "general-purpose",
                              "model": "sonnet", "effort": None},
                "verify": {"role": "ver", "agentType": "Explore", "model": None,
                           "effort": None},
                "record": {"role": "rec", "agentType": "Plan", "model": None,
                           "effort": "medium"},
                "wait": {"role": "waiter", "agentType": "general-purpose",
                         "model": None, "effort": None}}}
        self.assertEqual(json.loads(result.stdout), want)
        self.assertEqual(result.stdout, json.dumps(want, sort_keys=True) + "\n")

    def test_text_states_the_count(self):
        self.three()
        result = self.table("p")
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], "round table: 3 task(s), base 10 agents (3N+1), "
                                   "record batch 3")
        self.assertEqual(lines[1], "  a  tests=yes  after=-  landed=-  locks=-")
        self.assertEqual(lines[2], "  b  tests=yes  after=a  landed=-  locks=gpu")

    def test_declared_land_commands_and_done_target(self):
        self.parent("  - land bin/t --x\n  - after_land bin/t\n")
        self.write("old", "parent: p\nstatus: done")
        self.child("a", "round:\n  - after old")
        result = self.table("p", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        body = json.loads(result.stdout)
        self.assertEqual((body["land"], body["afterLand"]), ("bin/t --x", "bin/t"))
        self.assertEqual(body["tasks"][0]["after"], ["old"])

    def test_held_and_drafts_listed_not_tasks(self):
        self.parent()
        self.child("a")
        self.child("h", "last_attempt: fail")
        self.child("d", "status: draft")
        body = json.loads(self.table("p", "--json").stdout)
        self.assertEqual([t["id"] for t in body["tasks"]], ["a"])
        self.assertEqual((body["held"], body["drafts"]), (["h"], ["d"]))
        self.assertEqual(body["baseAgents"], 4)
        text = self.table("p").stdout
        self.assertIn("held (last_attempt: fail): h", text)
        self.assertIn("drafts (not written yet): d", text)

    def test_two_parents(self):
        self.parent()
        self.write("q", "parent: p\nstatus: live")
        self.child("a")
        self.write("z", "parent: q\nstatus: backlog")
        body = json.loads(self.table("p", "q", "--json").stdout)
        self.assertEqual([t["id"] for t in body["tasks"]], ["q", "a", "z"])
        self.assertEqual(body["parents"], ["p", "q"])


class Batch(Table):

    def test_accepted_and_refused(self):
        self.parent()
        self.child("a")
        body = json.loads(self.table("p", "--json", "--batch", "7").stdout)
        self.assertEqual(body["batch"], 7)
        for bad in ("0", "-1", "x", "2.5", "", "+3"):
            result = self.table("p", "--batch", bad)
            self.assertEqual(result.returncode, 2, bad)
            self.assertIn("--batch must be a positive integer", result.stderr)
            self.assertEqual(result.stdout, "")
        self.assertEqual(self.table("p", "--batch").returncode, 2)


class Refusals(Table):

    def lines(self, *args):
        result = self.table(*args)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        return result.stderr.splitlines()

    def test_unknown_parent(self):
        self.parent()
        self.assertEqual(self.lines("nope"), ["round table: unknown parent: nope"])

    def test_no_parent(self):
        self.assertEqual(self.table().returncode, 2)

    def test_stage_unbound_unknown_role_no_agent(self):
        self.script("bin/t")
        self.write("p", "roles:\n  - impl agent=general-purpose\n  - bare\n"
                        "check:\n  - git:pre-push bin/t\n"
                        "round:\n  - stage open impl\n  - stage implement ghost\n"
                        "  - stage verify bare\n  - stage record impl")
        self.child("a")
        self.assertEqual(self.lines("p"), [
            "round table: stage implement on unknown role: ghost",
            "round table: stage verify role bare has no agent=",
            "round table: stage unbound: wait"])

    def test_dependency_outside_table(self):
        self.parent()
        self.write("x", "status: backlog")
        self.child("a", "round:\n  - after x\n  - landed missing")
        self.assertEqual(self.lines("p"), [
            "round table: a depends on x, which is neither in the table nor done",
            "round table: a depends on missing, which is neither in the table nor done"])

    def test_cycle(self):
        self.parent()
        self.child("a", "round:\n  - after b")
        self.child("b", "round:\n  - landed c")
        self.child("c", "round:\n  - after a")
        self.assertEqual(self.lines("p"), [
            "round table: dependency cycle: a -> b -> c -> a"])

    def test_no_tests_with_default_land(self):
        self.parent()
        self.child("a")
        self.child("b", cwd=self.other_dir())
        lines = self.lines("p")
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith(
            "round table: b has no git:pre-push check and the landing command is the "
            "default plaude-land, which refuses without plaude.land.test"))

    def test_no_tests_with_declared_land_is_fine(self):
        self.parent("  - land bin/t\n")
        self.child("b", cwd=self.other_dir())
        result = self.table("p", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(json.loads(result.stdout)["tasks"][0]["tests"])


if __name__ == "__main__":
    unittest.main()

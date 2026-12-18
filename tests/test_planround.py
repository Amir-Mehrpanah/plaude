"""Tests for the `round:` key: parsing and the drift lines `plans check` prints."""

import os
import sys
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantree  # noqa: E402
import planround  # noqa: E402
import test_planrules as base  # noqa: E402


class Round(base.Tree):

    def run_plans(self, *args, **kwargs):
        env = dict(kwargs.get("env") or {})
        env.setdefault("CLAUDE_CONFIG_DIR", os.path.join(self.root, "cfg"))
        kwargs["env"] = env
        return base.Tree.run_plans(self, *args, **kwargs)


class Parsing(Round):

    def test_parse_item(self):
        self.assertEqual(planround.parse_item("after x"), ("after", "x"))
        self.assertEqual(planround.parse_item("stage open  planner "),
                         ("stage", "open  planner"))
        self.assertEqual(planround.parse_item("lock"), ("lock", ""))

    def test_block_list_kept_in_order(self):
        path = self.write("a", "round:\n  - after b\n  - lock gpu")
        self.assertEqual(plantree.parse_frontmatter(path)["round"],
                         ["after b", "lock gpu"])

    def test_tree_without_round_parses_as_before(self):
        path = self.write("a", "note: n\nround_x:\n  - after b")
        fields = plantree.parse_frontmatter(path)
        self.assertEqual(fields, base.old_parse_frontmatter(path))
        self.assertNotIn("round", fields)

    def test_inline_round_is_reported_by_the_existing_line(self):
        self.write("a", "round: lock gpu")
        self.assertEqual(self.drift(), ["  rule key needs a block list: a.md -> round"])


class Drift(Round):

    def test_clean_tree(self):
        self.script("bin/land")
        self.write("a", "roles:\n  - impl\n  - ver\nround:\n  - after b\n"
                        "  - landed b\n  - lock gpu-1\n  - stage implement impl\n"
                        "  - stage verify ver\n  - land bin/land -x\n"
                        "  - after_land sh -c true")
        self.write("b", "status: done")
        self.assertEqual(self.drift(), ["plan tree is consistent"])

    def test_each_line(self):
        self.write("a", "roles:\n  - impl\nround:\n"
                        "  - frob x\n"
                        "  - lock\n"
                        "  - stage implement\n"
                        "  - stage record impl\n"
                        "  - after nowhere\n"
                        "  - landed a\n"
                        "  - lock Bad_Name\n"
                        "  - stage sweep impl\n"
                        "  - stage implement ghost\n"
                        "  - land nothing-here --x")
        self.assertEqual(self.drift(), [
            "  unknown round verb: a.md -> frob",
            "  round item without argument: a.md -> lock",
            "  round item without argument: a.md -> stage",
            "  unknown round stage: a.md -> record",
            "  round dependency on unknown plan: a.md -> nowhere",
            "  round dependency on itself: a.md",
            "  bad round lock name: a.md -> Bad_Name",
            "  unknown round stage: a.md -> sweep",
            "  round stage on unknown role: a.md -> implement ghost",
            "  round command not found: a.md -> nothing-here",
        ])

    def test_cycle_across_three_nodes(self):
        self.write("a", "round:\n  - after b")
        self.write("b", "round:\n  - landed c")
        self.write("c", "round:\n  - after a")
        self.assertEqual(self.drift(), ["  round dependency cycle: a -> b -> c -> a"])

    def test_chain_is_not_a_cycle(self):
        self.write("a", "round:\n  - after b\n  - after c")
        self.write("b", "round:\n  - after c")
        self.write("c", "status: done")
        self.assertEqual(self.drift(), ["plan tree is consistent"])

    def test_stage_bound_twice_and_slot_declared_twice(self):
        self.script("bin/land")
        self.write("a", "roles:\n  - impl\nround:\n  - stage implement impl\n"
                        "  - land bin/land")
        self.write("b", "status: done\nround:\n  - stage implement impl\n"
                        "  - land bin/land\n  - after_land bin/land")
        self.write("c", "round:\n  - after_land bin/land")
        self.assertEqual(self.drift(), [
            "  round stage bound twice: implement (a.md, b.md)",
            "  round after_land declared twice: (b.md, c.md)",
            "  round land declared twice: (a.md, b.md)",
        ])

    def test_other_project_is_separate(self):
        self.write("a", "roles:\n  - impl\nround:\n  - stage implement impl")
        path = self.write("b", "round:\n  - stage implement impl")
        with open(path) as handle:
            text = handle.read()
        with open(path, "w") as handle:
            handle.write(text.replace("project: t", "project: u"))
        self.assertEqual(self.drift(), [
            "  round stage on unknown role: b.md -> implement impl"])

    def test_relative_command_resolves_in_the_declaring_cwd(self):
        self.script("bin/land")
        self.write("a", "round:\n  - land bin/land\n  - after_land bin/missing")
        self.assertEqual(self.drift(), ["  round command not found: a.md -> bin/missing"])


if __name__ == "__main__":
    unittest.main()

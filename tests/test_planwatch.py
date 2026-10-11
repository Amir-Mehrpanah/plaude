"""Tests for the `watch:` list key: parsing, drift lines, the resolved kind
table, project resolution and the events-file path.

Each test builds a throwaway tree under `tempfile.mkdtemp()` (see `Tree` in
`test_planrules`) and runs `plantree.py check` as a subprocess under the
interpreter running the tests.
"""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantree  # noqa: E402
import planwatch  # noqa: E402
import test_planrules as base  # noqa: E402


class Watch(base.Tree):

    def tree(self):
        """The loaded plans of the scratch tree, as `plans` loads them."""
        plans, _progress, _unmarked = plantree.load(self.plans)
        return plans


class Parsing(Watch):

    def test_block_list_kept_in_order(self):
        path = self.write("a", "watch:\n  - wake LANDED\n  - quiet HOT\n  - gate Stop")
        self.assertEqual(plantree.parse_frontmatter(path)["watch"],
                         ["wake LANDED", "quiet HOT", "gate Stop"])

    def test_parse_item(self):
        self.assertEqual(planwatch.parse_item("wake  LANDED"), ("wake", "LANDED"))
        self.assertEqual(planwatch.parse_item("gate PreToolUse:Agent"),
                         ("gate", "PreToolUse:Agent"))
        self.assertEqual(planwatch.parse_item("wake"), ("wake", ""))
        self.assertEqual(planwatch.parse_item(""), ("", ""))

    def test_tree_without_watch_parses_as_before(self):
        path = self.write("a", "note: n\ntags:\n  - wake X")
        fields = plantree.parse_frontmatter(path)
        self.assertEqual(fields, base.old_parse_frontmatter(path))
        self.assertNotIn("watch", fields)

    def test_inline_watch_is_reported_by_the_existing_line(self):
        self.write("a", "watch: wake LANDED")
        self.assertEqual(self.drift(), ["  rule key needs a block list: a.md -> watch"])


class Drift(Watch):

    def test_clean_tree(self):
        self.script("g.sh")
        self.write("a", "check:\n  - manual ./g.sh\nwatch:\n  - wake LANDED\n"
                        "  - quiet HOT_2\n  - gate manual")
        self.assertEqual(self.drift(), ["plan tree is consistent"])

    def test_every_line(self):
        self.write("a", "watch:\n  - frob X\n  - wake\n  - quiet lower\n"
                        "  - gate nonsense\n  - gate Stop")
        self.write("b", "watch:\n  - wake BOTH\n  - quiet BOTH")
        self.assertEqual(self.drift(), [
            "  unknown watch verb: a.md -> frob",
            "  watch item without argument: a.md -> wake",
            "  bad event kind: a.md -> lower",
            "  unknown watch gate event: a.md -> nonsense",
            "  watch gate event has no check: Stop",
            "  watch kind both wake and quiet: BOTH (b.md, b.md)",
        ])

    def test_both_names_the_two_files(self):
        self.write("a", "watch:\n  - wake K")
        self.write("b", "watch:\n  - quiet K")
        self.assertEqual(self.drift(),
                         ["  watch kind both wake and quiet: K (a.md, b.md)"])

    def test_gate_event_checked_at_any_status(self):
        self.script("g.sh")
        self.write("a", "watch:\n  - gate Stop")
        path = self.write("b", "check:\n  - Stop ./g.sh")
        text = open(path).read().replace("status: live", "status: done")
        open(path, "w").write(text)
        self.assertEqual(self.drift(), ["plan tree is consistent"])

    def test_missing_check_reported_once_per_event(self):
        self.write("a", "watch:\n  - gate Stop\n  - gate Stop")
        self.assertEqual(self.drift(), ["  watch gate event has no check: Stop"])


class Kinds(Watch):

    def test_builtin_defaults(self):
        self.write("a", "watch:\n  - gate manual")
        self.assertEqual(planwatch.kinds(self.tree()), {
            "GATE_CHANGE": True, "MAIN_MOVED": True,
            "WATCH_START": False, "WATCH_STOP": False})

    def test_declarations_and_overrides(self):
        self.write("a", "watch:\n  - wake LANDED\n  - quiet MAIN_MOVED\n  - bogus X")
        self.write("b", "watch:\n  - quiet COOL\n  - wake WATCH_STOP\n  - wake bad")
        table = planwatch.kinds(self.tree())
        self.assertTrue(table["LANDED"])
        self.assertFalse(table["COOL"])
        self.assertFalse(table["MAIN_MOVED"])
        self.assertTrue(table["WATCH_STOP"])
        self.assertNotIn("bad", table)
        self.assertNotIn("X", table)

    def test_declared_on_a_finished_node_still_counts(self):
        path = self.write("a", "watch:\n  - wake LANDED")
        text = open(path).read().replace("status: live", "status: done")
        open(path, "w").write(text)
        self.assertTrue(planwatch.kinds(self.tree())["LANDED"])

    def test_gate_events_in_tree_order_deduplicated(self):
        self.write("a", "order: 2\nwatch:\n  - gate Stop\n  - gate manual")
        self.write("b", "order: 1\nwatch:\n  - gate manual\n  - gate nope\n"
                        "  - gate PreToolUse:Agent")
        self.assertEqual(planwatch.gate_events(self.tree()),
                         ["manual", "PreToolUse:Agent", "Stop"])


class Project(Watch):

    def test_named_wins(self):
        self.write("a", "")
        self.assertEqual(planwatch.project_of(self.tree(), "other"), "other")

    def test_the_one_shared_project(self):
        self.write("a", "")
        self.write("b", "")
        self.assertEqual(planwatch.project_of(self.tree(), None), "t")

    def test_several_projects_is_none(self):
        self.write("a", "")
        path = self.write("b", "")
        text = open(path).read().replace("project: t", "project: u")
        open(path, "w").write(text)
        self.assertIsNone(planwatch.project_of(self.tree(), None))

    def test_no_plans_is_none(self):
        self.assertIsNone(planwatch.project_of({}, None))

    def test_events_path_whole_tree(self):
        os.makedirs(os.path.join(self.plans, "t"))
        self.assertEqual(planwatch.events_path(self.plans, "t"),
                         os.path.join(self.plans, "t", ".plaude", "events"))

    def test_events_path_fenced_tree(self):
        fenced = os.path.join(self.plans, "t")
        os.makedirs(fenced)
        self.assertEqual(planwatch.events_path(fenced, "t"),
                         os.path.join(fenced, ".plaude", "events"))

    def test_events_path_flat_tree(self):
        self.assertEqual(planwatch.events_path(self.plans, "t"),
                         os.path.join(self.plans, ".plaude", "events"))


if __name__ == "__main__":
    unittest.main()

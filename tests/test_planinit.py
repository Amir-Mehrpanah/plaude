"""Tests for planinit.py, the pure core of `plans init`.

Run from anywhere:

    python3 -m unittest discover -s ~/.claude/tools/tests
"""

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

TEMPLATE = os.path.join(TOOLS, "templates", "orchestrate-rules.md")
SIDECAR = os.path.join(TOOLS, "templates", "orchestrate-init.json")

ROOT = """---
plan: demo
project: demo
status: live
order: 1
title: Demo: a root with 'quotes'
cwd: {cwd}
check:
  - git:pre-push tests/run.sh
note: kept
---

# Demo

body: untouched
  - not an item
"""


def entry(kind, name="x"):
    return {"name": name, "type": kind, "question": "q"}


class Types(unittest.TestCase):

    def test_int_range_and_numerals(self):
        e = entry("int:1:100")
        for ok in (1, 100, 80, "80"):
            self.assertIsNone(planinit.validate_answer(e, ok), ok)
        for bad in (0, 101, "x", "8.5", None, True, [1]):
            self.assertTrue(planinit.validate_answer(e, bad), bad)

    def test_model_is_a_word(self):
        e = entry("model")
        for ok in ("sonnet", "claude-opus-4-5", "sonnet[1m]"):
            self.assertIsNone(planinit.validate_answer(e, ok), ok)
        for bad in ("", "two words", "-x", 3, None):
            self.assertTrue(planinit.validate_answer(e, bad), bad)

    def test_command_first_word_must_resolve(self):
        e = entry("command")
        self.assertIsNone(planinit.validate_answer(e, "true --flag"))
        self.assertIn("does not resolve",
                      planinit.validate_answer(e, "no-such-tool-xyz run"))
        self.assertTrue(planinit.validate_answer(e, "  "))
        self.assertTrue(planinit.validate_answer(e, ["true"]))

    def test_command_relative_path_resolves_against_cwd(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        script = os.path.join(root, "run.sh")
        with open(script, "w") as handle:
            handle.write("#!/bin/sh\n")
        e = entry("command")
        self.assertTrue(planinit.validate_answer(e, "./run.sh", root))
        os.chmod(script, 0o755)
        self.assertIsNone(planinit.validate_answer(e, "./run.sh", root))

    def test_kinds_and_commands_are_lists(self):
        kinds, commands = entry("kinds"), entry("commands")
        self.assertIsNone(planinit.validate_answer(kinds, []))
        self.assertIsNone(planinit.validate_answer(kinds, ["CI_FAIL", "A1"]))
        self.assertTrue(planinit.validate_answer(kinds, ["ci_fail"]))
        self.assertTrue(planinit.validate_answer(kinds, "CI_FAIL"))
        self.assertIsNone(planinit.validate_answer(commands, []))
        self.assertIsNone(planinit.validate_answer(commands, ["true", "false x"]))
        self.assertTrue(planinit.validate_answer(commands, ["true", "no-such-tool-xyz"]))
        self.assertTrue(planinit.validate_answer(commands, [""]))

    def test_yesno(self):
        e = entry("yesno")
        self.assertIsNone(planinit.validate_answer(e, "yes"))
        self.assertIsNone(planinit.validate_answer(e, "no"))
        for bad in ("y", True, None, ""):
            self.assertTrue(planinit.validate_answer(e, bad), bad)

    def test_unknown_type_is_a_problem(self):
        self.assertIn("unknown type", planinit.validate_answer(entry("blob"), 1))

    def test_word(self):
        word = entry("word")
        self.assertIsNone(planinit.validate_answer(word, "main"))
        for bad in ("a b", "", " ", 3):
            self.assertIn("not a valid word", planinit.validate_answer(word, bad))


class Load(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)

    def write(self, entries, template=TEMPLATE):
        path = os.path.join(self.root, "side.json")
        with open(path, "w") as handle:
            json.dump(entries, handle)
        return path

    def test_the_shipped_pair_loads(self):
        spec = planinit.load(TEMPLATE, SIDECAR)
        self.assertEqual(sorted(spec["fields"]), sorted(plantree.LIST_KEYS))
        self.assertTrue(spec["fields"]["check"])

    def test_disagreements_are_refused(self):
        with open(SIDECAR) as handle:
            good = json.load(handle)
        cases = {
            "without a sidecar entry": [e for e in good if e.get("name") != "quota_max"],
            "nothing uses": good + [entry("yesno", "orphan")],
            "unknown type": [dict(good[0], type="blob")] + good[1:],
            "repeated": good + [good[0]],
            "suggest of": [dict(e, suggest=500) if e.get("name") == "quota_max" else e
                           for e in good],
        }
        for needle, entries in cases.items():
            with self.assertRaises(planinit.InitError, msg=needle) as caught:
                planinit.load(TEMPLATE, self.write(entries))
            self.assertIn(needle.split()[0] if needle != "without a sidecar entry" else "placeholder", str(caught.exception), needle)


def config_entry(**fields):
    base = {"name": "land_x", "type": "word", "question": "q", "config": "plaude.land.x"}
    base.update(fields)
    return base


class ConfigEntries(unittest.TestCase):
    """The sidecar's `config:` and `allow:` entry kinds (step 4's fix: the suggested
    defaults of `plaude.land.*` are data)."""

    def spec(self, *extra):
        spec = planinit.load(TEMPLATE, SIDECAR)
        spec["entries"] = list(spec["entries"]) + list(extra)
        return spec

    def test_a_config_entry_needs_no_placeholder_and_no_lines(self):
        self.assertEqual(planinit.spec_problems(self.spec(config_entry())), [])

    def test_the_shipped_config_entries_carry_the_suggestions(self):
        got = dict((e["config"], e.get("suggest"))
                   for e in planinit.land_entries(planinit.load(TEMPLATE, SIDECAR)))
        self.assertEqual(got, {"plaude.land.test": None, "plaude.land.target": "main",
                               "plaude.land.remote": "origin"})
        self.assertFalse(hasattr(planinit, "LAND_SUGGEST"))

    def test_malformed_config_entries_are_refused(self):
        cases = {
            "plaude.land.<key>": config_entry(config="core.editor"),
            "plaude.land.<key> ": config_entry(config=3),
            "command or word": config_entry(type="yesno"),
            "no lines": config_entry(lines=[{"key": "watch", "line": "wake A"}]),
            "without question": config_entry(question=""),
            "suggest of": config_entry(suggest="two words"),
        }
        for needle, bad in cases.items():
            problems = planinit.spec_problems(self.spec(bad))
            self.assertTrue(any(needle.strip() in p for p in problems), (needle, problems))
        twice = self.spec(config_entry(), config_entry(name="land_y"))
        self.assertTrue(any("config key repeated" in p
                            for p in planinit.spec_problems(twice)))

    def test_malformed_allow_entries_are_refused(self):
        for bad in ({"allow": ""}, {"allow": 3}, {"allow": "Workflow", "name": "x"}):
            self.assertTrue(planinit.spec_problems(self.spec(bad)), bad)
        self.assertEqual(planinit.spec_problems(self.spec({"allow": "Bash(x:*)"})), [])

    def test_render_ignores_config_and_allow_entries(self):
        spec = self.spec(config_entry(), {"allow": "Workflow"})
        out = planinit.render(spec, {"prepush": "no", "test_cmd": "true"})
        self.assertTrue(out["check"])
        with self.assertRaises(planinit.InitError):
            planinit.render(spec, {"prepush": "no", "test_cmd": "true", "land_x": "a"})


class Render(unittest.TestCase):

    def setUp(self):
        self.spec = planinit.load(TEMPLATE, SIDECAR)

    def render(self, **answers):
        base = {"prepush": "no", "test_cmd": "true"}
        base.update(answers)
        return planinit.render(self.spec, base)

    def test_defaults_come_from_the_sidecar(self):
        got = self.render()
        text = "\n".join(got["check"])
        suggest = {e["name"]: e["suggest"] for e in self.spec["entries"]
                   if "suggest" in e}
        self.assertIn("--max {}".format(suggest["quota_max"]), text)
        self.assertIn("--for {}".format(suggest["hold_secs"]), text)
        self.assertNotIn("{", text)

    def test_overrides_win_and_numerals_are_accepted(self):
        got = self.render(quota_max="55", hold_secs=30, implementer_model="haiku")
        self.assertIn("--max 55", "\n".join(got["check"]))
        self.assertIn("--for 30", "\n".join(got["check"]))
        self.assertTrue([r for r in got["roles"] if "model=haiku" in r])

    def test_unanswered_without_suggest_is_a_refusal_naming_it(self):
        with self.assertRaises(planinit.InitError) as caught:
            planinit.render(self.spec, {"prepush": "no"})
        self.assertIn("test_cmd", str(caught.exception))
        with self.assertRaises(planinit.InitError) as caught:
            planinit.render(self.spec, {"test_cmd": "true"})
        self.assertIn("prepush", str(caught.exception))

    def test_invalid_and_unknown_answers_are_refused(self):
        with self.assertRaises(planinit.InitError) as caught:
            self.render(quota_max=500, wake=["lower"])
        self.assertIn("quota_max", str(caught.exception))
        self.assertIn("wake", str(caught.exception))
        with self.assertRaises(planinit.InitError):
            self.render(nonsense="x")

    def test_repeatable_lines_with_zero_one_and_two_items(self):
        base = len(self.render()["check"])
        self.assertEqual(self.render(gate=[])["check"].__len__(), base)
        one = self.render(gate=["true"])["check"]
        self.assertEqual(len(one), base + 2)
        two = self.render(gate=["true", "false"])["check"]
        self.assertEqual(len(two), base + 4)
        self.assertEqual([c.rsplit(" -- ", 1)[1] for c in two[base:]],
                         ["true", "false", "true", "false"])
        watch = self.render(wake=["A_B"], quiet=["C", "D"])["watch"]
        self.assertEqual(watch[-3:], ["wake A_B", "quiet C", "quiet D"])

    def test_prepush_yes_is_one_item_no_is_none(self):
        yes = self.render(prepush="yes", test_cmd="true -x")["check"]
        self.assertEqual([c for c in yes if c.startswith("git:pre-push")],
                         ["git:pre-push true -x"])
        no = self.render(prepush="no")["check"]
        self.assertEqual([c for c in no if c.startswith("git:pre-push")], [])

    def test_a_value_holding_braces_is_not_a_placeholder(self):
        got = self.render(gate=["true {x}"])  # a command that resolves: "true"
        self.assertTrue([c for c in got["check"] if c.endswith("-- true {x}")])

    def test_the_template_is_not_mutated(self):
        before = json.dumps(self.spec["fields"], sort_keys=True)
        self.render(gate=["true"])
        self.assertEqual(json.dumps(self.spec["fields"], sort_keys=True), before)


class Roots(unittest.TestCase):

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.base)
        self.cwd = os.path.join(self.base, "repo")
        os.makedirs(self.cwd)
        self.link = os.path.join(self.base, "link")
        os.symlink(self.cwd, self.link)
        self.plans = os.path.join(self.base, "plans")
        os.makedirs(self.plans)

    def node(self, name, project="p", cwd=None, parent=None):
        head = ["plan: " + name, "project: " + project, "status: live", "order: 1",
                "title: " + name]
        if cwd is not None:
            head.append("cwd: " + cwd)
        if parent:
            head.append("parent: " + parent)
        with open(os.path.join(self.plans, name + ".md"), "w") as handle:
            handle.write("---\n" + "\n".join(head) + "\n---\n\n# x\n")

    def ids(self, project="p", cwd=None):
        plans, _p, _u = plantree.load(self.plans)
        return [r["plan"] for r in planinit.roots_for(plans, project, cwd or self.cwd)]

    def test_one_matching_root_through_a_symlink(self):
        self.node("a", cwd=self.link)
        self.node("b", cwd=os.path.join(self.base, "elsewhere"))
        self.assertEqual(self.ids(), ["a"])

    def test_three_matching_roots(self):
        for name in ("a", "b", "c"):
            self.node(name, cwd=self.cwd)
        self.assertEqual(sorted(self.ids()), ["a", "b", "c"])

    def test_no_cwd_other_project_relative_and_children_are_never_offered(self):
        self.node("a")
        self.node("b", project="q", cwd=self.cwd)
        self.node("c", cwd=".")
        self.node("d", cwd=self.cwd)
        self.node("e", cwd=self.cwd, parent="d")
        self.assertEqual(self.ids(), ["d"])

    def test_tilde_is_expanded(self):
        old = os.environ.get("HOME")
        os.environ["HOME"] = self.base
        self.addCleanup(lambda: os.environ.__setitem__("HOME", old)
                        if old is not None else os.environ.pop("HOME", None))
        self.node("a", cwd="~/repo")
        self.assertEqual(self.ids(), ["a"])


class Merge(unittest.TestCase):

    def setUp(self):
        self.spec = planinit.load(TEMPLATE, SIDECAR)
        self.lines = planinit.render(self.spec, {"prepush": "no", "test_cmd": "true"})
        self.text = ROOT.format(cwd="/tmp/x")

    def merge(self, text=None, lines=None):
        return planinit.merge(self.text if text is None else text,
                              self.lines if lines is None else lines)

    def parsed(self, text):
        base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, base)
        path = os.path.join(base, "n.md")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        return plantree.parse_frontmatter(path)

    def test_adds_every_line_and_every_other_byte_survives(self):
        new, added, skipped, conflicts = self.merge()
        fields = self.parsed(new)
        for key in plantree.LIST_KEYS:
            for line in self.lines[key]:
                self.assertIn(line, fields[key])
        self.assertEqual(conflicts, [])
        self.assertEqual(skipped, [])
        self.assertEqual(len(added), sum(len(v) for v in self.lines.values()))
        # every original line survives, in order, as a subsequence
        rest = iter(new.splitlines(True))
        for line in self.text.splitlines(True):
            self.assertTrue(any(line == got for got in rest), repr(line))
        self.assertTrue(new.endswith("body: untouched\n  - not an item\n"))
        self.assertIn("git:pre-push tests/run.sh", self.parsed(new)["check"])

    def test_existing_items_stay_first_and_new_ones_follow_in_order(self):
        new = self.merge()[0]
        check = self.parsed(new)["check"]
        self.assertEqual(check[0], "git:pre-push tests/run.sh")
        self.assertEqual(check[1:], self.lines["check"])

    def test_a_second_identical_run_adds_nothing(self):
        first = self.merge()[0]
        second, added, skipped, conflicts = self.merge(first)
        self.assertEqual(second, first)
        self.assertEqual((added, conflicts), ([], []))
        self.assertEqual(len(skipped), sum(len(v) for v in self.lines.values()))

    def test_a_line_repeated_in_the_rendered_set_is_added_once(self):
        lines = {"watch": ["wake A", "wake A"]}
        new, added, skipped, _c = self.merge(lines=lines)
        self.assertEqual(self.parsed(new)["watch"], ["wake A"])
        self.assertEqual(len(added), 1)

    def test_new_key_goes_before_the_fence_and_keys_in_place_are_extended(self):
        new = self.merge(lines={"watch": ["wake A"], "check": ["Stop true"]})[0]
        lines = new.splitlines()
        self.assertEqual(lines[lines.index("note: kept") + 1:lines.index("note: kept") + 3],
                         ["watch:", "  - 'wake A'"])
        self.assertEqual(lines[lines.index("  - git:pre-push tests/run.sh") + 1],
                         "  - 'Stop true'")

    def test_indent_of_existing_items_is_kept(self):
        text = self.text.replace("  - git:pre-push", "    - git:pre-push")
        new = self.merge(text, {"check": ["Stop true"]})[0]
        self.assertIn("\n    - 'Stop true'\n", new)

    def test_crlf_files_stay_crlf(self):
        text = self.text.replace("\n", "\r\n")
        new = self.merge(text)[0]
        self.assertNotIn("\n", new.replace("\r\n", ""))
        self.assertEqual(self.parsed(new)["watch"], self.lines["watch"])

    def test_conflict_check_same_probe_other_threshold(self):
        first = self.merge()[0]
        lines = planinit.render(self.spec, {"prepush": "no", "test_cmd": "true",
                                            "quota_max": 90})
        new, added, _s, conflicts = self.merge(first, lines)
        kinds = [c for c in conflicts if "plans probe quota --max" in c[1]]
        self.assertEqual(len(kinds), 2)
        self.assertIn("--max 80", kinds[0][2])
        self.assertEqual(new, first)
        self.assertEqual(added, [])

    def test_a_second_pre_push_with_another_command_is_a_conflict(self):
        lines = {"check": ["git:pre-push make test"]}
        new, added, _s, conflicts = self.merge(lines=lines)
        self.assertEqual(conflicts, [("check", "git:pre-push make test",
                                      "git:pre-push tests/run.sh")])
        self.assertEqual((new, added), (self.text, []))
        again = {"check": ["git:pre-push tests/run.sh"]}
        _n, added, skipped, conflicts = self.merge(lines=again)
        self.assertEqual((added, conflicts), ([], []))
        self.assertEqual(len(skipped), 1)

    def test_conflict_role_redeclared_with_other_fields(self):
        first = self.merge()[0]
        lines = planinit.render(self.spec, {"prepush": "no", "test_cmd": "true",
                                            "implementer_model": "haiku"})
        new, added, _s, conflicts = self.merge(first, lines)
        self.assertEqual([c[0] for c in conflicts], ["roles"])
        self.assertTrue(conflicts[0][1].startswith("implementer"))
        self.assertEqual(new, first)

    def test_conflict_round_stage_rebound(self):
        text = self.text.replace("note: kept", "note: kept\nround:\n  - stage implement coder")
        new, added, _s, conflicts = self.merge(text, {"round": [
            "stage implement implementer", "stage verify verifier"]})
        self.assertEqual([c[1] for c in conflicts], ["stage implement implementer"])
        self.assertEqual(conflicts[0][2], "stage implement coder")
        self.assertEqual(added, [("round", "stage verify verifier")])
        self.assertNotIn("stage implement implementer", new)

    def test_conflict_round_land_slot(self):
        text = self.text.replace("note: kept", "note: kept\nround:\n  - land mine")
        _n, _a, _s, conflicts = self.merge(text, {"round": ["land theirs"]})
        self.assertEqual(len(conflicts), 1)

    def test_conflict_watch_kind_both_ways(self):
        text = self.text.replace("note: kept", "note: kept\nwatch:\n  - quiet LAND_FAIL")
        _n, _a, _s, conflicts = self.merge(text, {"watch": ["wake LAND_FAIL"]})
        self.assertEqual(conflicts, [("watch", "wake LAND_FAIL", "quiet LAND_FAIL")])

    def test_conflict_prose_only_same_reason_other_rule(self):
        text = self.text.replace("note: kept", "note: kept\nprose_only:\n  - why -- one")
        _n, _a, _s, conflicts = self.merge(text, {"prose_only": ["why -- two"]})
        self.assertEqual(len(conflicts), 1)

    def test_conflict_inline_value_is_reported_and_not_written(self):
        text = self.text.replace("note: kept", "note: kept\nwatch: wake X")
        new, added, _s, conflicts = self.merge(text, {"watch": ["wake A"],
                                                      "check": ["Stop true"]})
        self.assertEqual([c[0] for c in conflicts], ["watch"])
        self.assertIn("watch: wake X\n", new)
        self.assertNotIn("wake A", new)
        self.assertEqual(added, [("check", "Stop true")])

    def test_different_check_on_the_same_event_is_not_a_conflict(self):
        new, added, _s, conflicts = self.merge(lines={"check": [
            "PreToolUse:Agent plans probe spawn",
            "PreToolUse:Agent plans probe ignored .claude/worktrees"]})
        self.assertEqual(conflicts, [])
        self.assertEqual(len(added), 2)

    def test_quoting_of_colon_space_and_apostrophe(self):
        item = "PreToolUse:Bash echo 'a: b' # it's"
        new = self.merge(lines={"check": [item]})[0]
        self.assertIn("  - 'PreToolUse:Bash echo ''a: b'' # it''s'\n", new)
        self.assertEqual(self.parsed(new)["check"][-1], item)
        again = self.merge(new, {"check": [item]})
        self.assertEqual((again[0], again[1]), (new, []))

    def test_no_frontmatter_is_refused(self):
        for text in ("", "# plain\n", "---\nplan: a\n"):
            with self.assertRaises(planinit.InitError):
                planinit.merge(text, {"check": ["Stop true"]})

    def test_the_body_may_hold_fences_and_keys_without_effect(self):
        text = self.text + "\n---\ncheck:\n  - 'x'\n"
        new = self.merge(text, {"check": ["Stop true"]})[0]
        self.assertTrue(new.endswith("\n---\ncheck:\n  - 'x'\n"))

    def test_diff_is_unified_and_empty_when_equal(self):
        new = self.merge()[0]
        out = planinit.diff(self.text, new, "demo.md")
        self.assertTrue(out.startswith("--- a/demo.md\n+++ b/demo.md\n"))
        self.assertIn("+  - 'PreToolUse:Agent", out)
        self.assertEqual(planinit.diff(new, new), "")

    def test_nothing_is_written_to_disk(self):
        base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, base)
        before = os.listdir(base)
        self.merge()
        self.assertEqual(os.listdir(base), before)


class MergedRootChecks(unittest.TestCase):
    """The merged root, in a temp tree, is what `plans check` accepts."""

    def test_merged_root_has_only_expected_drift(self):
        base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, base)
        plans, project = os.path.join(base, "plans"), os.path.join(base, "project")
        config = os.path.join(base, "config")
        os.makedirs(plans)
        os.makedirs(project)
        os.makedirs(os.path.join(config, "agents"))
        shutil.copy(os.path.join(TOOLS, "agents", "planner.md"),
                    os.path.join(config, "agents", "planner.md"))
        with open(os.path.join(plans, "demo.md"), "w") as handle:
            handle.write(ROOT.format(cwd=project).replace(
                "  - git:pre-push tests/run.sh\n", ""))
        spec = planinit.load(TEMPLATE, SIDECAR)
        lines = planinit.render(spec, {"prepush": "yes", "test_cmd": "true",
                                       "gate": ["true"], "wake": ["CI_FAIL"]})
        path = os.path.join(plans, "demo.md")
        with open(path, encoding="utf-8") as handle:
            old = handle.read()
        new, _a, _s, conflicts = planinit.merge(old, lines)
        self.assertEqual(conflicts, [])
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(new)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("GIT_") and k != "PLANS_DIR"}
        env["CLAUDE_CONFIG_DIR"] = config
        result = subprocess.run(
            [sys.executable, os.path.join(TOOLS, "plantree.py"), "check",
             "--plans-dir", plans],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env, universal_newlines=True)
        bad = [l for l in result.stdout.splitlines()
               if l.strip() and "unrouted check:" not in l]
        self.assertEqual(bad, [], result.stdout)


if __name__ == "__main__":
    unittest.main()

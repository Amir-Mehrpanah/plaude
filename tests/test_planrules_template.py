"""Tests for templates/orchestrate-rules.md, the default orchestration rules.

Run from anywhere:

    python3 -m unittest discover -s ~/.claude/tools/tests
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import planprobes  # noqa: E402
import plantree  # noqa: E402

TEMPLATE = os.path.join(TOOLS, "templates", "orchestrate-rules.md")
SIDECAR = os.path.join(TOOLS, "templates", "orchestrate-init.json")
KEYS = ("check", "watch", "prose_only", "roles", "round")
PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


def fill(text, **values):
    """`text` with each `{name}` replaced from `values`; the suggested answers
    from the sidecar fill whatever `values` leaves out."""
    merged = {e["name"]: e["suggest"] for e in sidecar() if "suggest" in e}
    merged.update(values)
    for name, value in merged.items():
        if isinstance(value, (str, int)):
            text = text.replace("{" + name + "}", str(value))
    return text


def sidecar():
    with open(SIDECAR, encoding="utf-8") as handle:
        return json.load(handle)


def type_problem(kind, value):
    """A test-side stand-in for the engine's validation (step 2 owns the real
    one): a problem string, or None."""
    if kind.startswith("int:"):
        _word, low, high = kind.split(":")
        ok = isinstance(value, int) and int(low) <= value <= int(high)
    elif kind == "model":
        ok = isinstance(value, str) and re.match(r"^[A-Za-z0-9][A-Za-z0-9._\[\]-]*$", value)
    elif kind == "command":
        ok = isinstance(value, str) and value.split()
    elif kind in ("kinds", "commands"):
        ok = isinstance(value, list) and all(
            isinstance(v, str) and (re.match(r"^[A-Z][A-Z0-9_]*$", v) if kind == "kinds"
                                    else v.split()) for v in value)
    else:
        ok = kind == "yesno" and value in ("yes", "no")
    return None if ok else "{} is not a {}".format(value, kind)


def quote(item):
    return "'" + item.replace("'", "''") + "'"


def render(answers):
    """The template's lists with the suggested answers filled in, `answers`
    overriding, and each list answer's repeatable lines added."""
    entries = sidecar()
    values = {e["name"]: e["suggest"] for e in entries if "suggest" in e}
    values.update(answers)
    fields = plantree.parse_frontmatter(TEMPLATE)
    out = {k: [fill(v, **values) for v in fields.get(k, [])] for k in KEYS}
    for entry in entries:
        for line in entry.get("lines", []):
            if entry["type"] == "yesno":
                items = [None] if values[entry["name"]] == "yes" else []
            else:
                items = values[entry["name"]]
            for item in items:
                text = line["line"]
                if item is not None:
                    text = text.replace("{" + entry["name"] + "}", item)
                out[line["key"]].append(fill(text, **values))
    return out


class Template(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.plans = os.path.join(self.root, "plans")
        self.project = os.path.join(self.root, "project")
        os.makedirs(self.plans)
        os.makedirs(self.project)

    def raw(self):
        with open(TEMPLATE, encoding="utf-8") as handle:
            return handle.read()

    def fields(self):
        return plantree.parse_frontmatter(TEMPLATE)

    def test_every_placeholder_has_a_sidecar_entry_and_every_entry_is_used(self):
        entries = sidecar()
        names = [e["name"] for e in entries]
        self.assertEqual(len(names), len(set(names)))
        found = set(PLACEHOLDER.findall(self.raw()))
        for entry in entries:
            for line in entry.get("lines", []):
                found.update(PLACEHOLDER.findall(line["line"]))
        self.assertEqual(found - set(names), set())
        for entry in entries:
            for field in ("name", "question", "type"):
                self.assertTrue(entry.get(field), entry)
            self.assertTrue(entry["name"] in found or entry.get("lines"), entry)

    def test_every_suggest_passes_its_own_type(self):
        for entry in sidecar():
            if "suggest" in entry:
                self.assertIsNone(type_problem(entry["type"], entry["suggest"]), entry)
        suggested = {e["name"] for e in sidecar() if "suggest" in e}
        self.assertNotIn("test_cmd", suggested)
        self.assertNotIn("prepush", suggested)
        self.assertTrue({"quota_max", "hold_secs"} <= suggested)

    def test_no_prepush_line_is_fixed_in_the_template(self):
        for key in KEYS:
            for item in self.fields().get(key, []):
                self.assertNotIn("pre-push", item)

    def test_prepush_decides_the_one_pre_push_line(self):
        no = render({"prepush": "no", "test_cmd": "true"})
        self.assertEqual([c for c in no["check"] if "git:pre-push" in c], [])
        yes = render({"prepush": "yes", "test_cmd": "true"})
        self.assertEqual([c for c in yes["check"] if "git:pre-push" in c],
                         ["git:pre-push true"])

    def test_repeatable_lines_expand_per_item(self):
        got = render({"prepush": "no", "gate": ["heat-probe", "disk-probe"],
                      "wake": ["CI_FAIL"], "quiet": ["A", "B"]})
        self.assertEqual(len([c for c in got["check"] if "heat-probe" in c]), 2)
        self.assertEqual(len([c for c in got["check"] if "disk-probe" in c]), 2)
        self.assertIn("wake CI_FAIL", got["watch"])
        self.assertEqual(got["watch"][-2:], ["quiet A", "quiet B"])

    def test_suggested_roles_and_stages_come_from_the_template(self):
        got = render({"prepush": "no"})
        self.assertEqual(got["round"], ["stage implement implementer",
                                        "stage verify verifier"])
        self.assertEqual(len(got["roles"]), 3)
        self.assertFalse([r for r in got["roles"] if r.startswith("helper")])

    def test_no_selfmatch_and_strict_scope_everywhere(self):
        self.assertNotIn("selfmatch", self.raw())
        scopes = [c for c in self.fields()["check"] if " plans probe scope" in c]
        self.assertEqual(len(scopes), 4)
        for item in scopes:
            self.assertTrue(item.endswith("scope --strict"), item)

    def test_ignored_worktrees_on_both_spawn_events(self):
        checks = self.fields()["check"]
        for event in ("PreToolUse:Agent", "PreToolUse:Workflow"):
            self.assertIn(event + " plans probe ignored .claude/worktrees", checks)

    def test_watch_samples_both_spawn_gates_and_wakes_on_land_fail(self):
        self.assertEqual(self.fields()["watch"],
                         ["gate PreToolUse:Agent", "gate PreToolUse:Workflow",
                          "wake LAND_FAIL", "quiet LANDED"])

    def test_workflow_start_runs_the_round_lint_hook(self):
        self.assertIn("PreToolUse:Workflow plans round lint --hook",
                      self.fields()["check"])

    def test_every_prose_only_item_gives_its_reason(self):
        items = self.fields()["prose_only"]
        self.assertEqual(len(items), 6)
        for item in items:
            self.assertIn(" -- ", item)

    def test_every_named_probe_exists(self):
        names = set()
        for item in self.fields()["check"]:
            names.update(re.findall(r"plans probe (\w+)", item))
        self.assertTrue(names)
        for name in names:
            self.assertIn(name, planprobes.PROBES)

    def project_tree(self, prepush):
        """A temp plans dir whose one node carries the rendered lines, plus a
        child task and a temp config dir holding the planner agent; returns the
        env for the plans subprocess."""
        got = render({"prepush": prepush, "test_cmd": "true",
                      "gate": ["true"], "wake": ["CI_FAIL"]})
        config = os.path.join(self.root, "config")
        os.makedirs(os.path.join(config, "agents"))
        shutil.copy(os.path.join(TOOLS, "agents", "planner.md"),
                    os.path.join(config, "agents", "planner.md"))
        head = ["plan: demo", "project: demo", "status: live", "order: 1",
                "title: Demo", "cwd: " + self.project]
        for key in KEYS:
            head.append(key + ":")
            head.extend("  - " + quote(v) for v in got[key])
        with open(os.path.join(self.plans, "demo.md"), "w", encoding="utf-8") as h:
            h.write("---\n" + "\n".join(head) + "\n---\n\n# Demo\n")
        with open(os.path.join(self.plans, "demo-task.md"), "w", encoding="utf-8") as h:
            h.write("---\nplan: demo-task\nproject: demo\nparent: demo\n"
                    "status: backlog\norder: 1\ntitle: Task\ncwd: {}\n---\n\n# T\n"
                    .format(self.project))
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("GIT_") and k != "PLANS_DIR"}
        env["CLAUDE_CONFIG_DIR"] = config
        return env

    def run_plans(self, env, *args):
        return subprocess.run(
            [sys.executable, os.path.join(TOOLS, "plantree.py")] + list(args)
            + ["--plans-dir", self.plans],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env, universal_newlines=True)

    def test_filled_template_with_both_prepush_answers_passes_plans_check(self):
        for prepush in ("yes", "no"):
            env = self.project_tree(prepush)
            result = self.run_plans(env, "check")
            lines = [l for l in result.stdout.splitlines() if l.strip()]
            bad = [l for l in lines if "unrouted check:" not in l]
            self.assertEqual(bad, [], prepush + "\n" + result.stdout)
            for name in os.listdir(self.plans):
                os.remove(os.path.join(self.plans, name))
            shutil.rmtree(os.path.join(self.root, "config"))

    def test_round_table_accepts_the_stage_bindings(self):
        env = self.project_tree("yes")
        result = self.run_plans(env, "round", "table", "demo", "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        stages = json.loads(result.stdout)["stages"]
        self.assertEqual(sorted(stages), ["implement", "verify"])
        for stage in stages.values():
            self.assertTrue(stage["agentType"])

    def test_round_table_with_prepush_no_has_untested_tasks(self):
        env = self.project_tree("no")
        result = self.run_plans(env, "round", "table", "demo", "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        table = json.loads(result.stdout)
        self.assertTrue(table["tasks"])
        for task in table["tasks"]:
            self.assertIs(task["tests"], False)
        self.assertEqual(table["baseAgents"], len(table["tasks"]))

    def test_every_probe_in_the_rendered_lines_is_known(self):
        got = render({"prepush": "yes", "test_cmd": "true", "gate": ["true"]})
        names = set()
        for item in got["check"]:
            names.update(re.findall(r"plans probe (\w+)", item))
        self.assertTrue(names)
        for name in names:
            self.assertIn(name, planprobes.PROBES)

    def test_filled_template_has_only_unrouted_drift(self):
        path = os.path.join(self.plans, "orchestrate-rules.md")
        text = fill(self.raw()).replace("status: draft", "status: live")
        text = text.replace("cwd: .", "cwd: " + self.project)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("GIT_") and k != "PLANS_DIR"}
        config = os.path.join(self.root, "config")
        os.makedirs(os.path.join(config, "agents"))
        shutil.copy(os.path.join(TOOLS, "agents", "planner.md"),
                    os.path.join(config, "agents", "planner.md"))
        env["CLAUDE_CONFIG_DIR"] = config
        result = subprocess.run(
            [sys.executable, os.path.join(TOOLS, "plantree.py"),
             "--plans-dir", self.plans, "check"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env, universal_newlines=True)
        lines = [l for l in result.stdout.splitlines() if l.strip()]
        bad = [l for l in lines if "unrouted check:" not in l]
        self.assertEqual(bad, [], result.stdout)
        self.assertTrue(lines, result.stdout)


if __name__ == "__main__":
    unittest.main()

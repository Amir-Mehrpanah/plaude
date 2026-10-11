"""Tests for the `roles:` key: parsing, drift lines, the resolved map, `scope_for`
and `plans roles`.

Each test builds a throwaway tree under `tempfile.mkdtemp()` (see `Tree` in
`test_planrules`) and runs `plantree.py` as a subprocess under the interpreter
running the tests.
"""

import json
import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantree  # noqa: E402
import planroles  # noqa: E402
import test_planrules as base  # noqa: E402


class Roles(base.Tree):

    def tree(self):
        return plantree.load(self.plans)[0]

    def agent_file(self, name, where):
        path = os.path.join(where, "agents", name + ".md")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write("---\nname: {}\n---\n".format(name))

    def run_plans(self, *args, **kwargs):
        env = dict(kwargs.get("env") or {})
        env.setdefault("CLAUDE_CONFIG_DIR", os.path.join(self.root, "cfg"))
        kwargs["env"] = env
        return base.Tree.run_plans(self, *args, **kwargs)


class Parsing(Roles):

    def test_block_list_kept_in_order(self):
        path = self.write("a", "roles:\n  - 'impl model=sonnet gate=no'\n  - plain")
        self.assertEqual(plantree.parse_frontmatter(path)["roles"],
                         ["impl model=sonnet gate=no", "plain"])

    def test_parse_item(self):
        name, fields, problems = planroles.parse_item(
            "implementer model=sonnet effort=medium agent=general-purpose "
            "edit=cwd,plans gate=yes prompt=docs/i.md")
        self.assertEqual(name, "implementer")
        self.assertEqual(problems, [])
        self.assertEqual(fields, {
            "model": "sonnet", "effort": "medium", "agent": "general-purpose",
            "edit": "cwd,plans", "gate": "yes", "prompt": "docs/i.md"})
        self.assertEqual(planroles.parse_item("solo"), ("solo", {}, []))

    def test_parse_item_problems(self):
        self.assertEqual(planroles.parse_item("Bad")[2], [("bad role name", "Bad")])
        self.assertEqual(planroles.parse_item("")[2], [("bad role name", "")])
        self.assertEqual(planroles.parse_item("a color=red")[2],
                         [("unknown role field", "{role} color")])
        self.assertEqual(planroles.parse_item("a model")[2],
                         [("role field without value", "{role} model")])
        self.assertEqual(planroles.parse_item("a model= ")[2],
                         [("role field without value", "{role} model")])
        self.assertEqual(planroles.parse_item("a model=x model=y")[2],
                         [("repeated role field", "{role} model")])

    def test_tree_without_roles_parses_as_before(self):
        path = self.write("a", "note: n\ntags:\n  - impl model=x")
        fields = plantree.parse_frontmatter(path)
        self.assertEqual(fields, base.old_parse_frontmatter(path))
        self.assertNotIn("roles", fields)

    def test_inline_roles_is_reported_by_the_existing_line(self):
        self.write("a", "roles: impl model=sonnet")
        self.assertEqual(self.drift(), ["  rule key needs a block list: a.md -> roles"])


class Drift(Roles):

    def test_clean_tree(self):
        os.makedirs(os.path.join(self.project, "docs"))
        open(os.path.join(self.project, "docs", "i.md"), "w").close()
        self.write("a", "roles:\n  - implementer model=sonnet effort=low "
                        "agent=general-purpose edit=cwd,plans,src/*.py gate=no "
                        "prompt=docs/i.md\n  - helper model=haiku")
        self.assertEqual(self.drift(), ["plan tree is consistent"])

    def test_each_line(self):
        self.write("a", "roles:\n"
                        "  - Bad\n"
                        "  - r1 color=red\n"
                        "  - r2 model\n"
                        "  - r3 model=a model=b\n"
                        "  - r4 gate=maybe\n"
                        "  - r5 edit=none,cwd\n"
                        "  - r6 edit=cwd,,plans\n"
                        "  - r7 prompt=missing.md\n"
                        "  - r8 agent=nobody\n"
                        "  - r9 edit=worktree,plans")
        self.assertEqual(self.drift(), [
            "  bad role name: a.md -> Bad",
            "  unknown role field: a.md -> r1 color",
            "  role field without value: a.md -> r2 model",
            "  repeated role field: a.md -> r3 model",
            "  bad role gate: a.md -> r4 maybe",
            "  bad role edit scope: a.md -> r5 none,cwd",
            "  bad role edit scope: a.md -> r6 cwd,,plans",
            "  role prompt not found: a.md -> r7 missing.md",
            "  unknown role agent type: a.md -> r8 nobody",
            "  bad role edit scope: a.md -> r9 worktree,plans",
        ])

    def test_relative_paths_need_a_cwd(self):
        self.write("a", "roles:\n  - r1 edit=src/*.py\n  - r2 prompt=p.md\n"
                        "  - r3 edit=/abs/*.py,plans", cwd=False)
        self.assertEqual(self.drift(), [
            "  role edit glob needs a cwd: a.md -> r1",
            "  role prompt needs a cwd: a.md -> r2",
        ])

    def test_declared_twice_across_nodes(self):
        self.write("a", "roles:\n  - impl model=x")
        self.write("b", "status: done\nroles:\n  - impl model=y\n  - other")
        self.assertEqual(self.drift(), ["  role declared twice: impl (a.md, b.md)"])

    def test_same_name_in_two_projects_is_fine(self):
        self.write("a", "roles:\n  - impl")
        path = self.write("b", "roles:\n  - impl")
        with open(path) as handle:
            text = handle.read()
        with open(path, "w") as handle:
            handle.write(text.replace("project: t", "project: u"))
        self.assertEqual(self.drift(), ["plan tree is consistent"])

    def test_agent_lookup_in_both_agent_dirs(self):
        cfg = os.path.join(self.root, "cfg")
        self.agent_file("global-one", cfg)
        self.agent_file("local-one", os.path.join(self.project, ".claude"))
        self.write("a", "roles:\n  - r1 agent=global-one\n  - r2 agent=local-one\n"
                        "  - r3 agent=Explore\n  - r4 agent=Plan")
        self.assertEqual(self.drift(), ["plan tree is consistent"])

    def test_local_agent_not_seen_without_cwd(self):
        self.agent_file("local-one", os.path.join(self.project, ".claude"))
        self.write("a", "roles:\n  - r1 agent=local-one", cwd=False)
        self.assertEqual(self.drift(),
                         ["  unknown role agent type: a.md -> r1 local-one"])


class Resolved(Roles):

    def test_roles_resolves_paths_and_defaults(self):
        self.write("a", "roles:\n  - impl model=sonnet edit=cwd,src/*.py prompt=p.md\n"
                        "  - bare")
        map_ = planroles.roles(self.tree(), "t")
        self.assertEqual(sorted(map_), ["bare", "impl"])
        impl = map_["impl"]
        self.assertEqual(impl["model"], "sonnet")
        self.assertIsNone(impl["agent"])
        self.assertEqual(impl["edit"], ["cwd", os.path.join(self.project, "src/*.py")])
        self.assertTrue(impl["gate"])
        self.assertEqual(impl["prompt"], os.path.join(self.project, "p.md"))
        self.assertEqual((impl["plan"], impl["cwd"]), ("a", self.project))
        self.assertIsNone(map_["bare"]["edit"])

    def test_malformed_items_skipped_and_first_declaration_wins(self):
        self.write("a", "roles:\n  - dup model=first\n  - broken color=1")
        self.write("b", "roles:\n  - dup model=second")
        map_ = planroles.roles(self.tree(), "t")
        self.assertEqual(sorted(map_), ["dup"])
        self.assertEqual(map_["dup"]["model"], "first")

    def test_other_project_not_included(self):
        self.write("a", "roles:\n  - impl")
        self.assertEqual(planroles.roles(self.tree(), "zzz"), {})

    def test_scope_for_union_over_shared_type(self):
        self.write("a", "roles:\n"
                        "  - one agent=gp edit=plans,cwd\n"
                        "  - two agent=gp edit=cwd,/x/*.py\n"
                        "  - three agent=other edit=none\n"
                        "  - four agent=free\n"
                        "  - five")
        map_ = planroles.roles(self.tree(), "t")
        self.assertEqual(planroles.scope_for(map_, "gp"),
                         (["plans", "cwd", "/x/*.py"], ["one", "two"]))
        self.assertEqual(planroles.scope_for(map_, "other"), ([], ["three"]))
        self.assertEqual(planroles.scope_for(map_, "free"), (None, ["four"]))
        self.assertEqual(planroles.scope_for(map_, "nobody"), (None, []))
        self.assertEqual(planroles.scope_for(map_, None), (None, []))


class Command(Roles):

    def test_text_output(self):
        self.write("a", "roles:\n"
                        "  - zed model=haiku\n"
                        "  - impl model=sonnet effort=low agent=general-purpose edit=plans\n"
                        "  - helper agent=Explore\n"
                        "  - twin agent=general-purpose edit=cwd gate=no")
        result = self.run_plans("roles")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split("\n"), [
            "helper  model=-  effort=-  agent=Explore  edit=-  gate=yes  prompt=-  "
            "enforced: no (no edit scope)",
            "impl  model=sonnet  effort=low  agent=general-purpose  edit=plans  gate=yes  "
            "prompt=-  enforced: union with twin",
            "twin  model=-  effort=-  agent=general-purpose  edit=cwd  gate=no  "
            "prompt=-  enforced: union with impl",
            "zed  model=haiku  effort=-  agent=-  edit=-  gate=yes  prompt=-  "
            "enforced: no (no agent type)",
            ""])

    def test_enforced_yes(self):
        self.write("a", "roles:\n  - impl agent=Plan edit=cwd")
        self.assertTrue(self.run_plans("roles").stdout.endswith("enforced: yes\n"))

    def test_json_output(self):
        self.write("a", "roles:\n  - impl model=sonnet agent=Plan edit=cwd,src/*.py")
        result = self.run_plans("roles", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "project": "t",
            "roles": {"impl": {
                "model": "sonnet", "effort": None, "agent": "Plan",
                "edit": ["cwd", os.path.join(self.project, "src/*.py")],
                "gate": True, "prompt": None, "plan": "a", "cwd": self.project,
                "enforced": "yes"}}})
        self.assertEqual(result.stdout, json.dumps(json.loads(result.stdout),
                                                   sort_keys=True) + "\n")

    def test_empty_map(self):
        self.write("a", "note: x")
        text = self.run_plans("roles")
        self.assertEqual((text.returncode, text.stdout), (0, ""))
        result = self.run_plans("roles", "--json")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), {"project": "t", "roles": {}})

    def test_unresolved_project_refused(self):
        self.write("a", "roles:\n  - impl")
        path = self.write("b", "note: x")
        with open(path) as handle:
            text = handle.read()
        with open(path, "w") as handle:
            handle.write(text.replace("project: t", "project: u"))
        result = self.run_plans("roles")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        named = self.run_plans("roles", "--project", "t")
        self.assertEqual(named.returncode, 0)
        self.assertTrue(named.stdout.startswith("impl  "))

    def test_fenced_tree(self):
        # The project's own directory opened on its own, as a fenced session does.
        sub = os.path.join(self.plans, "t")
        os.makedirs(sub)
        self.write("a", "roles:\n  - impl")
        os.rename(os.path.join(self.plans, "a.md"), os.path.join(sub, "a.md"))
        self.plans = sub
        result = self.run_plans("roles", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list(json.loads(result.stdout)["roles"]), ["impl"])
        whole = os.path.dirname(sub)
        self.plans = whole
        self.assertEqual(list(json.loads(self.run_plans("roles", "--json").stdout)["roles"]),
                         ["impl"])


if __name__ == "__main__":
    unittest.main()

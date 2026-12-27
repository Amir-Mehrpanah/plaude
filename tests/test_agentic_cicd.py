"""The skill agentic-cicd: plaude's own files are its templates filled with plaude's values, and
nothing in the templates is about plaude."""
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "agentic-cicd"
VALUES = ROOT / ".github" / "agentic-cicd.json"
SHOP = {"PROJECT": "shop", "OWNER": "ann", "BASE": "next", "MAIN": "trunk", "TEST": "npm test",
        "AGENT_COMMANDS": ["npm run *", "node --test *"], "MODEL": "sonnet",
        "CHECKS": ["tests", "lint"], "AGENT_SETUP": [], "TEST_MATRIX": [], "TEST_SETUP": [],
        "PROTECTED": ["/package.json @ann"], "FORM_NOTE": "Be brief.", "BUG_FIELDS": []}


class AgenticCicd(unittest.TestCase):

    def fill(self, values):
        out = tempfile.TemporaryDirectory()
        self.addCleanup(out.cleanup)
        given = pathlib.Path(out.name) / "values.json"
        given.write_text(json.dumps(values), encoding="utf-8")
        subprocess.run([sys.executable, str(SKILL / "scripts" / "fill.py"), str(given), out.name],
                       check=True, stdout=subprocess.DEVNULL)
        return pathlib.Path(out.name)

    def test_plaudes_files_are_the_filled_templates(self):
        repo = self.fill(json.loads(VALUES.read_text(encoding="utf-8"))) / "repo"
        made = {str(p.relative_to(repo)) for p in repo.rglob("*") if p.is_file()}
        ours = {str(p.relative_to(ROOT)) for p in (ROOT / ".github").rglob("*") if p.is_file()}
        self.assertEqual(made, ours - {".github/agentic-cicd.json"} | {"CONTRIBUTING.md"})
        for name in sorted(made):
            with self.subTest(name):
                self.assertEqual((ROOT / name).read_text(encoding="utf-8"),
                                 (repo / name).read_text(encoding="utf-8"))

    def test_another_project_gets_only_its_own_values(self):
        out = self.fill(SHOP)
        text = "".join(p.read_text(encoding="utf-8") for part in ("repo", "rulesets")
                       for p in (out / part).rglob("*") if p.is_file())
        for word in ("plaude", "Mehrpanah", "tests/run.sh", "[[", "python", "Python", "opus"):
            self.assertNotIn(word, text)
        base = self.ruleset(out)
        self.assertEqual(base["conditions"]["ref_name"]["include"], ["refs/heads/next", "refs/heads/trunk"])
        self.assertEqual([c["context"] for r in base["rules"] if r["type"] == "required_status_checks"
                          for c in r["parameters"]["required_status_checks"]], ["tests", "lint"])

    def ruleset(self, out):
        self.assertEqual([p.name for p in (out / "rulesets").iterdir()], ["base.json"])
        return json.loads((out / "rulesets" / "base.json").read_text(encoding="utf-8"))

    def test_the_main_branch_can_be_the_base(self):
        base = self.ruleset(self.fill(dict(SHOP, BASE="trunk")))
        self.assertEqual(base["conditions"]["ref_name"]["include"], ["refs/heads/trunk"])

    def test_only_the_owner_merges(self):
        out = self.fill(SHOP)
        base = self.ruleset(out)
        self.assertIn({"type": "update"}, base["rules"])  # only who may bypass it can merge
        self.assertEqual([a["actor_type"] for a in base["bypass_actors"]], ["RepositoryRole"])
        for name in ("agent.md", "workflows/agent.yml"):
            self.assertNotIn("gh pr merge", (out / "repo" / ".github" / name).read_text(encoding="utf-8"))

    def test_a_revert_keeps_its_title_and_dropped_work_stays_dropped(self):
        brief = (self.fill(SHOP) / "repo" / ".github" / "agent.md").read_text(encoding="utf-8")
        push = brief[brief.index("\n4. Push the branch."):brief.index("\n5. Wait")]
        for text in ("titled `Revert issue #<issue>: <what>`", "`This reverts commit <full hash>.`",
                     "titled `Issue #<issue>: <what>`"):
            self.assertIn(text, push)  # the step every round goes through
        self.assertIn("newest pull request is merged or closed", brief)
        self.assertLess(brief.index("open pull request titled `Revert issue"), brief.index("to undo what is merged:**"))
        back = brief[brief.index("to bring dropped work back:**"):brief.index("- **The request is a question")]
        self.assertLess(back.index("merge or close\n  it first and stop"), back.index("branch anew"))
        self.assertIn("the\n  one the owner names, else the newest", back)

    def test_a_merge_from_chat_checks_the_base_and_not_the_author(self):
        answer = (SKILL / "task" / "answer.md").read_text(encoding="utf-8")
        fields = re.search(r"gh pr list .*--json (\S+)`", answer)[1].split(",")
        self.assertLessEqual({"baseRefName", "isCrossRepository", "headRefOid"}, set(fields))
        self.assertNotIn("author", fields)  # gh names a bot app/<name>, not <name>[bot]

    def test_the_brief_and_the_workflow_list_the_same_commands(self):
        repo = self.fill(SHOP) / "repo" / ".github"
        allowed = re.findall(r'(?m)^ {12}--allowedTools "Bash\((.*)\)"$',
                             (repo / "workflows" / "agent.yml").read_text(encoding="utf-8"))
        listed = re.search(r"arguments:\n\n((?:    .*\n)+)", (repo / "agent.md").read_text(encoding="utf-8"))
        self.assertEqual([line.strip() for line in listed[1].splitlines()], allowed)
        for command in ("npm test", "npm run *", "node --test *", "git *", "date *"):
            self.assertIn(command, allowed)

    def test_a_text_stays_one_yaml_string(self):
        values = dict(SHOP, PROJECT="shop: #1", BASE="1.10", TEST="make test: all",
                      FORM_NOTE='Note: say "please" \\ # é')
        repo = self.fill(values) / "repo" / ".github"
        for name, key, text in (
                ("ISSUE_TEMPLATE/bug.yml", "value", values["FORM_NOTE"]),
                ("ISSUE_TEMPLATE/feature.yml", "value", values["FORM_NOTE"]),
                ("ISSUE_TEMPLATE/bug.yml", "description", "Something in shop: #1 does not work"),
                ("ISSUE_TEMPLATE/feature.yml", "description", "Something shop: #1 should do"),
                ("workflows/tests.yml", "- run", values["TEST"]),
                ("workflows/agent.yml", "BASE", values["BASE"]),
                ("workflows/agent.yml", "OWNER", values["OWNER"])):
            with self.subTest(name + " " + key):
                # A JSON string is a YAML string too, and the standard library can read it.
                line = re.search(r"(?m)^ *%s: (.*)$" % key, (repo / name).read_text(encoding="utf-8"))
                self.assertEqual(json.JSONDecoder().raw_decode(line[1])[0], text)

    def test_a_value_of_the_wrong_kind_stops_with_its_name(self):
        for name, value in (("PROTECTED", "/package.json @ann"), ("CHECKS", "tests"), ("BUG_FIELDS", None),
                            ("AGENT_COMMANDS", ["*"]), ("AGENT_COMMANDS", ["make a, b"]), ("MODEL", "opus --x"),
                            ("BASE", "it's"), ("MAIN", "a$(id)"),
                            ("PROJECT", ["shop"]),("TEST", 'npm test "a"'), ("OWNER", "@ann")):
            with self.subTest(name), tempfile.TemporaryDirectory() as out:
                given = pathlib.Path(out) / "values.json"
                given.write_text(json.dumps(dict(SHOP, **{name: value})), encoding="utf-8")
                run = subprocess.run([sys.executable, str(SKILL / "scripts" / "fill.py"), str(given), out],
                                     capture_output=True, text=True)
                self.assertEqual(run.returncode, 1)
                self.assertIn("fill.py: %s must be" % name, run.stderr)
                self.assertEqual([p.name for p in pathlib.Path(out).iterdir()], ["values.json"])


if __name__ == "__main__":
    unittest.main()

"""The skill agentic-cicd: plaude's own files are its templates filled with plaude's values, except for
plaude's own test rule, and nothing in the templates is about plaude."""
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "agentic-cicd"
# Where plaude states its own test rule instead of the template's: one part of each of these files.
OWN = {".github/agent.md": r"(?s)- \*\*A feature not built yet, with that OK:.*?(?=\nThe issue's merged commits)",
       "CONTRIBUTING.md": r"- \*\*Bug:\*\*.*"}
VALUES = ROOT / ".github" / "agentic-cicd.json"
SHOP = {"PROJECT": "shop", "OWNER": "ann", "BASE": "trunk", "TEST": "npm test",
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
                ours, filled = ((top / name).read_text(encoding="utf-8") for top in (ROOT, repo))
                if name in OWN:
                    (ours, a), (filled, b) = (re.subn(OWN[name], "", text) for text in (ours, filled))
                    self.assertEqual((a, b), (1, 1))
                self.assertEqual(ours, filled)

    def test_another_project_gets_only_its_own_values(self):
        out = self.fill(SHOP)
        text = "".join(p.read_text(encoding="utf-8") for part in ("repo", "rulesets")
                       for p in (out / part).rglob("*") if p.is_file())
        for word in ("plaude", "Mehrpanah", "tests/run.sh", "[[", "python", "Python", "opus"):
            self.assertNotIn(word, text)
        base = self.ruleset(out)
        self.assertEqual(base["conditions"]["ref_name"]["include"], ["refs/heads/trunk"])
        self.assertEqual([c["context"] for r in base["rules"] if r["type"] == "required_status_checks"
                          for c in r["parameters"]["required_status_checks"]], ["tests", "lint"])

    def ruleset(self, out):
        self.assertEqual([p.name for p in (out / "rulesets").iterdir()], ["base.json"])
        return json.loads((out / "rulesets" / "base.json").read_text(encoding="utf-8"))

    def test_the_base_is_main_if_left_out(self):
        base = self.ruleset(self.fill({name: value for name, value in SHOP.items() if name != "BASE"}))
        self.assertEqual(base["conditions"]["ref_name"]["include"], ["refs/heads/main"])

    def test_the_closing_comment_gives_the_projects_command_to_try_a_beta(self):
        for values, tried, back in (
                (SHOP, "git fetch && git switch --detach origin/beta-<issue>", "git switch trunk"),
                (dict(SHOP, TRY="shop get beta-<issue>", BACK="shop get"), "shop get beta-<issue>", "shop get")):
            with self.subTest(tried):
                brief = (self.fill(values) / "repo" / ".github" / "agent.md").read_text(encoding="utf-8")
                end = brief[brief.index("End with one short comment"):brief.index("## Merging")]
                self.assertIn("how to try it:\n`%s`, then" % tried, end)
                self.assertIn("`%s` to go back" % back, end)
                self.assertEqual("git switch" in end, values is SHOP)

    def test_the_agent_merges_only_by_a_checked_pull_request(self):
        out = self.fill(SHOP)
        base = self.ruleset(out)
        rules = {r["type"]: r.get("parameters") for r in base["rules"]}
        self.assertEqual(set(rules), {"deletion", "non_fast_forward", "pull_request", "required_status_checks"})
        self.assertEqual(rules["pull_request"]["allowed_merge_methods"], ["squash"])
        self.assertTrue(rules["pull_request"]["require_code_owner_review"])
        self.assertEqual([a["actor_type"] for a in base["bypass_actors"]], ["RepositoryRole"])
        flow = (out / "repo" / ".github" / "workflows" / "agent.yml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"gh pr merge [^)]*", flow), ["gh pr merge --squash --match-head-commit *"])

    def test_only_a_request_to_merge_merges(self):
        brief = (self.fill(SHOP) / "repo" / ".github" / "agent.md").read_text(encoding="utf-8")
        cases = [case for case in brief.split("\n- **") if "go to Merging below" in case]
        self.assertEqual(len(cases), 1)
        self.assertIn('"merge with trunk"', cases[0])
        self.assertNotIn('"ok"', cases[0])
        self.assertRegex(brief, r'only an "ok" or praise, and no proposal or question of yours waits for it:\*\* merge nothing')
        self.assertIn('replying "merge with trunk" puts this change on `trunk`', brief)

    def test_a_run_belongs_to_the_owners_issue_or_its_own_pull_request(self):
        flow = (self.fill(SHOP) / "repo" / ".github" / "workflows" / "agent.yml").read_text(encoding="utf-8")
        script = re.search(r"(?s)        run: \|\n(          if \[ -n .*?GITHUB_OUTPUT\"\n)", flow)[1]
        pull = {"state": "open", "head": {"ref": "beta-12", "repo": {"full_name": "ann/shop"}}}
        issue = {"number": 12, "user": {"login": "ann"}, "labels": []}
        fork = {"ref": "beta-12", "repo": {"full_name": "bob/shop"}}
        found = "issue=12\nby=ann\n"
        for name, is_pull, pull, issue, wanted in (
                ("issue", "", {}, issue, found),
                ("pull request", "yes", pull, issue, found),
                ("fork", "yes", dict(pull, head=fork), issue, ""),
                ("deleted fork", "yes", dict(pull, head=dict(fork, repo=None)), issue, ""),
                ("merged", "yes", dict(pull, state="closed", merged=True), issue, found),
                ("closed", "yes", dict(pull, state="closed", merged=False), issue, ""),
                ("other branch", "yes", dict(pull, head=dict(pull["head"], ref="beta-12-x")), issue, ""),
                ("not labelled", "yes", pull, dict(issue, user={"login": "bob"}), ""),
                ("labelled", "yes", pull, dict(issue, user={"login": "bob"}, labels=[{"name": "agent"}]),
                 "issue=12\nby=bob\n")):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                folder = pathlib.Path(folder)
                (folder / "pulls").write_text(json.dumps(pull), encoding="utf-8")
                (folder / "issues").write_text(json.dumps(issue), encoding="utf-8")
                gh = folder / "gh"  # gh api repos/ann/shop/<kind>/<n> --jq <filter>
                gh.write_text('#!/bin/sh\nkind=${2#repos/ann/shop/}\nexec jq -r "$4" "%s/${kind%%%%/*}"\n' % folder,
                              encoding="utf-8")
                gh.chmod(0o755)
                env = dict(os.environ, PATH="%s:%s" % (folder, os.environ["PATH"]), REPO="ann/shop", OWNER="ann",
                           ISSUE="40" if is_pull else "12", IS_PULL=is_pull, GITHUB_OUTPUT=str(folder / "out"))
                subprocess.run(["bash", "-e", "-c", script], env=env, check=True)
                out = folder / "out"
                self.assertEqual(out.read_text(encoding="utf-8") if out.exists() else "", wanted)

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
                            ("BASE", "it's"), ("BASE", "a$(id)"),
                            ("PROJECT", ["shop"]), ("TEST", 'npm test "a"'), ("OWNER", "@ann")):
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

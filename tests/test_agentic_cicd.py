"""The skill agentic-cicd: plaude's own files are its templates filled with plaude's values, and
nothing in the templates is about plaude."""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "agentic-cicd"
VALUES = ROOT / ".github" / "agentic-cicd.json"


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
        out = self.fill({"PROJECT": "shop", "OWNER": "ann", "BETA": "next", "MAIN": "trunk", "TEST": "npm test",
                         "CHECKS": ["tests", "lint"], "AGENT_SETUP": [], "TEST_MATRIX": [], "TEST_SETUP": [],
                         "PROTECTED": ["/package.json @ann"], "FORM_NOTE": "Be brief.", "BUG_FIELDS": []})
        text = "".join(p.read_text(encoding="utf-8") for part in ("repo", "rulesets")
                       for p in (out / part).rglob("*") if p.is_file())
        for word in ("plaude", "Mehrpanah", "tests/run.sh", "[["):
            self.assertNotIn(word, text)
        beta, main = (json.loads((out / "rulesets" / name).read_text(encoding="utf-8"))
                      for name in ("beta.json", "main.json"))
        self.assertEqual(beta["conditions"]["ref_name"]["include"], ["refs/heads/next"])
        self.assertEqual(main["conditions"]["ref_name"]["include"], ["refs/heads/trunk"])
        self.assertEqual([c["context"] for r in beta["rules"] if r["type"] == "required_status_checks"
                          for c in r["parameters"]["required_status_checks"]], ["tests", "lint"])


if __name__ == "__main__":
    unittest.main()

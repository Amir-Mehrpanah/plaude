"""Tests for kw.py. Run from the skill directory: python3 -m unittest discover -s tests"""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "kw.py"
sys.path.insert(0, str(SCRIPT.parent))
import kw  # noqa: E402


class Kw(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.file = os.path.join(self.dir, "sub", "keywords.md")
        os.makedirs(os.path.join(self.dir, "plans", "ent"))
        patcher = mock.patch.dict(os.environ, {"PLAUDE_KEYWORDS": self.file,
                                               "CLAUDE_CONFIG_DIR": self.dir,
                                               "PLANS_DIR": os.path.join(self.dir, "plans", "ent")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_kw(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = kw.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def text(self):
        with open(self.file, encoding="utf-8") as handle:
            return handle.read()

    def test_missing_file_lists_nothing_and_is_not_created(self):
        code, out, _ = self.run_kw()
        self.assertEqual(code, 0)
        self.assertIn("no keywords yet", out)
        self.assertFalse(os.path.exists(self.file))

    def test_add_creates_file_with_header(self):
        code, out, _ = self.run_kw("add", "data collection", "--meaning", "collect a session",
                                   "--scope", "ent", "--ref", "~/m.md")
        self.assertEqual((code, out.strip()), (0, "added data collection"))
        text = self.text()
        self.assertTrue(text.startswith("# Keywords\n"))
        self.assertIn("## data collection\n- scope: ent\n- meaning: collect a session\n- ref: ~/m.md\n- added: ",
                      text)

    def add_sample(self):
        self.run_kw("add", "post drafting", "--meaning", "draft a post",
                    "--alias", "forum post loop", "--alias", "fpl", "--ref", "/x/loop.md")
        self.run_kw("add", "data collection", "--meaning", "collect")
        self.run_kw("add", "ship it", "--meaning", "commit and push", "--global")
        self.run_kw("add", "other", "--meaning", "x", "--project", "zz")

    def test_list_current_project_plus_global_without_headers(self):
        self.add_sample()
        self.assertIn("## data collection\n- scope: ent\n", self.text())
        self.assertIn("## ship it\n- scope: global\n", self.text())
        _, out, _ = self.run_kw()
        self.assertEqual(out, "data collection\n"
                              "  meaning  collect\n"
                              "\n"
                              "post drafting\n"
                              "  aliases  forum post loop, fpl\n"
                              "  meaning  draft a post\n"
                              "  ref      loop.md\n"
                              "\n"
                              "ship it\n"
                              "  meaning  commit and push\n")
        _, out, _ = self.run_kw("--project", "ZZ")
        self.assertEqual(out, "other\n  meaning  x\n\nship it\n  meaning  commit and push\n")
        _, out, _ = self.run_kw("list", "--scope", "zz")
        self.assertTrue(out.startswith("other\n"))

    def test_list_all_groups_under_headers(self):
        self.add_sample()
        expected = ("global\n"
                    "  ship it\n"
                    "    meaning  commit and push\n"
                    "\n"
                    "ent\n"
                    "  data collection\n"
                    "    meaning  collect\n"
                    "\n"
                    "  post drafting\n"
                    "    aliases  forum post loop, fpl\n"
                    "    meaning  draft a post\n"
                    "    ref      loop.md\n"
                    "\n"
                    "zz\n"
                    "  other\n"
                    "    meaning  x\n")
        _, out, _ = self.run_kw("--all")
        self.assertEqual(out, expected)
        with mock.patch.dict(os.environ, {"PLANS_DIR": ""}):
            _, out, _ = self.run_kw()
        self.assertEqual(out, "no plaude project here; showing every project\n" + expected)

    def test_detect_project_from_root_plan_cwd(self):
        work = os.path.join(self.dir, "work", "deep")
        os.makedirs(work)
        tree = os.path.join(self.dir, "plans", "proj")
        os.makedirs(tree)
        with open(os.path.join(tree, "00-proj.md"), "w", encoding="utf-8") as handle:
            handle.write("---\nplan: 00-proj\nproject: proj\ncwd: %s\n---\n" %
                         os.path.join(self.dir, "work"))
        with open(os.path.join(tree, "01-child.md"), "w", encoding="utf-8") as handle:
            handle.write("---\nplan: 01-child\nparent: 00-proj\ncwd: %s\n---\n" % work)
        with mock.patch.dict(os.environ, {"PLANS_DIR": ""}):
            self.assertEqual(kw.detect_project(work), "proj")
            self.assertIsNone(kw.detect_project(self.dir))
        self.assertEqual(kw.detect_project(self.dir), "ent")

    def test_list_wraps_long_meaning_under_value_column(self):
        meaning = " ".join(["word%02d" % i for i in range(30)])
        self.run_kw("add", "long", "--meaning", meaning)
        _, out, _ = self.run_kw("--all")
        lines = out.splitlines()
        self.assertGreater(len(lines), 3)
        self.assertTrue(lines[2].startswith("    meaning  word00"))
        for line in lines[2:]:
            self.assertLessEqual(len(line), 88)
        for line in lines[3:]:
            self.assertRegex(line, r"^ {13}word")
        self.assertEqual(" ".join(l.strip() for l in lines[2:]).replace("meaning  ", "", 1), meaning)
        _, out, _ = self.run_kw()
        self.assertRegex(out.splitlines()[2], r"^ {11}word")

    def test_aliases_show_remove_and_clash(self):
        ref = os.path.join(self.dir, "ref.md")
        with open(ref, "w", encoding="utf-8") as handle:
            handle.write("full procedure\n")
        self.run_kw("add", "post drafting", "--meaning", "draft", "--alias", "forum post loop",
                    "--alias", "fpl", "--ref", ref)
        code, out, _ = self.run_kw("show", "Forum Post Loop")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("post drafting\n  aliases  forum post loop, fpl\n"
                                       "  scope    ent\n  meaning  draft\n  ref      " + ref + "\n"
                                       "  added    "))
        self.assertIn("full procedure", out)
        code, _, err = self.run_kw("add", "fpl", "--meaning", "other")
        self.assertEqual(code, 1)
        self.assertIn("clashes", err)
        code, out, _ = self.run_kw("remove", "fpl")
        self.assertEqual((code, out.strip()), (0, "removed post drafting"))
        self.assertNotIn("post drafting", self.text())
        code, _, err = self.run_kw("remove", "fpl")
        self.assertEqual(code, 1)

    def test_add_existing_updates_and_keeps_date_and_hand_edits(self):
        os.makedirs(os.path.dirname(self.file))
        with open(self.file, "w", encoding="utf-8") as handle:
            handle.write("# Mine\n\nmy notes\n\n## a\n- meaning: old\n- added: 2020-01-01\n\n## b\n- meaning: bee\n")
        code, out, _ = self.run_kw("add", "A", "--meaning", "new")
        self.assertEqual((code, out.strip()), (0, "updated A"))
        text = self.text()
        self.assertTrue(text.startswith("# Mine\n\nmy notes\n"))
        self.assertIn("## A\n- meaning: new\n- added: 2020-01-01\n", text)
        self.assertIn("## b\n- meaning: bee\n", text)

    def test_add_existing_merges_only_given_fields(self):
        self.run_kw("add", "k", "--meaning", "m", "--alias", "a1", "--alias", "a2",
                    "--scope", "ent", "--ref", "/r.md")
        self.run_kw("add", "k", "--meaning", "m2")
        self.assertIn("## k\n- aliases: a1, a2\n- scope: ent\n- meaning: m2\n- ref: /r.md\n", self.text())
        self.run_kw("add", "k", "--alias", "a3")
        self.assertIn("## k\n- aliases: a3\n- scope: ent\n- meaning: m2\n- ref: /r.md\n", self.text())
        code, _, _ = self.run_kw("add", "k", "--no-alias", "--no-ref", "--global")
        self.assertEqual(code, 0)
        self.assertIn("## k\n- scope: global\n- meaning: m2\n- added: ", self.text())
        code, _, err = self.run_kw("add", "new")
        self.assertEqual(code, 2)
        self.assertIn("--meaning is required", err)

    def test_add_to_empty_file_has_no_leading_blank_line(self):
        os.makedirs(os.path.dirname(self.file))
        open(self.file, "w").close()
        self.run_kw("add", "k", "--meaning", "m")
        text = self.text()
        self.assertTrue(text.startswith("# Keywords\n"))
        self.assertNotIn("\n\n\n", text)
        self.assertEqual(kw.render("", [{"keyword": "k", "meaning": "m"}]), "## k\n- meaning: m\n")

    def test_newlines_rejected(self):
        for argv in (("a\nb", "--meaning", "m"), ("k", "--meaning", "m\nx"),
                     ("k", "--meaning", "m", "--alias", "x\ny")):
            code, _, err = self.run_kw("add", *argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("single line", err)
        self.assertFalse(os.path.exists(self.file))

    def test_show_missing_ref(self):
        self.run_kw("add", "x", "--meaning", "y", "--ref", os.path.join(self.dir, "nope.md"))
        _, out, _ = self.run_kw("show", "x")
        self.assertIn("(ref not found:", out)

    def test_atomic_write_leaves_old_file_on_failure(self):
        self.run_kw("add", "keep", "--meaning", "me")
        before = self.text()
        with mock.patch.object(kw, "render", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.run_kw("add", "new", "--meaning", "lost")
        self.assertEqual(self.text(), before)
        self.assertEqual(os.listdir(os.path.dirname(self.file)), ["keywords.md"])

    def test_cli_runs_as_script(self):
        env = dict(os.environ, PLAUDE_KEYWORDS=self.file)
        res = subprocess.run([sys.executable, "-I", str(SCRIPT), "add", "k", "--meaning", "m"],
                             env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(res.returncode, 0, res.stderr)
        res = subprocess.run([sys.executable, "-I", str(SCRIPT)], env=env, capture_output=True,
                             text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(res.stdout, "k\n  meaning  m\n")


if __name__ == "__main__":
    unittest.main()

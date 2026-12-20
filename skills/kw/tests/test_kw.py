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
        patcher = mock.patch.dict(os.environ, {"PLAUDE_KEYWORDS": self.file})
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

    def test_list_groups_by_scope_global_first_and_filters(self):
        self.run_kw("add", "post drafting", "--meaning", "draft a post", "--scope", "ent",
                    "--alias", "forum post loop")
        self.run_kw("add", "ship it", "--meaning", "commit and push")
        self.run_kw("add", "other", "--meaning", "x", "--scope", "zz")
        _, out, _ = self.run_kw("list")
        self.assertEqual(out, "[global]\n  ship it: commit and push\n\n"
                              "[ent]\n  post drafting (forum post loop): draft a post\n\n"
                              "[zz]\n  other: x\n")
        _, out, _ = self.run_kw("--scope", "ENT")
        self.assertIn("[ent]", out)
        self.assertIn("[global]", out)
        self.assertNotIn("[zz]", out)

    def test_aliases_show_remove_and_clash(self):
        ref = os.path.join(self.dir, "ref.md")
        with open(ref, "w", encoding="utf-8") as handle:
            handle.write("full procedure\n")
        self.run_kw("add", "post drafting", "--meaning", "draft", "--alias", "forum post loop",
                    "--alias", "fpl", "--ref", ref)
        code, out, _ = self.run_kw("show", "Forum Post Loop")
        self.assertEqual(code, 0)
        self.assertIn("## post drafting", out)
        self.assertIn("- aliases: forum post loop, fpl", out)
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
        self.assertIn("## A\n- scope: global\n- meaning: new\n- added: 2020-01-01\n", text)
        self.assertIn("## b\n- meaning: bee\n", text)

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
        self.assertEqual(res.stdout, "[global]\n  k: m\n")


if __name__ == "__main__":
    unittest.main()

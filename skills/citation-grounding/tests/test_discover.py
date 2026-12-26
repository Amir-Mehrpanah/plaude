"""The project is found from the current directory; ambiguity and absence stop, writing nothing."""
import contextlib
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock

import helpers
import accept
import check
import collect
import common
import fetch
import paths as paths_cli

MAIN = "\\documentclass{book}\n%% \\bibliography{commented}\n\\begin{document}\n%s\n\\end{document}\n"
BIB = "@article{alpha_2020, title = {Alpha}, author = {Smith, Ann}, year = {2020}}\n"
CITE = "Maps are popular \\cite{alpha_2020}.\n"


class DiscoverTest(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="cg-find-"))
        self.addCleanup(shutil.rmtree, self.top)
        self.addCleanup(os.chdir, os.getcwd())
        self.root = os.path.join(self.top, "proj")
        os.makedirs(os.path.join(self.root, ".git"))

    def write(self, rel, text=""):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def doc(self, d="tex", bib="refs"):
        self.write(d + "/main.tex", MAIN % ("\\input{ch/one}\n\\bibliography{%s}" % bib))
        self.write(d + "/ch/one.tex", CITE)
        self.write(d + "/" + bib + ".bib", BIB)

    def store(self, files=("ch/one.tex",), keys=("alpha_2020",)):
        claim = CITE.strip()
        recs = [{"id": common.record_id(f, k, claim), "file": f, "key": k, "claim": claim, "anchor": claim,
                 "claim_sha256": common.claim_hash(claim)} for f in files for k in keys]
        self.write("cited_papers/grounding.json", json.dumps({"version": 1, "papers": {}, "citations": recs}))
        return recs

    def run_in(self, d, main, *argv):
        """-> (what main printed, its stop message or None)."""
        os.chdir(os.path.join(self.root, d))
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                main(list(argv))
        except SystemExit as e:
            return out.getvalue(), str(e.code)
        return out.getvalue(), None

    def found(self, d=".", *argv):
        out, stopped = self.run_in(d, paths_cli.main, *argv)
        self.assertIsNone(stopped)
        got = dict(re.findall(r"^(\w+): +(.*)$", out, re.M))
        return [os.path.relpath(got[k], self.root) for k in ("root", "latex", "bib")]

    def stops(self, flag, *listed, d=".", main=paths_cli.main, argv=()):
        before = sorted(os.walk(self.top))
        _, msg = self.run_in(d, main, *argv)
        self.assertIsNotNone(msg)
        self.assertIn("pass " + flag, msg)
        self.assertEqual(sorted(msg.splitlines()[1:]), sorted("  " + x for x in listed))
        self.assertEqual(sorted(os.walk(self.top)), before)  # nothing created

    def test_from_a_subdirectory(self):
        self.doc()
        for d in (".", "tex", "tex/ch"):
            self.assertEqual(self.found(d), [".", "tex", "tex/refs.bib"])

    def test_store_beats_the_git_toplevel(self):
        self.doc("a/tex")
        self.write("a/cited_papers/grounding.json", '{"version": 1}')
        self.assertEqual(self.found("a/tex/ch"), ["a", "a/tex", "a/tex/refs.bib"])
        self.stops("--root", self.root, os.path.join(self.root, "a"))

    def test_no_root(self):
        self.doc()
        shutil.rmtree(os.path.join(self.root, ".git"))
        with mock.patch("os.path.exists", side_effect=lambda p, e=os.path.exists: e(p) and p.startswith(self.top)):
            self.stops("--root")
        self.assertEqual(self.found(".", "--root", self.root), [".", "tex", "tex/refs.bib"])

    def test_nested_repositories(self):
        self.doc("sub/tex")
        os.makedirs(os.path.join(self.root, "sub", ".git"))
        self.stops("--root", self.root, os.path.join(self.root, "sub"), d="sub/tex")

    def test_several_latex_roots(self):
        self.doc("a")
        self.doc("b")
        self.write("fig/plot.tex", "\\documentclass{standalone}\n")
        self.stops("--latex", "a", "b", d="a")
        self.stops("--latex", "a", "b", main=fetch.main, argv=["alpha_2020"])
        self.stops("--latex", "a", "b", main=collect.main, argv=["ch/one.tex"])
        self.assertEqual(self.found(".", "--latex", "b"), [".", "b", "b/refs.bib"])

    def test_no_latex_root(self):
        self.write("notes.tex", "% \\documentclass{book}\n")
        self.stops("--latex")

    def test_bibs(self):
        self.doc()
        self.write("tex/more.bib", BIB.replace("alpha", "beta"))
        self.assertEqual(self.found()[2], "tex/refs.bib")  # only the declared one
        self.write("tex/abbrev.bib", "@string{x = {X}}\n")
        self.write("tex/main.tex", MAIN % "\\bibliography{abbrev, refs, not-here}")
        self.assertEqual(self.found()[2], "tex/refs.bib")
        self.write("tex/main.tex", MAIN % "\\addbibresource{refs.bib}\\addbibresource{more.bib}")
        self.stops("--bib", "refs.bib", "more.bib")
        self.assertEqual(self.found(".", "--bib", "more.bib")[2], "tex/more.bib")
        self.store()
        self.assertEqual(self.found()[2], "tex/refs.bib")  # it holds the stored key

    def test_undeclared_bib_is_listed_not_picked(self):
        self.doc()
        self.write("tex/main.tex", MAIN % "")
        self.stops("--bib", "refs.bib")
        self.store()
        self.assertEqual(self.found()[2], "tex/refs.bib")

    def test_bib_declared_in_a_local_class(self):
        self.write("tex/main.tex", "\\documentclass[a4paper]{own}\n")
        self.write("tex/own.cls", "\\addbibresource{lib/refs.bib}\n")
        self.write("tex/lib/refs.bib", BIB)
        self.assertEqual(self.found(), [".", "tex", "tex/lib/refs.bib"])

    def test_store_settles_the_latex_root(self):
        self.doc("a")
        self.doc("b")
        self.write("b/ch/two.tex", CITE)
        self.store(["ch/two.tex"])
        self.assertEqual(self.found("a"), [".", "b", "b/refs.bib"])
        self.store(["b/ch/two.tex"])  # recorded from a parent of the \documentclass directory
        self.assertEqual(self.found(".", "--bib", "b/refs.bib"), [".", ".", "b/refs.bib"])
        self.store(["ch/one.tex"])  # under both
        self.stops("--latex", "a", "b")
        self.store(["ch/gone.tex"])
        self.stops("--latex", "a", "b")

    def test_old_layout_under_other_names(self):
        self.doc("Some_Template", "references/references")
        self.doc("slides")
        self.write("slides/ch/one.tex", "No citation.\n")
        rec = self.store()[0]
        self.assertEqual(self.found("Some_Template/ch"),
                         [".", "Some_Template", "Some_Template/references/references.bib"])
        out, _ = self.run_in("Some_Template", collect.main, "ch/one.tex")
        got = json.loads(out)["citations"][0]
        self.assertEqual((got["id"], got["file"]), (rec["id"], rec["file"]))
        flags = ["--root", self.root, "--latex", "Some_Template", "--bib", "references/references.bib"]
        self.assertEqual(self.run_in("Some_Template", check.main), self.run_in(".", check.main, *flags))

    def test_flags_that_name_nothing(self):
        self.doc()
        for flag in ("--root", "--latex", "--bib"):
            self.assertIn(flag + ": ", self.run_in(".", paths_cli.main, flag, "nope")[1])

    def test_accept_needs_a_store(self):
        self.stops("--root", main=accept.main, argv=["x", "--by", "A"])


if __name__ == "__main__":
    unittest.main()

"""Tests of unit_check.py's "paper as subject" and "equations in one display" checks. Run from the skill directory:
python3 -m unittest discover -s tests"""

import json
import subprocess
import sys
import unittest
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "critic" / "voice" / "data"
sys.path.insert(0, str(DATA))
from unit_check import crowded_displays, paper_subjects  # noqa: E402


def verbs(tex):
    return [v for v, _ in paper_subjects(tex)]


class PaperSubject(unittest.TestCase):
    def test_hits(self):
        cases = {
            r"Paper~\ref{paper:x} proves a bound on the error of the estimator.": ["proves"],
            r"Papers~\ref{paper:x} and \ref{paper:y} compare both estimators on images.": ["compare"],
            r"Papers~\ref{paper:x}, \ref{paper:y} and~\ref{paper:z} use one kernel.": ["use"],
            r"Paper~\ref{paper:x} therefore holds that the kernel is optimal.": ["holds"],
            r"Under weak assumptions, Paper~\ref{paper:x} derives the rate of the estimator.": ["derives"],
            r"Hence, \cref{paper:x} gives the rate of the estimator.": ["gives"],
            r"The estimator is cheap, and Paper~\ref{paper:y} also extends it to graphs.": ["extends"],
            r"The kernel that Paper~\ref{paper:x} chooses is smooth enough.": ["chooses"],
            r"Paper~\ref{paper:x}, in turn, bounds the variance of the estimator.": ["bounds"],
            r"Paper~\ref{paper:x} is a study of the estimator on images.": ["is"],
        }
        for tex, want in cases.items():
            with self.subTest(tex=tex):
                self.assertEqual(verbs(tex), want)

    def test_two_in_one_sentence(self):
        tex = r"Paper~\ref{paper:x} fits the model, and Paper~\ref{paper:y} tests it on graphs."
        self.assertEqual(verbs(tex), ["fits", "tests"])

    def test_non_hits(self):
        for tex in [
            r"In Paper~\ref{paper:x}, we prove a bound on the error of the estimator.",
            r"In Paper~\ref{paper:x} we prove a bound on the error of the estimator.",
            r"In Papers~\ref{paper:x} and \ref{paper:y} we compare both estimators.",
            r"With Paper~\ref{paper:x}, we extend the estimator to graphs.",
            r"The bound of Paper~\ref{paper:x} is tight for smooth kernels.",
            r"The estimator is tight for smooth kernels (Paper~\ref{paper:x}).",
            r"The estimator is tight (\cref{sec:a}, Papers~\ref{paper:x} and \ref{paper:y}).",
            r"A smooth kernel in Paper~\ref{paper:x} also lowers the variance.",
            r"The kernel of \cref{paper:x} gives a smooth estimate of the density.",
            r"Section~\ref{sec:a} gives the rate of the estimator on graphs.",
            r"% Paper~\ref{paper:x} proves a bound, in a comment only." + "\nWe test the bound on images.",
        ]:
            with self.subTest(tex=tex):
                self.assertEqual(verbs(tex), [])

    def test_genre_gates_the_flag(self):
        tex = r"Paper~\ref{paper:x} proves a bound on the error of the estimator in all our cases."

        def items(*genre):
            r = subprocess.run([sys.executable, "-I", str(DATA / "unit_check.py"), "-", "--json", *genre],
                               input=tex, capture_output=True, text=True, check=True)
            return [i for i in json.loads(r.stdout)["items"] if i["metric"] == "paper as subject"]

        for g in ("kappa", "thesis"):
            got = items("--genre", g)
            self.assertEqual(len(got), 1)
            self.assertTrue(got[0]["flag"].startswith("FLAG"))
        self.assertEqual(items(), [])


class OneChainPerDisplay(unittest.TestCase):
    def test_hits(self):
        for tex in [
            r"\[ a = b, \quad c = d \]",
            r"$$ f(x) = g(x) \quad \text{and} \quad h(x) = k(x) $$",
            r"\[ f(x) = g(x), \quad \|x\| = 1 \]",   # an equality without a word such as "for" is a second equation
            r"\[ f(x) = g(x), \quad x_1 + x_2 = 1 \]",
            r"\[ \E[X] = 0, \quad \E[X^2] = 1 \]",
            r"\[ f(x) \le g(x) \quad \text{and} \quad h(x) \le k(x) \]",
            r"\begin{gather} f(x) \le g(x) \\ h(x) \le k(x) \end{gather}",
            r"\begin{align} u &= v + w \\ r &= s(t) \end{align}",
            r"\begin{align*} u &= v & r &= s \end{align*}",
            r"\begin{align} u(x) \\ &= v \\ r &= s \end{align}",
            r"\begin{gather} u = v \\[2pt] \mu_{i=1} + r \le \frac{a}{b} \end{gather}",
            r"\begin{equation}\begin{aligned} u &= v \\ &= w \\ r &= s \end{aligned}\end{equation}",
        ]:
            with self.subTest(tex=tex):
                self.assertEqual(len(crowded_displays(tex)), 1)

    def test_non_hits(self):
        for tex in [
            r"\begin{align} u &= v, \\ &\overset{(\ast)}{=} w(a, b) \\ &\le \sum_{i=1}^n z_i . \end{align}",
            r"\[ f(x) = g(x), \quad x > 0 \]",
            r"\[ f(y) \le C, \quad \|x - y\| \le \delta/2 \]",
            r"\[ f(y) = C, \quad \|x - y\| \le \delta/2 \text{ and } \|x + y\| \le \delta/3 \]",
            r"\begin{align} f(y) &= g(y) \\ &\le C, \quad \|x - y\| \le \delta/2 \end{align}",
            r"\[ f(x) = g(x) \quad \text{for } \|x\| = 1 \]",
            r"\begin{tabular}{l} a \\[2pt] b = c \end{tabular} Here $x = y, z = w$, so \[ u = v \]",
            r"\[ y = f(x), \quad (x, y) \in A \times B \]",
            r"\[ f_i = g_i, \quad i = 1, \dots, n \]",
            r"\[ f_t = g_t, \quad t = T, T-1, \dots, 1 \]",
            r"\begin{align} f(x) &= g(x) && \forall x \in X, \\ &= h(x) && \text{for } h = k \end{align}",
            r"\[ f(x) = \begin{cases} 1, & x = 0 \\ 0, & y = 1 \end{cases} \]",
            r"\[ A = \begin{pmatrix} a = b & c = d \\ e = f & g = h \end{pmatrix} \]",
            r"\begin{align} \min_x\; & f(x) \\ \text{s.t. } & g(x) = 0, \\ & h(x) = 1 \end{align}",
            r"\begin{multline} a + b \\ + c = d + e \\ + f(a, b) = g \end{multline}",
            r"\begin{align} u &= \left( v + w \right. \\ &\quad \left. + z, k = 2 \right) \\ &\quad - y \le r \end{align}",
            r"\begin{eqnarray} u & = & v \\ & = & w = z \end{eqnarray}",
            r"\[ u = v \quad \iff \quad r = s \]",
            r"\[ c = \langle a, b \rangle = d \]",
            "\\[ a = b \\]\nHence we get\n\\[ c = d % e, f = g\n \\]",
        ]:
            with self.subTest(tex=tex):
                self.assertEqual(crowded_displays(tex), [])

    def test_the_flag_reaches_the_report(self):
        display = r"\[ a = b, \quad c = d \]"
        for tex in (display, "We now state both of the bounds that we need:\n" + display):
            r = subprocess.run([sys.executable, "-I", str(DATA / "unit_check.py"), "-", "--json", "--unit", "paragraph"],
                               input=tex, capture_output=True, text=True, check=True)
            got = [i for i in json.loads(r.stdout)["items"] if i["metric"] == "equations in one display"]
            self.assertEqual([i["value"] for i in got], [2])
            self.assertTrue(got[0]["flag"].startswith("FLAG"))


if __name__ == "__main__":
    unittest.main()

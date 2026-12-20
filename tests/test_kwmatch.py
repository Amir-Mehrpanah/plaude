"""Tests for hooks/kwmatch.py, the UserPromptSubmit keyword matcher (temp files only)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(TOOLS, "hooks", "kwmatch.py")

KEYWORDS = """# Keywords

## release check
- aliases: ship gate, rc
- scope: demo
- meaning: Run the tests, bump the version, tag the build.
- ref: ~/notes/release.md
- added: 2026-01-01

## weekly review
- scope: global
- meaning: Summarise the week's merged changes.
- added: 2026-01-01

## lint sweep
- scope: other
- meaning: Fix every lint warning.
- added: 2026-01-01
"""


class KwMatch(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.file = os.path.join(self.dir, "keywords.md")
        self.write(KEYWORDS)
        os.makedirs(os.path.join(self.dir, "plans", "demo"))
        self.env = dict(os.environ, HOME=self.dir, CLAUDE_CONFIG_DIR=self.dir,
                        PLAUDE_KEYWORDS=self.file,
                        PLANS_DIR=os.path.join(self.dir, "plans", "demo"))

    def write(self, text, mode="w"):
        with open(self.file, mode) as handle:
            handle.write(text)

    def run_hook(self, prompt, raw=None, **env):
        data = raw if raw is not None else json.dumps({"hook_event_name": "UserPromptSubmit",
                                                       "prompt": prompt, "cwd": self.dir})
        proc = subprocess.run([sys.executable, HOOK], input=data, env=dict(self.env, **env),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=10)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stderr, "")
        return proc.stdout

    def context(self, prompt, **env):
        out = self.run_hook(prompt, **env)
        if not out:
            return None
        data = json.loads(out)
        self.assertEqual(set(data), {"hookSpecificOutput"})
        spec = data["hookSpecificOutput"]
        self.assertEqual(spec["hookEventName"], "UserPromptSubmit")
        return spec["additionalContext"]

    def test_json_shape_and_line(self):
        ctx = self.context("please do the release check now")
        ref = os.path.join(self.dir, "notes", "release.md")
        self.assertEqual(ctx, 'Keyword match (from /kw): "release check": Run the tests, bump '
                              'the version, tag the build. Full procedure: ' + ref
                              + '. Follow it.')

    def test_case_and_whitespace_normalised(self):
        self.assertIn('"release check"', self.context("Release   CHECK\nplease"))
        self.assertIn('"release check"', self.context("release\tcheck"))

    def test_word_boundaries(self):
        for prompt in ("prerelease check", "release checks", "release checking",
                       "release_check", "releasecheck", "arc welding"):
            self.assertEqual(self.run_hook(prompt), "", prompt)
        self.assertIn('"release check"', self.context("(release check)."))
        self.assertIn('"release check"', self.context("the rc, then"))

    def test_alias_named_as_alias(self):
        ctx = self.context("run the Ship Gate")
        self.assertTrue(ctx.startswith('Keyword match (from /kw): "ship gate" (alias of '
                                       '"release check"): '), ctx)

    def test_dedup_and_prompt_order(self):
        ctx = self.context("weekly review, then release check, then ship gate, rc, weekly review")
        lines = ctx.split("\n")
        self.assertEqual(len(lines), 2)
        self.assertIn('"weekly review"', lines[0])
        self.assertIn('"release check"', lines[1])
        self.assertNotIn("Full procedure", lines[0])  # no ref, no procedure

    def test_scopes(self):
        self.assertIsNone(self.context("do a lint sweep"))           # another project's
        self.assertIsNotNone(self.context("do a weekly review"))     # global
        other = os.path.join(self.dir, "plans", "other")
        os.makedirs(other)
        self.assertIn('"lint sweep"', self.context("do a lint sweep", PLANS_DIR=other))
        self.assertIsNone(self.context("release check", PLANS_DIR=other))

    def test_no_match_is_silent(self):
        self.assertEqual(self.run_hook("nothing to see here"), "")
        self.assertEqual(self.run_hook(""), "")

    def test_kw_command_skipped(self):
        self.assertEqual(self.run_hook("/kw release check"), "")
        self.assertEqual(self.run_hook("  /kw add ship gate --meaning x"), "")
        self.assertIsNotNone(self.context("/other release check"))

    def test_fail_open(self):
        self.assertEqual(self.run_hook(None, raw="not json"), "")
        self.assertEqual(self.run_hook(None, raw="[1, 2]"), "")
        self.assertEqual(self.run_hook(None, raw=json.dumps({"prompt": 5})), "")
        self.assertEqual(self.run_hook("release check",
                                       PLAUDE_KEYWORDS=os.path.join(self.dir, "none.md")), "")
        with open(self.file, "wb") as handle:
            handle.write(b"## release check\n- meaning: \xff\xfe bad\n")
        self.assertEqual(self.run_hook("release check"), "")
        self.write("garbage\n## \n- : \n-meaning release check\n## x\n")
        self.assertEqual(self.run_hook("release check"), "")

    def test_cap(self):
        body = "".join("## word%d\n- scope: global\n- meaning: %s\n" % (i, "m" * 900)
                       for i in range(30))
        self.write(body)
        ctx = self.context(" ".join("word%d" % i for i in range(30)))
        lines = ctx.split("\n")
        self.assertLessEqual(len(lines), 8)
        self.assertLessEqual(len(ctx), 4000)
        self.assertTrue(all(len(line) < 600 for line in lines))

    def test_fast(self):
        start = time.monotonic()
        self.context("release check")
        self.assertLess(time.monotonic() - start, 2.0)  # loose: process start included


if __name__ == "__main__":
    unittest.main()

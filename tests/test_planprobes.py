"""Tests for `plans probe quota`, run through the real entry point under a
temporary CLAUDE_CONFIG_DIR."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class QuotaTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.sl = os.path.join(self.dir, "statusline")
        os.makedirs(self.sl)

    def tearDown(self):
        shutil.rmtree(self.dir)

    def put(self, sid, used, age, raw=None):
        path = os.path.join(self.sl, sid + ".json")
        with open(path, "w") as fh:
            fh.write(raw if raw is not None else json.dumps(
                {"rate_limits": {"seven_day": {"used_percentage": used}}}))
        t = time.time() - age
        os.utime(path, (t, t))

    def run_probe(self, *args, **kw):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.dir)
        p = subprocess.Popen([sys.executable, os.path.join(TOOLS, "plantree.py"),
                              "probe", "quota"] + list(args), env=env,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, universal_newlines=True)
        out, _ = p.communicate(kw.get("stdin", ""))
        return p.returncode, out

    def hook(self, sid):
        return json.dumps({"session_id": sid})

    def test_own_fresh_beats_other_fresh(self):
        self.put("me", 62, 10)
        self.put("other", 99, 1)
        self.assertEqual(self.run_probe("--max", "80", "--if-unknown", "no-go",
                                        stdin=self.hook("me")),
                         (0, "7d quota 62% (need <=80)\n"))

    def test_over_max_is_no_go(self):
        self.put("me", 90, 10)
        self.assertEqual(self.run_probe("--max", "80", "--if-unknown", "go",
                                        stdin=self.hook("me")),
                         (1, "7d quota 90% (need <=80)\n"))

    def test_own_stale_other_fresh(self):
        self.put("me", 10, 1000)
        self.put("other", 70, 20)
        self.assertEqual(self.run_probe("--max", "80", "--if-unknown", "no-go",
                                        stdin=self.hook("me")),
                         (0, "7d quota 70% (need <=80)\n"))

    def test_no_stdin_uses_freshest(self):
        self.put("a", 40, 100)
        self.put("b", 50, 5)
        self.assertEqual(self.run_probe("--max", "80", "--if-unknown", "no-go"),
                         (0, "7d quota 50% (need <=80)\n"))

    def test_all_stale_both_flags(self):
        self.put("a", 10, 400)
        self.put("b", 10, 900)
        for flag, code in (("go", 0), ("no-go", 1)):
            rc, out = self.run_probe("--max", "80", "--if-unknown", flag,
                                     stdin="not json")
            self.assertEqual(rc, code)
            self.assertRegex(out, r"^7d quota unknown \(freshest reading 4\d\ds old\)\n$")

    def test_max_age_flag(self):
        self.put("a", 10, 400)
        self.assertEqual(self.run_probe("--max", "80", "--max-age", "500",
                                        "--if-unknown", "no-go")[0], 0)

    def test_no_files(self):
        self.assertEqual(self.run_probe("--max", "80", "--if-unknown", "no-go"),
                         (1, "7d quota unknown (no readings)\n"))

    def test_malformed_and_missing_rate_limits_skipped(self):
        self.put("bad", 0, 1, raw="{not json")
        self.put("norl", 0, 2, raw="{}")
        self.put("good", 33, 50)
        self.assertEqual(self.run_probe("--max", "80", "--if-unknown", "no-go"),
                         (0, "7d quota 33% (need <=80)\n"))

    def test_only_unreadable_is_unknown(self):
        self.put("bad", 0, 1, raw="{not json")
        self.put("norl", 0, 2, raw='{"rate_limits": {}}')
        rc, out = self.run_probe("--max", "80", "--if-unknown", "go")
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("7d quota unknown"))

    def test_flags_required(self):
        self.assertEqual(self.run_probe("--max", "80")[0], 2)
        self.assertEqual(self.run_probe("--if-unknown", "go")[0], 2)


if __name__ == "__main__":
    unittest.main()

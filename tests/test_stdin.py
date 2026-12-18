"""The suite must not block on the caller's stdin: Claude Code's Bash tool hands
a child a socket that never closes, and a test that read it hung for 20-48 min."""
import os
import subprocess
import sys
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TESTS = os.path.dirname(os.path.abspath(__file__))
TIMEOUT = 120


def run_with_open_stdin(argv):
    """Run argv with a stdin pipe whose write end stays open; kill it on timeout."""
    proc = subprocess.Popen(argv, cwd=TESTS, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        out, _ = proc.communicate(timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        return None, "blocked: no exit within %d s with an open stdin" % TIMEOUT
    return proc.returncode, out.decode("utf-8", "replace")


class OpenStdin(unittest.TestCase):
    def test_gate_tests_finish_with_a_never_closing_stdin(self):
        # test_planrules.Gate once called plantree.main() in-process, which read
        # the suite's own stdin.
        code, out = run_with_open_stdin(
            [sys.executable, "-m", "unittest", "-q", "test_planrules.Gate"])
        self.assertEqual(code, 0, out)

    def test_run_sh_gives_the_suite_devnull_stdin(self):
        with open(os.path.join(TESTS, "run.sh")) as handle:
            self.assertIn("</dev/null", handle.read())


if __name__ == "__main__":
    unittest.main()

"""tui/test/parity/driver.py with stub interfaces: which tui runs, what it may delete,
what it compares. Stock itself is only driven by hand (tui/README.md)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARITY = os.path.join(TOOLS, "tui", "test", "parity")
sys.path.insert(0, PARITY)
import driver  # noqa: E402


def put(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(path, mode)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)


class Compare(Case):
    def test_only_paths_times_and_the_verb_are_ignored(self):
        a = " /tmp/a-1/sb-real/proj\n✻ Brewed for 0s · done 9:35 PM  \n✻ Percolating… (3s · ↓ 20 tokens)\n\n"
        b = " /home/x/w/sb-real/proj\n✻ Crunched for 1m 2s · done 21:36\n✻ Baking… (1m 4s · ↓ 20 tokens)\n"
        self.assertEqual(driver.normal(a), driver.normal(b))
        self.assertNotEqual(driver.normal(a), driver.normal(b.replace("20 tokens", "30 tokens")))
        self.assertNotEqual(driver.normal(a), driver.normal(b.replace("proj", "proj/sub")))

    def test_difference_and_missing_reference_count(self):
        for d, text in (("ref", "one\n"), ("cap", "two\n")):
            put("{}/{}/n.real.txt".format(self.tmp, d), text)
        ref, cap = self.tmp + "/ref", self.tmp + "/cap"
        self.assertTrue(driver.compare(ref, cap, ["n"]))
        self.assertFalse(driver.compare(ref, ref, ["n"]))
        self.assertTrue(driver.compare(ref, cap, ["absent"]))


class WorkDir(Case):
    def test_reference_and_foreign_directories_are_refused(self):
        put(self.tmp + "/ref/cap/00.real.txt", "x")
        ref = self.tmp + "/ref/cap"
        os.symlink(ref, self.tmp + "/alias")
        for path in (ref, self.tmp + "/ref", self.tmp + "/alias", ref + "/new"):
            with self.assertRaises(SystemExit):
                driver.work_dir(path, ref)
        with self.assertRaises(SystemExit):
            driver.work_dir(self.tmp + "/ref", None)   # not ours, not empty
        self.assertEqual(os.listdir(ref), ["00.real.txt"])

    def test_own_directory_is_reused(self):
        work = driver.work_dir(self.tmp + "/w", None)
        self.assertEqual(driver.work_dir(work, None), work)


@unittest.skipUnless(shutil.which("node") and shutil.which("tmux"), "needs node and tmux")
class Drive(Case):
    def test_runs_the_named_tui_beside_claude_and_stops_only_its_own(self):
        tui = self.tmp + "/some tui"
        sdk = "node_modules/@anthropic-ai/claude-agent-sdk"
        put(tui + "/package-lock.json", json.dumps({"packages": {sdk: {"version": "1"}}}))
        put(tui + "/" + sdk + "/package.json", '{"version": "1"}')
        put(tui + "/bin/claude-tui.js", "console.log('THE TUI', process.cwd(), process.env.ANTHROPIC_BASE_URL);"
                                        "setInterval(() => {}, 1e6);")
        put(self.tmp + "/bin/claude", '#!/bin/sh\necho "STOCK $PWD $HOME"\nexec sleep 1000\n', 0o755)
        env = dict(os.environ, PATH=self.tmp + "/bin" + os.pathsep + os.environ["PATH"])
        other = "bystander-{}".format(os.getpid())
        subprocess.run(["tmux", "-L", other, "-f", "/dev/null", "new-session", "-d", "sleep 1000"], env=env, check=True)
        self.addCleanup(subprocess.run, ["tmux", "-L", other, "kill-server"], env=env)
        work = self.tmp + "/w"
        r = subprocess.run([sys.executable, PARITY + "/driver.py", "--dir", work, "--tui", tui, "--settle", "3", "start"],
                           env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout)
        shown = {}
        for kind in ("real", "tui"):
            with open("{}/cap/00-start.{}.txt".format(work, kind)) as handle:
                shown[kind] = handle.read().replace("\n", "")
        self.assertIn("STOCK {0}/sb-real/proj {0}/sb-real/home".format(work), shown["real"])
        self.assertIn("THE TUI {}/sb-tui/proj http://127.0.0.1:".format(work), shown["tui"])
        self.assertEqual(subprocess.run(["tmux", "-L", other, "has-session"], env=env).returncode, 0)
        left = subprocess.run(["pgrep", "-f", work], stdout=subprocess.PIPE).stdout
        self.assertEqual(left, b"", "processes left running")


if __name__ == "__main__":
    unittest.main()

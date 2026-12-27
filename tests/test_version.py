"""`plaude --version` / `-V` / `plans --version`: one line, `plaude <short commit> <date>`, from the
tools checkout, answered by bin/plaude-shim before it looks for a Python. It never fails: anything
it cannot read is `plaude unknown`, exit 0. Each test runs the shim on a throwaway tools folder
with a PATH that holds no Python."""
import os
import shutil
import subprocess
import tempfile
import unittest
import hermetic  # noqa: F401
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIM = os.path.join(TOOLS, "bin", "plaude-shim")


class Version(unittest.TestCase):

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        # The entry points, linked as install.sh links them.
        self.links = os.path.join(self.tmp, "links")
        os.mkdir(self.links)
        for name in ("plaude", "plans"):
            os.symlink(SHIM, os.path.join(self.links, name))
        # What the shim may use, and no python: /usr/bin itself is not on PATH.
        self.path = os.path.join(self.tmp, "path")
        os.mkdir(self.path)
        for name in ("bash", "sh", "readlink", "git"):
            if shutil.which(name):
                os.symlink(shutil.which(name), os.path.join(self.path, name))
        self.tools = os.path.join(self.tmp, "tools")

    def git(self, *args, cwd=None):
        return subprocess.run(["git", "-C", cwd or self.tools, *args], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                              check=True).stdout.strip()

    def checkout(self, where=None):
        where = where or self.tools
        os.makedirs(where, exist_ok=True)
        self.git("init", "-q", cwd=where)
        with open(os.path.join(where, "plantui.py"), "w", encoding="utf-8") as handle:
            handle.write("raise SystemExit('the TUI must not start')\n")
        self.git("add", "plantui.py", cwd=where)
        self.git("commit", "-q", "-m", "one", cwd=where)
        return self.git("log", "-1", "--format=%h %cs", cwd=where)

    def run_shim(self, name="plaude", flag="--version", path=None):
        env = {k: v for k, v in os.environ.items() if k not in ("PLAUDE_PYTHON",)}
        env.update(PLAUDE_TOOLS=self.tools, PATH=path or self.path)
        bash = shutil.which("bash")
        return subprocess.run([bash, os.path.join(self.links, name), flag], env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, timeout=30)

    def assertPrints(self, line, **kwargs):
        result = self.run_shim(**kwargs)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, line + "\n", ""))

    def test_prints_the_short_commit_and_its_date(self):
        expected = self.checkout()
        self.assertRegex(expected, r"^[0-9a-f]{4,} \d{4}-\d{2}-\d{2}$")
        self.assertPrints("plaude " + expected)

    def test_short_flag_and_plans_print_the_same_line(self):
        expected = "plaude " + self.checkout()
        self.assertPrints(expected, flag="-V")
        self.assertPrints(expected, name="plans")
        self.assertPrints(expected, name="plans", flag="-V")

    def test_a_changed_tracked_file_is_dirty(self):
        expected = self.checkout()
        with open(os.path.join(self.tools, "plantui.py"), "a", encoding="utf-8") as handle:
            handle.write("# edited\n")
        self.assertPrints("plaude " + expected + " +dirty")

    def test_an_untracked_file_is_not_dirty(self):
        expected = self.checkout()
        with open(os.path.join(self.tools, "stray.txt"), "w", encoding="utf-8") as handle:
            handle.write("x\n")
        self.assertPrints("plaude " + expected)

    def test_a_folder_that_is_not_a_checkout_is_unknown(self):
        os.makedirs(self.tools)
        self.assertPrints("plaude unknown")

    def test_a_folder_inside_another_repository_is_unknown(self):
        outer = os.path.join(self.tmp, "outer")
        self.checkout(outer)
        self.tools = os.path.join(outer, "tools")
        os.makedirs(self.tools)
        self.assertPrints("plaude unknown")

    def test_a_missing_tools_folder_is_unknown(self):
        self.assertPrints("plaude unknown")

    def test_no_git_is_unknown(self):
        self.checkout()
        os.remove(os.path.join(self.path, "git"))
        self.assertPrints("plaude unknown")


if __name__ == "__main__":
    unittest.main()

"""The Python plaude runs: install.sh picks one >= 3.10 and writes the plaude-python wrapper,
and every command runs it (bin/plaude-findpython). Stub interpreters in a throwaway HOME: each
logs its name, reports the version it is given, and hands anything else to the real Python."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(TOOLS, "bin")

# Run with -c, a stub runs the code with its own sys.version_info, and without curses if so
# made; run on a file or stdin, it is the real Python.
STUB = """#!/bin/sh
echo "{path}" >> "{log}"
if [ "$1" = -c ]; then
    shift
    exec "{real}" -c 'import sys
sys.version_info = {version}
if not {curses}: sys.modules["curses"] = None
exec(sys.argv.pop(1))' "$@"
fi
exec "{real}" "$@"
"""


class InstallPython(unittest.TestCase):

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = os.path.join(self.tmp, "home")
        os.mkdir(self.home)
        self.log = os.path.join(self.tmp, "log")
        self.wrapper = os.path.join(self.home, ".local", "bin", "plaude-python")
        # everything the scripts need but no python: /usr/bin itself is not on PATH
        self.tools = os.path.join(self.tmp, "tools")
        os.mkdir(self.tools)
        for name in ("sh", "bash", "env", "readlink", "dirname", "basename", "cat", "grep", "sed",
                     "mkdir", "mv", "rm", "rmdir", "ln", "cmp", "cp", "chmod", "diff", "git", "id", "sleep"):
            if shutil.which(name):
                os.symlink(shutil.which(name), os.path.join(self.tools, name))
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("CLAUDE_CONFIG_DIR", "PLAUDE_PYTHON", "PLAUDE_TMUX", "CLAUDE_CODE_SESSION_ID")}
        self.env.update(HOME=self.home, PLAUDE_TOOLS=TOOLS, PATH=self.tools)

    def stub(self, where, version, curses=True, on_path=True):
        path = os.path.join(self.tmp, where)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(STUB.format(path=path, log=self.log, real=sys.executable,
                                     version=version, curses=curses))
        os.chmod(path, 0o755)
        folder = os.path.dirname(path)
        if on_path and folder not in self.env["PATH"].split(os.pathsep):
            self.env["PATH"] += os.pathsep + folder
        return path

    def run_(self, *argv, **env):
        return subprocess.run(argv, env=dict(self.env, **env), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True, cwd=self.tmp)

    def install(self, code=0, **env):
        done = self.run_("sh", os.path.join(TOOLS, "install.sh"), **env)
        self.assertEqual(done.returncode, code, done.stdout)
        return done.stdout

    def read(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def last(self):
        """The stub that ran last: the interpreter a command ended up on."""
        with open(self.log, encoding="utf-8") as handle:
            return handle.read().split("\n")[-2]

    def chosen(self):
        with open(self.wrapper, encoding="utf-8") as handle:
            return handle.read().split("exec '")[1].split("'")[0]

    def pick(self, **env):
        """The Python a fresh install without a terminal names, the machine's own unseen."""
        if not os.path.isdir(os.path.join(self.tmp, "checkout")):
            self.checkout()
        copy = os.path.join(self.tmp, "checkout")
        if os.path.exists(self.wrapper):
            os.remove(self.wrapper)
        done = self.run_("sh", os.path.join(copy, "install.sh"), PLAUDE_TOOLS=copy, **env)
        self.assertEqual(done.returncode, 0, done.stdout)
        return self.chosen()

    def test_first_python3_too_old(self):
        self.stub("a/python3", (3, 6, 8))
        good = self.stub("b/python3", (3, 10, 2))
        self.install()
        self.assertEqual(self.chosen(), good)
        self.assertFalse(os.path.islink(self.wrapper))
        self.assertTrue(os.access(self.wrapper, os.X_OK))
        self.assertEqual(self.run_(self.wrapper, "-c", "print(sys.version_info[1])").stdout, "10\n")
        self.assertIn("already        " + self.wrapper, self.install())

    def test_order(self):
        """$PLAUDE_PYTHON, then python3, then python3.10 and later."""
        versioned = self.stub("a/python3.11", (3, 11, 0))
        self.stub("a/python3.9", (3, 11, 0))
        self.assertEqual(self.pick(), versioned)
        plain = self.stub("b/python3", (3, 12, 0))
        self.assertEqual(self.pick(), plain)
        named = self.stub("c/mine", (3, 10, 0), on_path=False)
        self.assertEqual(self.pick(PLAUDE_PYTHON=named), named)

    def test_prefers_curses(self):
        bare = self.stub("a/python3", (3, 12, 0), curses=False)
        full = self.stub("b/python3", (3, 10, 0))
        self.assertEqual(self.pick(), full)
        os.remove(full)
        self.assertEqual(self.pick(), bare)

    def test_no_curses_is_a_warning(self):
        copy = self.checkout()
        bare = self.stub("a/python3", (3, 12, 0), curses=False)
        done = self.run_("sh", os.path.join(copy, "install.sh"), PLAUDE_TOOLS=copy)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("warning        " + bare + " has no curses", done.stdout)
        self.assertEqual(self.chosen(), bare)

    def checkout(self):
        """A copy of this checkout that looks for Pythons on $PATH and in the throwaway HOME
        only, not in the machine's own directories."""
        copy = os.path.join(self.tmp, "checkout")
        shutil.copytree(TOOLS, copy, ignore=shutil.ignore_patterns(".git", ".claude", "tests",
                                                                   "__pycache__"))
        path = os.path.join(copy, "bin", "plaude-findpython")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text.replace("FP_SYSTEM=/usr/bin:/usr/local/bin", "FP_SYSTEM=" + self.tmp + "/system")
                         .replace("FP_OPT=/opt", "FP_OPT=" + self.tmp + "/opt"))
        return copy

    def test_none_writes_nothing(self):
        copy = self.checkout()
        old = self.stub("a/python3", (3, 6, 8))
        done = self.run_("sh", os.path.join(copy, "install.sh"), PLAUDE_TOOLS=copy)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("3.10", done.stdout)
        self.assertRegex(done.stdout, old + r" +3\.6\.8, below the 3\.10 floor")
        self.assertEqual(os.listdir(self.home), [])

    def test_venv_survives(self):
        venv = os.path.join(self.tmp, "it's a venv")
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", venv], check=True)
        self.install(PLAUDE_PYTHON=os.path.join(venv, "bin", "python3"))
        out = self.run_(self.wrapper, "-c", "import sys; print(sys.prefix)").stdout
        self.assertEqual(out, venv + "\n")

    def test_shim_directory_is_resolved(self):
        """A pyenv or asdf shim changes Python with the directory: the wrapper names the
        interpreter behind it."""
        self.stub("pyenv/shims/python3", (3, 12, 0))
        self.install()
        self.assertEqual(self.chosen(), sys.executable)

    def test_replaces_a_link_not_its_target(self):
        good = self.stub("a/python3", (3, 12, 0))
        before = self.read(good)
        os.makedirs(os.path.dirname(self.wrapper))
        os.symlink(good, self.wrapper)
        self.install()
        self.assertFalse(os.path.islink(self.wrapper))
        self.assertEqual(self.read(good), before)

    def test_never_names_itself(self):
        good = self.stub("a/python3", (3, 12, 0))
        self.install()
        self.install(PLAUDE_PYTHON=self.wrapper)
        self.assertEqual(self.chosen(), good)

    def commands(self):
        return ([os.path.join(self.home, ".local", "bin", "plans"), "--help"],
                [os.path.join(self.home, ".local", "bin", "plaude"), "--help"],
                [os.path.join(BIN, "plaude-thread"), "--session", "s", "cue"],
                ["sh", os.path.join(BIN, "plaude-mute"), "--icon"])

    def test_every_command_runs_the_wrapper(self):
        picked = self.stub("a/python3", (3, 12, 0))
        self.install()
        self.env["PATH"] = self.tools  # the picked one is no longer on PATH
        self.stub("b/python3", (3, 13, 0))
        for argv in self.commands():
            open(self.log, "w").close()
            done = self.run_(*argv)
            self.assertEqual(done.returncode, 0, done.stdout)
            self.assertNotIn("?", done.stdout[:3])
            self.assertEqual(self.last(), picked, argv)

    def test_without_a_wrapper_commands_search(self):
        self.stub("a/python3", (3, 12, 0))
        self.install()
        os.remove(self.wrapper)
        self.env["PATH"] = self.tools
        self.stub("b/python3", (3, 6, 8))
        good = self.stub("c/python3", (3, 10, 0))
        for argv in self.commands():
            open(self.log, "w").close()
            done = self.run_(*argv)
            self.assertEqual(done.returncode, 0, done.stdout)
            self.assertEqual(self.last(), good, argv)

    def test_a_gone_python_is_named_and_not_replaced(self):
        gone = self.stub("a/python3", (3, 12, 0))
        self.install()
        os.remove(gone)
        self.stub("b/python3", (3, 12, 0))
        said = "plaude: its Python is gone: {}. Run plaude's install.sh again.\n".format(gone)
        plans, plaude, thread, mute = self.commands()
        for argv in ([self.wrapper, "-c", "pass"], plans, plaude, thread):
            done = self.run_(*argv)
            self.assertEqual((done.returncode, done.stdout), (127, said), argv)
        done = self.run_(*mute)
        self.assertEqual((done.returncode, done.stdout), (0, said + "[?]\n"))
        done = self.run_(plans[0], "gate")
        self.assertEqual((done.returncode, done.stdout), (0, ""))

    def test_commands_refuse_below_the_floor(self):
        copy = self.checkout()
        self.stub("a/python3", (3, 9, 18))
        plans = os.path.join(self.tmp, "plans")
        os.symlink(os.path.join(copy, "bin", "plaude-shim"), plans)
        done = self.run_(plans, "--help", PLAUDE_TOOLS=copy)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("3.9.18, below the 3.10 floor", done.stdout)
        self.assertEqual(self.run_(plans, "gate", PLAUDE_TOOLS=copy).returncode, 0)
        done = self.run_(os.path.join(copy, "bin", "plaude-thread"), "list")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("3.10", done.stdout)
        done = self.run_("sh", os.path.join(copy, "bin", "plaude-mute"), "--icon")
        self.assertEqual(done.stdout, "[?]\n")

    def test_doctor_floor(self):
        sys.path.insert(0, TOOLS)
        self.addCleanup(sys.path.remove, TOOLS)
        import plandoctor
        self.assertEqual(plandoctor.FLOOR, (3, 10))


if __name__ == "__main__":
    unittest.main()

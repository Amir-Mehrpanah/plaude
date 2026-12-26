"""plans doctor: the Python the installed hooks run, their imports, and plaude's real screen.
An install into a throwaway HOME, with stub interpreters (test_install_python)."""
import glob
import json
import os
import shutil
import subprocess
import sys
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

import test_install_python as base

sys.path.insert(0, base.TOOLS)
import plandoctor  # noqa: E402


class Doctor(base.InstallPython):

    def setUp(self):
        super().setUp()
        self.copy = self.checkout()
        self.env["PLAUDE_TOOLS"] = self.copy
        self.python = self.stub("a/python3", (3, 12, 0))
        done = self.run_("sh", os.path.join(self.copy, "install.sh"))
        self.assertEqual(done.returncode, 0, done.stdout)

    def ask(self, call):
        code = "import json, plandoctor, plantui; print(json.dumps(plandoctor.{}))".format(call)
        done = subprocess.run([sys.executable, "-c", code], env=self.env, cwd=self.copy,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              universal_newlines=True, check=True)
        return json.loads(done.stdout)

    def one_failure(self, *words):
        found = self.ask("check_binding_python(plantui)")
        bad = [line for line in found if line[0] != "ok"]
        self.assertEqual([line[0] for line in bad], ["FAIL"], found)
        for word in words + ("install.sh",):
            self.assertIn(word, bad[0][2])
        self.assertNotIn("\n", bad[0][2])

    def hook(self, name, text, mode="a"):
        with open(os.path.join(self.copy, "hooks", name), mode, encoding="utf-8") as handle:
            handle.write(text)

    def files(self):
        """{path: content} of the throwaway HOME, which holds the config directory."""
        return {os.path.join(folder, name): self.read(os.path.join(folder, name))
                for folder, _, names in os.walk(self.home)
                for name in names if "__pycache__" not in folder}

    def settings(self, change):
        path = os.path.join(self.home, ".claude", "settings.json")
        text = change(self.read(path))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_good_install(self):
        before = self.files()
        found = self.ask("check_binding_python(plantui)")
        self.assertEqual([line[:2] for line in found], [["ok", "binding python"], ["ok", "hooks"]])
        self.assertTrue(found[0][2].startswith(self.wrapper + " -> /"), found)
        self.assertTrue(found[0][2].endswith(", 3.12.0"), found)
        self.assertEqual(self.files(), before)  # importing did none of the hooks' work

    def test_old_python(self):
        self.stub("a/python3", (3, 6, 8))
        self.one_failure("3.6.8", "3.10")

    def test_missing_wrapper(self):
        os.remove(self.wrapper)
        self.one_failure(self.wrapper, "missing")

    def test_gone_python(self):
        os.remove(self.python)
        self.one_failure(self.python, "gone")

    def test_hook_that_fails_to_import(self):
        self.hook("kwmatch.py", "import no_such_module\n", "w")
        self.one_failure("kwmatch.py", "no_such_module")

    def test_timestamps_that_do_not_parse(self):
        self.hook("threads.py", "\ndef epoch(stamp):\n    return None\n")
        self.one_failure("threads.py", "timestamp")

    def test_main_is_not_run(self):
        mark = os.path.join(self.tmp, "ran")
        self.hook("kwmatch.py", "if __name__ == '__main__':\n    open({!r}, 'w')\n".format(mark), "w")
        self.assertEqual(self.ask("check_binding_python(plantui)")[1][0], "ok")
        self.assertFalse(os.path.exists(mark))

    def test_hooks_on_another_python(self):
        """The interpreter is read from the commands, not assumed to be the wrapper."""
        old = self.stub("old/python3", (3, 6, 8), on_path=False)
        self.settings(lambda text: text.replace("~/.local/bin/plaude-python", old))
        self.one_failure(old, "3.6.8", ".py (and ", "remove that entry from settings.json")

    def test_hook_of_another_tool(self):
        """Not plaude's, whether its folder is there or gone."""
        there = os.path.join(self.tmp, "other", "hooks")
        os.makedirs(there)

        def add(text):
            found = json.loads(text)
            for folder in (there, "/no/such/tool/hooks"):
                found["hooks"]["Stop"].append({"hooks": [
                    {"type": "command", "command": "python3 {}/notify.py".format(folder)}]})
            return json.dumps(found)

        self.settings(add)
        found = self.ask("check_binding_python(plantui)")
        self.assertEqual([line[:2] for line in found], [["ok", "binding python"], ["ok", "hooks"]])

    def test_checkout_that_is_gone(self):
        """An install leaves its entries, so the line says to remove them."""
        self.settings(lambda text: text.replace(self.copy, "/no/such/plaude"))
        self.one_failure("/no/such/plaude/hooks is gone", "remove its hooks from settings.json")

    def test_imports_do_no_work(self):
        """No module in hooks/ writes, deletes, connects or starts a program when imported."""
        audit = """
import sys
def audit(event, args):
    if (event == "open" and isinstance(args[1], str) and set(args[1]) & set("wax+")
            or event in ("os.mkdir", "os.remove", "os.rename", "os.rmdir", "os.kill", "os.fork",
                         "os.system", "os.exec", "os.posix_spawn", "subprocess.Popen",
                         "socket.connect", "socket.bind")):
        raise RuntimeError("work at import: " + event)
sys.addaudithook(audit)
"""
        scripts = sorted(glob.glob(os.path.join(self.copy, "hooks", "*.py")))

        def run():
            return subprocess.run([sys.executable, "-c", audit + plandoctor.IMPORT_HOOKS] + scripts,
                                  env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  universal_newlines=True, check=True).stdout

        self.assertEqual(run(), "done {}\n".format(len(scripts)))
        self.hook("kwmatch.py", "\nopen({!r}, 'w')\n".format(os.path.join(self.tmp, "ran")))
        self.assertIn("kwmatch.py: RuntimeError: work at import", run())

    def test_screen_without_tmux(self):
        self.assertEqual(self.ask("check_screen()"), [["warn", "screen", "skipped -- no tmux"]])

    def test_screen_when_tmux_fails(self):
        path = os.path.join(self.tmp, "a", "tmux")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\necho 'no server here' >&2\nexit 1\n")
        os.chmod(path, 0o755)
        self.assertEqual(self.screen(), [
            "FAIL", "screen", "not checked, tmux does not start: no server here -- fix tmux, "
                              "then run plans doctor again"])

    def screen(self):
        self.env["PATH"] = os.pathsep.join((os.path.dirname(self.wrapper), self.env["PATH"],
                                            os.environ["PATH"]))
        # an older plaude's state, which only a run on the default tree may move
        with open(os.path.join(self.home, ".claude", "plaude-collapsed.json"), "w",
                  encoding="utf-8") as handle:
            handle.write("[]")
        files, before = self.files(), set(glob.glob("/tmp/plans-doctor-*"))
        found = self.ask("check_screen()")
        self.assertEqual(self.files(), files)
        self.assertEqual(set(glob.glob("/tmp/plans-doctor-*")) - before, set())
        self.assertEqual(len(found), 1)
        return found[0]

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_screen_opens(self):
        self.assertEqual(self.screen(), ["ok", "screen", "plaude opens"])

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_whole_doctor(self):
        """The installed `plans doctor`, with a stub claude: no failure."""
        self.stub("a/claude", (3, 12, 0))
        found = self.run_(os.path.join(os.path.dirname(self.wrapper), "plans"), "doctor",
                          TMUX_TMPDIR=self.tmp, PATH=os.pathsep.join(
                              (os.path.dirname(self.wrapper), self.env["PATH"], os.environ["PATH"])))
        self.assertEqual(found.returncode, 0, found.stdout)
        for words in (r"ok +binding python ", r"ok +hooks +all ", r"ok +screen +plaude opens"):
            self.assertRegex(found.stdout, words)

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_first_install(self):
        """It ends in exit 0 and names the first step; a wrong PLANS_DIR fails."""
        self.stub("a/claude", (3, 12, 0))
        shutil.rmtree(os.path.join(self.home, ".claude"))
        env = {"PLAUDE_INSTALL_NO_DOCTOR": "", "TMUX_TMPDIR": self.tmp, "PATH": os.pathsep.join(
            (os.path.dirname(self.wrapper), self.env["PATH"], os.environ["PATH"]))}
        script = os.path.join(self.copy, "install.sh")
        done = self.run_("sh", script, **env)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertRegex(done.stdout, r"ok +plans dir .*plaude -n NAME")
        done = self.run_("sh", script, PLANS_DIR=os.path.join(self.tmp, "gone"), **env)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertRegex(done.stdout, r"FAIL +plans dir .*gone does not exist")

    def test_plans_dir(self):
        """Only the default folder may be absent; a loose file in it is no project."""
        plans = os.path.join(self.home, ".claude", "plans")
        shutil.rmtree(plans)
        first = ["ok", "plans dir", plans + " -- no project yet, start one with: plaude -n NAME"]
        self.assertEqual(self.ask("check_dirs(plandoctor.plantree.PLANS_DIR)"), [first])
        self.assertFalse(os.path.exists(plans))
        self.assertEqual(self.ask("check_dirs({!r})".format(plans + "/gone"))[0][0], "FAIL")
        os.symlink(os.path.join(self.tmp, "gone"), plans)
        self.assertEqual(self.ask("check_dirs(plandoctor.plantree.PLANS_DIR)")[0][0], "FAIL")
        os.remove(plans)
        os.makedirs(plans)
        with open(os.path.join(plans, "quiet-mapping-fox.md"), "w", encoding="utf-8") as handle:
            handle.write("# A plan-mode file\n")
        self.assertEqual(self.ask("check_dirs(plandoctor.plantree.PLANS_DIR)")[0], first)
        os.makedirs(os.path.join(plans, "one"))
        self.assertEqual(self.ask("check_dirs(plandoctor.plantree.PLANS_DIR)")[0],
                         ["ok", "plans dir", plans])

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_screen_that_closes(self):
        """What the old-tmux bug did: --help works, but plaude ends inside its new server."""
        path = os.path.join(self.copy, "plantui.py")
        text = self.read(path)
        call = "    curses.wrapper(loop, "
        self.assertIn(call, text)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text.replace(call, "    sys.exit('no screen')\n" + call))
        verdict, _, detail = self.screen()
        self.assertEqual(verdict, "FAIL", detail)
        self.assertIn("no screen -- run plaude", detail)


# only this module's tests: the inherited ones run in test_install_python
for name in dir(base.InstallPython):
    if name.startswith("test_"):
        setattr(Doctor, name, None)


def load_tests(loader, _tests, _pattern):
    return loader.loadTestsFromTestCase(Doctor)


if __name__ == "__main__":
    unittest.main()

"""install.sh asks which Python runs plaude: the search, the menu on a pty, and the answer
without a terminal. Stub interpreters in a throwaway HOME, installed from a copy of the
checkout that never looks in this machine's own directories."""
import json
import os
import pty
import re
import select
import signal
import subprocess
import time
import unittest
import notifyguard  # noqa: F401

import test_install_python as base

ASK = "Number or path"
YES_NO = "[y/N]"  # a question on the statusLine, denies or preferences


class InstallChoice(base.InstallPython):
    """The parent's stubs and helpers; its tests run in their own module."""

    def setUp(self):
        base.InstallPython.setUp(self)
        self.copy = self.checkout()
        self.env.update(PLAUDE_TOOLS=self.copy, PLAUDE_INSTALL_NO_DOCTOR="1")
        for name in ("HOMEBREW_PREFIX", "CONDA_PREFIX", "PYENV_ROOT"):
            self.env.pop(name, None)
        self.argv = ["sh", os.path.join(self.copy, "install.sh")]

    def shell_only(self, where):
        """A Python that runs only with a variable of this shell, as a module's may."""
        path = self.stub(where, (3, 13, 0))
        text = self.read(path)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text.replace("#!/bin/sh\n", '#!/bin/sh\n[ -n "$MODULE" ] || exit 1\n'))
        self.env["MODULE"] = "1"
        return path

    def quiet(self, code=0, **env):
        done = self.run_(*self.argv, **env)
        self.assertEqual(done.returncode, code, done.stdout)
        return done.stdout

    def ask(self, *replies, code=0, stop=None, consent=()):
        """The installer on a pty: each reply is typed at the next prompt; `stop` is a signal
        sent at the prompt after them. `consent` answers the yes/no questions, else Enter does; a signal is sent. What it
        printed."""
        master, slave = pty.openpty()
        proc = subprocess.Popen(self.argv, env=self.env, cwd=self.tmp, stdin=slave,
                                stdout=slave, stderr=slave, start_new_session=True)
        os.close(slave)
        self.addCleanup(os.close, master)
        out, seen, replies = "", 0, list(replies)
        agreed, consent = 0, list(consent)
        deadline = time.time() + 60
        while time.time() < deadline:
            if select.select([master], [], [], 0.5)[0]:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    break
                if not data:
                    break
                out += data.decode("utf-8", "replace")
            if out.count(ASK) > seen:
                seen += 1
                if replies:
                    os.write(master, (replies.pop(0) + "\n").encode())
                elif stop:
                    os.killpg(proc.pid, stop)
            if out.count(YES_NO) > agreed:
                agreed += 1
                reply = consent.pop(0) if consent else ""
                if isinstance(reply, signal.Signals):
                    os.killpg(proc.pid, reply)
                else:
                    os.write(master, (reply if reply == "\x04" else reply + "\n").encode())
        else:
            proc.kill()
            self.fail("the installer hangs: " + out)
        proc.wait()
        if code is not None:
            self.assertEqual(proc.returncode, code, out)
        return out.replace("\r\n", "\n")

    def settings(self, name="settings.json"):
        with open(os.path.join(self.home, ".claude", name), encoding="utf-8") as handle:
            return json.load(handle)

    def test_denies_and_preferences_are_asked_once(self):
        self.stub("a/python3", (3, 12, 0))
        out = self.ask("")
        self.assertEqual(out.count(YES_NO), 2)
        self.assertIn("plaude suggests these denied tools (13): NotebookEdit, ", out)
        self.assertRegex(out, r"plaude suggests these preferences \(\d+\): .*theme, .*skillOverrides \(\d+\)")
        data = self.settings()
        self.assertNotIn("deny", data["permissions"])
        self.assertNotIn("theme", data)
        self.assertIn("hooks", data)
        # Enter was an answer: neither question comes again
        self.assertNotIn(YES_NO, self.ask(""))
        self.assertNotIn("not added", self.quiet())
        self.assertEqual(self.settings(), data)

    def test_yes_adds_and_only_a_new_entry_is_asked_about(self):
        self.stub("a/python3", (3, 12, 0))
        self.ask("", consent=["y"])
        data = self.settings()
        self.assertEqual(len(data["permissions"]["deny"]), 13)
        self.assertNotIn("theme", data)
        path = os.path.join(self.copy, "templates", "settings.json")
        with open(path, encoding="utf-8") as handle:
            template = json.load(handle)
        template["permissions"]["deny"].append("NewTool")
        template["skillOverrides"]["new"] = "off"
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(template, handle)
        out = self.ask("", consent=["n", "yes"])
        self.assertIn("plaude suggests these denied tools (1): NewTool\n", out)
        self.assertIn("plaude suggests these preferences (1): skillOverrides.new\n", out)
        data["skillOverrides"] = {"new": "off"}
        self.assertEqual(self.settings(), data)

    def test_another_statusline_is_asked_about_once(self):
        self.stub("a/python3", (3, 12, 0))
        path = os.path.join(self.home, ".claude", "settings.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)

        def other(command):
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"statusLine": {"type": "command", "command": command}}, handle)

        other("npx one")
        out = self.ask("")
        self.assertIn("Your statusLine is not plaude's (1): npx one\nReplace it? [y/N]", out)
        self.assertEqual(self.settings()["statusLine"]["command"], "npx one")
        out = self.ask("")
        self.assertNotIn(YES_NO, out)
        self.assertIn("your statusLine: plaude cannot show", out)
        other("npx two")
        self.assertEqual(self.ask("", consent=["y"]).count(YES_NO), 1)
        self.assertIn("statusline-command.sh", self.settings()["statusLine"]["command"])

    def test_an_end_of_input_is_no_answer(self):
        self.stub("a/python3", (3, 12, 0))
        out = self.ask("", consent=["\x04"])
        self.assertIn("to add them: install.sh --with-denies", out)
        self.assertEqual(self.ask("").count(YES_NO), 1)

    def test_an_interrupted_question_leaves_the_settings(self):
        self.stub("a/python3", (3, 12, 0))
        out = self.ask("", consent=[signal.SIGINT], code=None)
        self.assertNotIn("Traceback", out)
        self.assertNotIn("Not touched", out)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".claude", "settings.json")))

    def test_enter_takes_the_first_good_one(self):
        self.stub("old/python3", (3, 6, 8))
        self.stub("a/python3", (3, 12, 0), curses=False)
        full = self.stub("b/python3", (3, 11, 4))
        out = self.ask("")
        self.assertRegex(out, r"\n   1  \S+/a/python3  3\.12\.0, \d+ ms, no curses")
        self.assertRegex(out, r"\n \* 2  \S+/b/python3  3\.11\.4, \d+ ms\n")
        self.assertNotIn("old/python3", out.split(ASK)[0])
        self.assertEqual(self.chosen(), full)

    def test_one_candidate_is_shown_too(self):
        only = self.stub("a/python3", (3, 12, 0))
        self.assertIn(only, self.ask("").split(ASK)[0])
        self.assertEqual(self.chosen(), only)

    def test_a_number_and_then_enter_keeps_it(self):
        self.stub("a/python3", (3, 12, 0))
        second = self.stub("b/python3", (3, 11, 0))
        self.ask("7", "2")
        self.assertEqual(self.chosen(), second)
        self.assertIn("already        " + self.wrapper, self.ask(""))
        self.assertEqual(self.chosen(), second)
        self.quiet()
        self.assertEqual(self.chosen(), second)

    def test_a_typed_path_is_checked(self):
        self.stub("a/python3", (3, 12, 0))
        old = self.stub("else/old", (3, 9, 1), on_path=False)
        good = self.stub("else/it's mine", (3, 10, 0), on_path=False)
        out = self.ask("/no/such", old, self.tmp, good)
        self.assertIn("/no/such: not there", out)
        self.assertIn(old + ": 3.9.1, below the 3.10 floor", out)
        self.assertIn(self.tmp + ": not a program", out)
        self.assertEqual(self.run_(self.wrapper, "-c", "print(1)").stdout, "1\n")
        self.assertEqual(self.last(), good)
        self.assertIn(good, self.ask("").split(ASK)[0])  # saved, so listed, and the default
        self.assertEqual(self.run_(self.wrapper, "-c", "print(1)").stdout, "1\n")
        self.assertEqual(self.last(), good)

    def test_an_interrupted_menu_writes_nothing(self):
        self.stub("a/python3", (3, 12, 0))
        self.ask(stop=signal.SIGINT, code=None)
        self.assertEqual(os.listdir(self.home), [])
        self.ask("")
        before = self.read(self.wrapper)
        self.stub("b/python3", (3, 11, 0))
        self.ask("\x04", code=1)
        self.ask(stop=signal.SIGINT, code=None)
        self.assertEqual(self.read(self.wrapper), before)
        self.assertEqual(self.run_(self.wrapper, "-c", "print(1)").stdout, "1\n")

    def test_no_terminal_keeps_the_saved_one(self):
        saved = self.stub("z/python3", (3, 12, 0))
        self.assertIn(self.wrapper + " -> " + saved, self.quiet())
        self.env["PATH"] = self.tools
        other = self.stub("a/python3", (3, 13, 0))
        self.assertIn(self.wrapper + " -> " + saved, self.quiet())
        os.remove(saved)
        self.assertIn(self.wrapper + " -> " + other, self.quiet())

    def test_a_gone_saved_one_is_named(self):
        saved = self.stub("a/python3", (3, 12, 0))
        self.quiet()
        os.remove(saved)
        other = self.stub("b/python3", (3, 12, 0))
        self.assertIn("The saved one is gone: " + saved, self.ask(""))
        self.assertEqual(self.chosen(), other)

    def test_plaude_python_overrides(self):
        self.stub("a/python3", (3, 12, 0))
        named = self.stub("else/mine", (3, 10, 0), on_path=False)
        old = self.stub("else/old", (3, 6, 8), on_path=False)
        self.assertIn("below the 3.10 floor", self.quiet(2, PLAUDE_PYTHON=old))
        self.assertEqual(os.listdir(self.home), [])
        self.quiet(PLAUDE_PYTHON=named)
        self.assertEqual(self.chosen(), named)
        self.env["PLAUDE_PYTHON"] = named
        self.assertNotIn(ASK, self.ask())
        self.env["PLAUDE_PYTHON"] = old
        self.assertNotIn(ASK, self.ask(code=2))
        self.assertEqual(self.chosen(), named)

    def test_one_that_needs_this_shell_is_never_the_default(self):
        module = self.shell_only("a/python3")
        self.assertIn("only with this shell's variables", self.quiet(2))
        plain = self.stub("b/python3", (3, 11, 0))
        self.assertRegex(self.ask(""), r"\n   1  \S+/a/python3 .*only with this shell's variables")
        self.assertEqual(self.chosen(), plain)
        self.ask("2")  # the saved one is first, the module's second
        self.assertEqual(self.chosen(), module)
        self.quiet()
        self.assertEqual(self.chosen(), plain)

    def hang(self, where, when="", on_path=True):
        """A Python that never answers, or only when the shell test `when` holds."""
        path = self.stub(where, (3, 12, 0), on_path=on_path)
        script = os.path.join(self.copy, "install.sh")
        text = self.read(script)
        self.assertRegex(text, r"\nLIMIT=\d+\n")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(re.sub(r"\nLIMIT=\d+\n", "\nLIMIT=2\n", text))
        text = self.read(path)
        # by its absolute path: a bare sleep is not on this PATH. Its child holds the output.
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text.replace("#!/bin/sh\n", "#!/bin/sh\nif %s; then echo $$ >> '%s'; "
                                      "/bin/sleep 300; exit; fi\n"
                                      % (when or "true", self.tmp + "/hung")))
        return path

    def assert_ended(self):
        """Every hung Python was started and is ended."""
        pids = [int(pid) for pid in self.read(self.tmp + "/hung").split()]
        self.assertTrue(pids)
        deadline = time.time() + 10
        for pid in pids:
            while time.time() < deadline:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.1)
            else:
                self.fail("still running: %d" % pid)

    def test_a_hung_one_is_skipped_and_named(self):
        saved = self.stub("z/python3", (3, 12, 0))
        self.quiet()
        self.env["PATH"] = self.tools
        hung = self.hang("a/python3")
        shim = self.hang("shims/python3")
        out = self.ask("").split(ASK)[0]
        for path in (hung, shim):
            self.assertIn("Skipped %s: no answer in 2 s\n" % path, out)
            self.assertNotIn(path + "  ", out)
        self.assertEqual(self.chosen(), saved)
        self.assert_ended()

    def test_a_hung_saved_one_is_named(self):
        saved = self.stub("a/python3", (3, 12, 0))
        self.quiet()
        self.hang("a/python3")
        before = self.read(self.wrapper)
        self.assertIn("Skipped %s: no answer in 2 s" % saved, self.quiet(2))
        self.assertEqual(self.read(self.wrapper), before)
        other = self.stub("b/python3", (3, 11, 0))
        self.assertIn("Skipped %s: no answer in 2 s" % saved, self.ask(""))
        self.assertEqual(self.chosen(), other)

    def test_a_hung_typed_or_named_one_is_refused(self):
        good = self.stub("a/python3", (3, 12, 0))
        hung = self.hang("else/hung", on_path=False)
        self.assertIn(hung + ": no answer in 2 s", self.quiet(2, PLAUDE_PYTHON=hung))
        self.assertEqual(os.listdir(self.home), [])
        self.assertIn(hung + ": no answer in 2 s", self.ask(hung, ""))
        self.assertEqual(self.chosen(), good)

    def test_one_that_hangs_without_this_shell_is_marked(self):
        self.env["MODULE"] = "1"
        self.hang("a/python3", when='[ -z "$MODULE" ]')
        plain = self.stub("b/python3", (3, 11, 0))
        self.assertRegex(self.ask(""), r"\n   1  \S+/a/python3 .*only with this shell's variables")
        self.assertEqual(self.chosen(), plain)

    def test_the_usual_directories_are_searched(self):
        self.env.update(HOMEBREW_PREFIX=self.tmp + "/brew", CONDA_PREFIX=self.tmp + "/conda",
                        PYENV_ROOT=self.tmp + "/pyenv")
        os.mkdir(os.path.join(self.home, ".conda"))
        with open(os.path.join(self.home, ".conda", "environments.txt"), "w") as handle:
            handle.write(self.tmp + "/my env\n" + self.tmp + "/removed\n")
        places = ["system/python3", "system/python3.12", "home/.local/bin/python3.11",
                  "opt/thing/bin/python3", "brew/bin/python3.13", "brew/opt/python@3.14/bin/python3.14",
                  "conda/bin/python3", "my env/bin/python3", "pyenv/versions/3.12.1/bin/python3"]
        for place in places:
            self.stub(place, (3, 12, 0), on_path=False)
        for place in ("system/python3-config", "system/python3.12-config", "system/python3.12m"):
            self.stub(place, (3, 12, 0), on_path=False)
        out = self.ask("").split(ASK)[0]
        for place in places:
            self.assertIn(" " + os.path.join(self.tmp, place) + "  ", out)
        self.assertNotIn("config", out)
        self.assertNotIn("3.12m", out)

    def test_one_file_is_listed_once_as_found(self):
        real = self.stub("cellar/python3.12", (3, 12, 0), on_path=False)
        for name in ("a", "b"):
            folder = os.path.join(self.tmp, name)
            os.mkdir(folder)
            os.symlink(real, os.path.join(folder, "python3"))
            self.env["PATH"] += os.pathsep + folder
        out = self.ask("").split(ASK)[0]
        self.assertNotIn("/b/python3", out)
        self.assertEqual(self.chosen(), os.path.join(self.tmp, "a", "python3"))

    def test_key_presses_run_the_wrapper(self):
        import sys
        self.stub("a/python3", (3, 12, 0))
        self.quiet()
        done = subprocess.run([sys.executable, "-c",
                               "import plantui; print(plantui.key_path_python())"],
                              env=self.env, cwd=self.copy, stdout=subprocess.PIPE,
                              universal_newlines=True)
        self.assertEqual(done.stdout, self.wrapper + "\n")

    def test_doctor_checks_the_wrapper(self):
        import sys

        def doctor():
            code = ("import plandoctor, plantui; "
                    "print(*plandoctor.check_binding_python(plantui)[0], sep='|')")
            return subprocess.run([sys.executable, "-c", code], env=self.env, cwd=self.copy,
                                  stdout=subprocess.PIPE, universal_newlines=True,
                                  check=True).stdout

        self.assertTrue(doctor().startswith("warn|binding python|"))
        saved = self.stub("a/python3", (3, 12, 0))
        self.quiet()
        self.assertTrue(doctor().startswith("ok|binding python|" + self.wrapper))
        os.remove(saved)
        out = doctor()
        self.assertTrue(out.startswith("FAIL|binding python|"), out)
        self.assertIn("install.sh", out)


# only this module's tests: the inherited ones run in test_install_python
for name in dir(base.InstallPython):
    if name.startswith("test_"):
        setattr(InstallChoice, name, None)


def load_tests(loader, _tests, _pattern):
    return loader.loadTestsFromTestCase(InstallChoice)


if __name__ == "__main__":
    unittest.main()

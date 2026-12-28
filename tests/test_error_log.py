"""Every failure leaves an ERROR record, a session that dies at start says why on the
terminal, and `plaude --log` prints a block to paste. Real tmux on a scratch
TMUX_TMPDIR and config dir; the user's servers are never seen."""

import contextlib
import io
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import hermetic
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantui  # noqa: E402

RECORD = r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4} ERROR pid=\d+ "
MAIN = 'if __name__ == "__main__":'


def read(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


class Base(unittest.TestCase):

    def setUp(self):
        self.base = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        self.config = os.path.join(self.base, "config")
        self.plans = os.path.join(self.config, "plans")
        self.tree = os.path.join(self.plans, "demo")
        self.sockets = os.path.join(self.base, "s")
        os.makedirs(self.tree)
        os.mkdir(self.sockets)
        env = mock.patch.dict(os.environ, CLAUDE_CONFIG_DIR=self.config,
                              TMUX_TMPDIR=self.sockets, TERM="screen")
        env.start()
        self.addCleanup(env.stop)
        # As a process under this config dir computes it: socket names depend on it.
        root = mock.patch.object(plantui.plantree, "PLANS_DIR", self.plans)
        root.start()
        self.addCleanup(root.stop)
        self.log = os.path.join(self.tree, ".plaude", "plaude.log")
        self.fallback = os.path.join(self.config, "plaude-logs", "plaude.log")

    def plaude(self, *args, tools=TOOLS, **env):
        return subprocess.run([sys.executable, os.path.join(tools, "plantui.py")] + list(args),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, encoding="utf-8",
                              env=dict(os.environ, **env), timeout=60)

    def read_only(self, path):
        if os.getuid() == 0:
            self.skipTest("root writes anywhere")
        os.chmod(path, 0o555)
        self.addCleanup(os.chmod, path, 0o755)


class Module(Base):
    """In this process, with the module's own state put back after."""

    def setUp(self):
        super().setUp()
        for name in ("_SOCKET", "_STATE_DIR", "_PLANS_DIR", "_TREE_KNOWN", "_START_ID"):
            self.addCleanup(setattr, plantui, name, getattr(plantui, name))
        self.addCleanup(self.close)
        plantui._TREE_KNOWN = False

    def close(self):
        if plantui._LOG is not None:
            plantui._LOG.close()
        plantui._LOG = None

    def fails(self, problem):
        with self.assertRaises(type(problem)) as caught:
            plantui.logged(mock.Mock(side_effect=problem))
        self.assertIs(caught.exception, problem)

    def test_an_exit_with_a_message_and_an_exception_are_logged(self):
        self.fails(SystemExit("before the tree"))
        self.assertRegex(read(self.fallback), RECORD + "before the tree\n")
        plantui.use_plans_dir(self.tree)
        self.fails(SystemExit("one\ntwo\ninstances: secret"))
        self.fails(ValueError("text of a plan"))
        self.fails(PermissionError(13, "Permission denied", "/x"))
        said = read(self.log)
        self.assertRegex(said, RECORD + r"one \| two\n")
        self.assertRegex(said, RECORD + r"ValueError at \S+:\d+ ")
        self.assertIn("PermissionError: Permission denied: /x at ", said)
        for hidden in ("secret", "text of a plan"):
            self.assertNotIn(hidden, said)

    def test_refusals_that_name_another_tree_do_not_name_it_in_the_log(self):
        other = os.path.join(self.plans, "hidden-tree")
        os.mkdir(other)
        missing = os.path.join(other, "gone")
        for call, args in ((plantui.create_instance, ("hidden-tree",)),
                           (plantui.allow_path, (missing, "hidden-tree")),
                           (plantui.disallow_path, (missing, "hidden-tree"))):
            with self.assertRaises(SystemExit) as caught:
                plantui.logged(call, *args)
            self.assertIn("hidden-tree", caught.exception.code)
        with mock.patch.object(plantui, "instance_sessions", return_value=None), \
                self.assertRaises(SystemExit):
            plantui.logged(plantui.delete_instance, "hidden-tree")
        with mock.patch.object(plantui, "instance_sessions", return_value=[]), \
                mock.patch("builtins.input", return_value="y"), \
                mock.patch.object(plantui.os, "rename",
                                  side_effect=PermissionError(13, "denied", other)), \
                self.assertRaises(SystemExit):
            plantui.logged(plantui.delete_instance, "hidden-tree")
        said = read(self.fallback)
        self.assertEqual(said.count(" ERROR "), 5, said)
        self.assertNotIn("hidden-tree", said)

    def test_answering_no_to_a_delete_is_not_a_failure(self):
        with mock.patch.object(plantui, "instance_sessions", return_value=[]), \
                mock.patch("builtins.input", return_value="n"), \
                self.assertRaises(SystemExit) as caught:
            plantui.logged(plantui.delete_instance, "demo")
        self.assertEqual(caught.exception.code, "kept demo")
        self.assertEqual(read(self.fallback), "")

    def test_a_failed_switch_and_failed_hooks_are_logged(self):
        plantui.use_plans_dir(self.tree)
        done = subprocess.CompletedProcess([], 1, "", "no current client\n")
        with mock.patch.object(plantui.subprocess, "run", return_value=done), \
                mock.patch.object(plantui, "session_exists", return_value=True), \
                mock.patch.object(plantui, "claim_server"), \
                mock.patch.object(plantui, "take_over_session"), \
                mock.patch.object(plantui, "on_instance_server", return_value=True), \
                mock.patch.dict(os.environ, TMUX="x,1,0"):
            plantui.hand_off_to_plaude_session(self.tree, None)
            plantui.install_session_end_hook("plan-x")
        for name in ("switch-client", "set-window-option", "set-hook"):
            self.assertRegex(read(self.log),
                             RECORD + "tmux {} failed: no current client\n".format(name))

    def test_numeric_exits_are_not_failures(self):
        self.fails(SystemExit(1))
        self.fails(SystemExit(None))
        self.assertEqual(read(self.fallback), "")

    def test_records_are_whole_and_home_is_a_tilde(self):
        home = os.path.expanduser("~")
        plantui.log_error("{0}/a {0}x \x1b[1m".format(home) + "y" * 900)
        text = re.sub("^" + RECORD, "", read(self.fallback)).rstrip("\n")
        self.assertTrue(text.startswith("~/a {}x  [1my".format(home)), text)
        self.assertTrue(text.endswith("y" * 900), text)

    def test_other_lines_cannot_pass_for_errors(self):
        plantui.use_plans_dir(self.tree)
        plantui.open_log()
        plantui.log("a\n2026-01-01 00:00:00 +0000 ERROR forged")
        self.assertEqual(plantui.error_records([self.log]), [])

    def test_rotation_at_open_and_during_a_run(self):
        plantui.use_plans_dir(self.tree)
        with mock.patch.object(plantui, "LOG_MAX_BYTES", 400):
            plantui.log_error("the early one")
            plantui.open_log()
            for _ in range(8):
                plantui.log("z" * 40)
            self.assertIn("the early one", read(self.log + ".1"))
            self.assertLess(os.path.getsize(self.log), 400)
            plantui.log_error("late")
        self.assertEqual(len(plantui.error_records([self.log])), 2)

    def test_an_unwritable_tree_falls_back_and_nothing_raises(self):
        self.read_only(self.tree)
        plantui.use_plans_dir(self.tree)
        plantui.log_error("lost tree")
        self.assertIn("lost tree", read(self.fallback))
        os.remove(self.fallback)
        self.read_only(os.path.dirname(self.fallback))
        plantui.open_log()
        plantui.log_error("x")

    def shares_only_errors(self):
        """A debug line now goes nowhere near the shared log; an error still gets there."""
        plantui.log("copied text")
        self.assertEqual(read(self.fallback), "")
        plantui.log_error("the failure")
        plantui.log("copied text")
        self.assertRegex(read(self.fallback), "^" + RECORD + "the failure\n$")

    def test_no_debug_line_is_shared_before_the_tree_is_known(self):
        plantui.open_log()
        self.shares_only_errors()

    def test_no_debug_line_is_shared_from_a_read_only_tree(self):
        self.read_only(self.tree)
        plantui.use_plans_dir(self.tree)
        plantui.open_log()
        self.shares_only_errors()

    def test_no_debug_line_is_shared_from_an_unwritable_state_directory(self):
        plantui.use_plans_dir(self.tree)
        self.read_only(os.path.dirname(self.log))
        plantui.open_log()
        self.shares_only_errors()

    def test_no_debug_line_is_shared_when_the_log_cannot_be_reopened_to_rotate(self):
        plantui.use_plans_dir(self.tree)
        plantui.open_log()
        plantui.log("z" * 400)
        self.read_only(self.log)
        self.read_only(os.path.dirname(self.log))
        with mock.patch.object(plantui, "LOG_MAX_BYTES", 300):
            self.shares_only_errors()
        self.assertNotIn("copied text", read(self.log))

    @unittest.skipUnless(os.path.exists("/dev/full"), "no /dev/full")
    def test_no_debug_line_is_shared_when_the_disk_fills_during_a_run(self):
        plantui.use_plans_dir(self.tree)
        os.symlink("/dev/full", self.log)
        plantui.open_log()
        self.assertIsNotNone(plantui._LOG)
        self.shares_only_errors()

    @unittest.skipUnless(os.path.exists("/dev/full"), "no /dev/full")
    def test_a_full_disk_stops_nothing(self):
        def full(path):
            return open("/dev/full", "ab", buffering=0)
        with mock.patch.object(plantui, "open_append", full):
            plantui.log_error("x")
            plantui.open_log()
            plantui.log("x")

    def test_tmux_failure_gives_the_subcommand_and_never_the_argv(self):
        plantui.use_plans_dir(self.tree)
        done = subprocess.CompletedProcess([], 1, "", "no space for it\n")
        with mock.patch.object(plantui.subprocess, "run", return_value=done):
            started, problem = plantui.new_session("plan-x", self.base, ["claude", "the prompt"])
        self.assertFalse(started)
        said = read(self.log)
        self.assertRegex(said, RECORD + "tmux new-session failed: no space for it\n")
        self.assertNotIn("the prompt", said)


class LogCommand(Base):

    def write(self, path, *texts):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            for text in texts:
                handle.write(text + "\n")

    def test_the_block(self):
        self.write(self.log, *("2026-01-0{} 10:00:00 +0100 ERROR pid=1 e{}".format(n, n)
                               for n in range(1, 8)), "2026-01-09 10:00:00 +0100 debug typed")
        self.write(self.log + ".1", "2026-01-08 10:00:00 +0100 ERROR pid=1 rotated")
        self.write(self.fallback, "2026-01-08 08:30:00 -0100 ERROR pid=1 newest")
        done = self.plaude("--log")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        lines = done.stdout.splitlines()
        self.assertLessEqual(len(lines), 60)
        for name in ("plaude: ", "python: ", "tmux: ", "os: ", "TERM: screen", "trees: 2"):
            self.assertTrue(any(line.startswith(name) for line in lines), name)
        self.assertEqual([line.split()[-1] for line in lines[-5:]],
                         ["e5", "e6", "e7", "rotated", "newest"])
        self.assertNotIn("typed", done.stdout)

    def test_a_fenced_session_reads_its_own_tree_and_the_fallback(self):
        other = os.path.join(self.plans, "other", ".plaude", "plaude.log")
        self.write(other, "2026-01-01 10:00:00 +0100 ERROR pid=1 theirs")
        self.write(self.log, "2026-01-01 10:00:00 +0100 ERROR pid=1 ours")
        self.write(self.fallback, "2026-01-01 10:00:00 +0100 ERROR pid=1 shared")
        said = self.plaude("--log", PLANS_DIR=self.tree).stdout
        self.assertIn("ours", said)
        self.assertIn("shared", said)
        self.assertNotIn("theirs", said)
        self.assertNotIn("plaude-other", said)

    def test_the_block_names_no_path_user_project_or_plan(self):
        with open(os.path.join(self.tree, "07-secret.md"), "w", encoding="utf-8") as handle:
            handle.write("---\nplan: 07-secret\nproject: acme corp\n---\n")
        home = os.path.join(self.base, "jdoe")
        at = "2026-01-01 10:00:00 +0100 ERROR pid=1 "
        self.write(self.log, *(at + text for text in (
            "PermissionError: Permission denied: ~/my work/x at plantui.py:12 run < a.py:3 b",
            "tmux new-session failed: error connecting to /tmp/tmux-1/plaude-demo (No such file or directory)",
            "tmux server plaude-demo-0a1b did not answer: owned by jdoe",
            "tmux switch-client failed: can't find session: plan-07-secret",
            "of acme corp | its checkout: {}/plaude | next: '/srv/x y'".format(home))))
        python = os.path.join(self.base, "my python")
        os.symlink(sys.executable, python)
        done = subprocess.run([python, os.path.join(TOOLS, "plantui.py"), "--log"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              encoding="utf-8", env=dict(os.environ, HOME=home), timeout=60)
        self.assertIn("\npython: <path> 3.", done.stdout)
        self.assertEqual([line[len(at):] for line in done.stdout.splitlines()[-5:]], [
            "PermissionError: Permission denied: <path> at plantui.py:12 run < a.py:3 b",
            "tmux new-session failed: error connecting to <path> (No such file or directory)",
            "tmux server plaude-<name>-0a1b did not answer: owned by <name>",
            "tmux switch-client failed: can't find session: plan-<name>",
            "of <name> | its checkout: <path> | next: '<path>"])

    def test_a_long_record_is_cut_only_after_its_names_are_hidden(self):
        os.mkdir(os.path.join(self.plans, "acme corp"))
        for length in range(270, 301):
            plantui.log_error("y" * length + " acme corp " + "z" * 400)
        shown = io.StringIO()
        with mock.patch.object(plantui, "ERRORS_SHOWN", 100), \
                contextlib.redirect_stdout(shown):
            plantui.show_log([os.path.join(self.plans, "acme corp")])
        records = [line.partition(" ERROR ")[2] for line in shown.getvalue().splitlines()
                   if " ERROR " in line]
        self.assertEqual([len(record) for record in records], [300] * 31)
        self.assertIn(" <name> z", records[0])
        for record in records:
            self.assertNotRegex(record, " a")

    def test_a_path_is_hidden_whole_whatever_its_directories_are_called(self):
        for name in ("a (b) c", "it's d", 'e" f', "g] h", "i: j", "k at x:3", "l) m"):
            for path in ("/srv/{}/secret", "~/{}/secret", "./{}/secret", "../{}/secret"):
                path = path.format(name)
                for text in ("denied: {} at plantui.py:12 run < a.py:3 <module>",
                             "connecting to {} (Connection refused)", "in {} | next: x",
                             "next: ls -ld {}"):
                    for shown in (path, repr(path), plantui.shlex.quote(path)):
                        with self.subTest(text=text, shown=shown):
                            said = plantui.neutral(text.format(shown), ())
                            self.assertEqual(said.replace("'<", "<").replace('"<', "<"),
                                             text.format("<path>"))

    def test_names_are_hidden_in_any_case_but_plain_words_stay(self):
        names = {"acme", "JDoe", "at", "Server", "tmux"}
        self.assertEqual(plantui.neutral(
            "tmux server plaude-server-0a1b of Acme did not answer: jdoe at plan-TMUX", names),
            "tmux server plaude-<name>-0a1b of <name> did not answer: <name> at plan-<name>")

    def test_an_unknown_name_is_not_in_the_block(self):
        for args in (("typo",), ("-d", "typo"), ("-n", ".typo"), ("--allow", "typo")):
            done = self.plaude(*args)
            self.assertIn("typo", done.stderr)
        said = self.plaude("--log").stdout
        self.assertEqual(said.count(" ERROR "), 4, said)
        self.assertNotIn("typo", said)

    def first_line(self, tools):
        shown = io.StringIO()
        with mock.patch.object(plantui, "__file__", os.path.join(tools, "plantui.py")), \
                contextlib.redirect_stdout(shown):
            plantui.show_log([])
        return shown.getvalue().splitlines()[0]

    def test_the_beta_is_named_only_while_it_is_checked_out(self):
        tools = os.path.join(self.base, "tools")
        os.mkdir(tools)

        def git(*args):
            return subprocess.run(["git", "-C", tools, "-c", "user.name=t", "-c", "user.email=t@t",
                                   *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, encoding="utf-8",
                                  check=True).stdout.strip()

        git("init", "-q", "-b", "main")
        git("commit", "-q", "--allow-empty", "-m", "one")
        commit = git("rev-parse", "--short=12", "HEAD")
        self.assertEqual(self.first_line(tools), "plaude: " + commit)
        git("switch", "-q", "--detach", "HEAD")
        git("config", "plaude.beta", "beta-3")
        self.assertEqual(self.first_line(tools), "plaude: {} beta-3".format(commit))
        # Back on a branch by hand: the old setting no longer names what is installed.
        git("switch", "-q", "main")
        self.assertEqual(self.first_line(tools), "plaude: " + commit)

    def test_no_tree_no_tmux_no_git(self):
        shutil.rmtree(self.config)
        done = self.plaude("--log", PATH=self.sockets)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("plaude: commit unknown", done.stdout)
        self.assertIn("tmux: not found", done.stdout)
        self.assertIn("no errors logged", done.stdout)


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class Start(Base):
    """`plaude demo` on a pty, from a copy of the checkout with a fault put into the
    process that runs inside the session."""

    def setUp(self):
        super().setUp()
        self.socket = plantui.instance_socket(self.tree)
        if self.socket == "plaude-demo":
            self.skipTest("not a private socket")
        self.addCleanup(self.tmux, "kill-server")

    def tmux(self, *args):
        return subprocess.run(["tmux", "-L", self.socket] + list(args),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, universal_newlines=True)

    def broken(self, fault):
        tools = os.path.join(self.base, "tools")
        hermetic.copy_checkout(tools)
        path = os.path.join(tools, "plantui.py")
        source = read(path)
        self.assertEqual(source.count(MAIN), 1)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(source.replace(MAIN, "def fault(*args, **kwargs):\n    {}\n\n"
                                        'if "--start-id" in sys.argv:\n    {}\n\n{}'.format(
                                            fault[1], fault[0], MAIN)))
        return tools

    def start(self, tools=TOOLS, until=None, module="plantui.py", args=("demo",)):
        """(exit status or None when it attached, what the terminal showed)"""
        master, slave = pty.openpty()
        process = subprocess.Popen(
            [sys.executable, os.path.join(tools, module)] + list(args),
            stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
        os.close(slave)
        said, end = b"", time.time() + 30
        try:
            while time.time() < end:
                if select.select([master], [], [], 0.05)[0]:
                    try:
                        said += os.read(master, 65536)
                    except OSError:
                        break
                if until and until():
                    return None, said.decode("utf-8", "replace")
            return process.wait(5), said.decode("utf-8", "replace").replace("\r\n", "\n")
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            os.close(master)

    def dies(self, fault, reason, **kwargs):
        status, said = self.start(self.broken(fault), **kwargs)
        self.assertNotIn(status, (0, None), said)
        self.assertIn(reason, said)
        self.assertIn("plaude --log", said)
        return said

    def record(self, text):
        self.assertRegex(read(self.log), RECORD.rstrip() + " start=[0-9a-f]+ " + text)

    def test_an_exit_inside(self):
        self.dies(("install_tmux_conf = fault", 'sys.exit("this is why\\nnext: do it")'),
                  "this is why\nnext: do it")
        self.record("this is why")

    def test_an_exception_before_curses(self):
        self.dies(("install_tmux_conf = fault", 'raise KeyError("plan text")'), "KeyError at ")
        self.record("KeyError at ")
        self.assertNotIn("plan text", read(self.log))

    def test_an_exception_in_the_first_draw_from_plans_tui(self):
        self.dies(("draw = fault", "return 1 / 0"), "ZeroDivisionError at ",
                  module="plantree.py", args=("tui", "--plans-dir", self.tree))
        self.record("ZeroDivisionError at ")

    def test_a_death_without_a_record(self):
        self.dies(("install_tmux_conf = fault", "os._exit(3)"), "logged no reason")
        self.assertIn("logged no reason", read(self.log))

    def test_a_failed_new_session(self):
        folder = os.path.join(self.base, "bin")
        os.mkdir(folder)
        with open(os.path.join(folder, "tmux"), "w", encoding="utf-8") as handle:
            handle.write('#!/bin/sh\ncase " $* " in *" new-session "*) '
                         'echo "no room" >&2; exit 1;; esac\nexec {} "$@"\n'
                         .format(shutil.which("tmux")))
        os.chmod(os.path.join(folder, "tmux"), 0o755)
        with mock.patch.dict(os.environ, PATH=folder + os.pathsep + os.environ["PATH"]):
            status, said = self.start()
        self.assertEqual(status, 1, said)
        self.assertIn("could not start plaude: no room\n", said)
        self.assertIn("plaude --log", said)
        self.assertEqual(read(self.log).count(" ERROR "), 1)
        self.assertRegex(read(self.log), RECORD + "tmux new-session failed: no room")

    def attached(self):
        return self.tmux("list-clients", "-F", "#{session_name}").stdout.strip() == "plaude"

    def test_a_good_start_attaches_once_drawn(self):
        status, said = self.start(until=self.attached)
        self.assertIsNone(status, said)
        self.assertRegex(self.tmux("show-options", "-qv", "-t", "=plaude:",
                                   plantui.READY_OPTION).stdout, "^[0-9a-f]+$")
        self.assertEqual(plantui.error_records([self.log, self.fallback]), [])

    def test_a_terminal_tmux_cannot_open(self):
        # tmux refuses an unknown terminal at its first call, before the attach.
        for term, why in (("dumb", "attach-session will fail: TERM=dumb does not support clear"),
                          ("no-such-terminal", "new-session failed: missing or unsuitable")):
            with self.subTest(term=term), mock.patch.dict(os.environ, TERM=term):
                status, said = self.start()
                self.assertEqual(status, 1, said)
                self.assertIn("terminal", said)
                shown = self.plaude("--log").stdout
                self.assertRegex(shown, "ERROR .*tmux " + why)

    def test_deleting_a_tree_with_sessions_tells_a_fenced_log_nothing_of_it(self):
        self.assertEqual(self.tmux("new-session", "-d", "-s", "plan-private",
                                   "sleep", "60").returncode, 0)
        done = self.plaude("-d", "demo")
        self.assertEqual(done.returncode, 1)
        self.assertIn("plan-private", done.stderr)
        fenced = os.path.join(self.plans, "fenced")
        os.mkdir(fenced)
        shown = self.plaude("--log", PLANS_DIR=fenced).stdout
        self.assertIn("plaude -d: the tree has live sessions", shown)
        for hidden in ("plan-private", self.socket, "demo"):
            self.assertNotIn(hidden, shown)

    def test_a_session_on_a_read_only_tree_shares_no_debug_line(self):
        self.read_only(self.tree)
        status, said = self.start(until=self.attached)
        self.assertIsNone(status, said)
        # It attached because the tree was drawn, which is after the first debug line.
        self.assertNotIn(" debug ", read(self.fallback))

    def test_read_only_tree_and_config_dir_still_start(self):
        for path in (self.tree, self.plans, self.config):
            self.read_only(path)
        status, said = self.start(until=self.attached)
        self.assertIsNone(status, said)


if __name__ == "__main__":
    unittest.main()

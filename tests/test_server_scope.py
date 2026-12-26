"""A plaude run under another config dir or from another checkout never reaches a
server of another install: non-default config dirs get socket names of their own,
plantui refuses a socket marked as another install's, and `plaude-mute tick` on a
foreign server only stops the ticks of the server it runs in. Real tmux on a scratch
TMUX_TMPDIR; the user's servers are never seen."""

import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantree  # noqa: E402
import plantui  # noqa: E402


class Saved(unittest.TestCase):
    KEYS = ("CLAUDE_CONFIG_DIR", "TMUX_TMPDIR", "TMUX", "HOME")

    def setUp(self):
        self.saved = {k: os.environ.get(k) for k in self.KEYS}
        self.addCleanup(self.restore)

    def restore(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class SocketNames(Saved):
    """Names only: nothing is started or written."""

    def test_default_config_keeps_its_names(self):
        home = pwd.getpwuid(os.getuid()).pw_dir
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(home, ".claude")
        self.assertEqual(plantui.config_suffix(), "")
        self.assertEqual(plantui.instance_socket(plantree.PLANS_DIR), "plaude")
        self.assertEqual(plantui.instance_socket(os.path.join(plantree.PLANS_DIR, "demo")),
                         "plaude-demo")

    def test_other_config_dir_gets_its_own_names(self):
        one, two = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, one, True)
        self.addCleanup(shutil.rmtree, two, True)
        os.environ["CLAUDE_CONFIG_DIR"] = one
        first = plantui.instance_socket(os.path.join(plantree.PLANS_DIR, "demo"))
        os.environ["CLAUDE_CONFIG_DIR"] = two
        second = plantui.instance_socket(os.path.join(plantree.PLANS_DIR, "demo"))
        self.assertTrue(first.startswith("plaude-demo-c"), first)
        self.assertNotEqual(first, second)
        self.assertNotEqual(plantui.instance_socket(plantree.PLANS_DIR), "plaude")

    def test_temp_home_is_not_the_default(self):
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        os.environ["HOME"] = home
        self.assertNotEqual(plantui.config_suffix(), "")


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class ForeignServer(Saved):

    def setUp(self):
        super().setUp()
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.other = os.path.realpath(tempfile.mkdtemp())
        self.tmpdir = tempfile.mkdtemp()
        for path in (self.dir, self.other, self.tmpdir):
            self.addCleanup(shutil.rmtree, path, True)
        os.environ.update(CLAUDE_CONFIG_DIR=self.dir, TMUX_TMPDIR=self.tmpdir)
        os.environ.pop("TMUX", None)
        self.socket = "plaude-scope-" + uuid.uuid4().hex[:8]
        self.assertEqual(self.tmux("new-session", "-d", "-s", "t").returncode, 0)
        self.addCleanup(self.tmux, "kill-server")
        old = plantui._SOCKET
        plantui._SOCKET = self.socket
        self.addCleanup(setattr, plantui, "_SOCKET", old)

    def tmux(self, *args):
        return subprocess.run(["tmux", "-L", self.socket, "-f", "/dev/null"] + list(args),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True)

    def mark(self, config, tools):
        self.tmux("set-option", "-g", "@plaude_config_dir", config)
        self.tmux("set-option", "-g", "@plaude_tools_dir", tools)

    def option(self, name):
        return self.tmux("show-options", "-gqv", name).stdout.strip()

    def test_refuses_a_server_of_another_config_dir(self):
        self.mark(self.other, os.path.realpath(TOOLS))
        with self.assertRaises(SystemExit) as caught:
            plantui.refuse_foreign_server()
        self.assertIn("another plaude install", str(caught.exception))
        self.assertEqual(self.option("@plaude_config_dir"), self.other)

    def test_refuses_a_server_of_another_checkout(self):
        self.mark(self.dir, self.other)
        with self.assertRaises(SystemExit):
            plantui.refuse_foreign_server()

    def test_uses_its_own_or_a_bare_unmarked_server(self):
        plantui.refuse_foreign_server()  # unmarked, no plaude options: no exit
        self.mark(self.dir, os.path.realpath(TOOLS))
        plantui.refuse_foreign_server()  # its own: no exit

    def refused(self):
        with self.assertRaises(SystemExit) as caught:
            plantui.refuse_foreign_server()
        self.assertIn("another plaude install", str(caught.exception))
        return str(caught.exception)

    def test_run_of_another_checkout_is_refused_with_the_way_out(self):
        old = os.path.join(self.other, "old place")
        self.tmux("set-option", "-g", "@plaude_run",
                  "/usr/bin/python3 " + os.path.join(old, "plantui.py"))
        said = self.refused()
        self.assertIn("ln -s {} '{}'".format(os.path.realpath(TOOLS), old), said)
        self.assertEqual(self.option("@plaude_config_dir"), "")
        self.assertEqual(self.option("@plaude_tools_dir"), "")
        os.symlink(TOOLS, old)  # what it said to do
        plantui.refuse_foreign_server()

    def test_a_moved_checkout_is_accepted_through_a_symlink(self):
        old = os.path.join(self.other, "old")
        self.mark(self.dir, old)
        self.assertIn("ln -s ", self.refused())
        os.symlink(TOOLS, old)
        plantui.refuse_foreign_server()
        plantui.claim_server()

    def test_claim_marks_an_unmarked_server(self):
        plantui.claim_server()
        self.assertEqual(plantui.server_marks(), plantui.own_marks())

    def test_claim_lost_to_another_install_is_refused(self):
        # The other install marks between our look and our marks.
        real = plantui.mark_commands

        def beaten():
            self.mark(self.other, self.other)
            return real()

        with mock.patch.object(plantui, "mark_commands", beaten), \
                self.assertRaises(SystemExit) as caught:
            plantui.claim_server()
        self.assertIn("another plaude install", str(caught.exception))
        self.assertEqual(plantui.server_marks(), (self.other, self.other))

    def test_conf_install_writes_nothing_to_a_foreign_server(self):
        self.mark(self.other, self.other)
        before = self.tmux("show-options", "-g").stdout
        with self.assertRaises(SystemExit):
            plantui.install_tmux_conf(os.path.join(self.dir, "plans"))
        self.assertEqual(self.tmux("show-options", "-g").stdout, before)

    def test_no_server_is_not_started(self):
        plantui._SOCKET = "plaude-none-" + uuid.uuid4().hex[:8]
        plantui.refuse_foreign_server()
        listed = subprocess.run(["tmux", "-L", plantui._SOCKET, "list-sessions"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)
        self.assertNotEqual(listed.returncode, 0)

    def tick(self, env_tmux=None):
        path = self.tmux("display", "-p", "#{socket_path}").stdout.strip()
        env = dict(os.environ)
        env.pop("CLAUDE_CODE_SESSION_ID", None)
        if env_tmux:
            env["TMUX"] = path + ",1,0"
        subprocess.run(["sh", plantui.MUTE_SCRIPT, "tick", path], env=env,
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)

    def test_tick_on_a_foreign_server_it_runs_in_stops_the_ticks(self):
        self.mark(self.other, os.path.realpath(TOOLS))
        self.tmux("set-option", "-g", "@plaude_tick", "1")
        self.tmux("set-option", "-g", "@plaude_mute", "[theirs]")
        self.tick(env_tmux=True)
        self.assertEqual(self.option("@plaude_tick"), "")
        self.assertEqual(self.option("@plaude_mute"), "[theirs]")

    def test_tick_on_a_foreign_server_from_outside_changes_nothing(self):
        self.mark(self.other, os.path.realpath(TOOLS))
        self.tmux("set-option", "-g", "@plaude_tick", "1")
        self.tick(env_tmux=False)
        self.assertEqual(self.option("@plaude_tick"), "1")


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class OwnerRule(Saved):
    """Who owns a server: one table through both programs that decide it, plantui's
    refuse_foreign_server and `plaude-mute sync`, which must agree. Neither marks."""

    MARKS = ("@plaude_config_dir", "@plaude_tools_dir")

    def setUp(self):
        super().setUp()
        self.base = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        # non-ASCII and a space, read under LC_ALL=C below
        self.dir, self.other, sockets = (
            os.path.join(self.base, name) for name in ("my cönfig", "other", "s"))
        for path in (self.dir, self.other, sockets):
            os.mkdir(path)
        self.link = os.path.join(self.base, "a línk")
        os.symlink(TOOLS, self.link)
        self.home = os.path.join(self.base, "home")
        os.mkdir(self.home)
        os.symlink(self.dir, os.path.join(self.home, ".claude"))
        os.environ.update(CLAUDE_CONFIG_DIR=self.dir, TMUX_TMPDIR=sockets)
        os.environ.pop("TMUX", None)

    def cases(self):
        """(name, ours, server environment (None: not in it), server options)"""
        config, tools = self.MARKS
        here = os.path.realpath(TOOLS)
        run = lambda checkout, python="/usr/bin/python3", rest="": {
            "@plaude_run": python + " " + os.path.join(checkout, "plantui.py") + rest}
        mine, theirs = {}, {"CLAUDE_CONFIG_DIR": self.other}
        no_config = {"CLAUDE_CONFIG_DIR": None}
        return [
            ("own marks", True, mine, {config: self.dir, tools: here}),
            ("own marks, whatever else", True, theirs,
             dict(run(self.other), **{config: self.dir, tools: here})),
            ("own marks through a symlink", True, mine, {config: self.dir, tools: self.link}),
            ("unmarked", True, mine, {}),
            ("unmarked, wrong mute_bin", True, mine, {"@plaude_mute_bin": "/bin/plaude-mute"}),
            ("own run", True, mine, run(here)),
            ("own run, space in the interpreter", True, mine, run(here, "/opt/my /py thon3")),
            ("own run, space and symlink in the checkout", True, mine, run(self.link)),
            ("own run, space in the plans path", True, mine,
             run(here, rest=" --plans-dir /some /where/my plans")),
            ("config dir from HOME", True, dict(no_config, HOME=self.home), {}),
            ("config dir with ~", True,
             {"HOME": self.base, "CLAUDE_CONFIG_DIR": "~/" + os.path.basename(self.dir)}, {}),
            ("config dir ~", True, {"HOME": self.dir, "CLAUDE_CONFIG_DIR": "~"}, {}),
            ("own config mark", True, mine, {config: self.dir}),
            ("own checkout mark", True, mine, {tools: here}),
            ("another's marks", False, mine, {config: self.other, tools: self.other}),
            ("another's config mark", False, mine, {config: self.other, tools: here}),
            ("another's checkout mark", False, mine, {config: self.dir, tools: self.other}),
            ("only another's config mark", False, mine, {config: self.other}),
            ("only another's checkout mark", False, mine, {tools: self.other}),
            ("own config mark, another environment", False, theirs, {config: self.dir}),
            ("own checkout mark, another run", False, mine,
             dict(run(self.other), **{tools: here})),
            ("another config dir", False, theirs, {}),
            ("another config dir, own mute_bin", False, theirs,
             {"@plaude_mute_bin": plantui.MUTE_SCRIPT}),
            ("another config dir from HOME", False, dict(no_config, HOME=self.other), {}),
            ("another run", False, mine, run(self.other)),
            ("another run, own name in its plans path", False, mine,
             run(self.other, rest=" --plans-dir " + os.path.join(here, "plantui.py"))),
            ("a run with no path", False, mine, {"@plaude_run": "plantui.py"}),
            ("neither variable", False, dict(no_config, HOME=None), {}),
            ("~ without HOME", False, {"HOME": None, "CLAUDE_CONFIG_DIR": "~/x"}, {}),
        ]

    def test_both_programs_give_the_same_verdict(self):
        for number, case in enumerate(self.cases()):
            with self.subTest(case[0]):
                self.check("plaude-owner-%d" % number, *case[1:])

    def check(self, socket, ours, environment, options):
        def tmux(*args):
            done = subprocess.run(["tmux", "-u", "-L", socket, "-f", "/dev/null"] + list(args),
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, encoding="utf-8")
            self.assertEqual(done.returncode, 0, done.stdout)
            return done.stdout

        tmux("new-session", "-d", "-s", "t")
        try:
            for name, value in environment.items():
                tmux("set-environment", "-g", *(["-u", name] if value is None else [name, value]))
            for name, value in options.items():
                tmux("set-option", "-g", name, value)
            before = tmux("show-options", "-g")
            with mock.patch.object(plantui, "_SOCKET", socket):
                try:
                    plantui.refuse_foreign_server()
                    said = None
                except SystemExit as refusal:
                    said = str(refusal)
            if ours:
                self.assertIsNone(said)
            else:
                self.assertIn("another plaude install", said or "accepted")
            self.assertEqual(tmux("show-options", "-g"), before)

            env = dict(os.environ, LC_ALL="C")
            env.pop("CLAUDE_CODE_SESSION_ID", None)
            done = subprocess.run(["sh", plantui.MUTE_SCRIPT, "sync"], env=env,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, encoding="utf-8")
            self.assertEqual((done.returncode, done.stdout), (0, ""))
            if ours:
                self.assertEqual(tmux("show-options", "-gqv", "@plaude_mute").strip(), "[\u266a]")
                for mark in self.MARKS:
                    self.assertEqual(tmux("show-options", "-gqv", mark).strip(),
                                     options.get(mark, ""))
            else:
                self.assertEqual(tmux("show-options", "-g"), before)
        finally:
            tmux("kill-server")


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class Start(Saved):
    """The start path from no server at all."""

    def setUp(self):
        super().setUp()
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.tmpdir = tempfile.mkdtemp()
        for path in (self.dir, self.tmpdir):
            self.addCleanup(shutil.rmtree, path, True)
        os.environ.update(CLAUDE_CONFIG_DIR=self.dir, TMUX_TMPDIR=self.tmpdir)
        os.environ.pop("TMUX", None)
        self.conf = os.path.join(TOOLS, "plaude.tmux.conf")
        for name, value in (("_SOCKET", "plaude-start-" + uuid.uuid4().hex[:8]),
                            ("tmux_conf", lambda: self.conf)):
            patch = mock.patch.object(plantui, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(plantui.tmux, "kill-server")

    def option(self, name):
        return plantui._server_ask("show-options", "-gqv", name)

    def wrong_conf(self):
        """What an old tmux made of the conf: a @plaude_mute_bin that is nobody's."""
        self.conf = os.path.join(self.dir, "wrong.conf")
        with open(self.conf, "w", encoding="utf-8") as handle:
            handle.write('source-file "{}"\nset-option -g @plaude_mute_bin '
                         '"/bin/plaude-mute"\n'.format(os.path.join(TOOLS, "plaude.tmux.conf")))

    def test_first_command_of_a_new_server_reads_the_marks(self):
        out = os.path.join(self.dir, "out")
        script = ("{{ tmux show-options -gqv @plaude_config_dir; "
                  "tmux show-options -gqv @plaude_tools_dir; }} > {0}.part; "
                  "mv {0}.part {0}; sleep 30").format(out)
        self.assertEqual(plantui.new_session("t", self.dir, ["sh", "-c", script]), (True, None))
        end = time.time() + 10
        while not os.path.exists(out) and time.time() < end:
            time.sleep(0.05)
        with open(out, encoding="utf-8") as handle:
            self.assertEqual(tuple(handle.read().splitlines()), plantui.own_marks())

    def test_conf_computes_no_identity(self):
        self.assertEqual(plantui.tmux("new-session", "-d", "-s", "t")[0], 0)
        for name in ("@plaude_config_dir", "@plaude_tools_dir", "@plaude_mute_bin"):
            self.assertEqual(self.option(name), "", name)
        plantui.tmux("set-option", "-g", "@plaude_mute_bin", "/some/plaude-mute")
        self.assertEqual(plantui.tmux("source-file", self.conf)[0], 0)
        self.assertEqual(self.option("@plaude_mute_bin"), "/some/plaude-mute")

    def test_wrong_mute_bin_is_not_refused_and_is_put_right(self):
        self.wrong_conf()
        plantui.refuse_foreign_server()  # no server: the normal first start
        self.assertEqual(plantui.new_session(plantui.PLAUDE_SESSION, self.dir,
                                             ["sleep", "30"]), (True, None))
        self.assertEqual(self.option("@plaude_mute_bin"), "/bin/plaude-mute")
        with mock.patch.object(plantui.os, "execvpe") as attach:
            plantui.hand_off_to_plaude_session(self.dir, None)
        self.assertTrue(attach.called)
        plantui.install_tmux_conf(os.path.join(self.dir, "plans"))
        self.assertEqual(os.path.realpath(self.option("@plaude_mute_bin")),
                         os.path.realpath(plantui.MUTE_SCRIPT))
        self.assertEqual(plantui.server_marks(), plantui.own_marks())

    def test_hand_off_uses_the_session_another_start_just_made(self):
        real = plantui.new_session

        def beaten(name, cwd, argv, **kwargs):
            real(name, cwd, ["sleep", "30"])
            return False, "could not start " + name

        with mock.patch.object(plantui, "new_session", beaten), \
                mock.patch.object(plantui.os, "execvpe") as attach:
            plantui.hand_off_to_plaude_session(self.dir, None)
        self.assertTrue(attach.called)

    def test_hand_off_never_attaches_to_another_install(self):
        self.assertTrue(plantui.new_session(plantui.PLAUDE_SESSION, self.dir,
                                            ["sleep", "30"])[0])
        plantui.tmux("set-option", "-g", "@plaude_tools_dir", self.dir)
        with mock.patch.object(plantui.os, "execvpe") as attach, \
                self.assertRaises(SystemExit):
            plantui.hand_off_to_plaude_session(self.dir, None)
        self.assertFalse(attach.called)

    def fake_tmux(self, body):
        """A tmux first on PATH that logs its arguments, then does BODY."""
        bin_ = os.path.join(self.dir, "bin")
        os.makedirs(bin_, exist_ok=True)
        path, log = os.path.join(bin_, "tmux"), os.path.join(self.dir, "log")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('#!/bin/sh\necho "$*" >> "{}"\n{}\n'.format(log, body))
        os.chmod(path, 0o755)
        return mock.patch.dict(os.environ, PATH=bin_ + os.pathsep + os.environ["PATH"]), log

    def test_a_tmux_that_does_not_answer_ends_the_start(self):
        for body in ("exec sleep 5", "echo 'some new error' >&2; exit 1"):
            patch, log = self.fake_tmux(body)
            with self.subTest(body=body), patch, \
                    mock.patch.object(plantui, "SERVER_TIMEOUT", 0.5), \
                    mock.patch.object(plantui, "use_plans_dir"), \
                    self.assertRaises(SystemExit) as caught:
                plantui.run(self.dir)
            self.assertIn("did not answer", str(caught.exception))
            with open(log, encoding="utf-8") as handle:
                sent = handle.read()
            self.assertNotIn("new-session", sent)
            self.assertNotIn("set-option", sent)


if __name__ == "__main__":
    unittest.main()

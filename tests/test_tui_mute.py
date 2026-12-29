"""The TUI's mute key flips the same flag bin/plaude-mute does, and every toggle
updates the tmux status label (@plaude_mute) at once."""

import fcntl
import os
import pty
import re
import shutil
import subprocess
import sys
import stat
import struct
import tempfile
import termios
import time
import unittest
import uuid
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantui  # noqa: E402
sys.path.insert(0, os.path.join(TOOLS, "hooks"))
import threads  # noqa: E402


class MuteKey(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.old = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = self.dir
        self.addCleanup(self.restore)

    def restore(self):
        if self.old is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = self.old

    def test_toggle_matches_plaude_mute(self):
        flag = os.path.join(self.dir, "plaude-muted")
        self.assertEqual(plantui.mute_label(), "[\u266a]")
        self.assertEqual(plantui.toggle_mute(), "[\u2801]")
        self.assertTrue(os.path.exists(flag))
        icon = subprocess.run([os.path.join(TOOLS, "bin", "plaude-mute"), "--icon"],
                              capture_output=True, text=True).stdout.strip()
        self.assertEqual(icon, "[\u2801]")
        self.assertEqual(plantui.toggle_mute(), "[\u266a]")
        self.assertFalse(os.path.exists(flag))

    def test_band_label_names_the_project(self):
        self.assertEqual(plantui.mute_label("demo"), "[demo]")
        self.assertEqual(plantui.project_name(os.path.join(self.dir, "plans", "demo")), "demo")
        self.assertEqual(plantui.project_name(plantui.plantree.PLANS_DIR), "plaude")

    def test_band_has_no_session_or_window_names(self):
        # tmux's defaults showed "[plan-00-e0:claude*": the session id and window command
        with open(os.path.join(TOOLS, "plaude.tmux.conf"), encoding="utf-8") as handle:
            conf = handle.read()
        for option in ("status-left", "window-status-format", "window-status-current-format"):
            self.assertIn("set-option -g {} ''\n".format(option), conf)
        self.assertIn("@plaude_project", conf)

    def test_bottom_hint_is_short_and_help_lists_key(self):
        self.assertEqual(plantui.hint_line(), "? for help")
        self.assertIn("u                  mute notifications", plantui.HELP)
        self.assertNotIn("  M  ", plantui.HELP)


    def test_u_key_sets_no_message(self):
        # The tmux label is the only feedback: no "notifications ..." flash.
        with open(plantui.__file__, encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn('"notifications " + toggle_mute()', source)
        self.assertEqual(len(re.findall(r'key == ord\("u"\):\n\s+toggle_mute\(\)', source)), 2)


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class MuteTmuxLabel(unittest.TestCase):
    """A toggle sets @plaude_mute on the plaude servers and status-right shows it
    straight away -- no wait for a #() job's status-interval."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.tmpdir = tempfile.mkdtemp()  # own socket dir: the user's servers are never seen
        self.addCleanup(shutil.rmtree, self.tmpdir, True)
        self.saved = {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "TMUX_TMPDIR", "TMUX")}
        self.addCleanup(self.restore)
        os.environ["CLAUDE_CONFIG_DIR"] = self.dir
        os.environ["TMUX_TMPDIR"] = self.tmpdir
        os.environ.pop("TMUX", None)
        self.socket = "plaude-test-" + uuid.uuid4().hex[:8]
        self.assertEqual(self.tmux("new-session", "-d", "-s", "t", "-x", "120", "-y", "5").returncode, 0)
        self.addCleanup(self.tmux, "kill-server")
        self.assertEqual(self.tmux("source-file", os.path.join(TOOLS, "plaude.tmux.conf")).returncode, 0)

    def restore(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def tmux(self, *args, socket=None):
        return subprocess.run(["tmux", "-L", socket or self.socket, "-f", "/dev/null"] + list(args),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True)

    def option(self, socket=None):
        return self.tmux("show", "-gqv", "@plaude_mute", socket=socket).stdout.strip()

    def label(self):
        return self.tmux("display", "-p", "-t", "t", "#{T:status-right}").stdout

    def test_tui_toggle_updates_server_and_status(self):
        self.assertEqual(self.option(), "")
        self.assertEqual(plantui.toggle_mute(), "[\u2801]")
        self.assertEqual(self.option(), "[\u2801]")
        self.assertIn("[\u2801]", self.label())
        self.assertEqual(plantui.toggle_mute(), "[\u266a]")
        self.assertEqual(self.option(), "[\u266a]")
        self.assertIn("[\u266a]", self.label())
        self.assertNotIn("[\u2801]", self.label())

    def test_cli_toggle_reaches_the_tmux_named_server_too(self):
        # A server not called plaude* is still updated when $TMUX names it (the
        # status-bar click runs plaude-mute inside the server).
        other = "test-" + uuid.uuid4().hex[:8]
        self.assertEqual(self.tmux("new-session", "-d", "-s", "o", socket=other).returncode, 0)
        self.addCleanup(self.tmux, "kill-server", socket=other)
        path = self.tmux("display", "-p", "#{socket_path}", socket=other).stdout.strip()
        env = dict(os.environ, TMUX=path + ",1,0")
        out = subprocess.run(["sh", plantui.MUTE_SCRIPT], env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, universal_newlines=True).stdout.strip()
        self.assertEqual(out, "muted")
        self.assertEqual(self.option(socket=other), "[\u2801]")
        self.assertEqual(self.option(), "[\u2801]")

    def test_startup_sets_label_from_the_flag(self):
        # As plaude starts the band is right at once, its threads clickable.
        self.assertEqual(self.option(), "")
        open(os.path.join(self.dir, "plaude-muted"), "w").close()
        os.environ["TMUX"] = os.path.join(  # session s1 runs on this server
            self.tmpdir, "tmux-%d" % os.getuid(), self.socket) + ",1,0"
        threads.declare("s1", 1, "alpha")
        del os.environ["TMUX"]
        old = plantui._SOCKET
        plantui._SOCKET = self.socket
        try:
            plantui.install_tmux_conf(os.path.join(self.dir, "demo"))
        finally:
            plantui._SOCKET = old
        self.assertIn("range=user|plaude_t1", self.option())
        self.assertIn("\u2801alpha", self.label())

    def test_no_tmux_still_toggles(self):
        env = dict(os.environ, PATH=tempfile.mkdtemp())  # no tmux on it
        self.addCleanup(shutil.rmtree, env["PATH"], True)
        for tool in ("rm", "mkdir", "dirname", "id"):
            os.symlink(shutil.which(tool), os.path.join(env["PATH"], tool))
        done = subprocess.run([shutil.which("sh"), plantui.MUTE_SCRIPT], env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual((done.returncode, done.stdout.strip(), done.stderr), (0, "muted", ""))
        self.assertTrue(os.path.exists(os.path.join(self.dir, "plaude-muted")))


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class SyncScope(unittest.TestCase):
    """`plaude-mute sync` writes only to the servers of its own install: marked with
    its config dir and checkout, or unmarked but started by this install. It marks none
    (test_server_scope.py OwnerRule has the whole rule).
    A run under a throwaway CLAUDE_CONFIG_DIR -- a test, a sandbox, another checkout --
    leaves every other server's options untouched. Real tmux, a scratch TMUX_TMPDIR."""

    WRITTEN = ("@plaude_mute", "@plaude_mute_bin", "@plaude_tick",
               "@plaude_config_dir", "@plaude_tools_dir")

    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.other = os.path.realpath(tempfile.mkdtemp())
        self.tmpdir = tempfile.mkdtemp()
        for path in (self.dir, self.other, self.tmpdir):
            self.addCleanup(shutil.rmtree, path, True)
        self.saved = {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "TMUX_TMPDIR", "TMUX")}
        self.addCleanup(self.restore)
        os.environ.update(CLAUDE_CONFIG_DIR=self.dir, TMUX_TMPDIR=self.tmpdir)
        os.environ.pop("TMUX", None)
        self.tools = os.path.realpath(TOOLS)
        self.tag = uuid.uuid4().hex[:8]

    def restore(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def tmux(self, socket, *args, env=None):
        return subprocess.run(["tmux", "-L", socket, "-f", "/dev/null"] + list(args),
                              env=env or os.environ, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True)

    def server(self, name, config=None, tools=None, started_with=None, run=None):
        """A server `plaude-<name>-<tag>`: marked with `config`/`tools` when given,
        started under CLAUDE_CONFIG_DIR=`started_with` (default this test's)."""
        socket = "plaude-%s-%s" % (name, self.tag)
        env = dict(os.environ, CLAUDE_CONFIG_DIR=started_with or self.dir)
        self.assertEqual(self.tmux(socket, "new-session", "-d", "-s", "t", env=env).returncode, 0)
        self.addCleanup(self.tmux, socket, "kill-server")
        if config:
            self.tmux(socket, "set-option", "-g", "@plaude_config_dir", config)
        if tools:
            self.tmux(socket, "set-option", "-g", "@plaude_tools_dir", tools)
        if run:
            self.tmux(socket, "set-option", "-g", "@plaude_run", run)
        return socket

    def options(self, socket):
        return {name: self.tmux(socket, "show-options", "-gqv", name).stdout.strip()
                for name in self.WRITTEN}

    def sync(self, **extra):
        env = dict(os.environ, **extra)
        env.pop("CLAUDE_CODE_SESSION_ID", None)
        done = subprocess.run(["sh", plantui.MUTE_SCRIPT, "sync"], env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_temp_config_changes_only_the_matching_server(self):
        foreign = self.server("foreign", config=self.other, tools=self.tools,
                              started_with=self.other)
        mine = self.server("mine", config=self.dir, tools=self.tools)
        before = self.options(foreign)
        self.sync()
        self.assertEqual(self.options(foreign), before)
        self.assertEqual(self.options(mine)["@plaude_mute"], "[\u266a]")
        self.assertEqual(os.path.realpath(self.options(mine)["@plaude_mute_bin"]),
                         os.path.realpath(plantui.MUTE_SCRIPT))

    def test_every_server_of_the_same_install_is_synced(self):
        mines = [self.server("mine%d" % n, config=self.dir, tools=self.tools)
                 for n in range(3)]
        open(os.path.join(self.dir, "plaude-muted"), "w").close()
        self.sync()
        self.assertEqual([self.options(s)["@plaude_mute"] for s in mines], ["[\u2801]"] * 3)

    def test_another_checkout_is_left_alone(self):
        other_tools = self.server("tools", config=self.dir, tools=self.other)
        before = self.options(other_tools)
        self.sync()
        self.assertEqual(self.options(other_tools), before)

    def test_unmarked_server_of_this_install_is_written_not_marked(self):
        bare = self.server("bare")
        old = self.server("old", run="/usr/bin/python3 " + os.path.join(TOOLS, "plantui.py"))
        self.sync()
        for socket in (bare, old):
            got = self.options(socket)
            self.assertEqual((got["@plaude_config_dir"], got["@plaude_tools_dir"],
                              got["@plaude_mute"]), ("", "", "[\u266a]"))

    def test_unmarked_server_of_another_config_or_checkout_is_left_alone(self):
        theirs = self.server("theirs", started_with=self.other)
        elsewhere = self.server("elsewhere", run="/usr/bin/python3 " +
                                os.path.join(self.other, "plantui.py"))
        before = {s: self.options(s) for s in (theirs, elsewhere)}
        self.sync()
        self.assertEqual({s: self.options(s) for s in (theirs, elsewhere)}, before)

    def test_marks_lost_between_tmux_versions_are_not_unset(self):
        """A client that cannot read an older server's text answers empty, status 0. Then
        neither a plain server passes for unmarked, nor our own for another's (whose
        ticks would be stopped). Once the client can read them, both are written."""
        stubs = os.path.join(self.tmpdir, "lossy")
        os.mkdir(stubs)
        with open(os.path.join(stubs, "tmux"), "w") as handle:
            handle.write('#!/bin/sh\ncase "$*" in *show-*) exit 0 ;; esac\nexec "%s" "$@"\n'
                         % shutil.which("tmux"))
        os.chmod(os.path.join(stubs, "tmux"), stat.S_IRWXU)
        plain = "plain-" + self.tag
        self.assertEqual(self.tmux(plain, "new-session", "-d", "-s", "t").returncode, 0)
        self.addCleanup(self.tmux, plain, "kill-server")
        for socket in (plain, self.server("own")):
            with self.subTest(socket=socket):
                self.tmux(socket, "set-option", "-g", "@plaude_tick", "1")
                path = self.tmux(socket, "display", "-p", "#{socket_path}").stdout.strip()
                before = self.options(socket)
                lossy = {"PATH": stubs + os.pathsep + os.environ["PATH"], "TMUX": path + ",1,0"}
                self.sync(**lossy)
                subprocess.run(["sh", plantui.MUTE_SCRIPT, "tick", path],
                               env=dict(os.environ, **lossy), stdin=subprocess.DEVNULL)
                self.assertEqual(self.options(socket), before)
                self.sync(TMUX=path + ",1,0")
                self.assertEqual(self.options(socket)["@plaude_mute"], "[\u266a]")

    def test_server_that_cannot_be_read_is_skipped(self):
        # Its own unmarked server, but one question fails or hangs: neither sync nor a
        # tick inside it writes anything, not even the end of the ticks.
        socket = self.server("mute")
        self.tmux(socket, "set-option", "-g", "@plaude_tick", "1")
        path = self.tmux(socket, "display", "-p", "#{socket_path}").stdout.strip()
        before = self.options(socket)
        stubs = os.path.join(self.tmpdir, "stubs")
        os.mkdir(stubs)
        real = shutil.which("tmux")
        broken = [(ask, "echo 'server busy' >&2; exit 1") for ask in
                  ("@plaude_config_dir", "@plaude_tools_dir", "CLAUDE_CONFIG_DIR", "@plaude_run")]
        if shutil.which("timeout"):
            broken.append(("@plaude_config_dir", "exec sleep 5"))
        for ask, does in broken:
            with self.subTest(ask=ask, does=does):
                with open(os.path.join(stubs, "tmux"), "w") as handle:
                    handle.write('#!/bin/sh\ncase "$*" in *" %s") %s ;; esac\nexec "%s" "$@"\n'
                                 % (ask, does, real))
                os.chmod(os.path.join(stubs, "tmux"), stat.S_IRWXU)
                env = {"PATH": stubs + os.pathsep + os.environ["PATH"], "TMUX": path + ",1,0"}
                self.sync(**env)
                subprocess.run(["sh", plantui.MUTE_SCRIPT, "tick", path],
                               env=dict(os.environ, **env), stdin=subprocess.DEVNULL)
                self.assertEqual(self.options(socket), before)
        self.sync()
        self.assertEqual(self.options(socket)["@plaude_mute"], "[\u266a]")

    def test_tmux_naming_a_foreign_server_does_not_reach_it(self):
        # An agent inside a plaude pane of the real install, with a throwaway config
        # dir: $TMUX names the real server, which is marked with another config dir.
        foreign = self.server("foreign", config=self.other, tools=self.tools,
                              started_with=self.other)
        path = self.tmux(foreign, "display", "-p", "#{socket_path}").stdout.strip()
        before = self.options(foreign)
        self.sync(TMUX=path + ",1,0")
        self.assertEqual(self.options(foreign), before)
        done = subprocess.run(["sh", plantui.MUTE_SCRIPT, "tick", path],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        self.assertEqual(done.returncode, 0)
        self.assertEqual(self.options(foreign), before)

    def test_plaude_start_marks_its_server(self):
        socket = self.server("start")
        old = plantui._SOCKET
        plantui._SOCKET = socket
        try:
            plantui.install_tmux_conf(os.path.join(self.dir, "plans"))
        finally:
            plantui._SOCKET = old
        got = self.options(socket)
        self.assertEqual((got["@plaude_config_dir"], got["@plaude_tools_dir"]),
                         (self.dir, self.tools))


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class BandRoom(unittest.TestCase):
    """The band gets the client width less what status-left and the window list render
    and one trailing cell -- measured by tmux, not the length caps. Real tmux, own server,
    a client attached through a pty of a known width."""

    WIDTH = 100

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.addCleanup(shutil.rmtree, self.tmpdir, True)
        self.saved = {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "TMUX_TMPDIR", "TMUX")}
        self.addCleanup(self.restore)
        os.environ.update(CLAUDE_CONFIG_DIR=self.dir, TMUX_TMPDIR=self.tmpdir)
        os.environ.pop("TMUX", None)
        self.stubs = os.path.join(self.tmpdir, "stubs")
        os.makedirs(self.stubs)
        for name in ("notify-send", "paplay", "aplay", "pw-play", "canberra-gtk-play"):
            path = os.path.join(self.stubs, name)
            with open(path, "w") as handle:
                handle.write("#!/bin/sh\nexit 0\n")
            os.chmod(path, stat.S_IRWXU)
        self.socket = "plaude-room-" + uuid.uuid4().hex[:8]
        self.assertEqual(self.tmux("new-session", "-d", "-s", "t", "-x", str(self.WIDTH),
                                   "-y", "10").returncode, 0)
        self.addCleanup(self.tmux, "kill-server")
        self.assertEqual(self.tmux("source-file", os.path.join(TOOLS, "plaude.tmux.conf")).returncode, 0)
        # no ticks: the band marches here, and one the status bar started before a change
        # could write its older width over the sync that is measured
        self.tmux("set-option", "-g", "status-right", "")
        self.tmux("set-option", "-g", "@plaude_project", "p")
        # labels long enough that nine of them outrun even the widest client here
        self.tmux("set-option", "-g", "@plaude_label_width", "40")
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 10, self.WIDTH, 0, 0))
        env = dict(os.environ, TERM="xterm")
        self.client = subprocess.Popen(
            ["tmux", "-L", self.socket, "-f", "/dev/null", "attach", "-t", "t"],
            stdin=slave, stdout=slave, stderr=slave, env=env, start_new_session=True)
        os.close(slave)
        self.addCleanup(os.close, master)
        self.addCleanup(self.client.wait)
        self.addCleanup(self.client.kill)
        deadline = time.time() + 5
        while not self.tmux("list-clients").stdout.strip() and time.time() < deadline:
            time.sleep(0.05)
        # session w runs on this server
        os.environ["TMUX"] = os.path.join(
            self.tmpdir, "tmux-%d" % os.getuid(), self.socket) + ",1,0"
        for n in range(1, 10):
            threads.declare("w", n, "a rather long topic label %d" % n)

    def restore(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def tmux(self, *args):
        return subprocess.run(["tmux", "-L", self.socket, "-f", "/dev/null"] + list(args),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True)

    def room(self):
        env = dict(os.environ, PATH=self.stubs + os.pathsep + os.environ["PATH"])
        env.pop("CLAUDE_CODE_SESSION_ID", None)
        subprocess.run(["sh", os.path.join(TOOLS, "bin", "plaude-mute"), "sync"], env=env,
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        # nine long topics outrun any room, so the band is exactly the room wide: the
        # cells it draws, without its click ranges and selected-thread styles
        band = self.tmux("show", "-gqv", "@plaude_mute").stdout.rstrip("\n")
        band = re.sub(r"#\{\?#\{==:" + re.escape(threads.SEL_FORMAT) + r",\d\},#\[.*?\],\}", "",
                      band)
        return len(re.sub(r"#\[[^\]]*\]", "", band).replace("#{l:####}", "#"))

    def test_empty_status_left_costs_only_the_trailing_cell(self):
        self.assertEqual(self.tmux("show", "-gqv", "status-left").stdout.strip(), "")
        self.assertEqual(self.room(), self.WIDTH - 1)

    def test_status_left_reduces_the_room_by_its_rendered_width(self):
        self.tmux("set-option", "-g", "status-left", "abcde")
        self.assertEqual(self.room(), self.WIDTH - 1 - 5)
        # a format: it counts what it renders (the session name, "t"), not its source text
        self.tmux("set-option", "-g", "status-left", "#{session_name}>")
        self.assertEqual(self.room(), self.WIDTH - 1 - 2)
        # and not status-left-length, a cap that a short status-left never reaches
        self.tmux("set-option", "-g", "status-left-length", "40")
        self.assertEqual(self.room(), self.WIDTH - 1 - 2)

    def test_window_list_reduces_the_room_by_its_rendered_width(self):
        self.tmux("set-option", "-g", "window-status-format", "#I:xy")
        self.tmux("set-option", "-g", "window-status-current-format", "#I:xyz")
        self.assertEqual(self.room(), self.WIDTH - 1 - 5)  # "0:xyz" alone
        self.tmux("new-window", "-d", "-t", "t")
        # "0:xyz" + separator + "1:xy"
        self.assertEqual(self.room(), self.WIDTH - 1 - 5 - 1 - 4)

    def test_band_pane_prefers_a_live_claude_then_the_latest_window(self):
        """A SIGKILLed claude leaves its @plaude_session on a surviving shell pane: the
        band's pane is the one running no shell, whichever is newer, and of several the
        one in the most recently active window."""
        live = os.path.join(self.stubs, "live")
        shutil.copy(shutil.which("sleep"), live)
        panes = {}

        def window(name, cmd, sel):
            pane = self.tmux("new-window", "-d", "-P", "-F", "#{pane_id}", "-n", name,
                             "-t", "t", cmd).stdout.strip()
            self.tmux("set-option", "-p", "-t", pane, "@plaude_session", "w")
            self.tmux("set-option", "-p", "-t", pane, "@plaude_sel", sel)
            panes[name] = pane

        def band_pane():
            env = dict(os.environ, PATH=self.stubs + os.pathsep + os.environ["PATH"])
            env.pop("CLAUDE_CODE_SESSION_ID", None)
            subprocess.run(["sh", os.path.join(TOOLS, "bin", "plaude-mute"), "sync"], env=env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
            return (self.tmux("show-options", "-gqv", "@plaude_band_pane").stdout.strip(),
                    self.tmux("show-options", "-gqv", "@plaude_band_sel").stdout.strip())

        window("old", "%s 600" % live, "1")
        time.sleep(1.2)
        window("stale", "sh", "3")  # newer, but only a shell
        self.assertEqual(band_pane(), (panes["old"], "1"))
        time.sleep(1.2)
        window("new", "%s 600" % live, "2")
        self.assertEqual(band_pane(), (panes["new"], "2"))


class WideBandRoom(BandRoom):
    """A client wider than any old status-right-length (160): plaude.tmux.conf's own
    length never caps the band, so it still spans the whole width."""

    WIDTH = 240


class ClickRunsOwnScript(unittest.TestCase):
    """A click on the band runs this checkout's plaude-mute, never one on PATH: the
    binding survives tmux's parsing intact (no $ eaten) and the click toggles the flag
    with a decoy plaude-mute first on PATH. Real tmux, own server, a pty client."""

    WIDTH = 60

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.addCleanup(shutil.rmtree, self.tmpdir, True)
        self.saved = {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "TMUX_TMPDIR", "TMUX")}
        self.addCleanup(self.restore)
        os.environ.update(CLAUDE_CONFIG_DIR=self.dir, TMUX_TMPDIR=self.tmpdir)
        os.environ.pop("TMUX", None)
        stubs = os.path.join(self.tmpdir, "stubs")
        os.makedirs(stubs)
        self.decoy_log = os.path.join(self.tmpdir, "decoy.log")
        for name in ("notify-send", "paplay", "aplay", "pw-play", "canberra-gtk-play"):
            self.stub(stubs, name, "exit 0")
        self.stub(stubs, "plaude-mute", 'echo "$*" >> "%s"; exit 0' % self.decoy_log)
        self.env = dict(os.environ, PATH=stubs + os.pathsep + os.environ["PATH"], TERM="xterm")
        self.env.pop("CLAUDE_CODE_SESSION_ID", None)
        self.socket = "plaude-click-" + uuid.uuid4().hex[:8]
        self.assertEqual(self.tmux("new-session", "-d", "-s", "t", "-x", str(self.WIDTH),
                                   "-y", "10").returncode, 0)
        self.addCleanup(self.tmux, "kill-server")
        self.assertEqual(self.tmux("source-file", os.path.join(TOOLS, "plaude.tmux.conf")).returncode, 0)
        self.tmux("set-option", "-g", "@plaude_project", "p")
        self.tmux("set-option", "-g", "mouse", "on")

    @staticmethod
    def stub(where, name, body):
        path = os.path.join(where, name)
        with open(path, "w") as handle:
            handle.write("#!/bin/sh\n%s\n" % body)
        os.chmod(path, stat.S_IRWXU)

    def restore(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def tmux(self, *args):
        return subprocess.run(["tmux", "-L", self.socket, "-f", "/dev/null"] + list(args),
                              env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True)

    def test_conf_has_no_dollar_for_tmux_to_eat(self):
        with open(os.path.join(TOOLS, "plaude.tmux.conf"), encoding="utf-8") as handle:
            lines = [line for line in handle if not line.lstrip().startswith("#")]
        self.assertEqual([line for line in lines if "$" in line], [])

    def test_parsed_binding_keeps_the_script_path(self):
        keys = self.tmux("list-keys", "-T", "root", "MouseDown1Status").stdout
        self.assertIn("plaude_mute", keys)
        self.assertEqual(keys.count("#{@plaude_mute_bin}"), 2, keys)
        self.assertNotIn('""', keys.replace('\\"', '"').replace('[ -f "#{', ''), keys)

    def test_click_toggles_through_own_script_not_path(self):
        self.tmux("set-option", "-g", "@plaude_mute_bin", plantui.MUTE_SCRIPT)
        self.tmux("set-option", "-g", "@plaude_mute", "[p]")
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 10, self.WIDTH, 0, 0))
        client = subprocess.Popen(
            ["tmux", "-L", self.socket, "-f", "/dev/null", "attach", "-t", "t"],
            stdin=slave, stdout=slave, stderr=slave, env=self.env, start_new_session=True)
        os.close(slave)
        self.addCleanup(os.close, master)
        self.addCleanup(client.wait)
        self.addCleanup(client.kill)
        drain = lambda: self.drain(master)
        deadline = time.time() + 5
        while not self.tmux("list-clients").stdout.strip() and time.time() < deadline:
            time.sleep(0.05)
            drain()
        time.sleep(0.3)
        drain()
        flag = os.path.join(self.dir, "plaude-muted")
        self.assertFalse(os.path.exists(flag))
        # the band "[p] " ends the bottom row: press and release on its "p"
        x, y = self.WIDTH - 2, 10
        os.write(master, ("\x1b[<0;%d;%dM\x1b[<0;%d;%dm" % (x, y, x, y)).encode())
        deadline = time.time() + 5
        while not os.path.exists(flag) and time.time() < deadline:
            time.sleep(0.05)
            drain()
        self.assertTrue(os.path.exists(flag))
        self.assertFalse(os.path.exists(self.decoy_log))

    @staticmethod
    def drain(fd):
        import select
        while select.select([fd], [], [], 0)[0]:
            try:
                if not os.read(fd, 65536):
                    return
            except OSError:
                return


if __name__ == "__main__":
    unittest.main()

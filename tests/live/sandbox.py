"""A throwaway home with plaude installed by its own install.sh, the real `claude` against
fake_api.py, and a terminal to type and click in.

The terminal is an outer tmux server's pane: keys and SGR mouse reports sent to it are what a
terminal sends, and its screen is what the user sees. Inside it runs `plaude`, on its own tmux
servers in the sandbox's TMUX_TMPDIR, so no running server, config or credential is touched."""
import glob
import json
import os
import shutil
import subprocess
import tempfile
import time

import fake_api

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KEY = "sk-ant-api03-" + "fake" * 8 + "-AAAAAAAA"
KEPT = ("PATH", "LANG", "LC_ALL", "USER", "LOGNAME", "SHELL")
OUTER = "terminal"


class Sandbox:
    def __init__(self, width=120, height=40, tmux_plaude_conf="", root=ROOT, hooks=None):
        self.width, self.height = width, height
        self.dir = tempfile.mkdtemp(prefix="pl-")
        self.home, self.project = os.path.join(self.dir, "home"), os.path.join(self.dir, "proj")
        self.config = os.path.join(self.home, ".claude")
        self.plans = os.path.join(self.config, "plans", "demo")
        stubs, sockets = os.path.join(self.dir, "stubs"), os.path.join(self.dir, "s")
        for folder in (self.config, self.project, stubs, sockets, self.plans):
            os.makedirs(folder)
        self.sounds = os.path.join(self.dir, "sounds.log")
        for name in ("notify-send", "paplay", "aplay", "pw-play", "canberra-gtk-play"):
            stub = os.path.join(stubs, name)
            with open(stub, "w") as handle:
                handle.write('#!/bin/sh\necho "{} $*" >> "{}"\n'.format(name, self.sounds))
            os.chmod(stub, 0o755)
        # The real claude, with a debug log, and in manual mode: auto mode's safety check needs
        # a real server.
        self.debug, real = os.path.join(self.dir, "debug.log"), os.path.join(self.dir, "real")
        os.makedirs(real)
        os.symlink(os.path.realpath(shutil.which("claude")), os.path.join(real, "claude"))
        with open(os.path.join(stubs, "claude"), "w") as handle:
            handle.write('#!/bin/sh\nexec "{}/claude" --debug-file "{}" "$@" --permission-mode default\n'.format(real, self.debug))
        os.chmod(os.path.join(stubs, "claude"), 0o755)
        self.api = fake_api.Fake()
        self.env = {k: os.environ[k] for k in KEPT if k in os.environ}
        self.env.update(
            HOME=self.home, TERM="xterm-256color", TMUX_TMPDIR=sockets, PLAUDE_TOOLS=root,
            PATH=os.pathsep.join([stubs, os.path.join(self.home, ".local", "bin"), self.env["PATH"]]),
            PLANS_DIR=self.plans, PLAUDE_INSTALL_NO_DOCTOR="1", PYTHONDONTWRITEBYTECODE="1",
            ANTHROPIC_BASE_URL="http://127.0.0.1:{}".format(self.api.port), ANTHROPIC_API_KEY=KEY,
            DISABLE_AUTOUPDATER="1", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
        with open(os.path.join(self.home, ".claude.json"), "w") as handle:
            json.dump({"hasCompletedOnboarding": True, "theme": "dark", "numStartups": 5,
                       "customApiKeyResponses": {"approved": [KEY[-20:]], "rejected": []},
                       "projects": {self.project: {"hasTrustDialogAccepted": True,
                                                   "hasCompletedProjectOnboarding": True}},
                       "autoUpdates": False, "hasSeenTasksHint": True,
                       "officialMarketplaceAutoInstallAttempted": True}, handle)
        # the user's own: kept by install.sh
        with open(os.path.join(self.config, "settings.json"), "w") as handle:
            json.dump({"tui": "fullscreen", "hooks": hooks or {}, "permissions": {
                "allow": ["Bash(echo:*)"], "ask": ["Bash(touch:*)"]}}, handle)
        out = subprocess.run(["bash", os.path.join(root, "install.sh")], env=self.env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        self.installed = out.stdout
        if out.returncode:
            raise RuntimeError(out.stdout)
        if tmux_plaude_conf:
            with open(os.path.join(self.home, ".tmux-plaude.conf"), "a") as handle:
                handle.write(tmux_plaude_conf + "\n")
        with open(os.path.join(self.plans, "00-demo.md"), "w") as handle:
            handle.write("---\nplan: 00-demo\nproject: demo\nstatus: live\norder: 0\n"
                         "title: demo (root)\ncwd: {}\n---\n\n# demo\n".format(self.project))
        self.socket = ""
        for name, head in (("commands/foo", ""), ("skills/bar/SKILL", "name: bar\ndescription: A test.\n"),
                           ("skills/fork/SKILL", "name: fork\ndescription: A test.\ncontext: fork\n")):
            path = os.path.join(self.config, name + ".md")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as handle:
                handle.write("---\n" + head + "---\nx:say " + name.split("/")[1] + " got $ARGUMENTS\n")

    # --- the terminal

    def tmux(self, server, *args):
        return subprocess.run(["tmux", "-S", self.path(server)] + list(args), env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def path(self, server):
        return os.path.join(self.env["TMUX_TMPDIR"], "tmux-%d" % os.getuid(), server)

    def open(self, command):
        os.makedirs(os.path.dirname(self.path(OUTER)), mode=0o700, exist_ok=True)
        done = self.tmux(OUTER, "-f", os.devnull, "new-session", "-d", "-s", "t", "-x", str(self.width),
                         "-y", str(self.height), "-c", self.project,
                         "env -u TMUX -u TMUX_PANE " + command)  # a plain terminal
        if done.returncode:
            raise RuntimeError(done.stderr)

    def keys(self, *keys):
        self.tmux(OUTER, "send-keys", "-t", "t", *keys)

    def type(self, words):
        self.tmux(OUTER, "send-keys", "-t", "t", "-l", words)

    def say(self, words):
        self.type(words)
        time.sleep(0.4)
        self.keys("Enter")

    def paste(self, words):
        """A bracketed paste, as a terminal sends one."""
        self.tmux(OUTER, "set-buffer", words)
        self.tmux(OUTER, "paste-buffer", "-p", "-t", "t")

    def screen(self, styled=False):
        return self.tmux(OUTER, "capture-pane", "-p", "-t", "t", *(["-e"] if styled else [])).stdout

    def band(self):
        return (self.screen().rstrip("\n").split("\n") or [""])[-1]

    def mouse(self, x, y, button=0):
        """A press and release (or a wheel step: button 64, 65) at 0-based cell x, y."""
        at = "%d;%d;%d" % (button, x + 1, y + 1)
        self.type("\x1b[<" + at + "M" + ("\x1b[<" + at + "m" if button < 64 else ""))

    def click(self, label):
        """Clicks the band where it shows `label` (every cell before it is one wide)."""
        self.mouse(self.band().index(label) + 1, self.height - 1)

    # --- the inner server

    def inner(self, *args):
        """tmux on plaude's server that runs the claude session."""
        if not self.socket:
            for path in glob.glob(self.path("plaude*")):
                names = self.tmux(os.path.basename(path), "list-sessions", "-F", "#{session_name}").stdout
                if "plan-" in names:
                    self.socket = os.path.basename(path)
        return self.tmux(self.socket, *args).stdout.rstrip("\n")

    def pane(self):
        for line in self.inner("list-panes", "-a", "-F", "#{session_name} #{pane_id}").split("\n"):
            if line.startswith("plan-"):
                return line.split()[1]
        return ""

    def option(self, name):
        return self.inner("display-message", "-p", "-t", self.pane(), "#{%s}" % name)

    def session(self):
        return self.option("@plaude_session")

    def close(self, keep=False):
        for path in glob.glob(self.path("*")):
            self.tmux(os.path.basename(path), "kill-server")
        self.api.server.shutdown()
        time.sleep(0.5)
        if not keep:
            shutil.rmtree(self.dir, ignore_errors=True)

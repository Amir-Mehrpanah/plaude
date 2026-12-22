#!/usr/bin/env python3
"""Drive stock Claude Code and a tui side by side in private tmux servers, against the
fake API (../fake-anthropic.js) with a throwaway HOME and config, and save the screens.

    python3 tui/test/parity/driver.py --dir /tmp/parity start edit-perm
    python3 tui/test/parity/driver.py --dir /tmp/parity --ref <captures> --only stock start

Captures go to <dir>/cap/NAME.{real,tui}.{txt,ansi}; `real` is stock, as in the audit.
With --ref, each stock capture is compared with the one of that name there, apart from
paths, times and the random verb; the exit status is 1 if one differs. The reference is only read.
Scenarios are in scenarios.py; a path to a .py file with `run(s)` (and `ROWS`) works too.
"""
import argparse
import difflib
import os
import re
import runpy
import shlex
import shutil
import signal
import subprocess
import sys
import time
import unicodedata

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from scenarios import SCENARIOS  # noqa: E402

TEST = os.path.dirname(HERE)
MARK = ".tui-parity"   # in a work directory this driver made, and may therefore empty
# Never the user's clipboard, browser or editor: each logs the call to clip.log instead.
STUBS = ("wl-copy wl-paste xclip xsel pbcopy xdg-open open code sensible-browser "
         "x-www-browser wslview firefox google-chrome").split()
# plaude's, tmux's and Claude Code's own variables would tell a session it runs inside another.
# TMUX_TMPDIR stays: it only says where the sockets are.
SCRUB = re.compile(r"PLAUDE|TMUX$|TMUX_PANE|CLAUDE|ANTHROPIC|VSCODE|AI_AGENT|FAKE_")


def clean_env():
    return {k: v for k, v in os.environ.items() if not SCRUB.match(k)}


class Fake:
    """One fake API process, on `port` (0: a free one)."""

    def __init__(self, sandbox, port, log):
        env = dict(clean_env(), FAKE_READY="1", FAKE_PROJ=sandbox + "/proj",
                   FAKE_WRITE_PATH=sandbox + "/proj/fake-out.txt", FAKE_LOG=log,
                   FAKE_BODIES=log[:-len(".log")] + ".jsonl")
        self.proc = subprocess.Popen(["node", TEST + "/fake-anthropic.js", str(port)], env=env,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, universal_newlines=True)
        ready = re.search(r"listening on (\d+)", self.proc.stdout.readline())
        if not ready:
            self.stop()
            raise SystemExit("the fake API did not start on port {}".format(port))
        self.port = int(ready.group(1))

    def stop(self):
        self.proc.terminate()
        self.proc.wait()
        self.proc.stdout.close()


class Screen:
    """One interface in its own tmux server. kind: `real` (stock) or `tui`."""

    def __init__(self, work, kind, command, port, rows=35, cols=120, settle=7):
        self.kind, self.capdir = kind, work + "/cap"
        self.sandbox = sb = "{}/sb-{}".format(work, kind)
        self.sock = "tui-parity-{}-{}".format(os.getpid(), kind)
        self.raw = "{}/{}.raw".format(self.capdir, kind)
        self.project()
        q = shlex.quote
        with open(sb + "/start.sh", "w") as f:
            f.write("cd {proj}\nexport HOME={home}\nsource {sandbox} {sb} {port}\n"
                    "for c in {stubs}; do printf '#!/bin/sh\\necho \"CALL %s $*\" >> \"%s\"\\n' $c {clip}"
                    " > {bin}/$c; chmod +x {bin}/$c; done\n"
                    "sleep 1\n{command}\necho \"EXITED $?\"\nPS1='SHELL$ ' exec bash --norc -i\n".format(
                        proj=q(sb + "/proj"), home=q(sb + "/home"), sandbox=q(TEST + "/sandbox.sh"), sb=q(sb),
                        port=port, stubs=" ".join(STUBS), clip=q(sb + "/clip.log"), bin=q(sb + "/stubs"),
                        command=command))
        try:
            subprocess.run(["tmux", "-L", self.sock, "-f", "/dev/null", "new-session", "-d", "-s", "s",
                            "-x", str(cols), "-y", str(rows), "bash " + q(sb + "/start.sh")],
                           env=dict(clean_env(), TERM="xterm-256color"), cwd=sb, check=True)
            for name, value in (("mouse", "on"), ("set-clipboard", "on"), ("escape-time", "5"),
                                ("history-limit", "5000")):
                self.t("set", "-g", name, value)
            self.t("pipe-pane", "-t", "s", "cat > " + q(self.raw))
            time.sleep(settle)
        except BaseException:
            self.stop()
            raise

    def project(self):
        """The small project every capture is made in."""
        proj = self.sandbox + "/proj"
        shutil.rmtree(self.sandbox, ignore_errors=True)
        os.makedirs(proj + "/sub/deep")
        os.makedirs(self.sandbox + "/home")
        for name, text in (("a.py", "def f():\n    # note\n    return 2\n\n\ndef g():\n    return f()\n"),
                           ("b.txt", "hello\nworld\n"), ("sub/deep/target_file.md", "# t\n"),
                           ("CLAUDE.md", "Be brief.\n")):
            with open(proj + "/" + name, "w") as f:
                f.write(text)
        env = {k: v for k, v in clean_env().items() if not k.startswith("GIT_")}
        subprocess.run(["git", "init", "-q", proj], env=env, check=True)
        subprocess.run(["git", "-C", proj, "add", "."], env=env, check=True)

    def stop(self):
        self.t("kill-server")   # this server only: the socket name carries our pid

    # -- driving. `w` is the wait afterwards, in seconds.
    def t(self, *args):
        return subprocess.run(["tmux", "-L", self.sock] + list(args), env=clean_env(), stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL).stdout.decode("utf-8", "replace")

    def k(self, *keys, w=.4):
        for key in keys:
            self.t("send-keys", "-t", "s", key)
            time.sleep(.08)
        time.sleep(w)

    def l(self, text, w=.4):   # noqa: E743  (the audit's name for literal text)
        self.t("send-keys", "-t", "s", "-l", text)
        time.sleep(w)

    def paste(self, text, w=.8):
        self.l("\x1b[200~" + text + "\x1b[201~", w)

    def say(self, text, w=4):
        self.l(text, .3)
        self.k("Enter", w=w)

    def mouse(self, button, x, y, up=False, w=.05):
        """SGR mouse report: 0 left, 1 middle, 2 right, +32 motion, 35 hover, 64/65 wheel."""
        self.l("\x1b[<{};{};{}{}".format(button, x, y, "m" if up else "M"), w)

    def click(self, x, y, w=.5, n=1, button=0):
        for _ in range(n):
            self.mouse(button, x, y, w=.02)
            self.mouse(button, x, y, up=True, w=.04)
        time.sleep(w)

    # -- reading
    def rows(self):
        return self.t("capture-pane", "-p", "-t", "s").split("\n")

    def find(self, text):
        """The 1-based (column, row) of the first `text` on screen, or None."""
        for n, row in enumerate(self.rows()):
            if text in row:
                before = row[:row.index(text)]
                return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in before) + 1, n + 1
        return None

    def cap(self, name):
        text = self.t("capture-pane", "-p", "-t", "s")
        ansi = self.t("capture-pane", "-p", "-e", "-t", "s")
        cursor = self.t("display", "-p", "-t", "s", "#{cursor_x},#{cursor_y} vis=#{cursor_flag}").strip()
        base = "{}/{}.{}".format(self.capdir, name, self.kind)
        with open(base + ".txt", "w", encoding="utf-8") as f:
            f.write(text)
        with open(base + ".ansi", "w", encoding="utf-8") as f:
            f.write(ansi + "\nCURSOR " + cursor)
        print("captured {}.{}".format(base, "{txt,ansi}"), flush=True)
        return text


def normal(text):
    """A capture without what differs between two runs of the same Claude Code."""
    text = re.sub(r"/\S*/sb-(real|tui)\b", "<sandbox>", text)
    text = re.sub(r"\w+ for (?:\d+[hms] ?)+· done \d+:\d\d(?: [AP]M)?", "<verb> for <time>", text)
    text = re.sub(r"\S+… \((?:\d+[hms] ?)+", "<verb>… (<time>", text)
    return [line.rstrip() for line in text.rstrip().split("\n")]


def compare(ref, cap, names):
    """Print how the stock captures `names` differ from the reference; True if any does."""
    differs = False
    for name in names:
        paths = ["{}/{}.real.txt".format(d, name) for d in (ref, cap)]
        if not os.path.exists(paths[0]):
            print("no reference {}".format(paths[0]))
            differs = True
            continue
        texts = []
        for path in paths:
            with open(path, encoding="utf-8") as f:
                texts.append(normal(f.read()))
        diff = list(difflib.unified_diff(texts[0], texts[1], paths[0], paths[1], lineterm=""))
        print("\n".join(diff) if diff else "same as the reference: {}".format(name))
        differs = differs or bool(diff)
    return differs


def within(path, parent):
    return os.path.commonpath([path, parent]) == parent


def work_dir(path, ref):
    """`path`, made ready. Only an empty directory or one this driver made is used."""
    work = os.path.realpath(path)
    if ref and (within(work, ref) or within(ref, work)):
        raise SystemExit("--dir {} overlaps the reference {}".format(work, ref))
    if os.path.exists(work) and os.listdir(work) and not os.path.exists(work + "/" + MARK):
        raise SystemExit("--dir {} is not empty and not a work directory of this driver".format(work))
    os.makedirs(work + "/cap", exist_ok=True)
    open(work + "/" + MARK, "w").close()
    return work


def scenario(name):
    if name in SCENARIOS:
        return SCENARIOS[name]
    if name.endswith(".py") and os.path.isfile(name):
        module = runpy.run_path(name)
        return module.get("ROWS", 35), module["run"]
    raise SystemExit("no scenario {}: one of {}, or a .py file".format(name, ", ".join(SCENARIOS)))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dir", required=True, help="work directory: new, empty, or from an earlier run")
    p.add_argument("--tui", default=os.path.dirname(TEST), help="the tui directory to run (default: this checkout's)")
    p.add_argument("--port", type=int, default=0,
                   help="the fake API's port for stock; the tui's is the next (default: free ones)")
    p.add_argument("--ref", help="directory of reference captures to compare stock with")
    p.add_argument("--only", choices=("stock", "tui"))
    p.add_argument("--settle", type=float, default=7, help="seconds to wait for an interface to start")
    p.add_argument("scenario", nargs="+", help="{}, or a .py file".format(", ".join(SCENARIOS)))
    a = p.parse_args()
    todo = [scenario(name) for name in a.scenario]
    ref = os.path.realpath(a.ref) if a.ref else None
    work = work_dir(a.dir, ref)
    tui = os.path.realpath(a.tui)
    kinds = [k for k in ("real", "tui") if a.only in (None, "stock" if k == "real" else "tui")]
    if "tui" in kinds and subprocess.run(["sh", TEST + "/sdk.sh", tui]).returncode:
        return 1
    commands = {"real": "claude", "tui": "node " + shlex.quote(tui + "/bin/claude-tui.js")}
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))   # so that `finally` stops what we started
    names = []
    for rows, run in todo:
        for kind in kinds:
            sandbox = "{}/sb-{}".format(work, kind)
            fake = Fake(sandbox, a.port and a.port + (kind == "tui"), "{}/api-{}.log".format(work, kind))
            try:
                screen = Screen(work, kind, commands[kind], fake.port, rows=rows, settle=a.settle)
                try:
                    if kind == "real":
                        cap = screen.cap
                        screen.cap = lambda name, cap=cap: (names.append(name), cap(name))[1]
                    run(screen)
                finally:
                    screen.stop()
            finally:
                fake.stop()
    return int(bool(ref and "real" in kinds and compare(ref, work + "/cap", names)))


if __name__ == "__main__":
    sys.exit(main())

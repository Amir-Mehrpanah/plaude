"""Tests for hooks/notify.py, bin/plaude-mute and the install.sh merge of the notify hook."""
import datetime
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(ROOT, "hooks", "notify.py")
MUTE = os.path.join(ROOT, "bin", "plaude-mute")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.config = os.path.join(self.tmp, "cfg")
        os.makedirs(self.config)
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        self.log = os.path.join(self.tmp, "calls")
        stub = os.path.join(self.bin, "notify-send")
        with open(stub, "w") as h:
            h.write('#!/bin/sh\nprintf "%s\\n" "$*" >> "{}"\n'.format(self.log))
        os.chmod(stub, stat.S_IRWXU)

    def env(self, **extra):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.config,
                   PATH=self.bin + os.pathsep + os.environ["PATH"])
        env.update(extra)
        return env

    def hook(self, data, **extra):
        p = subprocess.run(["python3", HOOK], input=json.dumps(data), env=self.env(**extra),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout + p.stderr, "")

    def calls(self):
        return open(self.log, encoding="utf-8").read().splitlines() if os.path.exists(self.log) else []


class Hook(Base):
    def test_muted_calls_nothing(self):
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.hook({"hook_event_name": "Notification", "cwd": "/x/proj", "message": "m"})
        self.hook({"hook_event_name": "Stop", "cwd": "/x/proj"})
        self.assertEqual(self.calls(), [])

    def test_urgency_per_event(self):
        self.hook({"hook_event_name": "Stop", "cwd": "/x/proj"})
        self.hook({"hook_event_name": "Notification", "cwd": "/x/proj", "message": "pick one"})
        done, needs = self.calls()
        self.assertEqual(done, "-a Claude Code proj \u00b7 done Waiting for you")
        self.assertEqual(needs, "-u critical -a Claude Code proj \u00b7 needs you pick one")

    def test_short_turn_skips_stop(self):
        stamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
        tr = os.path.join(self.tmp, "t.jsonl")
        with open(tr, "w") as h:
            h.write(json.dumps({"type": "user", "timestamp": stamp,
                                "message": {"content": "hi"}}) + "\n")
        data = {"hook_event_name": "Stop", "cwd": "/x/proj", "transcript_path": tr}
        self.hook(data)
        self.assertEqual(self.calls(), [])
        self.hook(data, PLAUDE_NOTIFY_MIN_SECONDS="0")
        self.assertEqual(len(self.calls()), 1)

    def test_garbage_stdin_exits_zero(self):
        p = subprocess.run(["python3", HOOK], input=b"not json", env=self.env(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b"", b""))


class Mute(Base):
    def run_mute(self, *args):
        return subprocess.run(["sh", MUTE] + list(args), env=self.env(), stdout=subprocess.PIPE,
                              universal_newlines=True).stdout.strip()

    def test_toggle(self):
        flag = os.path.join(self.config, "plaude-muted")
        self.assertEqual(self.run_mute("--icon"), "[notify]")
        self.assertEqual(self.run_mute(), "muted")
        self.assertTrue(os.path.exists(flag))
        self.assertEqual(self.run_mute("status"), "muted")
        self.assertEqual(self.run_mute("--icon"), "[muted]")
        self.assertEqual(self.run_mute(), "unmuted")
        self.assertFalse(os.path.exists(flag))


class Install(Base):
    def test_idempotent(self):
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        env = self.env(HOME=home, PLAUDE_TOOLS=ROOT)

        def go():
            return subprocess.run(["sh", os.path.join(ROOT, "install.sh")], env=env,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, universal_newlines=True).stdout
        path = os.path.join(self.config, "settings.json")
        out = go()
        self.assertIn("added          hook notify.py on Stop", out)
        self.assertIn("added          hook notify.py on Notification", out)
        first = open(path).read()
        hooks = json.loads(first)["hooks"]
        for event in ("Stop", "Notification"):
            self.assertEqual(sum("notify.py" in e["command"] for g in hooks[event] for e in g["hooks"]), 1)
        out = go()
        self.assertIn("already        hook notify.py on Stop", out)
        self.assertEqual(open(path).read(), first)


if __name__ == "__main__":
    unittest.main()

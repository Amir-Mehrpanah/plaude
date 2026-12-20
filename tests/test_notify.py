"""Tests for hooks/notify.py, bin/plaude-mute and the install.sh merge of the notify hook."""
import datetime
import json
import os
import re
import shutil
import stat
import sys
import subprocess
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(ROOT, "hooks", "notify.py")
MUTE = os.path.join(ROOT, "bin", "plaude-mute")
FREEDESKTOP = "/usr/share/sounds/freedesktop/stereo"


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
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.config, PLAUDE_NOTIFY_SOUND="0",
                   PATH=self.bin + os.pathsep + os.environ["PATH"])
        env.pop("PLAUDE_THREAD_SOUND_FILE", None)
        env.update(extra)
        return env

    def hook(self, data, **extra):
        p = subprocess.run([sys.executable, HOOK], input=json.dumps(data), env=self.env(**extra),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout + p.stderr, "")

    def calls(self):
        return open(self.log, encoding="utf-8").read().splitlines() if os.path.exists(self.log) else []



class SuiteGuard(unittest.TestCase):
    """tests/notifyguard.py keeps every test away from the real notifier and sound player."""

    def test_stubs_shadow_the_real_tools(self):
        for name in notifyguard.STUBS:
            self.assertEqual(shutil.which(name), os.path.join(notifyguard.BIN, name), name)
        self.assertEqual(os.environ.get("PLAUDE_NOTIFY_SOUND"), "0")

    def test_hook_in_the_inherited_env_reaches_only_the_stub(self):
        config = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, config)
        before = os.path.getsize(notifyguard.LOG) if os.path.exists(notifyguard.LOG) else 0
        env = dict(os.environ, CLAUDE_CONFIG_DIR=config)
        p = subprocess.run([sys.executable, HOOK], env=env, universal_newlines=True,
                           input=json.dumps({"hook_event_name": "Notification", "cwd": "/x/guard",
                                             "message": "m"}),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))
        with open(notifyguard.LOG, encoding="utf-8") as handle:
            handle.seek(before)
            calls = handle.read().splitlines()
        self.assertEqual([c.split()[0] for c in calls], ["notify-send"])
        self.assertIn("guard \u00b7 needs you", calls[0])

    def test_every_test_module_imports_the_guard(self):
        # unittest discovery has no per-module hook, so each module must opt in itself.
        here = os.path.dirname(os.path.abspath(__file__))
        missing = []
        for name in sorted(os.listdir(here)):
            if name.startswith("test_") and name.endswith(".py"):
                with open(os.path.join(here, name), encoding="utf-8") as handle:
                    if not re.search(r"^import notifyguard\b", handle.read(), re.M):
                        missing.append(name)
        self.assertEqual(missing, [], "add `import notifyguard` after `import unittest` in: "
                         + ", ".join(missing))

class SandboxGuard(Base):
    """hooks/threadsound.desktop_ok(): a sandbox (temp HOME / config dir) never reaches the
    desktop; PLAUDE_NOTIFY_SANDBOX_OK=1 lets it reach a stub only. Real binaries are only
    ever named through a mocked shutil.which, and subprocess is mocked: nothing real runs."""

    def setUp(self):
        super().setUp()
        sys.path.insert(0, os.path.join(ROOT, "hooks"))
        self.addCleanup(sys.path.remove, os.path.join(ROOT, "hooks"))
        import notify
        import threadsound
        self.notify, self.ts = notify, threadsound

    def mocked(self, which, **env):
        """Run the notices of a Notification with shutil.which -> `which` and subprocess
        mocked; returns the argv lists that would have been spawned."""
        from unittest import mock
        spawned = []
        record = lambda cmd, *a, **k: spawned.append(list(cmd)) or mock.MagicMock(returncode=0)
        with mock.patch.dict(os.environ, env), \
                mock.patch("shutil.which", lambda name: which.get(name)), \
                mock.patch("subprocess.run", record), mock.patch("subprocess.Popen", record):
            notices = self.notify.Notices()
            notices.add("p \u00b7 needs you", "m", True, "complete")
            notices.give()
            self.ts.run_queue([["paplay", "/x.oga"]])
        return spawned, notices

    def test_the_suite_is_a_sandbox(self):
        self.assertIsNotNone(self.ts.sandboxed())  # hermetic's temp HOME

    def test_real_home_is_not_a_sandbox(self):
        from unittest import mock
        home = self.ts.real_home()
        if home is None:
            self.skipTest("no password database")
        env = {"HOME": home}
        with mock.patch.dict(os.environ, env):
            for key in ("CLAUDE_CONFIG_DIR", "XDG_STATE_HOME"):
                os.environ.pop(key, None)
            self.assertIsNone(self.ts.sandboxed())
            os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(home, ".claude-work")
            self.assertIsNone(self.ts.sandboxed())
            os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(home, "elsewhere")
            self.assertIsNotNone(self.ts.sandboxed())
            os.environ["CLAUDE_CONFIG_DIR"] = self.config  # under the temp dir
            self.assertIsNotNone(self.ts.sandboxed())
            os.environ.pop("CLAUDE_CONFIG_DIR")
            os.environ["XDG_STATE_HOME"] = self.tmp
            self.assertIsNotNone(self.ts.sandboxed())

    def test_temp_home_with_real_binaries_spawns_nothing(self):
        real = {"notify-send": "/usr/bin/notify-send", "paplay": "/usr/bin/paplay"}
        for opt in ("0", "1"):  # opted in or not: a real binary is never run
            spawned, notices = self.mocked(real, PLAUDE_NOTIFY_SANDBOX_OK=opt,
                                           PLAUDE_NOTIFY_SOUND="1")
            self.assertEqual(spawned, [], opt)

    def test_sandbox_without_opt_in_logs_and_skips_the_stub(self):
        self.hook({"hook_event_name": "Notification", "cwd": "/x/p", "message": "m"},
                  PLAUDE_NOTIFY_SANDBOX_OK="0")
        self.assertEqual(self.calls(), [])
        with open(os.path.join(self.config, "plaude-logs", "notify.jsonl")) as handle:
            entry = json.loads(handle.read().splitlines()[-1])
        self.assertEqual((entry["sounds"], entry["reason"]), ("silent", "sandbox"))

    def test_opt_in_reaches_the_stub(self):
        self.hook({"hook_event_name": "Notification", "cwd": "/x/p", "message": "m"},
                  PLAUDE_NOTIFY_SANDBOX_OK="1")
        self.assertEqual(self.calls(), ["-u critical -a Claude Code p \u00b7 needs you m"])

    def test_is_stub(self):
        self.assertFalse(self.ts.is_stub("/usr/bin/notify-send"))
        self.assertFalse(self.ts.is_stub("/snap/bin/notify-send"))
        self.assertTrue(self.ts.is_stub(os.path.join(self.bin, "notify-send")))
        link = os.path.join(self.tmp, "link")
        os.symlink("/usr/bin/notify-send", link)  # a symlink to the real one is not a stub
        self.assertFalse(self.ts.is_stub(link))


class Sound(Base):
    def stub(self, name):
        path = os.path.join(self.bin, name)
        with open(path, "w") as h:
            h.write('#!/bin/sh\nprintf "%s %s\\n" "{}" "$*" >> "{}.snd"\n'.format(name, self.log))
        os.chmod(path, stat.S_IRWXU)

    def go(self, data, **extra):
        # PATH holds only the stubs so no real player can run
        extra.setdefault("PLAUDE_NOTIFY_SOUND", "1")
        extra["PATH"] = self.bin
        self.hook(data, **extra)
        import time
        time.sleep(0.5)
        f = self.log + ".snd"
        return open(f).read().splitlines() if os.path.exists(f) else []

    def test_canberra_preferred(self):
        self.stub("canberra-gtk-play")
        self.stub("pw-play")
        self.assertEqual(self.go({"hook_event_name": "Stop", "cwd": "/x/p"}),
                         ["canberra-gtk-play -f " + FREEDESKTOP + "/complete.oga"])
        os.remove(self.log + ".snd")
        self.assertEqual(self.go({"hook_event_name": "Notification", "cwd": "/x/p"}),
                         ["canberra-gtk-play -f " + FREEDESKTOP + "/complete.oga"])

    def test_plain_sound_is_the_pattern_source_by_path(self):
        # thread 1 plays the same file the patterns are rendered from, never a theme id
        self.stub("canberra-gtk-play")
        src = os.path.join(self.tmp, "bell.wav")
        open(src, "w").close()
        played = self.go({"hook_event_name": "Stop", "cwd": "/x/p"}, PLAUDE_THREAD_SOUND_FILE=src)
        self.assertEqual(played, ["canberra-gtk-play -f " + src])
        self.assertNotIn(" -i ", played[0])
        with open(os.path.join(self.config, "plaude-logs", "notify.jsonl")) as handle:
            entry = json.loads(handle.read().splitlines()[-1])
        self.assertEqual((entry["event"], entry["threads"], entry["sounds"]), ("Stop", [1], [src]))

    def test_pw_play_fallback(self):
        self.stub("pw-play")
        self.assertEqual(self.go({"hook_event_name": "Stop", "cwd": "/x/p"}),
                         ["pw-play /usr/share/sounds/freedesktop/stereo/complete.oga"])

    def test_muted_no_sound(self):
        self.stub("canberra-gtk-play")
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertEqual(self.go({"hook_event_name": "Notification", "cwd": "/x/p"}), [])

    def test_sound_off_keeps_popup(self):
        self.stub("canberra-gtk-play")
        self.assertEqual(self.go({"hook_event_name": "Notification", "cwd": "/x/p"},
                                  PLAUDE_NOTIFY_SOUND="0"), [])
        self.assertEqual(len(self.calls()), 1)

    def test_missing_player_ok(self):
        self.assertEqual(self.go({"hook_event_name": "Stop", "cwd": "/x/p"}), [])
        self.assertEqual(len(self.calls()), 1)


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
        # no sound-name hint: GNOME Shell would play it on top of plaude's own sound
        self.assertEqual(done, "-a Claude Code proj \u00b7 done Waiting for you")
        self.assertEqual(needs, "-u critical -a Claude Code proj \u00b7 needs you pick one")
        self.assertFalse([c for c in self.calls() if "sound-name" in c])

    def test_event_log_line_per_event(self):
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.hook({"hook_event_name": "Notification", "cwd": "/x/proj", "message": "m",
                   "session_id": "s1"})
        os.remove(os.path.join(self.config, "plaude-muted"))
        self.hook({"hook_event_name": "Stop", "cwd": "/x/proj", "agent_id": "a"})
        self.hook({"hook_event_name": "Notification", "cwd": "/x/proj", "message": "m"})
        path = os.path.join(self.config, "plaude-logs", "notify.jsonl")
        with open(path, encoding="utf-8") as handle:
            lines = [json.loads(l) for l in handle]
        self.assertEqual([(l["event"], l["muted"], l["sounds"], l.get("reason")) for l in lines],
                         [("Notification", True, "silent", "muted"),
                          ("Stop", False, "silent", "subagent"),
                          ("Notification", False, "silent", "sound off (PLAUDE_NOTIFY_SOUND=0)")])
        self.assertEqual(lines[0]["session"], "s1")
        self.assertEqual(lines[2]["threads"], [1])
        self.assertIn("time", lines[0])

    def test_event_log_rotates(self):
        logs = os.path.join(self.config, "plaude-logs")
        os.makedirs(logs)
        with open(os.path.join(logs, "notify.jsonl"), "w") as handle:
            handle.write("x" * (1 << 20) + "\n")
        self.hook({"hook_event_name": "Notification", "cwd": "/x/proj", "message": "m"})
        self.assertEqual(os.path.getsize(os.path.join(logs, "notify.jsonl.1")), (1 << 20) + 1)
        with open(os.path.join(logs, "notify.jsonl")) as handle:
            self.assertEqual(len(handle.read().splitlines()), 1)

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

    def test_subagent_stop_skipped(self):
        # agent_id is present only when the hook fires inside a subagent
        self.hook({"hook_event_name": "Stop", "cwd": "/x/proj",
                   "agent_id": "a5f14e0c130434301", "agent_type": "Explore"})
        self.assertEqual(self.calls(), [])
        self.hook({"hook_event_name": "Stop", "cwd": "/x/proj", "agent_type": "planner"})
        self.assertEqual(len(self.calls()), 1)  # --agent main thread: no agent_id

    def launch_transcript(self, *results):
        """A transcript: a prompt 60 s ago, then the tool-result user entries in `results`
        (toolUseResult dicts), as Claude Code writes them for background launches."""
        stamp = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.000Z")
        path = os.path.join(self.tmp, "t.jsonl")
        now = datetime.datetime.now().timestamp()
        with open(path, "w") as h:
            h.write(json.dumps({"type": "user", "timestamp": stamp(now - 60),
                                "message": {"content": "do the thing"}}) + "\n")
            for i, result in enumerate(results):
                h.write(json.dumps({"type": "user", "timestamp": stamp(now - 30),
                                    "message": {"content": [{"type": "tool_result",
                                                             "tool_use_id": "toolu_%d" % i,
                                                             "content": "launched"}]},
                                    "toolUseResult": result}) + "\n")
        return path

    def test_stop_waits_for_its_own_background_work(self):
        # payload shapes as Claude Code 2.1.352 sends them
        agent = {"id": "a5f14e0c130434301", "type": "subagent", "status": "running",
                 "description": "sleep probe", "agent_type": "Explore"}
        shell = {"id": "b6zcl2rnf", "type": "shell", "status": "running",
                 "description": "Sleep 25 seconds", "command": "sleep 25"}
        path = self.launch_transcript(
            {"isAsync": True, "status": "async_launched", "agentId": agent["id"]},
            {"stdout": "", "backgroundTaskId": shell["id"]})
        # the turn launched them and they still run: a wait, not the end
        for tasks in ([agent], [shell], [dict(shell, status="completed"), agent]):
            self.hook({"hook_event_name": "Stop", "cwd": "/x/proj", "background_tasks": tasks,
                       "transcript_path": path})
        self.assertEqual(self.calls(), [])
        # the turn that ends after the last agent reported
        self.hook({"hook_event_name": "Stop", "cwd": "/x/proj", "background_tasks": [],
                   "session_crons": [], "transcript_path": path})
        self.hook({"hook_event_name": "Stop", "cwd": "/x/proj", "transcript_path": path,
                   "background_tasks": [dict(agent, status="completed")]})
        self.assertEqual(len(self.calls()), 2)

    def test_scan_turn_launches_in_order_once(self):
        sys.path.insert(0, os.path.join(ROOT, "hooks"))
        import notify
        path = self.launch_transcript({"backgroundTaskId": "b1"},
                                      {"isAsync": True, "agentId": "a2"},
                                      {"backgroundTaskId": "b1"})
        start, launches = notify.scan_turn(path)
        self.assertIsNotNone(start)
        self.assertEqual([i for i, _ in launches], ["b1", "a2"])
        self.assertTrue(all(isinstance(t, float) for _, t in launches))

    def test_unattributed_running_work_notifies(self):
        # running work this turn did not launch (or with no id) does not silence the Stop
        for tasks in ([{"id": "a77", "type": "subagent", "status": "running"}],
                      [{"type": "shell", "status": "running"}]):
            self.hook({"hook_event_name": "Stop", "cwd": "/x/proj", "background_tasks": tasks,
                       "transcript_path": self.launch_transcript()})
        self.assertEqual(len(self.calls()), 2)

    def test_notification_kinds(self):
        running = [{"id": "a1", "type": "subagent", "status": "running"}]
        for kind in ("idle_prompt", "auth_success"):
            self.hook({"hook_event_name": "Notification", "cwd": "/x/proj",
                       "notification_type": kind, "message": "m"})
        self.assertEqual(self.calls(), [])
        self.hook({"hook_event_name": "Notification", "cwd": "/x/proj",
                   "notification_type": "permission_prompt", "message": "allow Bash?",
                   "background_tasks": running})
        self.hook({"hook_event_name": "Notification", "cwd": "/x/proj", "agent_id": "a1",
                   "notification_type": "permission_prompt", "message": "allow Edit?"})
        self.hook({"hook_event_name": "Notification", "cwd": "/x/proj",
                   "notification_type": "elicitation_dialog", "message": "pick"})
        self.hook({"hook_event_name": "Notification", "cwd": "/x/proj", "message": "untyped"})
        self.assertEqual(len(self.calls()), 4)

    def test_garbage_stdin_exits_zero(self):
        p = subprocess.run([sys.executable, HOOK], input=b"not json", env=self.env(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b"", b""))


class Mute(Base):
    def run_mute(self, *args):
        return subprocess.run(["sh", MUTE] + list(args), env=self.env(), stdout=subprocess.PIPE,
                              universal_newlines=True).stdout.strip()

    def test_toggle(self):
        flag = os.path.join(self.config, "plaude-muted")
        self.assertEqual(self.run_mute("--icon"), "[\u266a]")
        self.assertEqual(self.run_mute(), "muted")
        self.assertTrue(os.path.exists(flag))
        self.assertEqual(self.run_mute("status"), "muted")
        self.assertEqual(self.run_mute("--icon"), "[\u2801]")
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
        self.assertIn("added          hook notify.py on SubagentStop", out)
        first = open(path).read()
        hooks = json.loads(first)["hooks"]
        # SubagentStop: the moment a background agent ends, so its thread rings then
        for event in ("Stop", "SubagentStop", "Notification"):
            self.assertEqual(sum("notify.py" in e["command"] for g in hooks[event] for e in g["hooks"]), 1)
        out = go()
        self.assertIn("already        hook notify.py on Stop", out)
        self.assertEqual(open(path).read(), first)


if __name__ == "__main__":
    unittest.main()

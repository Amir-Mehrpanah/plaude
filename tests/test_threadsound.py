"""Per-thread Stop sounds: hooks/threadsound.py, bin/plaude-thread, the notify.py Stop
path (including the enforced declaration: a block on an undeclared turn) and the
SessionStart injection of the thread-sounds micro skill."""
import array
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import wave
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "hooks"))
import threadsound  # noqa: E402

HOOK = os.path.join(ROOT, "hooks", "notify.py")
THREAD = os.path.join(ROOT, "bin", "plaude-thread")
RATE = 8000


def write_source(path, frames=800, channels=1, value=20000):
    """A short square-ish 16-bit source: constant `value` then decaying."""
    samples = [int(value * (1 - i / float(frames))) for i in range(frames) for _ in range(channels)]
    threadsound.write_wav(path, channels, RATE, samples)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.config = os.path.join(self.tmp, "cfg")
        self.cache = os.path.join(self.tmp, "cache")
        os.makedirs(self.config)
        self.src = write_source(os.path.join(self.tmp, "src.wav"))
        self.saved = {k: os.environ.get(k) for k in (
            "CLAUDE_CONFIG_DIR", "XDG_CACHE_HOME", "PLAUDE_THREAD_SOUND_FILE",
            "PLAUDE_THREAD_STEP_MS", "PLAUDE_THREAD_GAP_MS")}
        os.environ.update(CLAUDE_CONFIG_DIR=self.config, XDG_CACHE_HOME=self.cache,
                          PLAUDE_THREAD_SOUND_FILE=self.src)
        os.environ.pop("PLAUDE_THREAD_STEP_MS", None)
        os.environ.pop("PLAUDE_THREAD_GAP_MS", None)
        self.addCleanup(self.restore)

    def restore(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class Pattern(Base):
    def test_grouping_table(self):
        self.assertEqual({n: threadsound.GROUPS[n] for n in range(1, 10)},
                         {1: (1,), 2: (2,), 3: (3,), 4: (2, 2), 5: (2, 3), 6: (3, 3),
                          7: (3, 2, 2), 8: (3, 3, 2), 9: (3, 3, 3)})
        for n in range(1, 10):
            self.assertEqual(sum(threadsound.GROUPS[n]), n)
            self.assertTrue(all(g <= 3 for g in threadsound.GROUPS[n]))

    def test_onsets(self):
        self.assertEqual(threadsound.onsets(1, 100, 300), [0])
        self.assertEqual(threadsound.onsets(3, 100, 300), [0, 100, 200])
        self.assertEqual(threadsound.onsets(4, 100, 300), [0, 100, 400, 500])
        self.assertEqual(threadsound.onsets(7, 100, 300), [0, 100, 200, 500, 600, 900, 1000])
        self.assertEqual(threadsound.onsets(9, 10, 50),
                         [0, 10, 20, 70, 80, 90, 140, 150, 160])

    def test_onsets_defaults_and_env(self):
        step, gap = threadsound.DEFAULT_STEP_MS, threadsound.DEFAULT_GAP_MS
        self.assertLess(step, gap)
        self.assertEqual(threadsound.onsets(4), [0, step, step + gap, 2 * step + gap])
        os.environ.update(PLAUDE_THREAD_STEP_MS="80", PLAUDE_THREAD_GAP_MS="250")
        self.assertEqual(threadsound.onsets(4), [0, 80, 330, 410])
        os.environ["PLAUDE_THREAD_STEP_MS"] = "junk"
        self.assertEqual(threadsound.timings(), (step, 250))

    def test_out_of_range_is_one(self):
        for bad in (0, 10, -3, None, "x"):
            self.assertEqual(threadsound.clamp(bad), 1)


class Mix(Base):
    def test_length_is_last_onset_plus_sound(self):
        for n in (1, 2, 4, 9):
            path = threadsound.render(n, step_ms=100, gap_ms=300)
            with wave.open(path, "rb") as handle:
                frames = handle.getnframes()
            last = threadsound.onsets(n, 100, 300)[-1]
            self.assertEqual(frames, last * RATE // 1000 + 800, n)

    def test_stereo_length(self):
        src = write_source(os.path.join(self.tmp, "st.wav"), channels=2)
        path = threadsound.render(2, src=src, step_ms=100, gap_ms=300)
        with wave.open(path, "rb") as handle:
            self.assertEqual((handle.getnchannels(), handle.getnframes()), (2, 800 + 800))

    def test_no_clipping(self):
        loud = [32767] * 400 + [-32768] * 400
        out = threadsound.mix(array.array("h", loud), 1, RATE, threadsound.onsets(9, 1, 2))
        self.assertLessEqual(max(out), 32767)
        self.assertGreaterEqual(min(out), -32768)
        self.assertGreater(max(out), 30000)  # scaled, not silenced

    def test_peak_kept_at_source_peak(self):
        out = threadsound.mix(array.array("h", [10000] * 100), 1, RATE, [0, 5])
        self.assertEqual(max(out), 10000)  # overlap sums to 20000, scaled back
        alone = threadsound.mix(array.array("h", [10000] * 100), 1, RATE, [0, 1000])
        self.assertEqual(max(alone), 10000)  # no overlap: untouched

    def test_onsets_land_where_computed(self):
        click = array.array("h", [1000] + [0] * 99)
        out = threadsound.mix(click, 1, RATE, [0, 10, 40])
        self.assertEqual([i for i, v in enumerate(out) if v], [0, 80, 320])


class Cache(Base):
    def test_cached_then_invalidated(self):
        first = threadsound.render(3)
        self.assertTrue(first.startswith(os.path.join(self.cache, "plaude", "thread-sounds")))
        stamp = os.stat(first).st_mtime_ns
        self.assertEqual(threadsound.render(3), first)
        self.assertEqual(os.stat(first).st_mtime_ns, stamp)  # not rendered again
        os.environ["PLAUDE_THREAD_STEP_MS"] = "77"
        second = threadsound.render(3)
        self.assertNotEqual(second, first)
        self.assertFalse(os.path.exists(first))  # the stale render is dropped
        later = time.time() + 5
        write_source(self.src, frames=900)
        os.utime(self.src, (later, later))
        third = threadsound.render(3)
        self.assertNotIn(third, (first, second))
        with wave.open(third, "rb") as handle:
            self.assertEqual(handle.getnframes(), 154 * RATE // 1000 + 900)

    def test_other_n_kept(self):
        a, b = threadsound.render(2), threadsound.render(5)
        self.assertTrue(os.path.exists(a) and os.path.exists(b))

    def test_unrenderable_is_none(self):
        os.environ["PLAUDE_THREAD_SOUND_FILE"] = os.path.join(self.tmp, "missing.oga")
        self.assertIsNone(threadsound.render(4))


class Records(Base):
    def test_per_session_and_consumed(self):
        threadsound.declare("s1", 4, "chrome extension")
        threadsound.declare("s2", 2)
        self.assertEqual(threadsound.take("s1"), 4)
        self.assertEqual(threadsound.take("s1"), 1)  # consumed: an undeclared turn plays 1
        self.assertEqual(threadsound.take("s2"), 2)
        self.assertEqual(threadsound.take("nobody"), 1)
        self.assertEqual(threadsound.take(None), 1)
        self.assertEqual(threadsound.load("s1")["threads"]["4"]["label"], "chrome extension")

    def test_label_assignment_and_reuse_past_nine(self):
        for i in range(9):
            self.assertEqual(threadsound.declare("s", None, "t%d" % i, now=100 + i), i + 1)
        self.assertEqual(threadsound.declare("s", None, "T3", now=200), 4)  # same label
        self.assertEqual(threadsound.declare("s", None, "t0", now=201), 1)
        # all nine taken: the least recently active (t1, number 2) is reused
        self.assertEqual(threadsound.declare("s", None, "tenth", now=202), 2)
        self.assertEqual(threadsound.load("s")["threads"]["2"]["label"], "tenth")


class Command(Base):
    def run_cmd(self, *args, **env):
        e = dict(os.environ, CLAUDE_CODE_SESSION_ID="sess-1")
        e.update(env)
        return subprocess.run([sys.executable, THREAD] + list(args), env=e,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True)

    def test_declare_by_env_session(self):
        done = self.run_cmd("3", "the course")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "3\n", ""))
        self.assertEqual(threadsound.load("sess-1")["current"], 3)
        self.assertEqual(self.run_cmd("list").stdout, "3  the course\n")
        self.assertEqual(self.run_cmd("notes").stdout, "1\n")
        self.run_cmd("--session", "other", "7")
        self.assertEqual(threadsound.load("other")["current"], 7)

    def test_muted_is_silent_noop(self):
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        done = self.run_cmd("5", "x")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.assertFalse(os.path.exists(threadsound.state_path("sess-1")))

    def test_no_session_noop(self):
        done = self.run_cmd("5", CLAUDE_CODE_SESSION_ID="")
        self.assertEqual((done.returncode, done.stdout), (0, ""))

    def test_usage_errors(self):
        self.assertEqual(self.run_cmd().returncode, 2)
        self.assertEqual(self.run_cmd("12").returncode, 2)


class StopHook(Base):
    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        self.snd = os.path.join(self.tmp, "snd")
        for name in ("canberra-gtk-play", "notify-send"):
            path = os.path.join(self.bin, name)
            with open(path, "w") as h:
                h.write('#!/bin/sh\nprintf "%s %s\\n" "{}" "$*" >> "{}"\n'.format(name, self.snd))
            os.chmod(path, stat.S_IRWXU)

    def stop(self, sound="1", hook_env=None, **payload):
        data = dict({"hook_event_name": "Stop", "cwd": "/x/p", "session_id": "sess-9"}, **payload)
        env = dict(os.environ, PATH=self.bin, PLAUDE_NOTIFY_SOUND=sound)
        # The suite itself may run inside a headless session: start from an attended one.
        env.pop("CLAUDE_CODE_SESSION_ATTENDED", None)
        env.pop("CLAUDE_CODE_ENTRYPOINT", None)
        env.update(hook_env or {})
        p = subprocess.run([sys.executable, HOOK], input=json.dumps(data), env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.out = json.loads(p.stdout) if p.stdout else None
        time.sleep(0.4)
        lines = open(self.snd).read().splitlines() if os.path.exists(self.snd) else []
        if os.path.exists(self.snd):
            os.remove(self.snd)
        self.lines = lines
        self.popups = [l for l in lines if l.startswith("notify-send")]
        return [l for l in lines if l.startswith("canberra")]

    def transcript(self, prompt_at, *extra):
        """A transcript whose last user prompt was at epoch `prompt_at`; `extra` entries
        (dicts) follow it."""
        def stamp(t):
            return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".000Z"
        path = os.path.join(self.tmp, "t.jsonl")
        with open(path, "w") as h:
            h.write(json.dumps({"type": "user", "timestamp": stamp(prompt_at),
                                "message": {"content": "do the thing"}}) + "\n")
            for entry in extra:
                h.write(json.dumps(entry) + "\n")
        return path

    def test_no_declaration_blocks_with_rule_and_list(self):
        threadsound.declare("sess-9", 2, "course posts", now=time.time() - 3600)
        threadsound.declare("sess-9", 5, "notify sound", now=time.time() - 1800)
        played = self.stop(transcript_path=self.transcript(time.time() - 60))
        self.assertEqual(self.out["decision"], "block")
        reason = self.out["reason"]
        self.assertIn("plaude-thread <N> <short label>", reason)
        self.assertIn("5  notify sound\n2  course posts", reason)
        self.assertIn("before launching it", reason)
        self.assertIn("declare the thread this turn finished last", reason)
        self.assertEqual((played, self.popups), ([], []))  # the turn is not over: no notice

    def test_nothing_recorded_blocks(self):
        self.stop()
        self.assertEqual(self.out["decision"], "block")
        self.assertIn("No threads declared yet", self.out["reason"])

    def test_declared_this_turn_plays_n(self):
        transcript = self.transcript(time.time() - 60)
        threadsound.declare("sess-9", 6, "x")
        played = self.stop(transcript_path=transcript)
        self.assertIsNone(self.out)
        self.assertEqual(len(played), 1)
        self.assertRegex(played[0], r"^canberra-gtk-play -f .*/thread-6-[0-9a-f]{12}\.wav$")
        self.assertEqual(len(self.popups), 1)

    def test_previous_turn_declaration_does_not_count(self):
        threadsound.declare("sess-9", 6, "x", now=time.time() - 120)
        self.stop(transcript_path=self.transcript(time.time() - 60))
        self.assertEqual(self.out["decision"], "block")

    def test_declaration_consumed(self):
        threadsound.declare("sess-9", 6, "x")
        self.stop()
        self.assertIsNone(self.out)
        self.stop()  # the next turn, no new declaration: blocked again
        self.assertEqual(self.out["decision"], "block")

    def test_reentered_never_blocks(self):
        # declared after the block: plays it
        threadsound.declare("sess-9", 4, "y")
        played = self.stop(stop_hook_active=True)
        self.assertIsNone(self.out)
        self.assertRegex(played[0], r"thread-4-")
        # not declared: the session's most recent thread
        threadsound.declare("sess-9", 7, "z", now=time.time() + 5)
        threadsound.take("sess-9")
        played = self.stop(stop_hook_active=True)
        self.assertIsNone(self.out)
        self.assertRegex(played[0], r"thread-7-")
        # nothing recorded at all: the plain sound
        played = self.stop(session_id="fresh", stop_hook_active=True)
        self.assertIsNone(self.out)
        self.assertEqual(played, ["canberra-gtk-play -i complete"])

    def test_block_then_reentry_full_cycle(self):
        long_ago = time.time() - 60
        self.stop(transcript_path=self.transcript(long_ago))
        self.assertEqual(self.out["decision"], "block")
        threadsound.declare("sess-9", 3, "t")
        # the block reason lands in the transcript as a fresh user entry: not a prompt
        feedback = {"type": "user", "timestamp": time.strftime(
                        "%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
                    "message": {"content": "Stop hook feedback:\n" + threadsound.MARKER + " ..."}}
        played = self.stop(transcript_path=self.transcript(long_ago, feedback),
                           stop_hook_active=True)
        self.assertIsNone(self.out)
        self.assertRegex(played[0], r"thread-3-")
        self.assertNotIn("blocked", threadsound.load("sess-9"))

    def test_unattended_never_blocks(self):
        for hook_env in ({"CLAUDE_CODE_SESSION_ATTENDED": "0"},
                         {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"},
                         {"CLAUDE_CODE_ENTRYPOINT": "sdk-py", "CLAUDE_CODE_SESSION_ATTENDED": "1"},
                         {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli", "CLAUDE_CODE_SESSION_ATTENDED": "0"}):
            played = self.stop(hook_env=hook_env,
                               transcript_path=self.transcript(time.time() - 60))
            self.assertIsNone(self.out, hook_env)
            self.assertEqual(played, ["canberra-gtk-play -i complete"], hook_env)
            self.assertEqual(len(self.popups), 1)
        threadsound.declare("sess-9", 4, "y")
        played = self.stop(hook_env={"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"})
        self.assertIsNone(self.out)
        self.assertRegex(played[0], r"thread-4-")  # a declaration still plays
        # attended interactive sessions are still enforced
        self.stop(hook_env={"CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDE_CODE_SESSION_ATTENDED": "1"})
        self.assertEqual(self.out["decision"], "block")

    def test_harness_entries_are_not_turn_starts(self):
        now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
        injected = [{"type": "user", "timestamp": now, "message": {"content": text}}
                    for text in ("<task-notification>\n<task-id>a1</task-id> done"
                                 "</task-notification>",
                                 "<system-reminder>x</system-reminder>",
                                 "[Request interrupted by user]")]
        injected.append({"type": "user", "timestamp": now, "message": {"content": [
            {"type": "text", "text": "<task-notification>shell done</task-notification>"}]}})
        path = self.transcript(time.time() - 60, *injected)
        notify = __import__("importlib").import_module("notify")
        self.assertLess(notify.turn_start(path), time.time() - 50)
        # declared after the real prompt but before the notifications: the turn's own
        # declaration plays (counted from a notification, the turn would read as short
        # and stay silent, or the declaration as stale)
        threadsound.declare("sess-9", 2, "x", now=time.time() - 30)
        played = self.stop(transcript_path=path)
        self.assertIsNone(self.out)
        self.assertRegex(played[0], r"thread-2-")
        # a real prompt typed after them is the turn start
        typed = {"type": "user", "timestamp": now, "message": {"content": "next please"}}
        path = self.transcript(time.time() - 60, *(injected + [typed]))
        self.assertGreater(notify.turn_start(path), time.time() - 10)

    def test_bad_record_fields_degrade_to_no_declaration(self):
        path = threadsound.state_path("sess-9")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        bad = [{"current": 3, "at": "bogus", "threads": {"3": {"label": "x", "last": "bogus"}}},
               {"current": "seven", "at": time.time(), "threads": ["odd"]},
               {"current": 3, "at": None, "blocked": "yes", "threads": {"x": 1, "4": "odd"}},
               {"current": [3], "at": {}, "threads": "odd"}]
        for record in bad:
            with open(path, "w") as h:
                json.dump(record, h)
            self.stop()
            self.assertEqual(self.out["decision"], "block", record)  # no declaration
            self.assertEqual(self.lines, [])
            with open(path, "w") as h:
                json.dump(record, h)
            played = self.stop(stop_hook_active=True)  # never loops, still sounds
            self.assertIsNone(self.out, record)
            self.assertEqual(len(played), 1, record)
            self.assertEqual(len(self.popups), 1, record)
        with open(path, "w") as h:
            json.dump({"current": 3, "at": "bogus", "threads": {"5": {"label": "x", "last": 9}}}, h)
        self.assertRegex(self.stop(stop_hook_active=True)[0], r"thread-5-")  # most recent

    def test_short_turn_not_blocked(self):
        played = self.stop(transcript_path=self.transcript(time.time() - 2))
        self.assertEqual((self.out, played, self.popups), (None, [], []))

    def test_sound_disabled_or_muted_not_blocked(self):
        self.stop(sound="0")
        self.assertIsNone(self.out)
        self.assertEqual(len(self.popups), 1)
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertEqual(self.stop(), [])
        self.assertIsNone(self.out)

    def test_no_session_not_blocked(self):
        self.assertEqual(self.stop(session_id=None), ["canberra-gtk-play -i complete"])
        self.assertIsNone(self.out)

    def test_skips_keep_rules(self):
        threadsound.declare("sess-9", 3)
        self.assertEqual(self.stop(agent_id="a1"), [])
        self.assertIsNone(self.out)  # a subagent is never blocked
        self.assertEqual(threadsound.load("sess-9")["current"], 3)  # nor consumes
        self.assertEqual(self.stop(hook_event_name="SubagentStop", agent_id="a1"), [])
        self.assertIsNone(self.out)
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertEqual(self.stop(), [])

    def launch(self, task_id, shell=False, at=None):
        """The user entry Claude Code writes when a background agent (or shell) starts."""
        result = ({"stdout": "", "backgroundTaskId": task_id} if shell else
                  {"isAsync": True, "status": "async_launched", "agentId": task_id})
        return {"type": "user",
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(at)),
                "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_x",
                                         "content": "Async agent launched successfully."}]},
                "toolUseResult": result}

    def running(self, *ids):
        return [{"id": i, "type": "subagent", "status": "running"} for i in ids]

    def start_alpha_on_thread_2(self):
        """A turn that declares thread 2 and launches agent alpha, still running."""
        threadsound.declare("sess-9", 2, "red widgets")
        played = self.stop(transcript_path=self.transcript(time.time() - 60,
                                                           self.launch("alpha")),
                           background_tasks=self.running("alpha"))
        self.assertEqual((played, self.popups, self.out), ([], [], None))
        self.assertEqual(threadsound.load("sess-9")["tasks"], {"alpha": 2})
        self.assertNotIn("current", threadsound.load("sess-9"))  # consumed

    def test_other_threads_work_does_not_silence(self):
        self.start_alpha_on_thread_2()
        threadsound.declare("sess-9", 3, "blue gadgets")
        played = self.stop(transcript_path=self.transcript(time.time() - 60),
                           background_tasks=self.running("alpha"))
        self.assertIsNone(self.out)
        self.assertRegex(played[0], r"thread-3-")
        self.assertEqual(len(self.popups), 1)

    def test_own_threads_work_silences_without_block(self):
        self.start_alpha_on_thread_2()
        threadsound.declare("sess-9", 2, "red widgets")
        path = self.transcript(time.time() - 60)
        self.assertEqual(self.stop(transcript_path=path,
                                   background_tasks=self.running("alpha", "beta")), [])
        self.assertEqual((self.out, self.popups), (None, []))
        # the task finishes; the turn that reports it declares thread 2 and notifies
        threadsound.declare("sess-9", 2, "red widgets")
        done = [{"id": "alpha", "type": "subagent", "status": "completed"}]
        played = self.stop(transcript_path=path, background_tasks=done)
        self.assertIsNone(self.out)
        self.assertRegex(played[0], r"thread-2-")
        self.assertEqual(threadsound.load("sess-9")["tasks"], {})  # finished work dropped

    def test_launch_seen_again_keeps_its_thread(self):
        self.start_alpha_on_thread_2()
        # a later sub-turn (task notification, same user prompt) declares thread 3: the
        # window still holds alpha's launch, which stays thread 2's
        threadsound.declare("sess-9", 3, "blue gadgets")
        played = self.stop(transcript_path=self.transcript(time.time() - 60,
                                                           self.launch("alpha")),
                           background_tasks=self.running("alpha"))
        self.assertRegex(played[0], r"thread-3-")
        self.assertEqual(threadsound.load("sess-9")["tasks"], {"alpha": 2})

    def test_unattributed_work(self):
        # running work no turn of this session launched: notifies (and enforces)
        self.stop(transcript_path=self.transcript(time.time() - 60),
                  background_tasks=self.running("stranger") + [{"status": "running"}])
        self.assertEqual(self.out["decision"], "block")
        threadsound.declare("sess-9", 4, "green gizmos")
        played = self.stop(transcript_path=self.transcript(time.time() - 60),
                           background_tasks=self.running("stranger"), stop_hook_active=True)
        self.assertRegex(played[0], r"thread-4-")
        # an undeclared turn that just launched work waits on it: silent, never blocked
        played = self.stop(transcript_path=self.transcript(time.time() - 60,
                                                           self.launch("gamma", shell=True)),
                           background_tasks=self.running("gamma"))
        self.assertEqual((played, self.out), ([], None))
        self.assertEqual(threadsound.load("sess-9")["tasks"]["gamma"], 0)
        # unattributed, it silences no later turn
        threadsound.declare("sess-9", 5, "gray gears")
        played = self.stop(transcript_path=self.transcript(time.time() - 60),
                           background_tasks=self.running("gamma"))
        self.assertRegex(played[0], r"thread-5-")

    def test_one_turn_launches_for_two_threads(self):
        # declare 4, launch red; declare 6, launch blue; finish thread 3 last
        now = time.time()
        threadsound.declare("sess-9", 4, "red widgets", now=now - 100)
        threadsound.declare("sess-9", 6, "blue gadgets", now=now - 80)
        threadsound.declare("sess-9", 3, "green gizmos", now=now - 60)
        path = self.transcript(now - 120, self.launch("red", at=now - 90),
                               self.launch("blue", shell=True, at=now - 70))
        played = self.stop(transcript_path=path, background_tasks=self.running("red", "blue"))
        self.assertIsNone(self.out)
        self.assertRegex(played[0], r"thread-3-")  # neither launch is thread 3's
        self.assertEqual(threadsound.load("sess-9")["tasks"], {"red": 4, "blue": 6})
        self.assertEqual(threadsound.load("sess-9")["decls"], [])  # consumed
        # a later sub-turn finishing thread 4 while red runs waits on it
        threadsound.declare("sess-9", 4, "red widgets")
        self.assertEqual(self.stop(transcript_path=path,
                                   background_tasks=self.running("red", "blue")), [])
        self.assertEqual(self.popups, [])

    def test_finish_one_thread_launch_another(self):
        # thread 3's task reported; the same turn launches thread 5 work and declares 3 last
        now = time.time()
        threadsound.declare("sess-9", 5, "gray gears", now=now - 50)
        threadsound.declare("sess-9", 3, "blue gadgets", now=now - 30)
        path = self.transcript(now - 120, self.launch("five", at=now - 40))
        done = [{"id": "three", "type": "subagent", "status": "completed"}]
        played = self.stop(transcript_path=path, background_tasks=done + self.running("five"))
        self.assertIsNone(self.out)
        self.assertRegex(played[0], r"thread-3-")
        self.assertEqual(len(self.popups), 1)
        self.assertEqual(threadsound.load("sess-9")["tasks"], {"five": 5})

    def test_launch_before_any_declaration_falls_back_to_final(self):
        now = time.time()
        threadsound.declare("sess-9", 7, "teal tools", now=now - 50)
        path = self.transcript(now - 120, self.launch("early", at=now - 90))
        self.assertEqual(self.stop(transcript_path=path,
                                   background_tasks=self.running("early")), [])
        self.assertEqual((self.out, self.popups), (None, []))  # its own thread: a wait
        self.assertEqual(threadsound.load("sess-9")["tasks"], {"early": 7})

    def test_finished_launch_not_recorded(self):
        threadsound.declare("sess-9", 2, "red widgets")
        path = self.transcript(time.time() - 60, self.launch("quick"))
        done = [{"id": "quick", "type": "subagent", "status": "completed"}]
        played = self.stop(transcript_path=path, background_tasks=done)
        self.assertRegex(played[0], r"thread-2-")
        self.assertEqual(threadsound.load("sess-9")["tasks"], {})

    def test_thread_at(self):
        data = {"decls": [[4, 100.0], [6, 200.0], [3, 300.0]]}
        self.assertEqual([threadsound.thread_at(data, t, final=3)
                          for t in (50, 100, 150, 250, 350, None)], [3, 4, 4, 6, 3, 3])
        self.assertEqual(threadsound.thread_at(data, 150, since=120, final=3), 3)
        self.assertEqual(threadsound.sanitize({"decls": [[4, 1.0], ["x", 2], [5], "odd"]})["decls"],
                         [[4, 1.0]])
        self.assertEqual(threadsound.sanitize({"decls": "odd"})["decls"], [])

    def test_unrenderable_falls_back_to_plain(self):
        os.environ["PLAUDE_THREAD_SOUND_FILE"] = os.path.join(self.tmp, "missing.oga")
        threadsound.declare("sess-9", 5)
        self.assertEqual(self.stop(), ["canberra-gtk-play -i complete"])

    def test_pw_play_only(self):
        os.remove(os.path.join(self.bin, "canberra-gtk-play"))
        path = os.path.join(self.bin, "pw-play")
        with open(path, "w") as h:
            h.write('#!/bin/sh\nprintf "%s\\n" "pw-play $*" >> "{}"\n'.format(self.snd))
        os.chmod(path, stat.S_IRWXU)
        threadsound.declare("sess-9", 2)
        self.stop()
        self.assertIsNone(self.out)
        self.assertEqual(len([l for l in self.lines if l.startswith("pw-play")]), 1)
        self.assertRegex(self.lines[0], r"^pw-play .*/thread-2-[0-9a-f]{12}\.wav$")
        self.stop()
        self.assertEqual(self.out["decision"], "block")  # enforced without canberra too


class Injection(Base):
    def brief(self):
        env = dict(os.environ)
        env.pop("PLANS_DIR", None)
        done = subprocess.run([sys.executable, os.path.join(ROOT, "plantree.py"), "brief", "--hook"],
                              input=json.dumps({"cwd": self.tmp}), env=env,
                              stdout=subprocess.PIPE, universal_newlines=True)
        return json.loads(done.stdout) if done.stdout else None

    def test_injected_only_when_unmuted(self):
        answer = self.brief()
        text = answer["hookSpecificOutput"]["additionalContext"]
        self.assertIn("plaude-thread <N>", text)
        self.assertIn("thread sounds", answer["systemMessage"])
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertIsNone(self.brief())  # no skills installed here, muted: nothing at all

    def test_skill_is_micro(self):
        with open(os.path.join(ROOT, "templates", "thread-sounds.md"), encoding="utf-8") as h:
            self.assertLessEqual(len(h.read().strip().splitlines()), 6)


if __name__ == "__main__":
    unittest.main()

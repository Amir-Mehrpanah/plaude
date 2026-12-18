"""Per-thread Stop sounds: hooks/threadsound.py, bin/plaude-thread, the notify.py Stop
path and the SessionStart injection of the thread-sounds micro skill."""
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

    def stop(self, **payload):
        data = dict({"hook_event_name": "Stop", "cwd": "/x/p", "session_id": "sess-9"}, **payload)
        env = dict(os.environ, PATH=self.bin, PLAUDE_NOTIFY_SOUND="1")
        p = subprocess.run([sys.executable, HOOK], input=json.dumps(data), env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))
        time.sleep(0.4)
        lines = open(self.snd).read().splitlines() if os.path.exists(self.snd) else []
        if os.path.exists(self.snd):
            os.remove(self.snd)
        return [l for l in lines if l.startswith("canberra")]

    def test_picks_declared_thread_then_one(self):
        threadsound.declare("sess-9", 6, "x")
        played = self.stop()
        self.assertEqual(len(played), 1)
        self.assertRegex(played[0], r"^canberra-gtk-play -f .*/thread-6-[0-9a-f]{12}\.wav$")
        self.assertEqual(self.stop(), ["canberra-gtk-play -i complete"])

    def test_nothing_recorded_plays_one(self):
        self.assertEqual(self.stop(), ["canberra-gtk-play -i complete"])

    def test_skips_keep_rules(self):
        threadsound.declare("sess-9", 3)
        self.assertEqual(self.stop(agent_id="a1"), [])
        self.assertEqual(threadsound.load("sess-9")["current"], 3)  # a subagent does not consume
        self.assertEqual(self.stop(background_tasks=[{"status": "running"}]), [])
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertEqual(self.stop(), [])

    def test_unrenderable_falls_back_to_plain(self):
        os.environ["PLAUDE_THREAD_SOUND_FILE"] = os.path.join(self.tmp, "missing.oga")
        threadsound.declare("sess-9", 5)
        self.assertEqual(self.stop(), ["canberra-gtk-play -i complete"])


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

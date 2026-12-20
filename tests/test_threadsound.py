"""The audio of per-thread sounds, hooks/threadsound.py: patterns, mixing, the render
cache and the play queue. Thread state and the hook paths: test_threads.py."""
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
        self.assertEqual({n: threadsound.groups(n) for n in range(1, 10)},
                         {1: (1,), 2: (2,), 3: (2, 1), 4: (2, 2), 5: (2, 2, 1), 6: (2, 2, 2),
                          7: (2, 2, 2, 1), 8: (2, 2, 2, 2), 9: (2, 2, 2, 2, 1)})
        for n in range(1, 10):
            self.assertEqual(threadsound.GROUPS[n], threadsound.groups(n))
            self.assertEqual(sum(threadsound.groups(n)), n)

    def test_braille_while_muted(self):
        """Muted, thread n is drawn as n braille dots; the notes come back unmuted."""
        want = ["\u2801", "\u2803", "\u2807", "\u2847", "\u28c7", "\u28e7", "\u28f7",
                "\u28ff", "\u28ff\u2801"]
        self.assertEqual([threadsound.glyph(n, True) for n in range(1, 10)], want)
        self.assertEqual([threadsound.dots(n) for n in range(1, 10)], want)
        for n in range(1, 9):  # one cell, n dots (a braille cell's bits are its dots)
            self.assertEqual(bin(ord(threadsound.dots(n)) - 0x2800).count("1"), n)
        self.assertEqual([threadsound.glyph(n, False) for n in (1, 2, 3, 9)],
                         ["\u266a", "\u266b", "\u266b\u266a", "\u266b\u266b\u266b\u266b\u266a"])
        config = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, config)
        saved = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = config
        try:
            self.assertEqual(threadsound.glyph(3), "\u266b\u266a")  # None: reads the flag
            open(os.path.join(config, "plaude-muted"), "w").close()
            self.assertEqual(threadsound.glyph(3), "\u2807")
            self.assertEqual(threadsound.note(3), "\u266b\u266a")  # note() is always notes
            os.remove(os.path.join(config, "plaude-muted"))
            self.assertEqual(threadsound.glyph(3), "\u266b\u266a")
        finally:
            if saved is None:
                os.environ.pop("CLAUDE_CONFIG_DIR", None)
            else:
                os.environ["CLAUDE_CONFIG_DIR"] = saved

    def test_number_reads_either_form(self):
        for n in range(1, 10):
            self.assertEqual(threadsound.number(threadsound.note(n)), n)
            self.assertEqual(threadsound.number(threadsound.dots(n)), n)
        for bad in ("", "x", "\u266b\u2801", "\u2800", None, "3"):
            self.assertIsNone(threadsound.number(bad), bad)

    def test_groups_read_the_glyph(self):
        """The sound is the glyph read aloud: ♫ a pair, ♪ a single, in the same order."""
        sys.path.insert(0, os.path.join(ROOT, "hooks"))
        import threads
        sound = {2: threads.NOTE2, 1: threads.NOTE1}
        for n in range(1, 13):
            self.assertEqual("".join(sound[g] for g in threadsound.groups(n)),
                             threads.glyph(n), n)

    def test_onsets(self):
        self.assertEqual(threadsound.onsets(1, 100, 300), [0])
        self.assertEqual(threadsound.onsets(3, 100, 300), [0, 100, 400])
        self.assertEqual(threadsound.onsets(4, 100, 300), [0, 100, 400, 500])
        self.assertEqual(threadsound.onsets(7, 100, 300), [0, 100, 400, 500, 800, 900, 1200])
        self.assertEqual(threadsound.onsets(9, 10, 50),
                         [0, 10, 60, 70, 120, 130, 180, 190, 240])

    def test_cache_key_carries_pattern_version(self):
        old = threadsound.cache_key(self.src, 100, 300)
        saved = threadsound.FORMAT_VERSION
        self.addCleanup(setattr, threadsound, "FORMAT_VERSION", saved)
        threadsound.FORMAT_VERSION = "1"
        self.assertNotEqual(threadsound.cache_key(self.src, 100, 300), old)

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
            last = 77 + threadsound.DEFAULT_GAP_MS  # 3 = a pair, then one copy a gap later
            self.assertEqual(handle.getnframes(), last * RATE // 1000 + 900)

    def test_other_n_kept(self):
        a, b = threadsound.render(2), threadsound.render(5)
        self.assertTrue(os.path.exists(a) and os.path.exists(b))

    def test_unrenderable_is_none(self):
        self.assertIsNone(threadsound.render(4, src=os.path.join(self.tmp, "missing.oga")))

    def test_one_file_for_plain_and_pattern(self):
        # the plain sound and the patterns resolve the same file; a missing override
        # falls back to the freedesktop file, never to a theme sound id
        self.assertEqual(threadsound.sound_file("complete"), self.src)
        self.assertEqual(threadsound.source_path(), self.src)
        os.environ["PLAUDE_THREAD_SOUND_FILE"] = os.path.join(self.tmp, "missing.oga")
        if sys.platform != "darwin":
            self.assertEqual(threadsound.sound_file("complete"),
                             os.path.join(threadsound.SOUND_DIR, "complete.oga"))
            self.assertEqual(threadsound.sound_file("dialog-warning"),
                             os.path.join(threadsound.SOUND_DIR, "dialog-warning.oga"))


class Queue(Base):
    def stub(self, name, sleep="0.3"):
        """A player that logs its start and end around a short sleep."""
        path = os.path.join(self.bin, name)
        with open(path, "w") as h:
            h.write('#!/bin/sh\necho "start $*" >> "{0}"\nsleep {1}\necho "end $*" >> "{0}"\n'
                    .format(self.log, sleep))
        os.chmod(path, stat.S_IRWXU)

    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        self.log = os.path.join(self.tmp, "log")
        self.stub("canberra-gtk-play")
        self.env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"])

    def lines(self, wait):
        deadline = time.time() + wait
        while time.time() < deadline:
            time.sleep(0.1)
        with open(self.log) as handle:
            return handle.read().splitlines()

    def test_two_queues_never_overlap(self):
        # two hooks queueing at once (two threads finishing): one sound after the other
        procs = [subprocess.Popen([sys.executable, os.path.join(ROOT, "hooks", "threadsound.py"),
                                   "queue", json.dumps([["canberra-gtk-play", "-f", name]])],
                                  env=self.env) for name in ("a", "b")]
        for proc in procs:
            self.assertEqual(proc.wait(), 0)
        lines = self.lines(0)
        self.assertEqual(len(lines), 4)
        self.assertEqual([l.split()[0] for l in lines], ["start", "end", "start", "end"])
        self.assertEqual(lines[0].split()[-1], lines[1].split()[-1])

    def test_play_queues_in_order_and_respects_sound_off(self):
        saved = os.environ.get("PATH"), os.environ.get("PLAUDE_NOTIFY_SOUND")
        os.environ.update(PATH=self.env["PATH"], PLAUDE_NOTIFY_SOUND="1")
        try:
            threadsound.play([("complete", 1), ("complete", 3)])
            lines = self.lines(2.5)
            os.environ["PLAUDE_NOTIFY_SOUND"] = "0"
            threadsound.play([("complete", 2)])
        finally:
            os.environ["PATH"], os.environ["PLAUDE_NOTIFY_SOUND"] = saved
        self.assertEqual(len(lines), 4, lines)
        self.assertEqual(lines[0], "start -f " + self.src)  # the plain sound, by file
        self.assertRegex(lines[2], r"^start -f .*/thread-3-[0-9a-f]{12}\.wav$")
        time.sleep(0.5)
        self.assertEqual(self.lines(0), lines)  # sound off: nothing more

    def test_no_player_is_silent(self):
        os.remove(os.path.join(self.bin, "canberra-gtk-play"))
        empty = dict(os.environ, PATH=self.bin)
        out = subprocess.run([sys.executable, "-c",
                              "import sys; sys.path.insert(0, %r); import threadsound; "
                              "print(threadsound.player_cmd('complete', 2))"
                              % os.path.join(ROOT, "hooks")], env=empty,
                             stdout=subprocess.PIPE, universal_newlines=True).stdout
        self.assertEqual(out.strip(), "None")


if __name__ == "__main__":
    unittest.main()

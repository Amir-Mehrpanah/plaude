"""Transcript timestamps (hooks/threads.py iso_stamp(), epoch()), as Python 3.10 parses
them. The normalised string is asserted, not only the parse: a newer Python's
fromisoformat accepts forms that 3.10 refuses."""
import json
import os
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

import hermetic  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "hooks"))
import autosync  # noqa: E402
import threads  # noqa: E402

BASE = "2023-11-14T22:13:20"
T0 = 1_700_000_000
# fraction as written: (as normalised, its microseconds)
FRACTIONS = {"": ("", 0),
             ".1": (".100000", 100000),
             ".12": (".120000", 120000),
             ".123": (".123000", 123000),
             ".123456": (".123456", 123456),
             ".123456789": (".123456", 123456)}


class Timestamps(unittest.TestCase):
    def test_normalised_string_and_epoch(self):
        for zone in ("Z", "+00:00"):
            for written, (normal, micros) in FRACTIONS.items():
                with self.subTest(zone=zone, fraction=written):
                    stamp = BASE + written + zone
                    self.assertEqual(threads.iso_stamp(stamp), BASE + normal + "+00:00")
                    self.assertAlmostEqual(threads.epoch(stamp), T0 + micros / 1e6, places=5)

    def test_other_offset_is_kept(self):
        stamp = "2023-11-14T23:43:20.5+01:30"
        self.assertEqual(threads.iso_stamp(stamp), "2023-11-14T23:43:20.500000+01:30")
        self.assertEqual(threads.epoch(stamp), T0 + 0.5)

    def test_not_a_timestamp(self):
        for stamp in (None, 5, "", "Z", "yesterday"):
            with self.subTest(stamp=stamp):
                self.assertIsNone(threads.epoch(stamp))

    def test_autosync_reads_stamps_through_the_same_normaliser(self):
        def entry(fraction, text):
            return json.dumps({"type": "assistant", "timestamp": BASE + fraction + "Z",
                               "message": {"role": "assistant",
                                           "content": [{"type": "text", "text": text}]}})
        seen = []
        real = threads.iso_stamp
        self.addCleanup(setattr, threads, "iso_stamp", real)
        threads.iso_stamp = lambda stamp: seen.append(real(stamp)) or real(stamp)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "t.jsonl")
            with open(path, "w") as handle:
                handle.write(entry(".1", "closing") + "\n" + entry(".9", "later") + "\n")
            got = autosync.closing_report({"transcript_path": path}, until=T0 + 0.5)
        self.assertEqual(got, "closing")
        self.assertIn(BASE + ".100000+00:00", seen)


if __name__ == "__main__":
    unittest.main()

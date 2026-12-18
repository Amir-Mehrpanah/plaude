"""`s` then `c`: the model chooser's option chords and the flags they add."""
import os
import sys
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import plantui  # noqa: E402

ENTER, ESC = 10, 27


def run_chooser(keys, chrome=True, node=None):
    """Drives choose_launch with `keys`, capturing each footer drawn."""
    feed = iter(keys)
    footers = []
    real = plantui.choose_from_list

    def fake_popup_key(stdscr, clicks=False):
        return next(feed)

    def record(stdscr, *args, **kwargs):
        return real(stdscr, *args, **kwargs)

    screen = mock.MagicMock()
    screen.getmaxyx.return_value = (40, 120)

    def addnstr(y, x, text, *rest):
        if y == 39:
            footers.append(text.strip())
    screen.addnstr.side_effect = addnstr
    options = (("c", "chrome", ("--chrome",), lambda: chrome),)
    with mock.patch.object(plantui, "popup_key", fake_popup_key), \
            mock.patch.object(plantui, "draw_popup_frame", return_value=(0, 80)), \
            mock.patch.object(plantui.curses, "keyname", lambda k: bytes([k])):
        result = plantui.choose_launch(screen, "opus", node, options=options)
    return result, footers


class LaunchOptions(unittest.TestCase):
    def test_plain_enter_adds_nothing(self):
        (model, flags, ok), _ = run_chooser([ENTER])
        self.assertTrue(ok)
        self.assertEqual(flags, ())

    def test_c_adds_chrome(self):
        (model, flags, ok), _ = run_chooser([ord("c"), ENTER])
        self.assertEqual(flags, ("--chrome",))

    def test_c_twice_toggles_off(self):
        (_, flags, _), _ = run_chooser([ord("c"), ord("c"), ENTER])
        self.assertEqual(flags, ())

    def test_no_chrome_c_is_unhandled(self):
        (_, flags, ok), footers = run_chooser([ord("c"), ENTER], chrome=False)
        self.assertTrue(ok)
        self.assertEqual(flags, ())
        self.assertTrue(any(f.startswith("unhandled key 99") for f in footers), footers)
        self.assertNotIn("c chrome", footers[0])

    def test_hint_offers_c_when_installed(self):
        _, footers = run_chooser([ESC])
        self.assertIn("c chrome", footers[0])

    def test_escape_cancels(self):
        (_, flags, ok), _ = run_chooser([ord("c"), ESC])
        self.assertFalse(ok)

    def test_argv_carries_flags(self):
        argv = plantui.claude_base("opus", ("--chrome",))
        self.assertIn("--chrome", argv)
        self.assertEqual(argv[-2:], ["--model", "opus"])
        self.assertNotIn("--chrome", plantui.claude_base("opus"))

    def test_choose_model_offers_no_chords(self):
        with mock.patch.object(plantui, "choose_launch",
                               return_value=("opus", (), True)) as launch:
            plantui.choose_model(None, "opus")
        self.assertEqual(launch.call_args[1]["options"], ())


if __name__ == "__main__":
    unittest.main()

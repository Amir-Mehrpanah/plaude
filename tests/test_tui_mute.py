"""The TUI's mute key flips the same flag bin/plaude-mute does."""

import os
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantui  # noqa: E402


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
        self.assertEqual(plantui.mute_label(), "[notify]")
        self.assertEqual(plantui.toggle_mute(), "[muted]")
        self.assertTrue(os.path.exists(flag))
        icon = subprocess.run([os.path.join(TOOLS, "bin", "plaude-mute"), "--icon"],
                              capture_output=True, text=True).stdout.strip()
        self.assertEqual(icon, "[muted]")
        self.assertEqual(plantui.toggle_mute(), "[notify]")
        self.assertFalse(os.path.exists(flag))

    def test_bottom_hint_is_short_and_help_lists_key(self):
        self.assertEqual(plantui.hint_line(), "? for help")
        self.assertIn("u                  mute notifications", plantui.HELP)
        self.assertNotIn("  M  ", plantui.HELP)


if __name__ == "__main__":
    unittest.main()

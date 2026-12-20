"""The Claude Code mods plaude ships (`mods/`) reach every session it starts, via `--plugin-dir`."""
import json
import os
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import plantui  # noqa: E402

FOOTER_GAP = os.path.join(ROOT, "mods", "footer-gap")


def plugin_dirs(argv):
    return [argv[i + 1] for i, word in enumerate(argv) if word == "--plugin-dir"]


class ShippedMods(unittest.TestCase):
    def test_footer_gap_is_a_plugin_folder_in_the_checkout(self):
        with open(os.path.join(FOOTER_GAP, ".claude-plugin", "plugin.json")) as handle:
            self.assertEqual(json.load(handle)["name"], "footer-gap")
        with open(os.path.join(FOOTER_GAP, "hooks", "hooks.json")) as handle:
            self.assertEqual(json.load(handle)["modules"], ["./register.tsx"])
        self.assertTrue(os.path.isfile(os.path.join(FOOTER_GAP, "hooks", "register.tsx")))

    def test_generated_types_are_not_shipped(self):
        """`.claude-plugin/types/` is what the engine writes beside a mod at each load."""
        self.assertFalse(os.path.exists(os.path.join(FOOTER_GAP, ".claude-plugin", "types",
                                                     "claude-code")))

    def test_mods_dir_is_beside_plantui(self):
        self.assertEqual(os.path.realpath(plantui.MODS_DIR), os.path.realpath(os.path.join(ROOT, "mods")))
        self.assertIn("footer-gap", plantui.MODS)


class LaunchCarriesMods(unittest.TestCase):
    def test_base_argv_loads_footer_gap(self):
        argv = plantui.claude_base("opus", ("--chrome",))
        self.assertEqual([os.path.realpath(d) for d in plugin_dirs(argv)],
                         [os.path.realpath(FOOTER_GAP)])
        self.assertTrue(all(os.path.isabs(d) for d in plugin_dirs(argv)))
        self.assertEqual(argv[0], "claude")
        self.assertEqual(argv[-2:], ["--model", "opus"])

    def test_plan_and_new_plan_sessions_both_load_it(self):
        plan = {"plan": "p", "path": "/tmp/p.md", "project": ""}
        with mock.patch.object(plantui, "session_name", return_value="plan-p"):
            argv = plantui.claude_argv(plan, "{path}", None)
        self.assertEqual(len(plugin_dirs(argv)), 1)
        self.assertEqual(argv[-1], "/tmp/p.md")  # the seed stays last
        with mock.patch.object(plantui, "new_plan_session_name", return_value="plan-new"):
            argv = plantui.claude_new_argv("{dir}", None, "/tmp")
        self.assertEqual(len(plugin_dirs(argv)), 1)

    def test_a_missing_mod_is_left_out(self):
        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(plantui.mod_flags(empty), [])
            with mock.patch.object(plantui, "MODS_DIR", empty):
                self.assertEqual(plugin_dirs(plantui.claude_base(None)), [])


if __name__ == "__main__":
    unittest.main()

"""The Claude Code mods plaude ships (`mods/`) reach every session it starts, via `--plugin-dir`."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import plantui  # noqa: E402

SHIPPED = [os.path.join(ROOT, "mods", name) for name in ("footer-gap", "thread-chat")]


def plugin_dirs(argv):
    return [argv[i + 1] for i, word in enumerate(argv) if word == "--plugin-dir"]


class ShippedMods(unittest.TestCase):
    def test_each_is_a_plugin_folder_in_the_checkout(self):
        for mod in SHIPPED:
            with open(os.path.join(mod, ".claude-plugin", "plugin.json")) as handle:
                self.assertEqual(json.load(handle)["name"], os.path.basename(mod))
            with open(os.path.join(mod, "hooks", "hooks.json")) as handle:
                self.assertEqual(json.load(handle)["modules"], ["./register.tsx"])
            self.assertTrue(os.path.isfile(os.path.join(mod, "hooks", "register.tsx")))

    def test_generated_types_are_not_shipped(self):
        """`.claude-plugin/types/` is what the engine writes beside a mod at each load, so it
        exists in a live checkout once a session has loaded the mod: it must be untracked and
        ignored, not absent."""
        types = os.path.join("mods", "footer-gap", ".claude-plugin", "types")
        tracked = subprocess.run(["git", "-C", ROOT, "ls-files", "--", types],
                                 stdout=subprocess.PIPE, universal_newlines=True, check=True)
        self.assertEqual(tracked.stdout, "")
        ignored = subprocess.run(["git", "-C", ROOT, "check-ignore", "-q", "--no-index",
                                  os.path.join(types, "claude-code", "index.d.ts")])
        self.assertEqual(ignored.returncode, 0)

    def test_mods_dir_is_beside_plantui(self):
        self.assertEqual(os.path.realpath(plantui.MODS_DIR), os.path.realpath(os.path.join(ROOT, "mods")))
        self.assertEqual(plantui.MODS, ("footer-gap", "thread-chat"))


class LaunchCarriesMods(unittest.TestCase):
    def test_base_argv_loads_the_mods(self):
        argv = plantui.claude_base("opus", ("--chrome",))
        self.assertEqual([os.path.realpath(d) for d in plugin_dirs(argv)],
                         [os.path.realpath(mod) for mod in SHIPPED])
        self.assertTrue(all(os.path.isabs(d) for d in plugin_dirs(argv)))
        self.assertEqual(argv[0], "claude")
        self.assertEqual(argv[-2:], ["--model", "opus"])

    def test_plan_and_new_plan_sessions_both_load_it(self):
        plan = {"plan": "p", "path": "/tmp/p.md", "project": ""}
        with mock.patch.object(plantui, "session_name", return_value="plan-p"):
            argv = plantui.claude_argv(plan, "{path}", None)
        self.assertEqual(len(plugin_dirs(argv)), len(SHIPPED))
        self.assertEqual(argv[-1], "/tmp/p.md")  # the seed stays last
        with mock.patch.object(plantui, "new_plan_session_name", return_value="plan-new"):
            argv = plantui.claude_new_argv("{dir}", None, "/tmp")
        self.assertEqual(len(plugin_dirs(argv)), len(SHIPPED))

    def test_a_missing_mod_is_left_out(self):
        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(plantui.mod_flags(empty), [])
            with mock.patch.object(plantui, "MODS_DIR", empty):
                self.assertEqual(plugin_dirs(plantui.claude_base(None)), [])


if __name__ == "__main__":
    unittest.main()

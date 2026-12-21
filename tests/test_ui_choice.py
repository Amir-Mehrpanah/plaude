"""PLAUDE_UI / `@plaude_ui`: which interface a session starts, and install.sh's npm step."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import plantui  # noqa: E402


class UiChoice(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("PLAUDE_UI", None)

    def choose(self, option="", runnable=True):
        with mock.patch.object(plantui, "tmux", return_value=(0, option + "\n")) as tmux, \
                mock.patch.object(plantui.shutil, "which", return_value="/usr/bin/node" if runnable else None), \
                mock.patch.object(plantui.os.path, "isdir", return_value=True), \
                mock.patch.object(plantui.os.path, "isfile", return_value=True):
            return plantui.claude_base("opus"), tmux

    def test_default_is_tui(self):
        argv, _ = self.choose()
        self.assertEqual(argv[:2], ["/usr/bin/node", plantui.TUI_SCRIPT])
        self.assertEqual(argv[-2:], ["--model", "opus"])

    def test_tmux_option_claude_selects_stock(self):
        argv, _ = self.choose("claude")
        self.assertEqual(argv[0], "claude")

    def test_tmux_option_tui_selects_tui(self):
        argv, tmux = self.choose("tui")
        self.assertEqual(argv[:2], ["/usr/bin/node", plantui.TUI_SCRIPT])
        self.assertEqual(argv[2:4], ["--permission-mode", plantui.PERMISSION_MODE])
        tmux.assert_called_with("show-options", "-gqv", "@plaude_ui")

    def test_env_selects_tui_and_wins_over_tmux(self):
        os.environ["PLAUDE_UI"] = "tui"
        argv, tmux = self.choose("claude")
        self.assertEqual(argv[1], plantui.TUI_SCRIPT)
        tmux.assert_not_called()
        os.environ["PLAUDE_UI"] = "claude"
        self.assertEqual(self.choose("tui")[0][0], "claude")

    def test_unrunnable_tui_falls_back_to_claude(self):
        self.assertEqual(self.choose(runnable=False)[0][0], "claude")

    def test_session_argv_keeps_name_and_seed(self):
        os.environ["PLAUDE_UI"] = "tui"
        plan = {"plan": "p1", "path": "/x/p1.md", "project": ""}
        with mock.patch.object(plantui.shutil, "which", return_value="/usr/bin/node"), \
                mock.patch.object(plantui.os.path, "isdir", return_value=True):
            argv = plantui.claude_argv(plan, "read {path}", "opus", ("--chrome",))
        self.assertEqual(argv[1], plantui.TUI_SCRIPT)
        self.assertIn("--chrome", argv)
        self.assertEqual(argv[-3], "-n")
        self.assertEqual(argv[-1], "read /x/p1.md")

    def test_tui_script_is_shipped(self):
        self.assertTrue(os.path.isfile(plantui.TUI_SCRIPT))
        self.assertTrue(os.path.isfile(os.path.join(TOOLS, "tui", "package-lock.json")))


class InstallNpm(unittest.TestCase):
    """install.sh runs `npm ci --ignore-scripts` in tui/, here against a stub npm."""

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        self.bin = os.path.join(self.home, "stubbin")
        os.makedirs(self.bin)
        self.log = os.path.join(self.home, "npm.log")
        stub = os.path.join(self.bin, "npm")
        with open(stub, "w") as handle:
            handle.write('#!/bin/sh\necho "$(pwd) $*" >> {}\n'.format(self.log))
        os.chmod(stub, 0o755)

    def install(self, **extra):
        env = dict(os.environ, HOME=self.home, CLAUDE_CONFIG_DIR=os.path.join(self.home, "cfg"),
                   PLAUDE_TOOLS=TOOLS, PATH=self.bin + os.pathsep + os.environ["PATH"])
        env.pop("PLAUDE_INSTALL_NO_NPM", None)
        env.update(extra)
        return subprocess.run(["sh", os.path.join(TOOLS, "install.sh")], env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True,
                              cwd=self.home).stdout

    def test_skip_variable_skips(self):
        out = self.install(PLAUDE_INSTALL_NO_NPM="1")
        self.assertIn("skipped        tui npm dependencies (PLAUDE_INSTALL_NO_NPM=1)", out)
        self.assertFalse(os.path.exists(self.log))

    @unittest.skipIf(os.path.exists(os.path.join(TOOLS, "tui", "node_modules", ".package-lock.json")),
                     "this checkout already has tui/node_modules")
    def test_npm_ci_in_tui(self):
        out = self.install()
        with open(self.log) as handle:
            calls = handle.read().split("\n")
        self.assertEqual(calls[0], os.path.join(TOOLS, "tui") + " ci --ignore-scripts --no-audit --no-fund")
        self.assertIn("installed", out)


if __name__ == "__main__":
    unittest.main()

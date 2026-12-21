"""Tests for hooks/tabhint.py: the tui's thread tab as UserPromptSubmit context (a fake
tmux on PATH, temp config dir)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(TOOLS, "hooks", "tabhint.py")

# Answers `display-message -p -t %7 '#{@plaude_sel}'` from $FAKE_SEL; logs its calls.
FAKE_TMUX = """#!/bin/sh
echo "$*" >> "$FAKE_LOG"
[ "$4" = "%7" ] || exit 1
printf '%s\\n' "$FAKE_SEL"
"""


class TabHint(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        bindir = os.path.join(self.dir, "bin")
        os.mkdir(bindir)
        tmux = os.path.join(bindir, "tmux")
        with open(tmux, "w") as handle:
            handle.write(FAKE_TMUX)
        os.chmod(tmux, 0o755)
        self.config = os.path.join(self.dir, "config")
        records = os.path.join(self.config, "plaude-threads")
        os.makedirs(records)
        with open(os.path.join(records, "s1.json"), "w") as handle:
            json.dump({"threads": {"3": {"label": "build  tools", "last": 1.0}}}, handle)
        self.log = os.path.join(self.dir, "tmux.log")
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("TMUX", "TMUX_PANE", "PLAUDE_AUTOSYNC_CHILD")}
        self.env.update(PATH=bindir + os.pathsep + os.environ.get("PATH", ""),
                        CLAUDE_CONFIG_DIR=self.config, FAKE_LOG=self.log, TMUX_PANE="%7")

    def run_hook(self, prompt="fix the build", sel="3", **extra):
        env = dict(self.env, FAKE_SEL=sel)
        for k, v in extra.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
        data = {"hook_event_name": "UserPromptSubmit", "session_id": "s1", "prompt": prompt}
        out = subprocess.run([sys.executable, HOOK], input=json.dumps(data), env=env,
                             capture_output=True, text=True, timeout=20)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        return out.stdout

    def test_thread_tab_names_tab_and_label(self):
        out = json.loads(self.run_hook(sel="3"))["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "UserPromptSubmit")
        self.assertEqual(out["additionalContext"],
                         '[plaude] The user typed this on thread tab 3 ("build tools"); '
                         "treat it as a hint for the sort step, the sort decides.")
        with open(self.log) as handle:
            self.assertIn("display-message -p -t %7 #{@plaude_sel}", handle.read())

    def test_thread_without_record_has_no_label(self):
        out = json.loads(self.run_hook(sel="5"))["hookSpecificOutput"]["additionalContext"]
        self.assertTrue(out.startswith("[plaude] The user typed this on thread tab 5; "), out)

    def test_nothing_on_main_unset_or_outside_tmux(self):
        self.assertEqual(self.run_hook(sel="0"), "")
        self.assertEqual(self.run_hook(sel=""), "")
        self.assertEqual(self.run_hook(sel="3", TMUX_PANE=None), "")
        self.assertEqual(self.run_hook(sel="3", TMUX_PANE="%9"), "")  # tmux fails
        self.assertEqual(self.run_hook(sel="3", PATH="/nonexistent"), "")  # no tmux

    def test_nothing_for_slash_commands_harness_turns_and_planner_run(self):
        self.assertEqual(self.run_hook(prompt="/compact keep the plan"), "")
        self.assertEqual(self.run_hook(prompt="  /rename x"), "")
        self.assertEqual(self.run_hook(prompt="<task-notification>done</task-notification>"), "")
        self.assertEqual(self.run_hook(PLAUDE_AUTOSYNC_CHILD="1"), "")
        self.assertFalse(os.path.exists(self.log), "no tmux call when it cannot matter")


if __name__ == "__main__":
    unittest.main()

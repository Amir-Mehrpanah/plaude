"""Tests for hooks/tabhint.py: the thread tab the tui recorded for a message, as
UserPromptSubmit context (a fake tmux on PATH, temp config dir)."""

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
sys.path.insert(0, os.path.join(TOOLS, "hooks"))
import threads  # noqa: E402

# A pane %7 whose options are files in $FAKE_OPTS; answers
# `display-message -p -t %7 '#{@opt}' ; set-option -p -u -t %7 @opt` and logs its calls.
FAKE_TMUX = """#!/bin/sh
echo "$*" >> "$FAKE_LOG"
[ "$4" = "%7" ] || exit 1
name=$(printf '%s' "$5" | sed 's/^#{@//; s/}$//')
[ -f "$FAKE_OPTS/$name" ] && cat "$FAKE_OPTS/$name"
echo
[ "$6" = ";" ] && [ "${12}" = "@$name" ] && rm -f "$FAKE_OPTS/$name"
exit 0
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
        self.opts = os.path.join(self.dir, "opts")
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("TMUX", "TMUX_PANE", "PLAUDE_AUTOSYNC_CHILD")}
        self.env.update(PATH=bindir + os.pathsep + os.environ.get("PATH", ""),
                        CLAUDE_CONFIG_DIR=self.config, FAKE_LOG=self.log, FAKE_OPTS=self.opts,
                        TMUX_PANE="%7")

    def mark(self, text, tab):
        """What the tui does at submit: @plaude_tab_<hash of the text> = tab."""
        os.makedirs(self.opts, exist_ok=True)
        with open(os.path.join(self.opts, "plaude_tab_" + threads.prompt_hash(text)), "w") as handle:
            handle.write(str(tab))

    def left(self):
        return sorted(os.listdir(self.opts)) if os.path.isdir(self.opts) else []

    def run_hook(self, prompt="fix the build", **extra):
        env = dict(self.env)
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

    def test_recorded_tab_names_tab_and_label_and_is_unset(self):
        self.mark("fix the build", 3)
        self.mark("another message", 5)
        out = json.loads(self.run_hook("fix the build\n"))["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "UserPromptSubmit")
        self.assertEqual(out["additionalContext"],
                         '[plaude] The user typed this on thread tab 3 ("build tools"); '
                         "treat it as a hint for the sort step, the sort decides.")
        option = "@plaude_tab_" + threads.prompt_hash("fix the build")
        with open(self.log) as handle:
            self.assertIn("display-message -p -t %7 #{{{0}}} ; set-option -p -u -t %7 {0}"
                          .format(option), handle.read())
        self.assertEqual(self.left(), ["plaude_tab_" + threads.prompt_hash("another message")],
                         "this message's record is gone, the other's stays")
        self.assertEqual(self.run_hook("fix the build"), "", "a record is used once")

    def test_thread_without_record_has_no_label(self):
        self.mark("fix the build", 5)
        out = json.loads(self.run_hook())["hookSpecificOutput"]["additionalContext"]
        self.assertTrue(out.startswith("[plaude] The user typed this on thread tab 5; "), out)

    def test_nothing_without_a_record_for_this_message(self):
        self.assertEqual(self.run_hook(), "", "no record: no hint, no fallback to the shown tab")
        self.mark("some other text", 3)
        self.assertEqual(self.run_hook(), "")
        self.mark("fix the build", 0)
        self.assertEqual(self.run_hook(), "", "main is no hint")
        self.mark("fix the build", 3)
        self.assertEqual(self.run_hook(TMUX_PANE=None), "")
        self.assertEqual(self.run_hook(TMUX_PANE="%9"), "")  # tmux fails
        self.assertEqual(self.run_hook(PATH="/nonexistent"), "")  # no tmux

    def test_nothing_for_slash_commands_harness_turns_and_planner_run(self):
        self.mark("/compact keep the plan", 3)
        self.assertEqual(self.run_hook(prompt="/compact keep the plan"), "")
        self.assertEqual(self.run_hook(prompt="  /rename x"), "")
        self.assertEqual(self.run_hook(prompt="<task-notification>done</task-notification>"), "")
        self.mark("fix the build", 3)
        self.assertEqual(self.run_hook(PLAUDE_AUTOSYNC_CHILD="1"), "")
        self.assertFalse(os.path.exists(self.log), "no tmux call when it cannot matter")


if __name__ == "__main__":
    unittest.main()

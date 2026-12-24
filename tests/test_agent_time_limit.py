import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
import json
import os
import subprocess
import sys
import tempfile
import time

HOOK = os.path.join(os.path.dirname(__file__), "..", "hooks", "agent-time-limit.py")


def call(tool, tool_input=None, ran=0, **env_extra):
    """The hook's answer to `tool` from an agent whose first call was `ran` seconds ago."""
    with tempfile.TemporaryDirectory() as t:
        d = os.path.join(t, "plaude-agent-time-limit-%d" % os.getuid())
        os.makedirs(d)
        with open(os.path.join(d, "a1"), "w") as f:
            f.write(repr(time.time() - ran))
        env = dict(os.environ, TMPDIR=t)
        for name in ("BASH_DEFAULT_TIMEOUT_MS", "BASH_MAX_TIMEOUT_MS"):
            env.pop(name, None)
        env.update(env_extra)
        inp = json.dumps({"agent_id": "a1", "tool_name": tool,
                          "tool_input": tool_input or {}})
        out = subprocess.run([sys.executable, HOOK], input=inp, env=env, timeout=20,
                             capture_output=True, text=True).stdout
    return json.loads(out)["hookSpecificOutput"] if out else None


class OneLimit(unittest.TestCase):
    def test_no_environment_variable_changes_the_ten_minutes(self):
        out = call("Read", ran=601, PLAUDE_AGENT_TIME_LIMIT="3600")
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("10 minutes", out["permissionDecisionReason"])


class BashNeverPastTheLimit(unittest.TestCase):
    def capped(self, out, low, high):
        self.assertNotIn("permissionDecision", out)  # never approves
        ms = out["updatedInput"]["timeout"]
        self.assertTrue(low <= ms <= high, ms)

    def test_long_timeout_is_cut_and_the_rest_kept(self):
        given = {"command": "make", "timeout": 600000, "description": "Build",
                 "dangerouslyDisableSandbox": False}
        out = call("Bash", given, ran=540)
        self.capped(out, 40000, 60000)
        self.assertEqual(dict(out["updatedInput"], timeout=600000), given)

    def test_missing_timeout_is_the_default(self):
        self.capped(call("Bash", {"command": "make"}, ran=540), 40000, 60000)
        self.assertIsNone(call("Bash", {"command": "make"}, ran=400))
        self.capped(call("Bash", {"command": "make"}, ran=400,
                         BASH_DEFAULT_TIMEOUT_MS="300000"), 180000, 200000)

    def test_a_call_that_ends_in_time_is_left_alone(self):
        self.assertIsNone(call("Bash", {"command": "ls", "timeout": 5000}, ran=540))
        self.assertIsNone(call("Read", ran=540))

    def test_wrap_up_has_a_bounded_grace(self):
        git = {"command": "git commit -m x", "timeout": 600000}
        self.capped(call("Bash", git, ran=599), 45000, 61000)
        self.capped(call("Bash", git, ran=630), 10000, 30000)
        self.assertIn("1 minute more", call("Bash", {"command": "ls"}, ran=630)
                      ["permissionDecisionReason"])
        for tool, tool_input in (("Bash", git), ("Read", {})):
            out = call(tool, tool_input, ran=661)
            self.assertEqual(out["permissionDecision"], "deny")
            self.assertIn("wrap-up time is over", out["permissionDecisionReason"])

    def test_the_reply_always_passes(self):
        for tool in ("StructuredOutput", "SubagentHandback"):
            self.assertIsNone(call(tool, ran=5000))


if __name__ == "__main__":
    unittest.main()

import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time

HOOK = os.path.join(os.path.dirname(__file__), "..", "hooks", "agent-time-limit.py")


def run(limit, agent="a1", tmp=None):
    env = dict(os.environ, TMPDIR=tmp)
    env.pop("PLAUDE_AGENT_TIME_LIMIT", None)
    if limit is not None:
        env["PLAUDE_AGENT_TIME_LIMIT"] = str(limit)
    inp = json.dumps({"agent_id": agent, "tool_name": "Read", "tool_input": {}})
    return subprocess.run([sys.executable, HOOK], input=inp, env=env,
                          capture_output=True, text=True).stdout


class AgentTimeLimit(unittest.TestCase):
    def test_message_uses_limit(self):
        for limit, text in ((0, None), (3600, "60 minutes"), (600, "10 minutes")):
            with tempfile.TemporaryDirectory() as t:
                if limit == 0:
                    run(0, tmp=t)
                    out = run(0, tmp=t)
                    self.assertIn("0 seconds", out)
                    continue
                run(limit, tmp=t)
                # backdate the recorded start beyond the limit
                d = os.path.join(t, os.listdir(t)[0])
                f = os.path.join(d, "a1")
                open(f, "w").write("1.0")
                out = run(limit, tmp=t)
                self.assertIn(text, json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"])

    def test_default_ten_minutes(self):
        with tempfile.TemporaryDirectory() as t:
            run(None, tmp=t)
            d = os.path.join(t, os.listdir(t)[0])
            open(os.path.join(d, "a1"), "w").write("1.0")
            self.assertIn("10 minutes", run(None, tmp=t))


def call(tool, tool_input=None, ran=0, **env_extra):
    """The hook's answer to `tool` from an agent whose first call was `ran` seconds ago."""
    with tempfile.TemporaryDirectory() as t:
        d = os.path.join(t, "plaude-agent-time-limit-%d" % os.getuid())
        os.makedirs(d)
        with open(os.path.join(d, "a1"), "w") as f:
            f.write(repr(time.time() - ran))
        env = dict(os.environ, TMPDIR=t)
        for name in ("PLAUDE_AGENT_TIME_LIMIT", "BASH_DEFAULT_TIMEOUT_MS",
                     "BASH_MAX_TIMEOUT_MS"):
            env.pop(name, None)
        env.update(env_extra)
        inp = json.dumps({"agent_id": "a1", "tool_name": tool,
                          "tool_input": tool_input or {}})
        out = subprocess.run([sys.executable, HOOK], input=inp, env=env, timeout=20,
                             capture_output=True, text=True).stdout
    return json.loads(out)["hookSpecificOutput"] if out else None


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

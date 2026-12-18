import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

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


if __name__ == "__main__":
    unittest.main()

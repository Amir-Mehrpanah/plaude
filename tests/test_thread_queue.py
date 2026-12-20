"""Agent names and the per-thread task queue: hooks/agent-named.py (thread required,
`<glyph>-<role>` names, one live agent per thread), hooks/agent-time-limit.py (no
background shell in an agent), and the done ring when a thread's queue goes empty
(hooks/threads.py, hooks/notify.py)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "hooks"))
import threads  # noqa: E402

NAMED = os.path.join(ROOT, "hooks", "agent-named.py")
LIMIT = os.path.join(ROOT, "hooks", "agent-time-limit.py")
NOTIFY = os.path.join(ROOT, "hooks", "notify.py")
THREAD = os.path.join(ROOT, "bin", "plaude-thread")
S = "sess-q"


class Base(unittest.TestCase):
    def setUp(self):
        self.config = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.config, True)
        self.saved = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = self.config
        self.addCleanup(self.restore)
        self.env = dict(os.environ, PLAUDE_NOTIFY_SOUND="0")
        for key in ("CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_ENTRYPOINT",
                    "PLAUDE_AUTOSYNC_CHILD", "PLAUDE_AGENT_SET_NAME"):
            self.env.pop(key, None)

    def restore(self):
        if self.saved is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = self.saved

    def hook(self, script, payload, env=None):
        p = subprocess.run([sys.executable, script], input=json.dumps(payload).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=dict(self.env, **(env or {})))
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)["hookSpecificOutput"] if p.stdout.strip() else None

    def launch(self, role="implementer", tool="t1", description="fix the parser",
               name="Agent"):
        tool_input = {"subagent_type": role, "description": description, "prompt": "do x"}
        if name == "Workflow":
            tool_input = {"script": "await agent('x', { agentType: 'implementer' })"}
        return self.hook(NAMED, {"hook_event_name": "PreToolUse", "session_id": S,
                                 "tool_name": name, "tool_use_id": tool,
                                 "tool_input": tool_input})

    def posted(self, tool, response, event="PostToolUse", name="Agent"):
        return self.hook(NAMED, {"hook_event_name": event, "session_id": S,
                                 "tool_name": name, "tool_use_id": tool,
                                 "tool_response": response})

    def subagent_stop(self, agent, *running):
        """`agent` ends; `running`: the ids the payload still lists as running."""
        data = {"hook_event_name": "SubagentStop", "session_id": S, "agent_id": agent,
                "agent_type": "implementer", "cwd": "/x/demo", "background_tasks": [
                    {"id": i, "type": "subagent", "status": "running"} for i in running]}
        p = subprocess.run([sys.executable, NOTIFY], input=json.dumps(data).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return self.rung()

    def rung(self):
        """The threads the last notify call rang, from its event log line."""
        with open(os.path.join(self.config, "plaude-logs", "notify.jsonl")) as handle:
            return json.loads(handle.readlines()[-1])["threads"]


class Names(Base):
    def test_launch_without_a_thread_is_refused(self):
        out = self.launch()
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn('plaude-thread N "<label>"', out["permissionDecisionReason"])
        self.assertFalse(os.path.exists(threads.state_path(S)) and
                         threads.load(S)["threads"])

    def test_name_is_glyph_and_role(self):
        threads.declare(S, 4, "alpha")
        out = self.launch(description="fix the parser")
        self.assertNotIn("permissionDecision", out)  # the permission flow is unchanged
        self.assertEqual((out["updatedInput"]["name"], out["updatedInput"]["description"]),
                         ("\u266b\u266b-implementer", "\u266b\u266b-implementer: fix the parser"))
        self.assertEqual(out["updatedInput"]["subagent_type"], "implementer")
        out = self.hook(NAMED, {"hook_event_name": "PreToolUse", "session_id": S,
                                "tool_name": "Agent", "tool_use_id": "t9", "tool_input": {
                                    "subagent_type": "verifier", "prompt": "x"}},
                        env={"PLAUDE_AGENT_SET_NAME": "0"})
        self.assertEqual(out["permissionDecision"], "deny")  # thread 4 is taken

    def test_one_live_agent_per_thread(self):
        threads.declare(S, 1, "alpha")
        self.assertIn("updatedInput", self.launch("implementer", "t1"))
        for role in ("implementer", "verifier"):  # any second agent on thread 1
            out = self.launch(role, "t2")
            self.assertEqual(out["permissionDecision"], "deny")
            self.assertIn("Workflow", out["permissionDecisionReason"])
            self.assertIn("\u266a-implementer", out["permissionDecisionReason"])
        self.assertEqual(self.launch("verifier", "t3", name="Workflow")["permissionDecision"],
                         "deny")
        threads.declare(S, 2, "beta")  # another thread: another glyph, its own agent
        self.assertEqual(self.launch("implementer", "t4")["updatedInput"]["name"],
                         "\u266b-implementer")

    def test_post_binds_and_the_end_frees_the_name(self):
        threads.declare(S, 1, "alpha")
        self.launch("implementer", "t1")
        self.posted("t1", {"isAsync": True, "status": "async_launched", "agentId": "a1"})
        record = threads.load(S)
        self.assertEqual((record["tasks"], record["names"]), ({"a1": 1}, {"a1": "\u266a-implementer"}))
        self.assertEqual(self.launch("verifier", "t2")["permissionDecision"], "deny")
        self.subagent_stop("a1")
        threads.declare(S, 1, "alpha")  # a new turn on the thread
        self.assertEqual(self.launch("verifier", "t3")["updatedInput"]["name"], "\u266a-verifier")

    def test_failed_or_foreground_launch_lapses(self):
        threads.declare(S, 1, "alpha")
        self.launch("implementer", "t1")
        self.posted("t1", {"error": "x"}, event="PostToolUseFailure")
        self.assertIn("updatedInput", self.launch("implementer", "t2"))
        self.posted("t2", {"content": [{"type": "text", "text": "the result"}]})  # foreground
        record = threads.load(S)
        self.assertEqual((record["tasks"], record["threads"]["1"].get("pending")), ({}, None))
        self.assertIn("updatedInput", self.launch("implementer", "t3"))

    def test_workflow_joins_the_queue_by_task_id(self):
        threads.declare(S, 3, "alpha")
        self.assertIsNone(self.launch(name="Workflow", tool="w1"))  # allowed, input kept
        self.posted("w1", "Workflow launched in background. Task ID: wf7", name="Workflow")
        self.assertEqual(threads.load(S)["names"], {"wf7": "\u266b\u266a-workflow"})

    def test_exempt_sessions(self):
        for extra in ({"agent_id": "sub1"}, {"session_id": ""}):
            payload = {"hook_event_name": "PreToolUse", "session_id": S, "tool_name": "Agent",
                       "tool_use_id": "t1", "tool_input": {"subagent_type": "implementer"}}
            payload.update(extra)
            self.assertIsNone(self.hook(NAMED, payload))
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertIsNone(self.launch())


class Queue(Base):
    def two_tasks(self):
        threads.declare(S, 2, "alpha")
        with threads.locked(S):
            record = threads.load(S)
            threads.attribute(record, ["a1", "a2"], 2)
            threads.save(S, record)

    def test_rings_once_when_the_last_task_ends(self):
        self.two_tasks()
        self.assertEqual(self.subagent_stop("a1", "a2"), [])  # one of two: no ring
        self.assertEqual(self.subagent_stop("a2"), [2])  # the last: rings
        self.assertEqual(self.subagent_stop("a2"), [])  # once
        self.assertEqual(self.subagent_stop("a1"), [])
        self.assertTrue(threads.load(S)["threads"]["2"]["free"])

    def test_open_own_task_holds_the_ring(self):
        self.two_tasks()
        threads.declare(S, 2, task="write post into doc")
        self.assertEqual(self.subagent_stop("a1", "a2"), [])
        self.assertEqual(self.subagent_stop("a2"), [])  # the orchestrator still owes it
        record = threads.load(S)
        self.assertEqual((threads.completed(record), threads.idle(record)), ([], []))
        missing = []
        threads.declare(S, 2, close="no such task", missing=missing)
        self.assertEqual((missing, threads.completed(threads.load(S))), (["no such task"], []))
        threads.declare(S, 2, close="Write post  into doc")
        self.assertEqual(threads.completed(threads.load(S)), [2])  # drained: rings at Stop

    def test_done_closes_own_tasks_and_waits_for_agents(self):
        self.two_tasks()
        threads.declare(S, 2, task="review")
        threads.declare(S, 2, mark=threads.DONE)
        record = threads.load(S)
        self.assertEqual((record["threads"]["2"].get("queue"), threads.completed(record)),
                         (None, []))  # agents still run
        self.assertEqual(self.subagent_stop("a1", "a2"), [])
        self.assertEqual(self.subagent_stop("a2"), [2])

    def test_waiting_thread_does_not_ring_on_drain(self):
        self.two_tasks()
        threads.declare(S, 2, mark=threads.WAIT, reason="approve")
        self.subagent_stop("a1", "a2")
        self.assertEqual(self.subagent_stop("a2"), [])

    def test_cli_task_and_close(self):
        env = dict(self.env, CLAUDE_CODE_SESSION_ID=S)
        run = lambda *a: subprocess.run([sys.executable, THREAD] + list(a), env=env,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        universal_newlines=True)
        self.assertEqual(run("5", "alpha", "--task", "write post").stdout, "5\n")
        self.assertIn("     task  write post", run("list").stdout)
        self.assertEqual(run("5", "--close").returncode, 2)
        self.assertEqual(run("5", "--task", "x", "--done").returncode, 2)
        self.assertEqual(run("5", "--close", "write post").stdout, "5\n")
        self.assertEqual(threads.completed(threads.load(S)), [5])


class WorkflowOnStop(Base):
    def stop(self, path, tasks):
        data = {"hook_event_name": "Stop", "session_id": S, "cwd": "/x/demo",
                "transcript_path": path, "background_tasks": tasks}
        p = subprocess.run([sys.executable, NOTIFY], input=json.dumps(data).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=dict(self.env, PLAUDE_NOTIFY_SOUND="1", PLAUDE_NOTIFY_MIN_SECONDS="0"))
        self.assertEqual(p.returncode, 0, p.stderr)
        return (json.loads(p.stdout) if p.stdout.strip() else None), self.rung()

    def test_a_running_workflow_keeps_its_thread_busy(self):
        # Regression: a Workflow launched after `plaude-thread 4` was not the thread's
        # work, so the Stop said "Nothing runs for thread(s) 4".
        stamp = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))
        now = time.time()
        threads.declare(S, 4, "alpha", now=now - 50)
        path = os.path.join(self.config, "t.jsonl")
        with open(path, "w") as h:
            h.write(json.dumps({"type": "user", "timestamp": stamp(now - 60),
                                "message": {"content": "run it"}}) + "\n")
            h.write(json.dumps({"type": "user", "timestamp": stamp(now - 40),
                                "message": {"content": [{"type": "tool_result", "tool_use_id": "w1",
                                            "content": "Workflow launched in background. Task ID: wf7"}]},
                                "toolUseResult": {"status": "async_launched", "taskId": "wf7",
                                                  "taskType": "local_workflow"}}) + "\n")
        running = [{"id": "wf7", "type": "local_workflow", "status": "running"}]
        out, rung = self.stop(path, running)
        self.assertEqual((out, rung), (None, []))  # not idle, no ring
        self.assertEqual(threads.load(S)["tasks"], {"wf7": 4})
        # a workflow agent ends while the workflow still runs: no ring
        self.assertEqual(self.subagent_stop_with("wa1", running), [])
        self.assertEqual(self.subagent_stop_with("wa2", []), [4])  # its last agent: rings

    def subagent_stop_with(self, agent, tasks):
        data = {"hook_event_name": "SubagentStop", "session_id": S, "agent_id": agent,
                "agent_type": "implementer", "cwd": "/x/demo", "background_tasks": tasks}
        p = subprocess.run([sys.executable, NOTIFY], input=json.dumps(data).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return self.rung()


class BackgroundShell(Base):
    def test_agent_background_bash_is_refused(self):
        base = {"hook_event_name": "PreToolUse", "tool_name": "Bash"}
        bg = dict(base, tool_input={"command": "sleep 99", "run_in_background": True})
        out = self.hook(LIMIT, dict(bg, agent_id="sub1"))
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("background shell", out["permissionDecisionReason"])
        self.assertIsNone(self.hook(LIMIT, bg))  # the main session may
        fg = dict(base, agent_id="sub1", tool_input={"command": "ls"})
        self.assertIsNone(self.hook(LIMIT, fg))


if __name__ == "__main__":
    unittest.main()

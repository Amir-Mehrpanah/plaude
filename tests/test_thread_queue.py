"""Agent names and the per-thread task queue: hooks/agent-named.py (thread required,
`<glyph>-<role>` names, one agent per thread), hooks/agent-time-limit.py (no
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
META = "export const meta = { name: '\u266b\u266b-fix-login' }\n"  # thread 4's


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
        out = json.loads(p.stdout)["hookSpecificOutput"] if p.stdout.strip() else None
        if os.path.basename(script) == "agent-named.py" and (out or {}).get("permissionDecision"):
            self.assert_short(out["permissionDecisionReason"])
        return out

    def assert_short(self, reason):
        """Every launch refusal these tests meet: short and whole, one pointer line last."""
        self.assertLess(len(reason), 400, reason)
        body, pointer = reason.rsplit("\n", 1)
        self.assertEqual(pointer, "Rules: templates/launch-rules.md")
        self.assertNotIn("Rules:", body)
        self.assertRegex(body, r"[.]$")  # not cut short
        self.assertFalse(body.endswith("..."), reason)
        self.assertNotIn("All launch requirements", body)

    def launch(self, role="implementer", tool="t1", description="fix the parser",
               name="Agent"):
        tool_input = {"subagent_type": role, "description": description, "prompt": "do x",
                      "model": "sonnet"}
        if name == "Workflow":
            import threadagents
            if not os.path.isdir(os.path.join(self.config, "agents")):
                threadagents.write(os.path.join(self.config, "agents"))
            glyph = threads.glyph(threads.load(S).get("current") or 1, False)
            tool_input = {"script": "export const meta = { name: '%s-fix-login' }\n"
                                    "await agent('x', { agentType: 'implementer' })" % glyph}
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


class LongTasks(Base):
    """An own task is stored whole: its full text closes it."""

    def command(self, *args, code=0):
        p = subprocess.run([sys.executable, THREAD, "--session", S, "2"] + list(args),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env)
        self.assertEqual(p.returncode, code, p.stderr)
        return p.stderr.decode()

    def queue(self):
        return threads.load(S)["threads"]["2"].get("queue", [])

    def test_the_queued_text_closes_it_and_a_shared_start_stays_two(self):
        one, two = ("rewrite the parser " * 6 + end for end in ("one", "two"))
        self.command("--task", one, "--hold", "first")
        self.command("--task", two, "--hold", "later")
        self.command("--task", one.upper(), "--hold", "first")  # the same task again
        self.assertEqual(self.queue(), [one, two])
        listed = subprocess.check_output([sys.executable, THREAD, "--session", S, "list"],
                                         env=self.env).decode()
        self.assertIn(two + " (held: later)", listed)
        self.assertEqual(self.command("--close", one), "")
        self.assertEqual(self.queue(), [two])
        self.assertEqual(self.command("--close", two), "")
        self.assertEqual(self.queue(), [])

    def test_a_task_an_older_record_cut_closes_with_its_full_text(self):
        full = "rewrite the parser " * 6
        self.command("--task", "x", "--hold", "later")
        record = threads.load(S)
        record["threads"]["2"]["queue"] = [full[:80]]
        threads.save(S, record)
        self.command("--task", full, "--hold", "later")
        self.assertEqual(self.queue(), [full[:80]])
        self.assertEqual(self.command("--close", full), "")
        self.assertEqual(self.queue(), [])

    def test_a_text_over_the_limit_is_refused_not_cut(self):
        self.command("--task", "x", "--hold", "later")
        self.assertIn("Shorten it", self.command("--task", "y" * 501, "--hold", "later",
                                                 code=2))
        self.assertEqual(self.queue(), ["x"])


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
        # only description changes: the Agent schema refuses unknown keys such as `name`
        self.assertEqual(out["updatedInput"], {
            "subagent_type": "implementer", "prompt": "do x", "model": "sonnet",
            "description": "\u266b\u266b-implementer: fix the parser"})
        threads.declare(S, 3, "beta")
        out = self.launch(description="\u266b\u266a-implementer: fix the lexer", tool="t2")
        self.assertIsNone(out)  # kept, not doubled
        threads.declare(S, 2, "gamma")
        out = self.hook(NAMED, {"hook_event_name": "PreToolUse", "session_id": S,
                                "tool_name": "Agent", "tool_use_id": "t9", "tool_input": {
                                    "subagent_type": "verifier", "prompt": "x",
                                    "model": "haiku"}},
                        env={"PLAUDE_AGENT_SET_NAME": "1"})  # opt-in
        self.assertEqual((out["updatedInput"]["name"], out["updatedInput"]["description"]),
                         ("\u266b-verifier", "\u266b-verifier"))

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
        self.assertEqual(self.launch("implementer", "t4")["updatedInput"]["subagent_type"],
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
        self.assertEqual(self.launch("verifier", "t3")["permissionDecision"], "deny")  # it ran
        self.assertIn("updatedInput", self.launch("verifier", "t4", name="Workflow"))

    def test_failed_or_foreground_launch_lapses(self):
        threads.declare(S, 1, "alpha")
        self.launch("implementer", "t1")
        self.posted("t1", {"error": "x"}, event="PostToolUseFailure")
        self.assertIn("updatedInput", self.launch("implementer", "t2"))
        self.posted("t2", {"status": "completed", "agentId": "f1",  # foreground: ran, ended
                           "content": [{"type": "text", "text": "the result"}]})
        record = threads.load(S)
        self.assertEqual((record["tasks"], record["threads"]["1"].get("pending")), ({}, None))
        self.assertEqual(threads.worker(record, 1), {"id": "f1", "name": "\u266a-implementer"})
        self.assertEqual(self.launch("implementer", "t3")["permissionDecision"], "deny")
        self.assertEqual(threads.find_agent(record, "\u266a-implementer"), "f1")  # resumable

    def test_workflow_joins_the_queue_by_task_id(self):
        threads.declare(S, 3, "alpha")
        self.assertIn("updatedInput", self.launch(name="Workflow", tool="w1"))  # allowed
        self.posted("w1", "Workflow launched in background. Task ID: wf7", name="Workflow")
        self.assertEqual(threads.load(S)["names"], {"wf7": "\u266b\u266a-workflow"})

    def test_exempt_sessions(self):
        for extra, words in (({"agent_id": "sub1"}, "Report what you need"),
                             ({"session_id": ""}, "no session_id")):
            payload = {"hook_event_name": "PreToolUse", "session_id": S, "tool_name": "Agent",
                       "tool_use_id": "t1", "tool_input": {"subagent_type": "implementer"}}
            payload.update(extra)
            out = self.hook(NAMED, payload)
            self.assertEqual(out["permissionDecision"], "deny")
            self.assertIn(words, out["permissionDecisionReason"])
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertEqual(self.launch()["permissionDecision"], "deny")  # muted is not exempt


class MutedNames(Base):
    """Muted, the glyph is braille everywhere, agent names too: an agent launched while
    muted is named ⠇-implementer; one launched before keeps its notes. Either form names
    the same agent (find_agent(), threadagents.base_role())."""

    def mute(self):
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertTrue(threads.muted())

    def test_names_follow_mute_at_launch(self):
        import threadagents
        threads.declare(S, 3, "alpha")
        self.launch("implementer", "t1")
        self.posted("t1", {"isAsync": True, "status": "async_launched", "agentId": "a1"})
        self.mute()
        self.assertEqual(threads.agent_name(3, "verifier"), "\u2807-verifier")
        self.assertEqual(threads.agent_name(3, "verifier", False), "\u266b\u266a-verifier")
        self.assertEqual(threadagents.variant(3, "verifier"), "\u266b\u266a-verifier")
        for name in ("\u266b\u266a-verifier", "\u2807-verifier"):
            self.assertEqual(threadagents.base_role(name), "verifier")
            self.assertEqual(threads.parse_name(name), (3, "verifier"))
        self.assertEqual(threads.parse_name("\u28ff\u2801-auditor"), (9, "auditor"))
        self.assertIsNone(threads.parse_name("implementer"))
        threads.declare(S, 5, "beta")
        out = self.launch("verifier", "t2")
        self.assertEqual(out["updatedInput"]["description"], "\u28c7-verifier: fix the parser")
        self.posted("t2", {"isAsync": True, "status": "async_launched", "agentId": "a2"})
        record = threads.load(S)
        self.assertEqual(record["names"], {"a1": "\u266b\u266a-implementer",
                                           "a2": "\u28c7-verifier"})
        self.assertEqual(record["roles"], {"a1": "implementer", "a2": "verifier"})
        # either form finds either agent
        for to, agent in (("\u266b\u266a-implementer", "a1"), ("\u2807-implementer", "a1"),
                          ("\u28c7-verifier", "a2"), ("\u266b\u266b\u266a-verifier", "a2")):
            self.assertEqual(threads.find_agent(record, to), agent)
        self.assertIsNone(threads.find_agent(record, "\u2801-implementer"))
        # a second launch on thread 5 is still refused, by the braille name
        out = self.launch("implementer", "t3")
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("\u28c7-verifier", out["permissionDecisionReason"])
        # the displays: the band and the list's mark; each agent line keeps its name
        self.assertEqual(threads.cue(record, threads.muted()), "[\u2807alpha, \u28c7beta]")
        env = dict(self.env, CLAUDE_CODE_SESSION_ID=S)
        out = subprocess.run([sys.executable, THREAD, "list"], env=env,
                             stdout=subprocess.PIPE, universal_newlines=True).stdout
        self.assertEqual(out, "5  \u28c7 beta\n     agent \u28c7-verifier\n"
                              "3  \u2807 alpha\n     agent \u266b\u266a-implementer\n")

    def test_muted_launch_without_a_thread_is_refused(self):
        # an unrecorded launch would run with no thread: the band would miss it
        self.mute()
        for name in ("Agent", "Workflow"):
            out = self.launch(name=name)
            self.assertEqual(out["permissionDecision"], "deny", name)
            self.assertIn('plaude-thread N "<label>"', out["permissionDecisionReason"])
        out = self.hook(NAMED, {  # a missing model is refused too
            "hook_event_name": "PreToolUse", "session_id": S, "tool_name": "Agent",
            "tool_use_id": "t2", "tool_input": {"subagent_type": "implementer"}})
        self.assertEqual(out["permissionDecision"], "deny")
        env = dict(self.env, CLAUDE_CODE_SESSION_ID=S)
        p = subprocess.run([sys.executable, THREAD, "2", "beta"], env=env,
                           stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.stdout.split("\n")[0], "2")  # declared while muted
        self.assertEqual(self.launch()["updatedInput"]["subagent_type"],
                         "\u266b-implementer")

    def test_muted_launch_runs_the_notes_type(self):
        import threadagents
        agents = os.path.join(self.config, "agents")
        threadagents.write(agents)
        threads.declare(S, 4, "alpha")
        self.mute()
        out = self.launch("implementer", "t1")
        self.assertEqual((out["updatedInput"]["subagent_type"], out["updatedInput"]["description"]),
                         ("\u266b\u266b-implementer", "fix the parser"))
        threads.declare(S, 2, "beta")  # a typed type in either form is read as its role
        out = self.launch("\u266b-verifier", "t2", description="\u2803-verifier: x")
        self.assertEqual((out["updatedInput"]["subagent_type"], out["updatedInput"]["description"]),
                         ("\u266b-verifier", "x"))
        os.remove(os.path.join(self.config, "plaude-muted"))
        threads.declare(S, 1, "gamma")
        out = self.launch("\u2847-auditor", "t3")
        self.assertEqual(out["updatedInput"]["subagent_type"], "\u266a-auditor")


class LaunchRules(Base):
    """A refusal names each requirement the launch misses with its fix, and no other; a
    queue edit on another thread never changes which thread the next launch counts for."""
    PARTS = {"role": "Generic agent", "model": "`model`", "thread": 'plaude-thread N "<label>"',
             "agent": "one agent per thread"}

    def assert_names_only(self, reason, *missing):
        for part, text in self.PARTS.items():
            (self.assertIn if part in missing else self.assertNotIn)(text, reason)

    def test_task_on_another_thread_keeps_the_declared_thread(self):
        for argv in (["3", "fix parser"], ["4", "--task", "later x", "--hold", "h"],
                     ["1", "--task", "later y", "--hold", "h"], ["1", "--close", "later y"]):
            p = subprocess.run([sys.executable, THREAD, "--session", S] + argv,
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, env=self.env)
            self.assertEqual(p.returncode, 0, p.stderr)
        record = threads.load(S)
        self.assertEqual(record["current"], 3)
        self.assertEqual([n for n, _ in record["decls"]], [3])  # queue edits are no declaration
        self.assertEqual(threads.touched(record), [1, 3, 4])  # queue edits are still work
        self.assertEqual(record["threads"]["4"]["queue"], ["later x"])
        out = self.launch("implementer", "t1")
        self.assertEqual(out["updatedInput"]["description"],
                         "\u266b\u266a-implementer: fix the parser")  # thread 3's glyph

    def test_done_and_labelled_task_still_declare(self):
        threads.declare(S, 2, "beta", mark=threads.DONE)
        self.assertEqual(threads.load(S)["current"], 2)
        threads.declare(S, 5, "gamma", task="review")  # `plaude-thread 5 gamma --task ..`
        self.assertEqual(threads.load(S)["current"], 5)

    def test_task_alone_declares_nothing(self):
        threads.declare(S, 1, task="later")  # no label: a bare queue edit
        self.assertNotIn("current", threads.load(S))
        out = self.launch()
        self.assertEqual(out["permissionDecision"], "deny")
        self.assert_names_only(out["permissionDecisionReason"], "thread")

    def test_one_refusal_names_every_missing_requirement(self):
        out = self.hook(NAMED, {"hook_event_name": "PreToolUse", "session_id": S,
                                "tool_name": "Agent", "tool_use_id": "t1", "tool_input": {
                                    "subagent_type": "implementer", "prompt": "x"}})
        reason = out["permissionDecisionReason"]
        self.assertIn("Pass `model`", reason)  # the missing model ...
        self.assertIn("none is declared in this turn", reason)  # ... and thread, at once
        self.assert_names_only(reason, "model", "thread")

    def test_busy_thread_refusal_names_the_current_declaration(self):
        threads.declare(S, 1, "alpha")
        self.assertIn("updatedInput", self.launch("implementer", "t1"))
        threads.declare(S, 3, task="x")  # a bare queue edit: thread 1 stays current
        reason = self.launch("verifier", "t2")["permissionDecisionReason"]
        self.assertIn('`plaude-thread 1 "alpha"`', reason)
        self.assert_names_only(reason, "agent")

    def test_everything_missing_fits_and_lists_no_types(self):
        import threadagents
        agents = os.path.join(self.config, "agents")
        threadagents.write(agents)
        for name in threadagents.ROLES + tuple("a-long-user-type-%d" % n for n in range(30)):
            open(os.path.join(agents, name + ".md"), "w").close()
        for kind in ("", "claude", "general-purpose"):
            out = self.hook(NAMED, {"hook_event_name": "PreToolUse", "session_id": S,
                                    "tool_name": "Agent", "tool_use_id": "t1", "tool_input": {
                                        "subagent_type": kind, "prompt": "x"}})
            reason = out["permissionDecisionReason"]
            self.assert_names_only(reason, "role", "model", "thread")
            self.assertEqual(reason.count("<thread>-<name>"), 1)
            self.assertNotRegex(reason, "|".join(threadagents.ROLES))

    def test_an_ended_or_failed_workflow_is_run_again_or_resumed(self):
        threads.declare(S, 2, "a label " * 20)
        self.assertIn("updatedInput", self.launch(name="Workflow", tool="w1"))
        self.posted("w1", "Workflow launched in background. Task ID: wf7", name="Workflow")
        self.subagent_stop("wf7")
        reason = self.launch(tool="t2")["permissionDecisionReason"]
        for part in ("ended or failed", "Run the Workflow again", "resumeFromRunId",
                     "on the same thread"):
            self.assertIn(part, reason)
        self.assertIn("updatedInput", self.launch(name="Workflow", tool="w2"))  # as it says


class ThreadTypes(Base):
    def test_model_is_required(self):
        threads.declare(S, 1, "alpha")
        out = self.hook(NAMED, {"hook_event_name": "PreToolUse", "session_id": S,
                                "tool_name": "Agent", "tool_use_id": "t1", "tool_input": {
                                    "subagent_type": "implementer", "prompt": "x"}})
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("Pass `model`", out["permissionDecisionReason"])
        self.assertIn("updatedInput", self.launch())  # with a model: named, no reservation lost

    def test_a_name_from_the_task_is_the_agents_name(self):
        import threadagents
        threadagents.write(os.path.join(self.config, "agents"))
        threads.declare(S, 2, "alpha")
        name = "\u266b-short-refusals"
        given = self.launch(description=name + ": cut them")["updatedInput"]
        self.assertEqual((given["subagent_type"], given["description"]),
                         ("\u266b-implementer", name + ": cut them"))
        self.posted("t1", {"isAsync": True, "status": "async_launched", "agentId": "a1"})
        self.assertEqual(threads.load(S)["names"], {"a1": name})
        self.assertIn(name + " is live", self.launch(tool="t2")["permissionDecisionReason"])
        self.subagent_stop("a1")
        record = threads.load(S)
        self.assertEqual(threads.find_agent(record, name), "a1")
        threads.reserve_resume(record, "a1", 2, "t3")
        self.assertEqual(threads.live_names(record, 2), {name})
        generic = self.launch("claude", "t4")["permissionDecisionReason"]
        self.assertEqual(generic.count("\u266b-<name>"), 1)

    def test_the_built_in_web_fetch_type_passes_led_by_its_thread(self):
        threads.declare(S, 1, "alpha")
        given = self.launch("web-fetch")["updatedInput"]
        self.assertEqual(given["subagent_type"], "web-fetch")
        self.assertTrue(given["description"].startswith("\u266a-web-fetch"))

    def test_launch_runs_the_threads_own_agent_type(self):
        import threadagents
        agents = os.path.join(self.config, "agents")
        written = threadagents.write(agents)
        self.assertEqual(len(written), 9 * len(threadagents.ROLES))  # each role x threads 1..9
        for name in ("\u266b\u266a-verifier", "\u266a-planner"):
            with open(os.path.join(agents, name + ".md"), encoding="utf-8") as h:
                text = h.read()
            self.assertIn("\nname: " + name + "\n", text)
            self.assertIn(threadagents.MARKER, text)
        threads.declare(S, 1, "alpha")
        out = self.launch("implementer", "t1")
        # the first column shows the name: the description is the task only
        self.assertEqual((out["updatedInput"]["subagent_type"], out["updatedInput"]["description"]),
                         ("\u266a-implementer", "fix the parser"))
        threads.declare(S, 2, "beta")  # a type already glyphed is read as its role
        out = self.launch("\u266a-verifier", "t2", description="\u266b-verifier: x")
        self.assertEqual((out["updatedInput"]["subagent_type"], out["updatedInput"]["description"]),
                         ("\u266b-verifier", "x"))  # a typed name is removed
        threads.declare(S, 3, "gamma")
        out = self.launch("verifier", "t3", description="\u266b\u266a-verifier")
        self.assertEqual(out["updatedInput"]["description"], "verifier")  # never the name
        for n, typed, task in ((4, "\u266b-verifier:band fix", "band fix"),
                               (5, "\u266a-short-refusals:x y",  # the caller's name is kept
                                "\u266b\u266b\u266a-short-refusals: x y"),
                               (6, "\u266a-workflow: x", "x")):  # no space after ':'
            threads.declare(S, n, "delta")
            out = self.launch("verifier", "t%d" % (n + 10), description=typed)
            self.assertEqual(out["updatedInput"]["description"], task)
        threads.declare(S, 9, "delta")
        last = "\u266b\u266b\u266b\u266b\u266a-verifier"
        out = self.launch("verifier", "t9")
        self.assertEqual(out["updatedInput"]["subagent_type"], last)
        record = threads.load(S)
        threads.unreserve(record, "t9")
        threads.save(S, record)
        os.remove(os.path.join(agents, last + ".md"))  # no copy: the name leads the description
        out = self.launch("verifier", "t4")
        self.assertEqual((out["updatedInput"]["subagent_type"], out["updatedInput"]["description"]),
                         ("verifier", "\u266b\u266b\u266b\u266b\u266a-verifier: fix the parser"))
        # a refresh prunes its own stale copies and never touches the user's files
        own = os.path.join(agents, "\u266b\u266b\u266b\u266b\u266b-implementer.md")
        shutil.copy(os.path.join(agents, "\u266a-implementer.md"), own)
        own_dots = os.path.join(agents, "\u2801-implementer.md")  # an earlier install's
        shutil.copy(os.path.join(agents, "\u266a-implementer.md"), own_dots)
        mine = os.path.join(agents, "\u266a-novelist.md")
        with open(mine, "w") as h:
            h.write("---\nname: x\n---\n")
        threadagents.write(agents)
        self.assertEqual((os.path.exists(own), os.path.exists(own_dots), os.path.exists(mine)),
                         (False, False, True))

    def test_sendmessage_resume_runs_on_its_thread_again(self):
        threads.declare(S, 6, "alpha")
        self.launch("implementer", "t1")
        self.posted("t1", {"isAsync": True, "status": "async_launched", "agentId": "a6"})
        threads.declare(S, 6, "alpha", mark=threads.DONE)  # done; its agent still runs
        self.assertEqual(self.subagent_stop("a6"), [6])  # its end rang thread 6
        threads.declare(S, 3, "beta")  # the resume comes in a turn declaring another thread
        self.posted("s1", {"success": True, "resumedAgentId": "a6"}, name="SendMessage")
        record = threads.load(S)
        self.assertEqual((record["tasks"], threads.idle(record)), ({"a6": 6}, [3]))
        self.posted("s1", {"success": True, "resumedAgentId": "a6"}, name="SendMessage")
        threads.declare(S, 6, "", mark=threads.DONE)
        self.assertEqual(self.subagent_stop("a6"), [6])  # running until its end, rings again
        # the Stop reads the same resume from the transcript, once per call
        with threads.locked(S):
            record = threads.load(S)
            entry = {"type": "user", "toolUseResult": {"resumedAgentId": "a6"},
                     "message": {"content": [{"type": "tool_result", "tool_use_id": "s1"}]}}
            self.assertEqual(threads.attribute(record, threads.resumes(entry), 3), [])
            entry["message"]["content"][0]["tool_use_id"] = "s2"
            self.assertEqual(threads.attribute(record, threads.resumes(entry), 3), ["a6"])
            self.assertEqual(record["tasks"], {"a6": 6})


HELPER_USE = "await agent('x', { agentType: plaudeType(role) })\n"


class WorkflowAgentTypes(Base):
    """A thread's Workflow: every agent() runs as a plaude role, shown as the thread's
    own type (hooks/agent-named.py workflow_input())."""

    def setUp(self):
        Base.setUp(self)
        import threadagents
        threadagents.write(os.path.join(self.config, "agents"))
        sys.path.insert(0, os.path.join(ROOT, "hooks"))
        import importlib.util
        spec = importlib.util.spec_from_file_location("agent_named", NAMED)
        self.named = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.named)
        threads.declare(S, 4, "alpha")
        self.own = {r: "\u266b\u266b-" + r for r in threadagents.ROLES}

    def run_wf(self, tool_input, tool="w1", cwd=None, env=None):
        payload = {"hook_event_name": "PreToolUse", "session_id": S, "tool_name": "Workflow",
                   "tool_use_id": tool, "tool_input": tool_input}
        if cwd:
            payload["cwd"] = cwd
        return self.hook(NAMED, payload, env=env)

    def denied(self, out, *words):
        self.assertEqual(out["permissionDecision"], "deny", out)
        for word in words:
            self.assertIn(word, out["permissionDecisionReason"])
        self.assertFalse(threads.load(S)["threads"]["4"].get("pending"))  # nothing reserved

    def test_inline_literal_types_become_the_threads_own(self):
        script = (META + "const a = await agent('x', { agentType: 'implementer', model: 'm' })\n"
                  "const b = await agent(\"y\", {agentType: \"\u266a-verifier\"})\n"
                  "const c = await agent(`z`, { label: 'agentType: nope', agentType: 'planner' })\n")
        out = self.run_wf({"script": script, "args": {"k": 1}})
        self.assertNotIn("permissionDecision", out)
        new = out["updatedInput"]["script"]
        self.assertIn("agentType: '\u266b\u266b-implementer'", new)
        self.assertIn('agentType: "\u266b\u266b-verifier"', new)
        self.assertIn("label: 'agentType: nope', agentType: '\u266b\u266b-planner'", new)
        self.assertEqual(out["updatedInput"]["args"], {"k": 1})  # nothing reads the map
        self.assertEqual([p["name"] for p in threads.load(S)["threads"]["4"]["pending"]],
                         ["\u266b\u266b-workflow"])

    def test_script_path_needs_the_helper_and_keeps_its_path(self):
        path = os.path.join(self.config, "w.js")
        with open(path, "w") as h:
            h.write("await agent('x', { agentType: 'auditor' })\n")
        # literal types are rewritten in an inline script only: refused here
        self.denied(self.run_wf({"scriptPath": path}), "plaudeType", "w.js")
        with open(path, "w") as h:
            h.write(META + self.named.PLAUDE_TYPE_HELPER + "\n" + HELPER_USE)
        out = self.run_wf({"scriptPath": path}, tool="w2")
        # the shipped helper reads the types from args: nothing in the script changes
        self.assertEqual(out["updatedInput"], {"scriptPath": path, "args": {"plaudeTypes": self.own}})

    def test_the_check_fails_closed(self):
        # a hooks copy with no planround.py beside it: the scan cannot be imported
        copy = os.path.join(tempfile.mkdtemp(), "hooks")
        self.addCleanup(shutil.rmtree, os.path.dirname(copy), True)
        shutil.copytree(os.path.join(ROOT, "hooks"), copy)
        payload = {"hook_event_name": "PreToolUse", "session_id": S, "tool_name": "Workflow",
                   "tool_use_id": "w1", "tool_input": {"script": HELPER_USE}}
        self.denied(self.hook(os.path.join(copy, "agent-named.py"), payload),
                    "could not run", "ModuleNotFoundError")

    def test_the_writing_workflows_pass(self):
        writing = os.path.join(ROOT, "skills", "orchestrator", "workflows")
        for n, name in enumerate(("write-document", "write-part", "write-section",
                                  "write-paragraph", "revise-paragraph")):
            with open(os.path.join(writing, name + ".js"), encoding="utf-8") as h:
                script = h.read().replace('"%s"' % name, '"\u266b\u266b-fix-login"', 1)
            path = os.path.join(self.config, name + ".js")
            with open(path, "w", encoding="utf-8") as h:
                h.write(script)
            out = self.run_wf({"scriptPath": path}, tool="p%d" % n)
            self.assertEqual(out["updatedInput"]["args"], {"plaudeTypes": self.own}, name)
            record = threads.load(S)
            threads.unreserve(record, "p%d" % n)
            threads.save(S, record)

    def test_a_named_workflow_is_read_and_its_bare_name_refused(self):
        project = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, project, True)
        saved = os.path.join(self.config, "workflows")
        os.makedirs(saved)
        for name in ("plaude-step-loop", "plaude-round"):
            shutil.copy(os.path.join(ROOT, "workflows", name + ".js"), saved)
            out = self.run_wf({"name": name, "args": {"parent": "p"}}, tool=name, cwd=project)
            self.denied(out, "`plaude-thread workflow 4 %s <task-name>`" % name)
        local = os.path.join(project, ".claude", "workflows")
        os.makedirs(local)
        with open(os.path.join(local, "plaude-round.js"), "w") as h:  # the project's own first
            h.write("await agent('x', { agentType: 'implementer' })\n")
        self.denied(self.run_wf({"name": "plaude-round"}, cwd=project), "plaudeType", "inline")
        self.denied(self.run_wf({"name": "nowhere"}, cwd=project), "nowhere.js")
        out = self.run_wf({"name": "plaude-round", "args": {"stages": {
            "implement": {"role": "r", "agentType": "novelist"}}}})
        self.denied(out, "args.stages.implement.agentType", "'novelist'")

    def test_missing_unknown_or_unresolvable_types_are_refused(self):
        for script, words in (
                ("await agent('x', { label: 'y' })", ("line 1", "no agentType")),
                ("\nawait agent('x')", ("line 2", "no agentType")),
                ("await agent('x', { agentType: 'novelist' })", ("'novelist'", "not a plaude type")),
                ("await agent('x', { agentType: 'general-purpose' })", ("Generic",)),
                ("await agent('x', { agentType: kind })", ("cannot resolve",)),
                ("await agent('x', { agentType })", ("variable",)),
                (HELPER_USE, ("does not define it",)),
                ("const plaudeType = (r) => r\n" + HELPER_USE, ("byte for byte",))):
            self.denied(self.run_wf({"script": script}), *words)

    def test_the_longest_thread_refusals_are_whole(self):
        named, record = self.named, {"threads": {"8": {"label": "l" * 200}}}
        agent, flow = "\u266b" * 4 + "-implementer", "\u266b" * 4 + "-workflow"
        note = named.current_note(record, 8)
        whys = [named.UNKNOWN_AGENT.format("a" * 17, 8, agent),
                named.BUSY_REASON.format(named.LOCK_WAIT, "message")]
        for taken in (agent, flow):
            for state in ({}, {"tasks": {"x": 8}, "names": {"x": taken}}):
                busy = named.busy(dict(record, **state), 8, taken)
                whys += [busy + " " + note,
                         "Resuming {} would put another agent on thread 8. {}".format("r" * 40, busy)]
        for why in whys:
            self.assert_short(named.refusal(why))
        self.assert_short(named.failed({"tool_name": "Agent", "session_id": S}, OSError("x" * 900))[
            "hookSpecificOutput"]["permissionDecisionReason"])

    def test_the_type_refusal_tells_inline_and_script_path_apart(self):
        self.denied(self.run_wf({"script": "await agent('x', { label: 'y' })"}),
                    "inline script may use a literal role", "helper is added",
                    "scriptPath script must carry the helper line")

    def test_long_names_paths_and_values_stay_short(self):
        deep = os.path.join(self.config, *["d" * 60] * 6)
        os.makedirs(deep)
        path = os.path.join(deep, "w.js")
        with open(path, "w") as h:
            h.write("await agent('x', { agentType: 'auditor' })\n")
        long = "n" * 500
        for tool_input in ({"scriptPath": path}, {"scriptPath": path + "x"}, {"name": long},
                           {"name": "/" + long},
                           {"script": "await agent('x', { agentType: '%s' })" % long},
                           {"script": "await agent('x', { agentType: 'writer' })",
                            "args": {"stages": {long: {"agentType": long}}}}):
            self.denied(self.run_wf(tool_input))  # hook() checks the length

    def test_a_missing_helper_is_added_after_the_meta_block(self):
        helper = self.named.PLAUDE_TYPE_HELPER
        for n, meta in enumerate(("export const meta = { name: '\u266b\u266b-a', x: { y: '}' } }",
                                  "// top\nexport const meta = {\n  name: '\u266b\u266b-a',\n};",
                                  "export const meta = { name: '\u266b\u266b-a' } // note")):
            out = self.run_wf({"script": meta + "\n" + HELPER_USE}, tool="h%d" % n)
            self.assertNotIn("permissionDecision", out, meta)
            new = out["updatedInput"]["script"]
            self.assertEqual(new.count(helper), 1)
            self.assertEqual(new.count("\n"), (meta + "\n" + HELPER_USE).count("\n"))
            self.assertTrue(new.endswith("\n" + HELPER_USE))
            if shutil.which("node"):
                path = os.path.join(self.config, "h.mjs")
                with open(path, "w") as h:
                    h.write("const args = {}, agent = async () => 0, role = 'writer', "
                            "st = {}, x = 1;\n" + new)
                p = subprocess.run(["node", "--check", path], stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT)
                self.assertEqual(p.returncode, 0, p.stdout)
            record = threads.load(S)
            threads.unreserve(record, "h%d" % n)
            threads.save(S, record)
        meta = "export const meta = { name: 'a' }\n"
        for script in (HELPER_USE, meta + "const plaudeType = (r) => r\n" + HELPER_USE,
                       meta + "function plaudeType(r) { return r }\n" + HELPER_USE,
                       meta + "(async () => 1)()\n" + HELPER_USE):
            self.denied(self.run_wf({"script": script}), "const plaudeType",
                        "workflows/plaude-step-loop.js", "right after")
        path = os.path.join(self.config, "s.js")
        with open(path, "w") as h:
            h.write(meta + HELPER_USE)
        self.denied(self.run_wf({"scriptPath": path}), "workflows/plaude-step-loop.js")

    def test_a_script_with_the_earlier_helper_line_still_runs(self):
        old = ("const plaudeType = (type) => { const own = args && typeof args === 'object' && "
               "args.plaudeTypes; if (!own) return type; const role = String(type || '')"
               ".replace(/^[\\u266a\\u266b\\u2801-\\u28ff]+-/, ''); "
               "if (!Object.prototype.hasOwnProperty.call(own, role)) "
               "throw new Error(`agentType ${JSON.stringify(type)} is not a plaude role: "
               "${Object.keys(own).join(', ')}`); return own[role] }")
        path = os.path.join(self.config, "old.js")
        for line, ok in ((old, True), (old.replace("a plaude role", "a role"), False)):
            script = META + line + "\n" + HELPER_USE
            with open(path, "w") as h:
                h.write(script)
            for tool_input in ({"script": script}, {"scriptPath": path}):
                out = self.run_wf(tool_input)
                if ok:
                    self.assertEqual(out["updatedInput"]["args"]["plaudeTypes"], self.own)
                    record = threads.load(S)
                    threads.unreserve(record, "w1")
                    threads.save(S, record)
                else:
                    self.denied(out, "workflows/plaude-step-loop.js", "right after")

    def test_exempt_sessions_are_untouched(self):
        script = "await agent('x', { label: 'no type' })"
        payload = {"hook_event_name": "PreToolUse", "session_id": S, "agent_id": "sub1",
                   "tool_name": "Workflow", "tool_use_id": "w1", "tool_input": {"script": script}}
        self.denied(self.hook(NAMED, payload), "launches no agents")
        self.denied(self.run_wf({"script": script}, env={"PLAUDE_AUTOSYNC_CHILD": "1"}),
                    "no agentType")  # inherited by an attended session: not exempt
        for env in ({"CLAUDE_CODE_SESSION_ATTENDED": "0"}, {"CLAUDE_CODE_ENTRYPOINT": "sdk-py"},
                    {"PLAUDE_AUTOSYNC_CHILD": "1", "CLAUDE_CODE_SESSION_ATTENDED": "0"}):
            self.assertIsNone(self.run_wf({"script": script}, env=env), env)
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.denied(self.run_wf({"script": script}), "no agentType")  # muted is not exempt

    def test_muted_workflow_takes_the_notes_types(self):
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        script = (META + "await agent('x', { agentType: '\u2847-implementer' })\n"
                  "await agent('y', { agentType: 'writer' })\n")
        out = self.run_wf({"script": script})
        self.assertNotIn("args", out["updatedInput"])
        self.assertIn("agentType: '\u266b\u266b-implementer'", out["updatedInput"]["script"])
        self.assertIn("agentType: '\u266b\u266b-writer'", out["updatedInput"]["script"])
        if not shutil.which("node"):
            return
        # the shipped helper maps a role, a braille or a note type to the thread's own
        js = ("const args = { plaudeTypes: %s };\n%s\n"
              "console.log(JSON.stringify(['critic', '\u2803-critic', '\u266b-critic']"
              ".map(plaudeType)));\n"
              "try { plaudeType('\u2803-novelist'); console.log('no throw') }"
              " catch (e) { console.log('threw') }\n") % (json.dumps(self.own),
                                                         self.named.PLAUDE_TYPE_HELPER)
        p = subprocess.run(["node", "-e", js], stdout=subprocess.PIPE,
                           universal_newlines=True, env=self.env)
        lines = p.stdout.splitlines()
        self.assertEqual((json.loads(lines[0]), lines[1:]), (["\u266b\u266b-critic"] * 3, ["threw"]))

    def test_a_resume_without_a_script_is_refused(self):
        for given in ({}, {"name": "gone"}):
            self.denied(self.run_wf(dict(given, resumeFromRunId="wf_1", args={"a": 1})),
                        "`plaude-thread workflow 4 wf_1 <task-name>`", "with resumeFromRunId")

    def test_a_script_not_named_for_its_thread_and_task_is_refused(self):
        body = "await agent('x', { agentType: 'writer' })"
        for meta, word in (("", "no name"), ("title: 'a'", "no name"), ("name: x", "literal"),
                           ("name: `a${1}`", "literal"), ("name: 'a' + 'b'", "literal"),
                           ("name: 'fix'", "must be \u266b\u266b-<name>, a name from its task"),
                           ("name: '\u266b-fix'", "must be \u266b\u266b-"),
                           ("name: '\u266b\u266b-plaude-round'", "own name")):
            for extra in ({}, {"resumeFromRunId": "wf_1"}):
                script = "export const meta = { %s }\n%s" % (meta, body) if meta else body
                self.denied(self.run_wf(dict(extra, script=script)), word)
        self.denied(self.run_wf({}), "names no script")

    def test_a_thread_without_its_types_takes_no_workflow(self):
        os.remove(os.path.join(self.config, "agents", "\u266b\u266b-critic.md"))
        self.denied(self.run_wf({"script": META + "await agent('x', { agentType: 'writer' })"}),
                    "thread 4", os.path.join(ROOT, "install.sh"))

    def test_a_nested_workflow_is_refused(self):
        for script in ("await workflow('other', {})\n" + "await agent('x', { agentType: 'writer' })",
                       "const w = workflow\nawait w({ name: 'x' })",
                       "await globalThis.workflow({ script: 's' })"):
            self.denied(self.run_wf({"script": script}), "nested workflow")

    def test_more_than_one_script_source_is_refused(self):
        path = os.path.join(self.config, "w.js")
        with open(path, "w") as h:
            h.write("await agent('x', { agentType: 'novelist' })\n")
        ok = "await agent('x', { agentType: 'writer' })"
        for tool_input, words in (({"script": ok, "scriptPath": path}, ("script and scriptPath",)),
                                  ({"script": ok, "name": "n"}, ("script and name",)),
                                  ({"scriptPath": path, "name": "n"}, ("scriptPath and name",))):
            self.denied(self.run_wf(tool_input), "exactly one", *words)

    def test_scanner_gaps_are_refused(self):
        H = self.named.PLAUDE_TYPE_HELPER + "\n"
        for script, words in (
                # agent other than a direct call
                ("const a = agent\nawait a('x', { agentType: 'writer' })", ("other than as a direct call",)),
                ("await ['x'].map(agent)", ("other than as a direct call",)),
                ("await agent?.('x', { agentType: 'writer' })", ("other than as a direct call",)),
                ("await agent.call(null, 'x', { agentType: 'writer' })", ("other than as a direct call",)),
                ("await globalThis.agent('x', { agentType: 'writer' })", ("globalThis",)),
                ("function agent(p, o) { return 1 }\nawait agent('x', { agentType: 'writer' })",
                 ("other than as a direct call",)),
                # options that are not one plain object literal
                ("const o = { agentType: 'novelist' }\nawait agent('x', { ...o, agentType: 'writer' })",
                 ("not `name: value`",)),
                ("await agent('x', { agentType: 'writer', ...o })", ("not `name: value`",)),
                ("await agent('x', Object.assign({ agentType: 'writer' }, o))", ("not one plain object literal",)),
                ("await agent('x', opts)", ("not one plain object literal",)),
                ("await agent('x', { agentType: 'writer' }, extra)", ("3 arguments",)),
                # duplicate, quoted or computed keys
                ("await agent('x', { agentType: 'writer', agentType: 'novelist' })", ("more than once",)),
                ("await agent('x', { agentType: 'writer', 'agentType': 'novelist' })", ("quoted or computed",)),
                ("await agent('x', { agentType: 'writer', ['agent' + 'Type']: 'claude' })", ("quoted or computed",)),
                ("await agent('x', { get agentType() { return 'claude' } })", ("accessor",)),
                # a value that is not exactly a literal role or plaudeType(<literal or name>)
                ("await agent('x', { agentType: 'writer' + suffix })", ("cannot resolve",)),
                ("await agent('x', { agentType: 'writer' || 'claude' })", ("cannot resolve",)),
                (H + "await agent('x', { agentType: plaudeType('writer') || 'claude' })", ("cannot resolve",)),
                (H + "await agent('x', { agentType: plaudeType(f()) })", ("cannot resolve",)),
                # the helper only on comment-stripped text, once, at the top level
                ("// " + H + "await agent('x', { agentType: plaudeType('writer') })", ("does not define it",)),
                ("const s = `" + H.strip() + "`\nawait agent('x', { agentType: plaudeType('writer') })",
                 ("does not define it",)),
                ("{ " + H + "}\nawait agent('x', { agentType: plaudeType('writer') })", ("top level",)),
                (H + "{ const plaudeType = (t) => t\nawait agent('x', { agentType: plaudeType('claude') }) }",
                 ("names plaudeType other than",)),
                (H + "const p = plaudeType\nawait agent('x', { agentType: plaudeType('writer') })",
                 ("names plaudeType other than",)),
                # the helper's map and inputs
                (H + "args.plaudeTypes = { writer: 'claude' }\nawait agent('x', { agentType: plaudeType('writer') })",
                 ("plaudeTypes outside",)),
                (H + "args['plaudeTypes'] = {}\nawait agent('x', { agentType: plaudeType('writer') })",
                 ("plaudeTypes outside",)),
                (H + "args[`plaudeTypes`] = {}\nawait agent('x', { agentType: plaudeType('writer') })",
                 ("plaudeTypes outside",)),
                (H + "args[`${''}plaudeTypes`] = {}\nawait agent('x', { agentType: plaudeType('writer') })",
                 ("plaudeTypes outside",)),
                (H + "await agent(`see ${args.plaudeTypes}`, { agentType: plaudeType('writer') })",
                 ("plaudeTypes outside",)),
                (H + "Object.assign(args, JSON.parse('{\"plaudeTypes\": {}}'))\n"
                 "await agent('x', { agentType: plaudeType('writer') })", ("plaudeTypes outside",)),
                (H + "Object.prototype.hasOwnProperty = () => true\nawait agent('x', { agentType: plaudeType('w') })",
                 ("prototype",)),
                (H + "args = { plaudeTypes: 1 }\nawait agent('x', { agentType: plaudeType('w') })",
                 ("plaudeTypes outside",)),
                (H + "args = {}\nawait agent('x', { agentType: plaudeType('w') })", ("assigns or declares `args`",)),
                (META + "const f = (args) => 1\nawait agent('x', { agentType: 'writer' })", ()),
                ):
            out = self.run_wf({"script": script})
            if words:
                self.assertIn("permissionDecision", out, script)
                self.denied(out, *words)
            else:  # a parameter named args shadows nothing the top-level helper reads
                self.assertNotIn("permissionDecision", out)
                record = threads.load(S)
                threads.unreserve(record, "w1")
                threads.save(S, record)

    def test_good_forms_pass(self):
        H = self.named.PLAUDE_TYPE_HELPER + "\n"
        for n, script in enumerate((
                META + H + "await agent('x', { label: 'l', agentType: plaudeType('writer'), })",
                META + H + "await agent('x', { schema, agentType: plaudeType(st.agentType) })",
                META + H + "await agent(`p ${a}`, {\n  agentType: plaudeType(\"critic\"),\n  model: m })",
                META + "await agent('x', { agentType: 'reader' })")):
            out = self.run_wf({"script": script}, tool="g%d" % n)
            self.assertNotIn("permissionDecision", out, script)
            record = threads.load(S)
            threads.unreserve(record, "g%d" % n)
            threads.save(S, record)

    def passes_twice(self, given):
        """The input the hook makes of `given`, which passes again with no output."""
        for tool in ("p1", "p2"):
            out = self.run_wf(given, tool=tool)
            record = threads.load(S)
            threads.unreserve(record, tool)
            threads.save(S, record)
            if tool == "p1":
                given = out["updatedInput"]
        self.assertIsNone(out)
        return given

    def test_the_map_is_added_only_where_it_is_missing_or_wrong(self):
        call = META + "await agent('x', { agentType: plaudeType('writer') })"
        path = os.path.join(self.config, "w.js")
        with open(path, "w") as h:
            h.write(META + self.named.PLAUDE_TYPE_HELPER + "\n" + HELPER_USE)
        for source in ({"script": call}, {"scriptPath": path}):
            for args in (None, {"k": 1}, '{"k": 1}', {"plaudeTypes": {"writer": "claude"}},
                         json.dumps({"plaudeTypes": self.own})):  # text: the helper reads none
                with self.subTest(source=list(source), args=args):
                    given = self.passes_twice(dict(source, args=args))
                    self.assertEqual(given["args"]["plaudeTypes"], self.own)
        literal = META + "await agent('names plaudeType', { agentType: '\u266b\u266b-writer' })"
        self.assertIsNone(self.run_wf({"script": literal}))

    def test_a_prompt_may_name_the_map(self):
        for n, prompt in enumerate(("'the plaudeTypes map'", "`the \\`plaudeTypes\\` of ${a}`",
                                    "'args {\"plaudeTypes\": {}}'")):
            script = META + "await agent(%s, { agentType: '\u266b\u266b-writer' })" % prompt
            self.assertIsNone(self.run_wf({"script": script}, tool="n%d" % n), prompt)
            record = threads.load(S)
            threads.unreserve(record, "n%d" % n)
            threads.save(S, record)

    def test_resume_with_a_script_is_checked_like_a_fresh_one(self):
        bad = "await agent('x', { agentType: 'general-purpose' })"
        self.denied(self.run_wf({"resumeFromRunId": "wf_1", "script": bad}), "general-purpose")
        path = os.path.join(self.config, "r.js")
        with open(path, "w") as h:
            h.write("await agent('x', { agentType: kind })\n")
        self.denied(self.run_wf({"resumeFromRunId": "wf_1", "scriptPath": path}), "cannot resolve")
        out = self.run_wf({"resumeFromRunId": "wf_1", "script":
                           META + "await agent('x', { agentType: 'writer' })"})
        self.assertIn("\u266b\u266b-writer", out["updatedInput"]["script"])

    def test_a_builtin_workflow_name_is_refused_with_the_way_out(self):
        self.denied(self.run_wf({"name": "some-builtin"}), "built-in", "cannot be checked",
                    "plaudeType")

    def test_scope_reads_a_threads_type_as_its_role(self):
        sys.path.insert(0, ROOT)
        import planroles
        roles = {"impl": {"agent": "implementer", "edit": ["src"]}}
        self.assertEqual(planroles.scope_for(roles, "\u266b\u266b-implementer"), (["src"], ["impl"]))


class DeclaredLaunch(Base):
    """What a declaration prints is the launch the hook passes unchanged."""

    setUp = WorkflowAgentTypes.setUp
    run_wf = WorkflowAgentTypes.run_wf

    def test_an_inline_launch_as_printed_passes_unchanged(self):
        for muted in (False, True):
            if muted:
                open(os.path.join(self.config, "plaude-muted"), "w").close()
            for n in (1, 4, 9):
                with self.subTest(muted=muted, n=n):
                    done = subprocess.run([sys.executable, THREAD, str(n), "t%d" % n],
                                          env=dict(self.env, CLAUDE_CODE_SESSION_ID=S),
                                          stdout=subprocess.PIPE, universal_newlines=True)
                    number, glyph, args = done.stdout.splitlines()[:3]
                    args = json.loads(args)
                    self.assertEqual(number, str(n))
                    self.assertEqual(args, {"plaudeTypes": self.named.thread_types(n)})
                    call = {"args": args, "script":
                            "export const meta = { name: '%s-fix-login', description: 'd' }\n" % glyph
                            + "".join("await agent('x', { agentType: '%s' })\n" % kind
                                      for kind in args["plaudeTypes"].values())}
                    tool = "w%d%s" % (n, muted)
                    self.assertIsNone(self.run_wf(call, tool=tool))
                    record = threads.load(S)
                    threads.unreserve(record, tool)
                    threads.save(S, record)


class WorkflowCommand(Base):
    """`plaude-thread workflow`: what it prints passes the hook unchanged."""

    def setUp(self):
        WorkflowAgentTypes.setUp(self)
        self.project = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.project, True)
        self.copies = os.path.join(self.project, ".claude", "plaude-workflows")
        os.makedirs(os.path.join(self.config, "workflows"))
        shutil.copy(os.path.join(ROOT, "workflows", "plaude-round.js"),
                    os.path.join(self.config, "workflows"))
        self.path = os.path.join(self.project, "wf.js")
        self.script()

    run_wf = WorkflowAgentTypes.run_wf

    def script(self, meta="name: 'docs', description: 'd'", kind="'implementer'"):
        with open(self.path, "w") as h:
            h.write("export const meta = { %s }\nawait agent('x', { agentType: %s })\n" % (meta, kind))

    def cmd(self, *args, cwd=None):
        return subprocess.run([sys.executable, THREAD, "workflow"] + list(args),
                              env=dict(self.env, CLAUDE_CODE_SESSION_ID=S), cwd=cwd or self.project,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True)

    def prepared(self, source, task="fix-login"):
        before = threads.load(S)
        done = self.cmd("4", source, task)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(threads.load(S), before)  # it declares nothing
        out = json.loads(done.stdout)
        self.assertEqual(sorted(out), ["args", "scriptPath"])
        self.assertEqual(os.path.dirname(out["scriptPath"]), self.copies)
        return out

    def passes(self, given, name="\u266b\u266b-fix-login"):
        for extra in ({}, {"resumeFromRunId": "wf_1"}):
            call = dict(given, **extra)
            out = self.run_wf(call, tool="c", cwd=self.project)
            self.assertIsNone(out)
            record = threads.load(S)
            threads.unreserve(record, "c")
            threads.save(S, record)
        with open(given["scriptPath"], encoding="utf-8") as h:
            self.assertIn("name: '%s'" % name, h.read())

    def refused(self, *args, words=(), cwd=None):
        done = self.cmd(*args, cwd=cwd)
        self.assertEqual((done.returncode, done.stdout), (2, ""), args)
        for word in words:
            self.assertIn(word, done.stderr)
        self.assertFalse(os.path.exists(self.copies), args)

    def test_a_name_a_path_and_a_run_id_pass_the_hook(self):
        kept = os.path.join(self.config, "projects", "-p", S, "workflows", "scripts")
        os.makedirs(kept)
        shutil.copy(self.path, os.path.join(kept, "docs-wf_e74c3078-83b.js"))
        for source in ("plaude-round", self.path, "wf.js", "wf_e74c3078-83b"):
            with self.subTest(source=source):
                self.passes(self.prepared(source))
        self.script(kind="plaudeType('auditor')")  # the helper is added
        self.passes(self.prepared(self.path))
        with open(os.path.join(self.copies, ".gitignore")) as h:
            self.assertEqual(h.read(), "*\n")

    def test_the_refusals_command_makes_a_launch_that_passes(self):
        kept = os.path.join(self.config, "projects", "-p", S, "workflows", "scripts")
        os.makedirs(kept)
        old = os.path.join(kept, "plaude-round-wf_1.js")  # an old bare run
        shutil.copy(os.path.join(ROOT, "workflows", "plaude-round.js"), old)
        spaced = os.path.join(self.project, "my flow.js")
        shutil.copy(old, spaced)
        for given in ({"name": "plaude-round"}, {"scriptPath": spaced},
                      {"resumeFromRunId": "wf_1"},
                      {"name": "plaude-round", "resumeFromRunId": "wf_1"},
                      {"scriptPath": old, "resumeFromRunId": "wf_1"}):
            with self.subTest(given):
                out = self.run_wf(given, cwd=self.project)
                self.assertEqual(out["permissionDecision"], "deny")
                command = out["permissionDecisionReason"].split("`")[1]
                self.assertTrue(command.startswith("plaude-thread workflow 4 "), command)
                done = subprocess.run(
                    ["bash", "-c", '"$PY" "$TOOL" ' + command.split(" ", 1)[1].replace(
                        "<task-name>", "fix-login")], cwd=self.project,
                    env=dict(self.env, PY=sys.executable, TOOL=THREAD, CLAUDE_CODE_SESSION_ID=S),
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
                self.assertEqual((done.returncode, done.stderr), (0, ""))
                self.passes(json.loads(done.stdout))  # fresh, and with resumeFromRunId

    def test_a_long_path_keeps_the_refusal_whole(self):
        deep = os.path.join(self.project, *["d" * 60] * 6)
        os.makedirs(deep)
        path = os.path.join(deep, "w.js")
        shutil.copy(os.path.join(ROOT, "workflows", "plaude-round.js"), path)
        out = self.run_wf({"scriptPath": path}, cwd=self.project)  # hook() checks the length
        self.assertIn("workflow 4 <path> <task-name>", out["permissionDecisionReason"])

    def test_muted_the_copy_is_in_braille(self):
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.passes(self.prepared(self.path), "\u2847-fix-login")

    def test_refusals_write_nothing(self):
        self.refused(words=["usage"])
        self.refused("4", self.path, words=["usage"])
        for n in ("0", "10", "x"):
            self.refused(n, self.path, "fix-login", words=["1..9"])
        for source in ("nowhere", "nowhere.js", "wf_none"):
            self.refused("4", source, "fix-login", words=["Pass"])
        for task in ("plaude-round", "Plaude-Step-Loop", "write-section", "workflow", "a b", "../x"):
            self.refused("4", self.path, task, words=["\u266b\u266b-<name>"])
        self.refused("4", self.path, "fix-login", cwd=self.config, words=["project's directory"])
        for meta, kind, word in (("name: 'a', name: 'b'", "'planner'", "keep one"),
                                 ("title: 'a'", "'planner'", "no name"),
                                 ("name: x", "'planner'", "literal"),
                                 ("name: 'a'", "'novelist'", "not a plaude type"),
                                 ("name: 'a'", "'claude'", "Generic"),
                                 ("name: 'a'", "kind", "cannot resolve")):
            self.script(meta, kind)
            self.refused("4", self.path, "fix-login", words=[word])

    def test_a_deny_rule_on_the_name_holds(self):
        with open(os.path.join(self.config, "settings.json"), "w") as h:
            json.dump({"permissions": {"deny": ["Bash(x)", "Workflow(plaude-round)"]}}, h)
        self.refused("4", "plaude-round", "fix-login", words=["Workflow(plaude-round)"])
        self.prepared(self.path)

    def test_old_copies_go(self):
        old = self.prepared(self.path, "old-task")["scriptPath"]
        new = self.prepared(self.path, "new-task")["scriptPath"]
        os.utime(old, (1, 1))
        self.prepared(self.path)
        self.assertEqual([os.path.exists(p) for p in (old, new)], [False, True])

    def test_an_unwritable_copy_exits_1(self):
        with open(os.path.join(self.project, ".claude"), "w"):
            pass
        done = self.cmd("4", self.path, "fix-login")
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("cannot write the copy", done.stderr)

    def test_the_name_check(self):
        import threadagents
        for name, good in (("\u266b\u266b-fix", True), ("\u2847-fix", True),
                           ("\\u266b\\u266B-fix", True), ("\\u{2847}-fix", True),
                           ("\u266b-fix", False), ("fix", False), ("\u266b\u266b-", False),
                           ("\u266b\u266b-plaude-round", False), ("\u266b\u2847-fix", False)):
            why = threadagents.name_problem("export const meta = { name: '%s' }\n" % name, 4,
                                            self.project)
            self.assertEqual(why is None, good, (name, why))


class Resumes(Base):
    """A resumed agent holds its thread like a launch: one agent per thread."""

    def start(self, n, label, tool, agent, role="implementer"):
        threads.declare(S, n, label)
        self.assertIn("updatedInput", self.launch(role, tool))
        self.posted(tool, {"isAsync": True, "status": "async_launched", "agentId": agent})

    def message(self, to, tool="s1"):
        return self.hook(NAMED, {"hook_event_name": "PreToolUse", "session_id": S,
                                 "tool_name": "SendMessage", "tool_use_id": tool,
                                 "tool_input": {"to": to, "message": "go on"}})

    def resume(self, agent, tool="s1"):
        self.posted(tool, {"success": True, "resumedAgentId": agent}, name="SendMessage")

    def test_a_resumed_agent_blocks_a_new_launch_on_its_thread(self):
        self.start(2, "beta", "t1", "a2", "verifier")
        threads.declare(S, 2, "beta", mark=threads.DONE)
        self.assertEqual(self.subagent_stop("a2"), [2])
        threads.declare(S, 2, "beta")
        self.assertIsNone(self.message("a2"))  # a free thread: the resume passes
        self.resume("a2")
        record = threads.load(S)
        self.assertEqual((record["tasks"], record["names"]), ({"a2": 2}, {"a2": "\u266b-verifier"}))
        out = self.launch("implementer", "t2")
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("\u266b-verifier", out["permissionDecisionReason"])
        self.assertIsNone(self.message("a2", "s2"))  # a message to itself, running: passes
        self.subagent_stop("a2")
        self.assertEqual(self.launch("implementer", "t3")["permissionDecision"], "deny")
        self.assertIsNone(self.message("a2", "s3"))  # ended: it alone goes on

    def test_a_resume_onto_a_busy_thread_is_refused(self):
        self.start(1, "alpha", "t1", "a1")
        self.subagent_stop("a1")
        self.assertIn("updatedInput", self.launch("x", "t2", name="Workflow"))
        self.posted("t2", "Workflow launched in background. Task ID: b1", name="Workflow")
        for to in ("a1", "\u266a-implementer"):  # by id or by name
            out = self.message(to)
            self.assertEqual(out["permissionDecision"], "deny")
            self.assertIn("Workflow", out["permissionDecisionReason"])
            self.assertIn("\u266a-workflow", out["permissionDecisionReason"])
        self.assertIsNone(self.message("nobody"))  # unknown: passes
        self.subagent_stop("b1")
        self.assertIn("has run on", self.message("a1")["permissionDecisionReason"])

    def test_a_resumed_agent_keeps_its_thread_busy_at_stop(self):
        self.start(3, "gamma", "t1", "a3")
        self.subagent_stop("a3")
        threads.declare(S, 3, "gamma")
        self.resume("a3")
        data = {"hook_event_name": "Stop", "session_id": S, "cwd": "/x/demo",
                "background_tasks": [{"id": "a3", "type": "subagent", "status": "running"}]}
        p = subprocess.run([sys.executable, NOTIFY], input=json.dumps(data).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=dict(self.env, PLAUDE_NOTIFY_SOUND="1",
                                    PLAUDE_NOTIFY_MIN_SECONDS="0"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), b"")  # not sent back: thread 3 is not idle
        self.assertEqual(threads.idle(threads.load(S)), [])

    def test_a_resume_and_a_launch_in_one_message_cannot_share_a_thread(self):
        self.start(6, "alpha", "t1", "a6")
        self.subagent_stop("a6")
        threads.declare(S, 6, "alpha")
        self.assertIsNone(self.message("a6", "s1"))  # resume first: it reserves thread 6
        out = self.launch("verifier", "t2")  # same message, not yet returned
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("\u266b\u266b\u266b-implementer", out["permissionDecisionReason"])
        self.assertIsNone(self.message("a6", "s1"))  # its own retry is not a clash
        self.resume("a6", "s1")  # its PostToolUse: the reservation becomes the task
        record = threads.load(S)
        self.assertEqual((record["tasks"], record["threads"]["6"].get("pending")),
                         ({"a6": 6}, None))
        self.assertEqual(self.launch("verifier", "t3")["permissionDecision"], "deny")

    def test_a_launch_then_a_resume_in_one_message_is_refused(self):
        self.start(5, "alpha", "t1", "a5")
        self.subagent_stop("a5")
        threads.declare(S, 5, "beta")  # another piece of work on the slot
        self.assertIn("updatedInput", self.launch("verifier", "t2"))  # pending, not returned
        out = self.message("a5", "s1")
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("\u266b\u266b\u266a-verifier", out["permissionDecisionReason"])

    def test_a_failed_resume_frees_its_reservation(self):
        self.start(4, "alpha", "t1", "a4")
        self.subagent_stop("a4")
        threads.declare(S, 4, "alpha")
        self.assertIsNone(self.message("a4", "s1"))
        self.posted("s1", {"error": "x"}, event="PostToolUseFailure", name="SendMessage")
        self.assertFalse(threads.load(S)["threads"]["4"].get("pending"))
        self.assertIn("updatedInput", self.launch("verifier", "t2", name="Workflow"))

    def test_a_reply_turn_that_resumes_an_agent_is_not_sent_back(self):
        # thread 3 opened in an earlier turn; this turn only messages its ended agent
        self.start(3, "gamma", "t1", "a3")
        self.subagent_stop("a3")
        threads.declare(S, 3, "gamma")
        with threads.locked(S):
            record = threads.load(S)
            threads.consume(record)
            threads.save(S, record)
        self.resume("a3")
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 60))
        path = os.path.join(self.config, "t.jsonl")
        with open(path, "w") as handle:
            handle.write(json.dumps({"type": "user", "timestamp": stamp,
                                     "message": {"content": "ask it"}}) + "\n")
        data = {"hook_event_name": "Stop", "session_id": S, "cwd": "/x/demo",
                "transcript_path": path,
                "background_tasks": [{"id": "a3", "type": "subagent", "status": "running"}]}
        p = subprocess.run([sys.executable, NOTIFY], input=json.dumps(data).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=dict(self.env, PLAUDE_NOTIFY_SOUND="1"))
        self.assertEqual((p.returncode, p.stdout.strip()), (0, b""))  # not sent back

    def test_an_unmarked_user_file_is_never_the_threads_type(self):
        agents = os.path.join(self.config, "agents")
        os.makedirs(agents)
        with open(os.path.join(agents, "\u266a-implementer.md"), "w", encoding="utf-8") as h:
            h.write("---\nname: x\n---\n")
        threads.declare(S, 1, "alpha")
        self.assertEqual(self.launch("implementer", "t1")["updatedInput"]["subagent_type"],
                         "implementer")


class OneAgent(Base):
    """Outside a Workflow a thread has one agent for its piece of work, live or ended."""
    start, message, resume = Resumes.start, Resumes.message, Resumes.resume

    def refused(self, out, *words):
        self.assertEqual((out or {}).get("permissionDecision"), "deny", out)
        for word in ("Workflow",) + words:
            self.assertIn(word, out["permissionDecisionReason"])

    def workflow(self, tool, task):
        self.assertIn("updatedInput", self.launch(tool=tool, name="Workflow"))
        self.posted(tool, "Workflow launched in background. Task ID: " + task, name="Workflow")

    def stop_task(self, task, response=None, event="PostToolUse"):
        if response is None:
            response = {"message": "Successfully stopped task: %s (x)" % task, "task_id": task,
                        "task_type": "local_agent"}
        self.hook(NAMED, {"hook_event_name": event, "session_id": S, "tool_name": "TaskStop",
                          "tool_use_id": "k1", "tool_input": {"task_id": task},
                          "tool_response": response})

    def stop(self):
        """The turn's Stop, sound on, nothing running: (sent back, threads rung)."""
        path = os.path.join(self.config, "t.jsonl")
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 60))
        with open(path, "w") as handle:
            handle.write(json.dumps({"type": "user", "timestamp": stamp,
                                     "message": {"content": "stop it"}}) + "\n")
        p = subprocess.run([sys.executable, NOTIFY], input=json.dumps(
            {"hook_event_name": "Stop", "session_id": S, "cwd": "/x/demo",
             "transcript_path": path, "background_tasks": []}).encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=dict(self.env, PLAUDE_NOTIFY_SOUND="1", PLAUDE_NOTIFY_MIN_SECONDS="0"))
        self.assertEqual(p.returncode, 0, p.stderr)
        return b"block" in p.stdout, self.rung()

    def test_the_implementer_verifier_implementer_sequence(self):
        self.start(2, "beta", "t1", "a1")
        self.subagent_stop("a1")
        threads.declare(S, 2, "beta")
        self.refused(self.launch("verifier", "t2"), "\u266b-implementer has already run",
                     "implement, verify, fix, land")
        self.refused(self.launch("implementer", "t3"), "has already run")
        self.assertIsNone(self.message("\u266b-implementer"))  # the same agent goes on
        self.resume("a1")
        self.subagent_stop("a1")
        self.workflow("w1", "wf1")
        self.refused(self.message("a1"), "\u266b-workflow is live")
        self.subagent_stop("wf1")
        self.refused(self.message("a1"), "\u266b-workflow has run")
        self.refused(self.launch("verifier", "t4"), "\u266b-workflow has run")
        self.refused(self.message("a0123456789abcdef"), "\u266b-workflow")  # one of its agents
        self.workflow("w2", "wf2")  # a Workflow again

    def test_finished_or_relabelled_starts_clean(self):
        self.start(2, "beta", "t1", "a1")
        threads.declare(S, 2, "beta", mark=threads.DONE)
        self.assertEqual(self.subagent_stop("a1"), [2])
        self.start(2, "beta", "t2", "a2", "verifier")  # it rang: new work
        threads.declare(S, 2, "gamma")  # a2 is live: the label changes nothing
        self.subagent_stop("a2")
        self.refused(self.launch("implementer", "t3"), "\u266b-verifier")
        threads.declare(S, 2, "GAMMA")  # the same label
        self.refused(self.launch("implementer", "t3"))
        threads.declare(S, 2, "delta")
        self.assertIn("updatedInput", self.launch("implementer", "t3"))

    def test_done_but_not_rung_is_the_same_work(self):
        self.start(2, "beta", "t1", "a1")
        self.subagent_stop("a1")
        threads.declare(S, 2, "beta", mark=threads.DONE)
        threads.declare(S, 2, "beta")
        self.refused(self.launch("verifier", "t2"))

    def test_older_records_are_migrated(self):
        self.start(2, "beta", "t1", "a1")
        self.subagent_stop("a1")
        self.start(3, "gamma", "t2", "a2")
        threads.declare(S, 4, "empty")
        record = threads.load(S)
        want = record.pop("workers")
        threads.save(S, record)
        self.assertEqual(threads.load(S)["workers"], want)
        self.assertEqual(sorted(want), ["2", "3"])
        self.assertIsNone(self.message("a1"))
        threads.declare(S, 4, "empty")
        self.assertIn("updatedInput", self.launch("verifier", "t3"))
        for bad in ([], "x", {"2": 1}, {"2": {"id": 3, "name": "x"}}, {"7": {"id": "a", "name": "x"}}):
            self.assertNotIn("7", threads.sanitize(dict(record, workers=bad))["workers"])

    def test_taskstop_releases_at_once(self):
        self.start(2, "beta", "t1", "a1")
        for bad in ("Error: no task a1", {"error": "x", "task_id": "a1"}, {}):
            self.stop_task("a1", bad)
        self.stop_task("a1", event="PostToolUseFailure")
        self.assertEqual(threads.load(S)["tasks"], {"a1": 2})  # a failed stop frees nothing
        self.refused(self.launch(tool="w1", name="Workflow"), "is live")
        self.stop_task("a1")
        record = threads.load(S)
        self.assertEqual((record["tasks"], record["names"], threads.live_names(record, 2)),
                         ({}, {}, set()))
        self.refused(self.launch("verifier", "t2"), "has already run")
        self.workflow("w1", "wf1")  # the same turn
        self.stop_task("wf1")
        self.assertEqual(threads.load(S)["tasks"], {})

    def test_taskstop_never_makes_a_done_sound(self):
        self.start(2, "beta", "t1", "a1")
        threads.declare(S, 2, "beta", mark=threads.DONE)
        with threads.locked(S):  # that turn ended with the agent still running
            record = threads.load(S)
            threads.close(record)
            threads.consume(record)
            threads.save(S, record)
        self.stop_task("a1")
        self.assertEqual(threads.completed(threads.load(S)), [])
        self.assertEqual(self.stop(), (True, []))  # asked for --done or --wait instead
        threads.declare(S, 2, "beta", mark=threads.DONE)
        self.assertEqual(self.stop(), (False, [2]))

    def closed_with(self, *others):
        """Thread 2: agent a1 and `others` run, and an earlier turn called it done."""
        self.start(2, "beta", "t1", "a1")
        with threads.locked(S):
            record = threads.load(S)
            threads.attribute(record, list(others), 2)
            threads.save(S, record)
        threads.declare(S, 2, "beta", mark=threads.DONE)
        with threads.locked(S):
            record = threads.load(S)
            threads.close(record)
            threads.consume(record)
            threads.save(S, record)
        self.assertIn("closed", threads.load(S)["threads"]["2"])

    def stop_shell(self, task):
        self.stop_task(task, {"message": "Successfully stopped task: %s (x)" % task,
                              "task_id": task, "task_type": "local_bash"})

    def test_taskstop_reopens_while_something_else_still_runs(self):
        self.closed_with("b2")
        self.stop_task("a1")
        record = threads.load(S)
        info = record["threads"]["2"]
        self.assertEqual((record["tasks"], info["state"], "settled" in info, "closed" in info),
                         ({"b2": 2}, threads.OPEN, False, False))
        self.assertEqual(self.subagent_stop("b2"), [])  # the rest ends: still no sound
        self.assertEqual(self.stop(), (True, []))  # asked for --done or --wait instead

    def test_taskstop_then_the_rest_ends_before_the_stop(self):
        self.closed_with("b2")
        self.stop_task("a1")
        self.assertEqual(self.stop()[1], [])  # b2 is not in the running ids any more

    def test_stopping_a_leftover_shell_keeps_the_thread_done(self):
        self.closed_with("b2")
        self.stop_shell("b2")
        self.assertIn("settled", threads.load(S)["threads"]["2"])
        self.assertEqual(self.subagent_stop("a1"), [2])  # its agent finished: it rings

    def test_a_shell_stopped_after_the_agent_does_not_ring(self):
        self.closed_with("b2")
        self.stop_task("a1")
        self.stop_shell("b2")
        self.assertEqual(threads.completed(threads.load(S)), [])

    def test_taskstop_after_done_in_the_same_turn_does_not_ring(self):
        self.start(2, "beta", "t1", "a1")
        threads.declare(S, 2, "beta", mark=threads.DONE)
        self.stop_task("a1")
        self.assertEqual(self.stop(), (True, []))

    def test_an_unrecorded_agent_is_refused_for_its_own_reason(self):
        threads.declare(S, 2, "beta")
        self.workflow("w1", "wf1")
        out = self.message("a0123456789abcdef")
        self.refused(out, "no record of agent a0123456789abcdef", "\u266b-workflow",
                     "`plaude-thread workflow 2 <run id> <task-name>`")
        self.assertNotIn("Resuming", out["permissionDecisionReason"])

    def denied(self, out, *words):
        self.assertEqual(out["permissionDecision"], "deny")
        for word in words:
            self.assertIn(word, out["permissionDecisionReason"])

    def test_an_unrecorded_agent_needs_a_declared_thread(self):
        self.denied(self.message("a0123456789abcdef"), "none is declared", "plaude-thread N")
        threads.declare(S, 2, "beta")
        self.assertIsNone(self.message("a0123456789abcdef"))

    def test_an_ended_agent_whose_thread_is_gone_needs_a_declared_one(self):
        self.start(2, "beta", "t1", "a2")
        with threads.locked(S):
            record = threads.load(S)
            threads.finish(record, ended={"a2"})
            record["threads"], record["owners"], record["workers"] = {}, {}, {}
            record.update(current=None, decls=[], carry=None)
            threads.save(S, record)
        self.denied(self.message("a2"), "none is declared", "plaude-thread N")

    def test_ordinary_messages_pass(self):
        for to in ("main", "another-session", "a9"):  # no record at all
            self.assertIsNone(self.message(to))
        self.start(2, "beta", "t1", "a2")
        for extra in ({}, {"agent_id": "sub1"}):  # from the main session, from an agent
            for to in ("a2", "\u266b-implementer", "main", "another-session"):
                self.assertIsNone(self.hook(NAMED, dict(extra, **{
                    "hook_event_name": "PreToolUse", "session_id": S, "tool_name": "SendMessage",
                    "tool_use_id": "s1", "tool_input": {"to": to, "message": "go on"}})), to)

    def test_an_agent_resumes_none(self):
        self.start(2, "beta", "t1", "a2")
        self.subagent_stop("a2")
        for to in ("a2", "a0123456789abcdef"):
            self.denied(self.hook(NAMED, {
                "hook_event_name": "PreToolUse", "session_id": S, "agent_id": "sub1",
                "tool_name": "SendMessage", "tool_use_id": "s1",
                "tool_input": {"to": to, "message": "go"}}), "resumes none")


class Broken(Base):
    """A payload or a hook that is broken refuses the call, and says so."""

    TOOLS = ("Agent", "Workflow", "SendMessage")

    def raw(self, text, script=NAMED, args=(), **env):
        p = subprocess.run([sys.executable, script] + list(args), input=text.encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=dict(self.env, **env))
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)["hookSpecificOutput"] if p.stdout.strip() else None

    def payload(self, tool, **extra):
        return json.dumps(dict({"hook_event_name": "PreToolUse", "session_id": S, "tool_name": tool,
                                "tool_use_id": "t1", "tool_input": {
                                    "subagent_type": "implementer", "model": "opus",
                                    "to": "main"}}, **extra))

    def broken(self, out, *words):
        self.assertEqual(out["permissionDecision"], "deny")
        why = out["permissionDecisionReason"]
        self.assert_short(why)
        for word in ("hook is broken", "install.sh") + words:
            self.assertIn(word, why)

    def copy(self, name, text):
        """The hooks' folder copied, `text` added to its `name`."""
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        shutil.copytree(os.path.join(ROOT, "hooks"), os.path.join(root, "hooks"))
        with open(os.path.join(root, "hooks", name), "a") as handle:
            handle.write("\n" + text + "\n")
        return os.path.join(root, "hooks", "agent-named.py")

    def test_an_odd_payload(self):
        threads.declare(S, 1, "alpha")
        for text in ("{not json", "", "[1, 2]", "{}"):
            self.broken(self.raw(text))
        for tool in self.TOOLS:
            for given in (None, "x", ["x"]):
                self.broken(self.raw(self.payload(tool, tool_input=given)), "tool_input")
            self.broken(self.raw(self.payload(tool, session_id=None)), "no session_id")
        self.assertIsNone(self.raw("{not json", args=["stop"]))  # the TaskStop row
        self.assertIsNone(self.raw("{not json", CLAUDE_CODE_SESSION_ATTENDED="0"))

    def test_an_error_on_a_message(self):
        script = self.copy("threads.py", "def find_agent(*a):\n    raise OSError('disk gone')")
        self.broken(self.raw(self.payload("SendMessage"), script), "disk gone")

    def test_a_failed_import(self):
        for name in ("rules.py", "threadagents.py", "threads.py"):
            for error in ("raise ImportError('gone')", "raise SystemExit('gone')", "def ("):
                script = self.copy(name, error)
                for tool in self.TOOLS:
                    with self.subTest(name=name, error=error, tool=tool):
                        self.broken(self.raw(self.payload(tool), script))
                self.assertIsNone(self.raw(self.payload("Agent", hook_event_name="PostToolUse"),
                                           script))

    def test_a_slow_hook_refuses_before_its_timeout(self):
        import importlib
        self.assertEqual(importlib.import_module("agent-named").DEADLINE, 8)
        for name, text in (("threads.py", "def load(*a):\n    time.sleep(60)"),
                           ("rules.py", "import time; time.sleep(60)")):
            script = self.copy(name, text)
            with open(script) as handle:
                source = handle.read()
            with open(script, "w") as handle:
                handle.write(source.replace("DEADLINE = 8.0", "DEADLINE = 1.0"))
            began = time.monotonic()
            self.broken(self.raw(self.payload("Agent"), script), "TimeoutError", "no answer")
            self.assertLess(time.monotonic() - began, 8)

    def test_a_bad_record_is_named(self):
        threads.declare(S, 1, "alpha")
        path = threads.state_path(S)
        for text in ("{half", "[]"):
            with open(path, "w") as handle:
                handle.write(text)
            out = self.launch()
            self.assertEqual(out["permissionDecision"], "deny")
            self.assertIn(os.path.basename(path) + " is broken", out["permissionDecisionReason"])
        self.assertIsNone(self.raw(self.payload("SendMessage")))  # to main
        threads.declare(S, 1, "alpha")  # the fix it names
        self.assertIn("updatedInput", self.launch())
        shutil.rmtree(os.path.dirname(path))
        open(os.path.dirname(path), "w").close()
        self.assertIn("cannot be written", self.launch()["permissionDecisionReason"])

    def test_no_free_number_with_live_work_is_refused(self):
        for n in range(1, 10):
            threads.declare(S, n, "topic %d" % n, now=time.time() - 100 + n)
        with threads.locked(S):
            record = threads.load(S)
            threads.attribute(record, ["a1"], 1)
            record["names"]["a1"] = "\u266a-implementer"
            record["threads"]["1"]["last"] = 1  # the least recently active
            threads.save(S, record)
        self.assertEqual(threads.declare(S, None, "new topic"), 1)
        out = self.launch()
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("is live on thread 1", out["permissionDecisionReason"])


class Slots(Base):
    """A thread number is a slot: held 10 s after its ring for the same topic, then free."""

    def test_held_ten_seconds_then_reused(self):
        threads.declare(S, 1, "alpha", now=90)
        threads.declare(S, 2, "beta", now=90)
        with threads.locked(S):
            record = threads.load(S)
            threads.played(record, 2, now=100)  # thread 2 rang at t=100
            threads.save(S, record)
        self.assertEqual(threads.declare(S, None, "gamma", now=105), 3)  # 2 is held
        self.assertEqual(threads.declare(S, None, "beta", now=109), 2)  # same topic keeps it
        with threads.locked(S):
            record = threads.load(S)
            threads.played(record, 2, now=200)
            threads.save(S, record)
        self.assertEqual(threads.declare(S, None, "delta", now=210.5), 2)  # freed: reused

    def test_resume_keeps_the_slot_only_within_the_hold(self):
        threads.declare(S, 6, "alpha")
        with threads.locked(S):
            record = threads.load(S)
            threads.attribute(record, ["a6"], 6)
            threads.finish(record, ended={"a6"})
            threads.played(record, 6, now=time.time() - 3)  # rang 3 s ago
            threads.attribute(record, [("a6", None, "s1")], 2)
            self.assertEqual(record["tasks"], {"a6": 6})  # within 10 s: its own slot
            threads.finish(record, ended={"a6"})
            threads.played(record, 6, now=time.time() - 30)  # rang 30 s ago
            threads.attribute(record, [("a6", None, "s2")], 2)
            self.assertEqual(record["tasks"], {"a6": 2})  # a fresh slot: the declaration

    def test_a_stale_thread_gives_its_slot_up(self):
        now = time.time()
        threads.declare(S, 1, "alpha", now=now - 13 * 3600)  # never rang, idle 13 h
        threads.declare(S, 2, "beta", now=now)
        n = threads.declare(S, None, "gamma", now=now)
        record = threads.load(S)
        self.assertEqual((n, record["threads"]["1"]["label"]), (1, "gamma"))
        with threads.locked(S):  # one with an agent still running keeps it
            record = threads.load(S)
            record["threads"]["1"]["last"] = now - 13 * 3600
            threads.attribute(record, ["a1"], 1)
            record["threads"]["1"]["last"] = now - 13 * 3600
            threads.save(S, record)
        self.assertEqual(threads.declare(S, None, "delta", now=now), 3)


class Queue(Base):
    def two_tasks(self):
        threads.declare(S, 2, "alpha")
        with threads.locked(S):
            record = threads.load(S)
            threads.attribute(record, ["a1", "a2"], 2)
            threads.save(S, record)

    def test_rings_once_when_the_last_task_ends(self):
        self.two_tasks()
        threads.declare(S, 2, "alpha", mark=threads.DONE)  # done; its agents still run
        self.assertEqual(self.subagent_stop("a1", "a2"), [])  # one of two: no ring
        self.assertEqual(self.subagent_stop("a2"), [2])  # the last: rings
        self.assertEqual(self.subagent_stop("a2"), [])  # once
        self.assertEqual(self.subagent_stop("a1"), [])
        self.assertTrue(threads.load(S)["threads"]["2"]["free"])

    def test_an_agent_end_never_rings_before_done(self):
        # the orchestrator has not called the thread done: its last agent's end leaves it
        # open (idle, so the Stop asks for --done or --wait), never rung or blinking
        self.two_tasks()
        self.assertEqual(self.subagent_stop("a1", "a2"), [])
        self.assertEqual(self.subagent_stop("a2"), [])
        record = threads.load(S)
        self.assertEqual((threads.completed(record), threads.idle(record),
                          threads.lingering(record)), ([], [2], []))
        threads.declare(S, 2, "alpha", mark=threads.DONE)
        self.assertEqual(threads.completed(threads.load(S)), [2])  # rings at this turn's end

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

    def test_only_the_last_task_close_settles(self):
        # closing one of two own tasks leaves the orchestrator's part open: an agent's end
        # does not ring it; closing the last one does
        self.two_tasks()
        threads.declare(S, 2, task="draft the intro")
        threads.declare(S, 2, task="draft the outro")
        missing = []
        threads.declare(S, 2, close="draft the intro", missing=missing)
        self.assertEqual(missing, [])
        self.assertFalse(threads.load(S)["threads"]["2"].get("settled"))
        threads.declare(S, 2, close="draft the outro")
        self.assertTrue(threads.load(S)["threads"]["2"].get("settled"))
        self.assertEqual(self.subagent_stop("a1", "a2"), [])
        self.assertNotEqual(self.subagent_stop("a2"), [])  # settled and drained: rings

    def test_close_matching_nothing_keeps_settled(self):
        # a stray --close after --done changes nothing: the last agent's end still rings
        self.two_tasks()
        threads.declare(S, 2, "alpha", mark=threads.DONE)
        missing = []
        threads.declare(S, 2, close="no such task", missing=missing)
        self.assertEqual(missing, ["no such task"])
        self.assertTrue(threads.load(S)["threads"]["2"].get("settled"))
        self.assertEqual(self.subagent_stop("a1", "a2"), [])
        self.assertNotEqual(self.subagent_stop("a2"), [])  # settled and drained: rings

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
        self.assertEqual(run("5", "alpha", "--task", "write post", "--hold", "x").stdout, "5\n")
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
        threads.declare(S, 4, "alpha", mark=threads.DONE)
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


class BandShowsRunning(Base):
    """The band is empty only when nothing runs: every launch that passes is recorded on
    its declared thread (muted or not, Agent or Workflow), and any running task shows."""

    def mute(self):
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertTrue(threads.muted())

    def check_launch(self, muted, name, n, tool, task):
        if muted:
            self.mute()
        threads.declare(S, n, "topic%d" % n)
        out = self.launch(tool=tool, name=name)
        self.assertIn("updatedInput", out, out)
        response = ({"isAsync": True, "status": "async_launched", "agentId": task}
                    if name == "Agent" else "Workflow launched in background. Task ID: " + task)
        self.posted(tool, response, name=name)
        record = threads.load(S)
        self.assertEqual(record["tasks"][task], n)
        return record

    def test_launches_get_a_real_thread_muted_or_not(self):
        cases = [(False, "Agent", 1), (False, "Workflow", 2), (True, "Agent", 3),
                 (True, "Workflow", 4)]
        for i, (muted, name, n) in enumerate(cases):
            record = self.check_launch(muted, name, n, "t%d" % i, "task%d" % i)
        self.assertNotIn(0, record["tasks"].values())
        self.assertEqual(threads.cue(record, True),
                         "[\u2801topic1, \u2803topic2, \u2807topic3, \u2847topic4]")

    def test_a_running_agent_keeps_its_thread_shown(self):
        record = self.check_launch(True, "Agent", 6, "t1", "a1")
        self.assertEqual(threads.cue(record, True), "[\u28e7topic6]")
        # the thread is marked done and its slot freed: the running agent still shows it
        with threads.locked(S):
            record = threads.load(S)
            record["threads"]["6"].update(free=True, state="done")
            record["decls"], record["current"] = [], None
            threads.save(S, record)
        self.assertEqual(threads.cue(threads.load(S), True), "[\u28e7topic6]")
        self.subagent_stop("other", "a1")  # another task ends; a1 still runs
        self.assertEqual(threads.cue(threads.load(S), True), "[\u28e7topic6]")
        self.subagent_stop("a1")
        self.assertEqual(threads.cue(threads.load(S), True), "[\u2801]")

    def sequence(self, muted):
        """One session's launches and ends; returns (record, cue as drawn then)."""
        shutil.rmtree(os.path.join(self.config, "plaude-threads"), True)
        flag = os.path.join(self.config, "plaude-muted")
        if muted:
            open(flag, "w").close()
        elif os.path.exists(flag):
            os.remove(flag)
        self.assertEqual(threads.muted(), muted)
        threads.declare(S, 1, "alpha")
        self.launch(tool="t1")
        self.posted("t1", {"isAsync": True, "status": "async_launched", "agentId": "a1"})
        threads.declare(S, 3, "beta")
        self.launch(tool="t2", name="Workflow")
        self.posted("t2", "Workflow launched in background. Task ID: wf2", name="Workflow")
        threads.declare(S, 5, "gamma")
        self.assertIn("updatedInput", self.launch(tool="t3"))
        self.posted("t3", {"isAsync": True, "status": "async_launched", "agentId": "a3"})
        self.subagent_stop("a1", "wf2", "a3")
        record = threads.load(S)
        return record, threads.cue(record, threads.muted())

    @staticmethod
    def numbered(text):
        """A cue with each glyph (notes or braille) replaced by its number in braces."""
        import re
        table = {}
        for n in range(1, 10):
            for m in (False, True):
                table[threads.glyph(n, m)] = n
        pattern = "|".join(re.escape(g) for g in sorted(table, key=len, reverse=True))
        return re.sub(pattern, lambda m: "{%d}" % table[m.group(0)], text)

    def normal(self, value):
        """A record with times zeroed and agent names reduced to (thread, role), and
        without `braille` (the glyph form each name launched in: glyphs only) and the
        random `piece`."""
        if isinstance(value, dict):
            return {k: self.normal(v) for k, v in value.items()
                    if k not in ("braille", "piece")}
        if isinstance(value, list):
            return [self.normal(v) for v in value]
        if isinstance(value, float):
            return 0.0
        if isinstance(value, str) and threads.parse_name(value):
            return "%d-%s" % threads.parse_name(value)
        return value

    def test_mute_changes_only_the_glyphs(self):
        loud, loud_cue = self.sequence(False)
        quiet, quiet_cue = self.sequence(True)
        self.assertEqual(self.normal(quiet), self.normal(loud))
        self.assertNotEqual(quiet_cue, loud_cue)
        self.assertEqual(self.numbered(quiet_cue), self.numbered(loud_cue))
        self.assertIn("{3}beta", loud_cue.replace("\u266b\u266a", "{3}"))
        self.assertEqual((loud.get("braille"), quiet.get("braille")), ([], ["a1", "wf2", "a3"]))
        # toggling mute re-draws the same threads with the other glyphs
        for record in (loud, quiet):
            self.assertEqual(threads.cue(record, True), quiet_cue)
            self.assertEqual(threads.cue(record, False), loud_cue)

    def test_the_hook_failing_denies_the_launch(self):
        copy = os.path.join(tempfile.mkdtemp(), "hooks")
        self.addCleanup(shutil.rmtree, os.path.dirname(copy), True)
        shutil.copytree(os.path.join(ROOT, "hooks"), copy)
        with open(os.path.join(copy, "threads.py"), "a") as h:
            h.write("\ndef locked(session_id, timeout=None):\n    raise OSError('disk gone')\n")
        threads.declare(S, 1, "alpha")
        self.mute()
        for name in ("Agent", "Workflow"):
            tool_input = ({"subagent_type": "implementer", "prompt": "x", "model": "sonnet"}
                          if name == "Agent"
                          else {"script": "await agent('x', { agentType: 'implementer' })"})
            payload = {"hook_event_name": "PreToolUse", "session_id": S, "tool_name": name,
                       "tool_use_id": "t1", "tool_input": tool_input}
            out = self.hook(os.path.join(copy, "agent-named.py"), payload)
            self.assertEqual(out["permissionDecision"], "deny", name)
            self.assertIn("disk gone", out["permissionDecisionReason"])

    def test_any_running_task_makes_the_cue_non_empty(self):
        import random
        rng = random.Random(7)
        values = [0, 1, 2, 5, 9, 10, -1, "3", "x", None, True]
        for _ in range(500):
            threads_ = {}
            for k in rng.sample(range(1, 10), rng.randint(0, 4)):
                info = {"last": rng.random(), "label": rng.choice(["", "a", "b c"])}
                if rng.random() < 0.5:
                    info["free"] = True
                if rng.random() < 0.5:
                    info["state"] = rng.choice(["open", "done", "wait", "stale"])
                threads_[str(k)] = info
            tasks = {"i%d" % j: rng.choice(values) for j in range(rng.randint(0, 3))}
            record = {"threads": threads_, "tasks": tasks}
            for muted in (False, True):
                for project in (None, "demo"):
                    text = threads.cue(record, muted, width=500, project=project)
                    empty = {None: "[" + threads.glyph(1, muted) + "]",
                             "demo": "[demo]"}[project]
                    if tasks:
                        self.assertNotEqual(text, empty, record)
                    for v in tasks.values():
                        n = threads._thread_no(v)
                        if n:
                            self.assertIn(threads.glyph(n, muted), text, record)
                    if any(not threads._thread_no(v) for v in tasks.values()):
                        self.assertIn(threads.UNOWNED_MARK, text, record)


class VerifierGaps(Base):
    """The banner stays honest at the edges: a headless session is exempt, a busy lock refuses (never times the hook out), a reply with no id keeps its launch on
    the band, an idle band is a pure glyph swap, a resume keeps its launch name."""

    def mute(self, on=True):
        flag = os.path.join(self.config, "plaude-muted")
        if on:
            open(flag, "w").close()
        elif os.path.exists(flag):
            os.remove(flag)
        self.assertEqual(threads.muted(), on)

    def test_headless_sdk_session_is_exempt(self):
        payload = {"hook_event_name": "PreToolUse", "session_id": S, "tool_name": "Agent",
                   "tool_use_id": "t1", "tool_input": {"subagent_type": "implementer",
                                                       "prompt": "x"}}
        for env in ({"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"},
                    {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli", "CLAUDE_CODE_SESSION_ATTENDED": "0"}):
            p = subprocess.run([sys.executable, NAMED], input=json.dumps(payload).encode(),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               env=dict(self.env, **env))
            self.assertEqual((p.returncode, p.stdout.strip()), (0, b""), p.stderr)

    def test_a_held_lock_refuses_within_the_timeout(self):
        import importlib
        named = importlib.import_module("agent-named")
        self.assertLess(named.LOCK_WAIT, 5)  # well under the hook's 10 s timeout
        threads.declare(S, 1, "alpha")
        with threads.locked(S):  # another hook holds the record
            began = time.monotonic()
            out = self.launch()
            took = time.monotonic() - began
            out2 = self.hook(NAMED, {"hook_event_name": "PreToolUse", "session_id": S,
                                     "tool_name": "SendMessage", "tool_use_id": "s1",
                                     "tool_input": {"to": "a1", "message": "go"}})
            p = subprocess.run([sys.executable, "-c",
                                "import sys; sys.path.insert(0, %r); import threads\n"
                                "with threads.locked(%r, 0.2): pass" % (
                                    os.path.join(ROOT, "hooks"), S)],
                               stderr=subprocess.PIPE, env=self.env)
        self.assertIn(b"LockBusy", p.stderr)
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("stayed locked", out["permissionDecisionReason"])
        self.assertLess(took, 8)
        self.assertGreaterEqual(took, named.LOCK_WAIT * 0.9)
        self.assertEqual(out2["permissionDecision"], "deny")
        self.assertIsNone(threads.load(S)["threads"]["1"].get("pending"))  # not recorded
        self.assertIn("updatedInput", self.launch())  # the lock free: it passes

    def test_a_reply_with_no_id_keeps_the_launch_on_its_thread(self):
        threads.declare(S, 2, "beta")
        self.assertIn("updatedInput", self.launch(tool="t1"))
        self.posted("t1", "Agent started; details elsewhere")  # no id plaude can read
        record = threads.load(S)
        self.assertEqual(threads.kept(record), [(2, record["threads"]["2"]["pending"][0])])
        self.assertEqual(threads.cue(record, False), "[\u266bbeta]")
        self.assertEqual(threads.cue(record, True, project="demo"), "[demo: \u2803beta]")
        out = self.launch(role="verifier", tool="t2")  # it holds the thread
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("\u266b-implementer", out["permissionDecisionReason"])
        self.subagent_stop("other")  # another agent's end: thread 2 neither drains nor rings
        record = threads.load(S)
        self.assertNotEqual(record["threads"]["2"].get("state"), "done")
        self.assertEqual(threads.cue(record, False), "[\u266bbeta]")
        # the Stop gives it the running id still untracked: it stays on thread 2
        data = {"hook_event_name": "Stop", "session_id": S, "cwd": "/x/demo",
                "background_tasks": [{"id": "x9", "type": "subagent", "status": "running"}]}
        p = subprocess.run([sys.executable, NOTIFY], input=json.dumps(data).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        record = threads.load(S)
        self.assertEqual((record["tasks"], record["names"]), ({"x9": 2}, {"x9": "\u266b-implementer"}))
        self.assertEqual(threads.kept(record), [])
        self.assertEqual(threads.cue(record, False), "[\u266bbeta]")
        threads.declare(S, 2, "beta", mark=threads.DONE)
        self.assertEqual(self.subagent_stop("x9"), [2])  # its end rings the thread
        # an ended foreground call (status completed) only lapses
        threads.declare(S, 3, "gamma")
        self.launch(tool="t3")
        self.posted("t3", {"status": "completed", "content": []})
        self.assertEqual(threads.kept(threads.load(S)), [])

    def test_idle_band_is_a_pure_glyph_swap(self):
        for record in ({}, {"threads": {"1": {"last": 1, "free": True, "label": "a"}}}):
            loud = threads.cue(record, False, project="demo")
            quiet = threads.cue(record, True, project="demo")
            self.assertEqual((loud, quiet), ("[demo]", "[demo]"))
            self.assertEqual(BandShowsRunning.numbered(threads.cue(record, True)),
                             BandShowsRunning.numbered(threads.cue(record, False)))
        # the TUI's label, when the cue cannot be drawn, is unknown, never empty
        sys.path.insert(0, ROOT)
        import plantui
        from unittest import mock
        with mock.patch.object(threads, "cue", side_effect=RuntimeError("x")):
            self.assertEqual(plantui.mute_label("demo"), "[demo: ?]")
            self.assertEqual(plantui.mute_label(), "[?]")

    def test_a_resumed_agent_keeps_its_launch_name(self):
        for launched_muted, n in ((True, 3), (False, 5)):
            self.mute(launched_muted)
            threads.declare(S, n, "topic")
            self.assertIn("updatedInput", self.launch(tool="t%d" % n))
            agent = "a%d" % n
            self.posted("t%d" % n, {"isAsync": True, "status": "async_launched", "agentId": agent})
            name = threads.load(S)["names"][agent]
            self.assertEqual(name, threads.agent_name(n, "implementer", launched_muted))
            self.subagent_stop(agent)
            self.mute(not launched_muted)  # the mute state flips before the resume
            threads.declare(S, n, "topic")
            msg = self.hook(NAMED, {"hook_event_name": "PreToolUse", "session_id": S,
                                    "tool_name": "SendMessage", "tool_use_id": "s%d" % n,
                                    "tool_input": {"to": agent, "message": "go on"}})
            self.assertIsNone(msg)
            pending = threads.load(S)["threads"][str(n)]["pending"]
            self.assertEqual([p["name"] for p in pending], [name])
            self.posted("s%d" % n, {"success": True, "resumedAgentId": agent}, name="SendMessage")
            self.assertEqual(threads.load(S)["names"][agent], name)
            self.subagent_stop(agent)


class Waits(Base):
    """What a queued task waits for (`waits`), and the launch that starts it. Thread 2
    holds the task `T`; thread 5 or a plan file is what it waits for."""
    T = "write the docs"

    def wait_on(self, after, text=T, n=2):
        threads.declare(S, n, task=text)
        data = threads.load(S)
        data["threads"][str(n)].setdefault("waits", {})[text] = {"after": after}
        threads.save(S, data)

    def on_thread(self, text=T, m=5):
        info = threads.load(S)["threads"][str(m)]
        self.wait_on({"thread": m, "piece": info["piece"], "label": info["label"]}, text)

    def node(self, status):
        path = os.path.join(self.config, "node.md")
        with open(path, "w") as handle:
            handle.write("---\nplan: x\nstatus: %s\n---\nstatus: other\n" % status)
        return path

    def state(self, text=T):
        """The state as the next save records it."""
        self.change(lambda data: None)
        return threads.load(S)["threads"]["2"]["waits"][text]["state"]

    def change(self, do):
        data = threads.load(S)
        do(data)
        threads.save(S, data)

    def queue(self):
        return threads.load(S)["threads"]["2"].get("queue", [])

    def two(self):
        threads.declare(S, 2, "docs")
        threads.declare(S, 5, "parser")
        self.on_thread()
        self.assertEqual(self.state(), "waiting")

    # --- the state table

    def test_finished_when_the_thread_is_done_or_rang_and_it_lasts(self):
        self.two()
        self.change(lambda d: threads.played(d, 5))
        self.assertEqual(self.state(), "finished")
        threads.declare(S, 5, "else", since=time.time() + 1)  # the number is reused
        self.assertNotIn("free", threads.load(S)["threads"]["5"])
        self.assertEqual(self.state(), "finished")
        self.wait_on({"thread": 5, "piece": threads.load(S)["threads"]["5"]["piece"]}, "b")
        self.assertEqual(self.state("b"), "waiting")
        threads.declare(S, 5, mark=threads.DONE)
        self.assertEqual(self.state("b"), "finished")

    def test_not_finished_while_its_agent_runs(self):
        self.two()
        self.change(lambda d: threads.attribute(d, ["a5"], 5))
        threads.declare(S, 5, mark=threads.DONE)
        self.assertEqual(self.state(), "waiting")
        self.change(lambda d: threads.finish(d, ended=["a5"]))
        self.assertEqual(self.state(), "finished")

    def test_parked_then_resumed(self):
        self.two()
        threads.declare(S, 5, mark=threads.WAIT, reason="a key")
        self.assertEqual(self.state(), "parked")
        threads.declare(S, 5)
        self.assertEqual(self.state(), "waiting")

    def test_gone_when_a_live_number_is_relabelled(self):
        self.two()
        threads.declare(S, 5, "parser")  # the same work, declared again
        self.assertEqual(self.state(), "waiting")
        threads.declare(S, 5, "release")
        self.assertEqual(self.state(), "gone")
        threads.declare(S, 5, "parser")
        self.assertEqual(self.state(), "gone")

    def test_gone_when_a_stale_slot_is_reused(self):
        self.two()
        self.change(lambda d: d["threads"]["5"].update(last=1.0))
        for n in (1, 3, 4):
            threads.declare(S, n, "t%d" % n)
        self.assertEqual(self.state(), "waiting")
        self.assertEqual(threads.declare(S, label="release"), 5)
        self.assertEqual(self.state(), "gone")

    def test_gone_when_the_number_holds_nothing(self):
        self.two()
        self.change(lambda d: d["threads"].pop("5"))
        self.assertEqual(self.state(), "gone")

    def test_node_states(self):
        for first, state in (("live", "waiting"), ("backlog", "waiting"), ("done", "finished"),
                             ("stale", "gone")):
            self.wait_on({"plan": "x", "path": self.node("live")}, first)
            self.node(first)
            self.assertEqual(self.state(first), state)
            self.node("live")
            self.assertEqual(self.state(first), state)  # finished and gone last
            threads.declare(S, 2, close=first, task="keep")

    def test_node_file_deleted_or_unreadable(self):
        path = self.node("live")
        self.wait_on({"plan": "x", "path": path})
        self.assertEqual(self.state(), "waiting")
        os.unlink(path)
        self.assertEqual(self.state(), "gone")
        for i, bad in enumerate((self.config, "/no/such\0file")):
            self.wait_on({"plan": "x", "path": bad}, "bad %d" % i)
            self.assertEqual(self.state("bad %d" % i), "gone")

    def test_one_read_per_node_wait(self):
        from unittest import mock
        self.wait_on({"plan": "x", "path": self.node("live")}, "a")
        self.wait_on({"plan": "x", "path": self.node("live")}, "b")
        data = threads.load(S)
        with mock.patch("builtins.open", side_effect=open) as opened:
            threads.update_waits(data)
        self.assertEqual(opened.call_count, 2)

    # --- the piece

    def test_a_report_keeps_the_piece_and_a_revival_changes_it(self):
        threads.declare(S, 5, "parser")
        self.change(lambda d: threads.played(d, 5))
        piece = threads.load(S)["threads"]["5"]["piece"]
        threads.declare(S, 5, "parser")
        self.assertEqual(threads.load(S)["threads"]["5"]["piece"], piece)
        for start in (lambda d: threads.attribute(d, ["b1"], 5),
                      lambda d: threads.ran_foreground(d, 5, "x-verifier", "b2")):
            self.change(lambda d: (d["tasks"].clear(), threads.played(d, 5)))
            before = threads.load(S)["threads"]["5"]["piece"]
            self.change(start)
            self.assertNotEqual(threads.load(S)["threads"]["5"]["piece"], before)

    # --- the record

    def test_an_older_record_loads_and_gets_pieces(self):
        threads.declare(S, 2, "docs", task="plain")
        self.change(lambda d: None)
        with open(threads.state_path(S)) as handle:
            raw = json.load(handle)
        del raw["threads"]["2"]["piece"]
        for waits in (None, 7, ["x"], {"plain": 3}, {"plain": {"after": 5, "state": []}},
                      {"plain": {"after": {"thread": 5}}}, {"other": {"hold": "why"}}):
            raw["threads"]["2"]["waits"] = waits
            with open(threads.state_path(S), "w") as handle:
                json.dump(raw, handle)
            info = threads.load(S)["threads"]["2"]
            self.assertEqual(info["queue"], ["plain"])
            self.assertNotIn("waits", info)
            self.assertNotIn("piece", info)
        self.change(lambda d: None)
        self.assertTrue(threads.load(S)["threads"]["2"]["piece"])
        self.assertEqual(self.queue(), ["plain"])

    def test_ring_and_close_leave_no_waits(self):
        self.two()
        self.on_thread("b")
        data = threads.load(S)
        threads.close_tasks(data["threads"]["2"], ["B"])
        self.assertEqual(list(data["threads"]["2"]["waits"]), [self.T])
        threads.close_tasks(data["threads"]["2"])
        self.assertNotIn("waits", data["threads"]["2"])
        data = threads.load(S)
        threads.played(data, 2)
        self.assertNotIn("waits", data["threads"]["2"])

    # --- the start

    def ready(self):
        """T and `second` are ready, `plain` waits for nothing; thread 2 is current."""
        threads.declare(S, 2, "docs", task="plain")
        threads.declare(S, 5, "parser")
        self.on_thread()
        self.on_thread("second")
        threads.declare(S, 5, mark=threads.DONE)
        threads.declare(S, 2, "docs")

    def test_each_kind_of_launch_takes_the_oldest_ready_task(self):
        for name, reply in (
                ("Agent", {"isAsync": True, "status": "async_launched", "agentId": "a1"}),
                ("Workflow", {"status": "async_launched", "taskId": "w1", "runId": "wf_1"}),
                ("Agent", {"status": "completed", "agentId": "a2"})):
            with self.subTest(name=name, reply=reply):
                shutil.rmtree(os.path.dirname(threads.state_path(S)), True)
                self.ready()
                self.assertNotIn("permissionDecision", self.launch(name=name) or {})
                self.assertEqual(self.queue(), ["plain", self.T, "second"])  # not started yet
                self.posted("t1", reply, name=name)
                self.assertEqual(self.queue(), ["plain", "second"])
                info = threads.load(S)["threads"]["2"]
                self.assertEqual(list(info["waits"]), ["second"])
                self.assertEqual(info["state"], threads.OPEN)  # no --done
                self.assertNotIn("settled", info)

    def test_a_resume_takes_the_task(self):
        threads.declare(S, 2, "docs")
        self.launch()
        self.posted("t1", {"isAsync": True, "status": "async_launched", "agentId": "a1"})
        self.subagent_stop("a1")
        self.ready()
        self.posted("s1", {"success": True, "resumedAgentId": "a1"}, name="SendMessage")
        self.assertEqual(self.queue(), ["plain", "second"])

    def test_a_parked_or_gone_wait_is_taken_too(self):
        for end in (lambda: threads.declare(S, 5, mark=threads.WAIT, reason="x"),
                    lambda: threads.declare(S, 5, "release")):
            shutil.rmtree(os.path.dirname(threads.state_path(S)), True)
            self.two()
            end()
            self.change(lambda d: threads.ran(d, 2, "a1", "x"))
            self.assertEqual(self.queue(), [])

    def test_shell_refusal_and_failure_take_none(self):
        self.ready()
        full = ["plain", self.T, "second"]
        self.change(lambda d: threads.attribute(d, ["shell1"], 2))
        self.assertEqual(self.queue(), full)
        self.launch()
        self.posted("t1", None, event="PostToolUseFailure")
        self.assertEqual(self.queue(), full)
        self.launch(tool="t2")
        self.assertEqual(self.launch(tool="t3")["permissionDecision"], "deny")
        self.assertEqual(self.queue(), full)

    def test_a_launch_before_the_wait_is_over_takes_none(self):
        self.two()
        threads.declare(S, 2, "docs")
        self.launch()
        self.posted("t1", {"isAsync": True, "status": "async_launched", "agentId": "a1"})
        self.assertEqual(self.queue(), [self.T])

    def test_the_tenth_topic_spares_a_thread_with_own_tasks(self):
        for n in range(1, 10):
            threads.declare(S, n, "t%d" % n, now=time.time() - 100 + n,
                            task="keep" if n < 4 else None)
        self.assertEqual(threads.assign(threads.load(S), "new"), 4)


class WaitCommand(Base):
    """`plaude-thread N --task T --after | --hold`: its forms, refusals and list texts."""

    def setUp(self):
        super().setUp()
        self.plans = os.path.join(self.config, "tree")
        os.makedirs(self.plans)
        self.env.update(CLAUDE_CODE_SESSION_ID=S, PLANS_DIR=self.plans)
        threads.declare(S, 2, "docs")
        threads.declare(S, 5, "parser")

    def cmd(self, *args, code=0):
        p = subprocess.run([sys.executable, THREAD] + list(args), env=self.env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
        self.assertEqual(p.returncode, code, p.stderr)
        return p.stderr if code else p.stdout

    def node(self, plan, status, folder=""):
        os.makedirs(os.path.join(self.plans, folder), exist_ok=True)
        path = os.path.join(self.plans, folder, plan + ".md")
        with open(path, "w") as handle:
            handle.write("---\nplan: %s\nstatus: %s\n---\n" % (plan, status))
        return path

    def refused(self, says, *args):
        with open(threads.state_path(S)) as handle:
            before = handle.read()
        error = self.cmd(*args, code=2)
        self.assertIn(says, error)
        self.assertEqual(error.count("\n"), 1, error)
        with open(threads.state_path(S)) as handle:
            self.assertEqual(handle.read(), before)

    def note(self, text="t"):
        """What the list shows after task `text`."""
        lines = [l for l in self.cmd("list").splitlines() if l.startswith("     task  " + text)]
        self.assertEqual(len(lines), 1, lines)
        return lines[0][len("     task  " + text):]

    def test_after_a_thread(self):
        self.assertEqual(self.cmd("2", "--task", "t", "--after", "5"), "2\n")
        data = threads.load(S)
        self.assertEqual(data["threads"]["2"]["waits"], {"t": {"state": "waiting", "after": {
            "thread": 5, "piece": data["threads"]["5"]["piece"], "label": "parser"}}})
        self.assertEqual(self.note(), " (waiting for thread 5, parser)")
        self.cmd("5", "--wait", "a key")
        self.assertEqual(self.note(), " (thread 5, parser, is parked)")
        self.cmd("5")
        self.assertEqual(self.cmd("5", "--done"), '5\nready: thread 2 "t"\n')
        self.assertEqual(self.note(), " (ready: thread 5, parser, finished)")
        self.assertEqual(self.cmd("5", "--done"), "5\n")  # said once

    def test_a_closed_last_task_makes_ready_too(self):
        self.cmd("5", "--task", "own", "--hold", "x")
        self.cmd("--session", S, "docs", "--after", "5", "--task", "t")  # any order, by label
        self.assertEqual(self.cmd("5", "--close", "own"), '5\nready: thread 2 "t"\n')

    def test_gone(self):
        self.cmd("2", "--task", "t", "--after", "5")
        self.assertEqual(self.cmd("5", "release").count("ready:"), 0)
        self.assertEqual(self.note(), " (thread 5, parser, is gone)")

    def test_no_ready_line_while_its_agent_runs(self):
        self.cmd("2", "--task", "t", "--after", "5")
        with threads.locked(S):
            data = threads.load(S)
            threads.attribute(data, ["a5"], 5)
            threads.save(S, data)
        self.assertEqual(self.cmd("5", "--done"), "5\n")
        self.assertEqual(self.note(), " (waiting for thread 5, parser)")

    def test_after_a_node(self):
        for folder in ("", "project"):  # one project's tree, and the folder of them all
            plan = "00-x" + folder
            path = self.node(plan, "live", folder)
            self.cmd("2", "--task", "t", "--after", plan)
            self.assertEqual(threads.load(S)["threads"]["2"]["waits"]["t"]["after"],
                             {"plan": plan, "path": path})
            self.assertEqual(self.note(), " (waiting for %s)" % plan)
            self.node(plan, "done", folder)
            self.assertEqual(self.note(), " (ready: %s is done)" % plan)
            self.node(plan, "stale", folder)
            self.assertEqual(self.note(), " (%s is gone)" % plan)

    def test_hold_and_replacement(self):
        self.assertEqual(self.cmd("2", "--task", "t", "--hold", "needs  the key"), "2\n")
        self.assertEqual(self.note(), " (held: needs the key)")
        self.cmd("2", "--task", "T", "--after", "5")
        self.assertEqual(self.note(), " (waiting for thread 5, parser)")
        self.cmd("2", "--task", "t", "--hold", "later")
        self.assertEqual(self.note(), " (held: later)")
        self.refused_plain("2", "--task", "t")  # nor does it clear the hold
        self.assertEqual(self.note(), " (held: later)")
        threads.declare(S, 2, task="t")  # stored without a reason: an older record
        self.assertEqual(self.note(), " (waits for nothing: start it)")
        info = threads.load(S)["threads"]["2"]
        self.assertEqual((info["queue"], info.get("waits")), (["t"], None))

    def refused_plain(self, *args):
        with open(threads.state_path(S)) as handle:
            before = handle.read()
        error = self.cmd(*args, code=2)
        self.assertEqual(error.count("\n"), 2, error)
        for says in ("start it now", "its own thread", "--after <thread | plan-id>", "--hold"):
            self.assertIn(says, error)
        with open(threads.state_path(S)) as handle:
            self.assertEqual(handle.read(), before)

    def test_a_task_that_waits_for_nothing_is_refused(self):
        self.refused_plain("2", "--task", "t")
        self.refused_plain("3", "new topic", "--task", "t")

    def test_after_what_runs_on_its_own_thread(self):
        self.refused("nothing runs on thread 2. Start the task now",
                     "2", "--task", "t", "--after", "2")
        with threads.locked(S):
            data = threads.load(S)
            threads.attribute(data, ["a2"], 2)
            threads.save(S, data)
        self.cmd("2", "--task", "t", "--after", "2")
        self.assertEqual(self.note(), " (waiting for thread 2, docs)")
        with threads.locked(S):
            data = threads.load(S)
            self.assertEqual(threads.due(data), [])
            data["tasks"].pop("a2")
            threads.update_waits(data)
            self.assertEqual(threads.due(data), [(2, "t")])
            threads.save(S, data)
        self.assertEqual(self.note(), " (ready: thread 2, docs, has nothing running)")
        with threads.locked(S):
            data = threads.load(S)
            threads.start_task(data, 2)  # the next launch there is its start
            self.assertNotIn("queue", data["threads"]["2"])

    def test_a_finished_threads_label_outlives_its_number(self):
        self.cmd("2", "--task", "t", "--after", "5")
        self.cmd("5", "--done")
        self.cmd("5", "release")
        self.assertIn("thread 5, parser,", self.note())

    def test_usage(self):
        for says, args in (
                ("need --task", ("2", "--after", "5")),
                ("need --task", ("2", "--hold", "x")),
                ("need --task", ("2", "--done", "--after", "5")),
                ("need --task", ("2", "--task", "--after", "5")),
                ("need --task", ("2", "--task", " ", "--after", "5")),
                ("only one of", ("2", "--task", "t", "--after", "5", "--hold", "x")),
                ("only one of", ("2", "--task", "t", "--after", "5", "--after", "6")),
                ("needs a thread", ("2", "--task", "t", "--after")),
                ("needs the reason", ("2", "--task", "t", "--hold", ""))):
            with self.subTest(args=args):
                self.refused(says, *args)
        self.assertIn("--after <M | plan-id> | --hold WHY", self.cmd("--help", code=2))

    def test_refused_threads(self):
        after = lambda m: ("2", "--task", "t", "--after", m)
        for m in ("7", "0"):
            self.refused("not live", *after(m))
        threads.declare(S, 5, mark=threads.DONE)
        self.refused("Start the task now", *after("5"))
        with threads.locked(S):
            data = threads.load(S)
            threads.played(data, 5)
            threads.save(S, data)
        self.refused("Start the task now", *after("5"))

    def test_refused_cycles(self):
        threads.declare(S, 6, "tests")
        self.cmd("5", "--task", "a", "--after", "2")
        self.refused("already waits", "2", "--task", "t", "--after", "5")
        self.cmd("6", "--task", "b", "--after", "5")
        self.refused("already waits", "2", "--task", "t", "--after", "6")
        self.cmd("6", "--task", "c", "--after", "2")  # no cycle
        self.cmd("5", "--task", "a", "--hold", "x")  # the wait is dropped, and so is the cycle
        self.cmd("5", "--close", "a")
        threads.declare(S, 5, "parser")
        self.cmd("2", "--task", "t", "--after", "5")

    def test_refused_nodes(self):
        after = lambda plan: ("2", "--task", "t", "--after", plan)
        self.node("old", "stale")
        self.node("over", "done")
        self.refused("is stale", *after("old"))
        self.refused("Start the task now", *after("over"))
        for plan in ("nope", "12", "../tree/old", "-x"):
            self.refused("no plan node", *after(plan))
        self.env.pop("PLANS_DIR")
        self.refused("no PLANS_DIR", *after("old"))

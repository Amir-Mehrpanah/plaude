"""Replays of whole turns through the hooks as Claude Code calls them (payload plus
transcript, in the entry shapes Claude Code 2.1.355 writes): which thread a launch belongs
to in a turn Claude Code opened itself, when the idle-thread reminder is due, and the
check of a workflow's name."""
import datetime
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
import threadagents  # noqa: E402
import threads  # noqa: E402

NAMED = os.path.join(ROOT, "hooks", "agent-named.py")
NOTIFY = os.path.join(ROOT, "hooks", "notify.py")
THREAD = os.path.join(ROOT, "bin", "plaude-thread")
S = "turns-1"
ONE, TWO = "\u266a", "\u266b"
SCRIPT = ("export const meta = {\n  name: 'docs-check',\n  description: 'Check: name: x',\n}\n"
          "return await agent('x', { agentType: 'implementer' })\n")


class Session(unittest.TestCase):
    """One session's transcript and hook calls; `clock` is the time of the next entry."""

    def setUp(self):
        self.config = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.config, True)
        saved = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = self.config
        self.addCleanup(lambda: os.environ.pop("CLAUDE_CONFIG_DIR", None) if saved is None
                        else os.environ.update(CLAUDE_CONFIG_DIR=saved))
        self.env = dict(os.environ, PLAUDE_NOTIFY_SOUND="1", CLAUDE_CODE_SESSION_ID=S)
        for key in ("CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_ENTRYPOINT",
                    "PLAUDE_AUTOSYNC_CHILD", "PLAUDE_AGENT_SET_NAME"):
            self.env.pop(key, None)
        folder = os.path.join(self.config, "projects", "p")
        os.makedirs(folder)
        self.path = os.path.join(folder, S + ".jsonl")
        self.tools = 0

    # --- the transcript ---
    def write(self, kind, at=None, **entry):
        stamp = datetime.datetime.fromtimestamp(time.time() if at is None else at,
                                                datetime.timezone.utc)
        entry.update(type=kind, timestamp=stamp.isoformat().replace("+00:00", "Z"))
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")
        time.sleep(0.002)

    def user(self, text, **entry):
        self.write("user", message={"role": "user", "content": text}, **entry)

    def says(self, stop="end_turn", **entry):
        self.write("assistant", message={"role": "assistant", "stop_reason": stop, "content": [
            {"type": "text", "text": "ok"}]}, **entry)

    def call(self, name):
        self.tools += 1
        tool = "toolu_%d" % self.tools
        self.write("assistant", message={"role": "assistant", "stop_reason": "tool_use",
                                         "content": [{"type": "tool_use", "id": tool,
                                                      "name": name, "input": {}}]})
        return tool

    def result(self, tool, **result):
        self.write("user", toolUseResult=result, message={"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tool, "content": "done"}]})

    def queued(self, text, human=True):
        kind = {"humanTurn": True, "commandMode": "prompt"} if human else {
            "commandMode": "task-notification"}
        self.write("attachment", attachment=dict(type="queued_command", prompt=text, **kind))

    @staticmethod
    def notice(task):
        return ("<task-notification>\n<task-id>{}</task-id>\n<status>completed</status>\n"
                "</task-notification>".format(task))

    # --- the hooks ---
    def hook(self, script, payload):
        payload = dict(payload, session_id=S, transcript_path=self.path, cwd="/x/demo")
        p = subprocess.run([sys.executable, script], input=json.dumps(payload).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env)
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        out = json.loads(p.stdout) if p.stdout.strip() else {}
        return out.get("hookSpecificOutput", out)

    def declare(self, *args):
        tool = self.call("Bash")
        subprocess.run([sys.executable, THREAD] + list(args), env=self.env, check=True,
                       stdout=subprocess.DEVNULL)
        self.result(tool)

    def launch(self, task="w1", on=None, **tool_input):
        """A Workflow call; the thread it was recorded on, or the refusal's text.
        `on`: the thread its default script is named for, else the current one."""
        agents = os.path.join(self.config, "agents")
        if not os.path.isdir(agents):
            threadagents.write(agents)
        tool = self.call("Workflow")
        if not tool_input:
            glyph = threads.glyph(on or threads.load(S).get("current") or 1, False)
            tool_input = {"script": SCRIPT.replace("'docs", "'%s-docs" % glyph)}
        call = {"tool_name": "Workflow", "tool_use_id": tool,
                "tool_input": tool_input}
        self.out = self.hook(NAMED, dict(call, hook_event_name="PreToolUse"))
        if self.out.get("permissionDecision") == "deny":
            self.result(tool)
            return self.out["permissionDecisionReason"]
        reply = {"status": "async_launched", "taskId": task}
        self.hook(NAMED, dict(call, hook_event_name="PostToolUse", tool_response=reply))
        self.result(tool, **reply)
        return threads.load(S)["owners"].get(task)

    def shell(self, task):
        self.result(self.call("Bash"), backgroundTaskId=task)

    def stop_task(self, task):
        tool = self.call("TaskStop")
        reply = {"message": "Successfully stopped task: " + task, "task_id": task,
                 "task_type": "local_workflow"}
        self.hook(NAMED, {"hook_event_name": "PostToolUse", "tool_name": "TaskStop",
                          "tool_use_id": tool, "tool_input": {"task_id": task},
                          "tool_response": reply})
        self.result(tool, **reply)

    def stop(self, *running, **payload):
        self.says()
        out = self.hook(NOTIFY, dict({"hook_event_name": "Stop", "background_tasks": [
            {"id": i, "status": "running"} for i in running]}, **payload))
        if out.get("decision") == "block":
            self.user("Stop hook feedback:\n" + out["reason"], isMeta=True)
        return out

    def prompted(self, text="and this", event="UserPromptSubmit", **payload):
        return self.hook(NOTIFY, dict(payload, hook_event_name=event, prompt=text)).get(
            "additionalContext", "")


class HarnessTurns(Session):
    """A launch in a turn Claude Code opened itself."""

    def refused(self, got):
        self.assertIn("none is declared", str(got))

    def two_threads(self):
        """A user turn that leaves w1 running on thread 1 and w2, declared last, on 2."""
        self.user("do both")
        self.declare("1", "alpha")
        self.assertEqual(self.launch("w1"), 1)
        self.declare("2", "beta")
        self.assertEqual(self.launch("w2"), 2)
        self.stop("w1", "w2")

    def test_the_next_step_after_a_background_command_ended(self):
        self.user("do it")
        self.declare("1", "alpha")
        self.shell("b1")
        self.assertEqual(self.stop("b1"), {})
        self.user(self.notice("b1"))
        self.assertEqual(self.launch(), 1)

    def test_the_notified_tasks_thread_wins_over_the_latest_declaration(self):
        self.two_threads()
        self.user(self.notice("w1"))
        self.assertEqual(self.launch("w3", on=1), 1)

    def test_an_agents_hand_back_names_its_thread(self):
        self.two_threads()
        self.hook(NOTIFY, {"hook_event_name": "SubagentStop", "agent_id": "w1",
                           "background_tasks": [{"id": "w2", "status": "running"}]})
        self.user('Another Claude session sent a message:\n<agent-message from="w1">done',
                  isMeta=True)
        self.assertEqual(self.launch("w3", on=1), 1)

    def test_a_declaration_in_the_turn_wins(self):
        self.two_threads()
        self.user(self.notice("w1"))
        self.declare("3", "gamma")
        self.assertEqual(self.launch("w3"), 3)

    def test_the_thread_survives_the_stop_hooks_send_back(self):
        self.two_threads()
        self.user(self.notice("w1"))
        self.assertEqual(self.stop("w2")["decision"], "block")
        self.assertEqual(self.launch("w3", on=1), 1)

    def test_an_unknown_task_falls_back_to_the_latest_declaration(self):
        self.two_threads()
        self.stop_task("w2")
        self.user("# Autonomous loop tick", isMeta=True)
        self.assertEqual(self.launch("w3", on=2), 2)

    def test_an_unconsumed_older_declaration_is_no_declaration_of_this_turn(self):
        # interrupted before its Stop: the declaration of 2 is still in the record
        self.two_threads()
        self.user("# Autonomous loop tick", isMeta=True)
        self.declare("2", "beta")
        self.user("[Request interrupted by user]")
        self.user(self.notice("w1"))
        self.assertEqual(self.launch("w3", on=1), 1)

    def test_tasks_of_two_threads_are_ambiguous(self):
        self.two_threads()
        self.user(self.notice("w1"))
        self.user(self.notice("w2"))
        self.refused(self.launch("w3"))

    def test_a_second_notice_during_the_turn_is_ambiguous_too(self):
        self.two_threads()
        self.user(self.notice("w1"))
        self.result(self.call("Bash"))
        self.queued(self.notice("w2"), human=False)
        self.refused(self.launch("w3"))

    def test_a_user_prompt_ends_a_declaration(self):
        self.two_threads()
        self.user("something else")
        self.refused(self.launch("w3"))
        self.stop("w1", "w2")
        self.user("# Autonomous loop tick", isMeta=True)
        self.refused(self.launch("w3"))  # and a later turn does not bring it back

    def test_the_undeclared_command_of_a_later_user_turn_stays_refused(self):
        # 2026-12-22: declared, a new prompt, a shell launched with no declaration, its
        # notice: neither the shell nor the user's last text has a thread
        self.user("do it")
        self.declare("1", "alpha")
        self.launch("w1")
        self.stop("w1")
        self.user("what takes so long")
        self.shell("b1")
        self.stop("w1", "b1")
        self.user(self.notice("b1"))
        self.stop_task("w1")
        self.refused(self.launch("w3"))

    def test_a_message_typed_during_the_turn_is_the_users_prompt(self):
        self.two_threads()
        self.user(self.notice("w1"))
        self.result(self.call("Bash"))
        self.queued("also fix the footer")
        self.refused(self.launch("w3"))

    def test_a_message_typed_after_the_declaration_ends_it_for_later_turns(self):
        self.user("do it")
        self.declare("1", "alpha")
        self.queued("also fix the footer")
        self.assertEqual(self.launch("w1"), 1)  # the turn itself: as before
        self.stop("w1")
        self.user("# Autonomous loop tick", isMeta=True)
        self.stop_task("w1")
        self.refused(self.launch("w3"))

    def test_a_finished_or_parked_thread_takes_no_silent_launch(self):
        for flag in ("--done", "--wait"):
            with self.subTest(flag):
                self.user("do it")
                self.declare("1", "alpha")
                self.launch("w" + flag)
                self.declare("1", flag)
                self.stop("w" + flag)
                self.user(self.notice("w" + flag))
                self.refused(self.launch("w3"))
                self.stop()

    def test_a_reused_number_does_not_take_the_old_topics_task(self):
        self.user("do it")
        self.declare("1", "alpha")
        self.shell("b1")
        self.stop("b1")
        record = threads.load(S)
        threads.finish(record, ended={"b1"})
        threads.played(record, 1)
        threads.save(S, record)
        self.user("new work")
        self.declare("1", "beta")
        self.launch("w1")
        self.stop("w1")
        self.user("thanks")
        self.stop("w1")
        self.user(self.notice("b1"))
        self.stop_task("w1")
        self.refused(self.launch("w3"))

    def test_one_agent_per_thread_holds(self):
        self.two_threads()
        self.user("# Autonomous loop tick", isMeta=True)
        got = self.launch("w3", on=2)  # thread 2, where w2 still runs
        self.assertIn("is live on thread 2", got)
        self.assertNotIn("this turn, `", got)

    def test_a_shell_of_the_turn_joins_the_same_thread(self):
        self.two_threads()
        self.user(self.notice("w1"))
        self.shell("b3")
        self.stop("w2", "b3")
        self.assertEqual(threads.load(S)["tasks"], {"w2": 2, "b3": 1})

    def test_a_compaction_during_the_turn_keeps_the_declaration(self):
        self.user("do it")
        self.declare("1", "alpha")
        self.user("This session is being continued from a previous conversation",
                  isCompactSummary=True)
        self.assertEqual(self.launch(), 1)


class InheritedAutosync(Session):
    """PLAUDE_AUTOSYNC_CHILD in an attended session exempts it from nothing."""

    def test_end_to_end(self):
        self.env["PLAUDE_AUTOSYNC_CHILD"] = "1"
        p = subprocess.run([sys.executable, os.path.join(ROOT, "plantree.py"), "brief", "--hook"],
                           input=json.dumps({"cwd": self.config}).encode(), env=self.env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertIn(b"additionalContext", p.stdout)
        self.user("do it")
        self.assertIn("none is declared", self.launch("w1"))
        self.declare("1", "docs")
        tool = self.call("Agent")
        call = {"tool_name": "Agent", "tool_use_id": tool, "tool_input": {
            "subagent_type": "implementer", "model": "opus", "description": "x", "prompt": "x"}}
        self.assertIn("updatedInput", self.hook(NAMED, dict(call, hook_event_name="PreToolUse")))
        self.hook(NAMED, dict(call, hook_event_name="PostToolUse", tool_response={
            "status": "async_launched", "agentId": "a1"}))
        self.assertEqual(threads.load(S)["tasks"], {"a1": 1})
        self.hook(NOTIFY, {"hook_event_name": "SubagentStop", "agent_id": "a1",
                           "background_tasks": []})
        self.assertEqual(threads.load(S)["tasks"], {})


class IdleReminder(Session):
    """The reminder about idle threads, at a prompt during a turn and after one."""

    def test_silent_about_the_thread_the_running_turn_works_on(self):
        threads.declare(S, 5, "older", now=time.time() - 900)
        record = threads.load(S)
        threads.consume(record)  # that turn ended
        threads.save(S, record)
        self.user("do it")
        self.declare("1", "alpha")
        text = self.prompted()
        self.assertNotIn("1 (alpha)", text)
        self.assertIn("5 (older)", text)  # left idle by a turn that ended

    def test_silent_between_stopping_a_run_and_the_next_launch(self):
        self.user("do it")
        self.declare("1", "alpha")
        self.launch("w1")
        self.stop("w1")
        self.user("go on")
        self.stop_task("w1")
        self.assertEqual(self.prompted(), "")
        self.assertEqual(self.prompted(event="SessionStart", source="compact"), "")
        self.assertIn("1 (alpha)", self.prompted(event="SessionStart", source="resume"))

    def test_silent_while_a_turn_handles_the_threads_notice(self):
        self.user("do it")
        self.declare("1", "alpha")
        self.launch("w1")
        self.stop("w1")
        self.hook(NOTIFY, {"hook_event_name": "SubagentStop", "agent_id": "w1",
                           "background_tasks": []})
        self.assertIn("1 (alpha)", self.prompted())  # no turn runs
        self.user(self.notice("w1"))
        self.assertIn("1 (alpha)", self.prompted(self.notice("w1")))  # the turn's own prompt
        self.call("Bash")
        self.assertEqual(self.prompted(), "")

    def test_said_once_the_turn_is_over(self):
        self.user("do it")
        self.declare("1", "alpha")
        self.assertEqual(self.stop()["decision"], "block")
        self.assertEqual(self.prompted(), "")  # sent back: the turn goes on
        self.stop(stop_hook_active=True)
        self.assertIn("1 (alpha)", self.prompted())
        self.user("next")
        self.assertIn("1 (alpha)", self.prompted("next"))
        self.call("Bash")
        self.assertIn("1 (alpha)", self.prompted())  # this turn does not work on it

    def test_said_after_an_interrupted_turn(self):
        for end in (lambda: self.user("[Request interrupted by user]"),
                    lambda: self.says("stop_sequence", isApiErrorMessage=True)):
            self.user("do it")
            self.declare("1", "alpha")
            end()
            self.assertIn("1 (alpha)", self.prompted())


class QueueNotice(Session):
    """The queued tasks a prompt names: due ones at once, then every 30 minutes."""

    def record(self, change):
        record = threads.load(S)
        change(record["threads"])
        threads.save(S, record)

    def age(self, seconds=1801, n="2"):
        def change(entries):
            for wait in entries[n]["waits"].values():
                wait["told"] -= seconds
        self.record(change)

    def stored(self, n, task):
        """A task stored without a reason, as records from before that rule have them."""
        threads.declare(S, int(n), task=task)

    def waiting(self):
        """Thread 1 runs workflow w1; thread 2's task waits for it."""
        self.user("do it")
        self.declare("1", "alpha")
        self.launch("w1")
        self.declare("2", "--task", "write docs", "--after", "1")

    def node(self, status):
        with open(os.path.join(self.config, "p-a.md"), "w", encoding="utf-8") as handle:
            handle.write("---\nplan: p-a\nstatus: %s\n---\n" % status)

    def test_a_workflows_notice_names_the_waiting_task_in_its_turn(self):
        self.waiting()
        self.declare("1", "--done")
        self.stop("w1")
        self.assertEqual(self.prompted(), "")
        self.user(self.notice("w1"))
        text = self.prompted(self.notice("w1"))
        self.assertIn("2 write docs (ready: thread 1, alpha, finished)", text)
        for way in ("SendMessage", "--close", "--hold", "--wait"):
            self.assertIn(way, text)
        self.assertLess(len(text), 400)
        self.assertEqual(threads.completed(threads.load(S)), [1])  # it rings at the Stop
        self.assertEqual(self.stop()["decision"], "block")  # for the ready task
        self.stop(stop_hook_active=True)
        self.assertTrue(threads.load(S)["threads"]["1"]["free"])

    def test_only_a_final_notice_of_a_threads_own_task_ends_it(self):
        self.waiting()
        self.prompted(self.notice("w1").replace("completed", "running"))
        self.prompted("see " + self.notice("w1"))  # the user's text
        self.assertIn("w1", threads.load(S)["tasks"])
        record = threads.load(S)
        record["tasks"]["w0"] = 0
        record["threads"]["1"]["work"].append("w1")  # resumed since
        threads.save(S, record)
        self.prompted(self.notice("w1") + self.notice("w0"))
        self.assertEqual(set(threads.load(S)["tasks"]), {"w0", "w1"})

    def test_named_once_then_after_thirty_minutes(self):
        self.user("do it")
        self.stored("2", "write docs")
        self.assertIn("2 write docs (nothing runs there)", self.prompted())  # in hand too
        self.assertEqual(self.prompted(), "")
        self.age(1700)
        self.assertEqual(self.prompted(), "")
        self.age(101)
        self.assertIn("write docs", self.prompted())
        self.assertEqual(self.prompted(), "")
        self.declare("2", "beta")
        self.launch("w2")
        self.assertEqual(self.prompted(), "")  # it runs: no longer due
        self.assertNotIn("waits", threads.load(S)["threads"]["2"])
        self.assertIn("write docs", self.prompted(self.notice("w2")))  # newly due

    def test_due_again_between_two_prompts_is_named_at_once(self):
        self.user("do it")
        self.stored("2", "write docs")
        self.assertIn("write docs", self.prompted())
        self.declare("2", "beta")
        self.launch("w2")  # by the turn that was told; the next prompt is its end notice
        self.assertIn("2 write docs", self.prompted(self.notice("w2")))
        self.assertEqual(self.prompted(), "")

    def test_parked_again_between_two_prompts_is_named_at_once(self):
        self.waiting()
        self.declare("1", "--wait", "a key")
        self.assertIn("(thread 1, alpha, is parked)", self.prompted())
        self.declare("1", "alpha")
        self.declare("1", "--wait", "a key")
        self.assertIn("(thread 1, alpha, is parked)", self.prompted())
        self.assertEqual(self.prompted(), "")

    def test_a_hold_starts_its_own_thirty_minutes(self):
        self.stored("2", "write docs")
        self.assertIn("write docs", self.prompted())
        self.age()
        self.declare("2", "--task", "write docs", "--hold", "after lunch")
        self.assertEqual(self.prompted(), "")
        self.age(1700)
        self.assertEqual(self.prompted(), "")
        self.age(101)
        self.assertIn("(held: after lunch)", self.prompted())
        self.stored("2", "write docs")  # no longer held: due
        self.assertIn("(nothing runs there)", self.prompted())

    def test_a_node_done_on_disk_is_named_at_the_next_prompt(self):
        self.env["PLANS_DIR"] = self.config
        self.node("live")
        self.declare("2", "--task", "write docs", "--after", "p-a")
        self.assertEqual(self.prompted(), "")
        self.assertIn("(waiting for p-a)", self.prompted(event="SessionStart", source="resume"))
        self.assertEqual(self.prompted(event="SessionStart", source="compact"), "")
        self.node("done")
        self.assertIn("write docs (ready: p-a is done)", self.prompted())
        self.assertEqual(self.prompted(), "")

    def test_the_stop_reads_the_node_again(self):
        self.env["PLANS_DIR"] = self.config
        self.node("live")
        self.declare("2", "--task", "write docs", "--after", "p-a")
        self.node("done")
        self.stop()
        self.node("live")
        self.assertIn("ready: p-a is done", self.prompted())

    def test_parked_and_gone_say_so(self):
        self.waiting()
        self.declare("1", "--wait", "a key")
        self.assertIn("write docs (thread 1, alpha, is parked)", self.prompted())
        self.declare("1", "alpha")  # it goes on: `told` is dropped
        self.assertEqual(self.prompted(), "")
        self.record(lambda entries: entries["1"].update(piece="other"))
        self.assertIn("write docs (thread 1, alpha, is gone)", self.prompted())
        self.declare("2", "--wait", "a key")
        self.assertEqual(self.prompted(), "")  # parked on the user

    def test_a_held_task_comes_back_with_its_reason(self):
        self.declare("2", "--task", "write docs", "--hold", "after lunch")
        self.assertEqual(self.prompted(), "")
        self.assertIn("(held: after lunch)", self.prompted(event="SessionStart",
                                                           source="resume"))
        self.assertEqual(self.prompted(), "")
        self.age()
        self.assertIn("(held: after lunch)", self.prompted())
        self.assertEqual(threads.due(threads.load(S)), [])

    def test_the_text_stays_short(self):
        for n in "234":
            self.stored(n, n * 80)
        text = self.prompted()
        self.assertLess(len(text), 400)
        for n in "234":
            self.assertIn("\n%s %s" % (n, n * 20), text)
        self.declare("5", "--task", "x" * 80, "--hold", "y" * 200)
        text = self.prompted(event="SessionStart", source="resume")
        self.assertLess(len(text), 400)
        self.assertIn("(held: yyy", text)
        for n in "2345":
            self.stored(n, "more")
        text = self.prompted()
        self.assertIn("4 ready. See `plaude-thread list`", text)
        self.assertLess(len(text), 400)

    def test_the_idle_reminder_is_unchanged(self):
        self.user("do it")
        self.declare("1", "alpha")
        self.stop(stop_hook_active=True)
        first = self.prompted()
        self.assertEqual(first, threads.nudge(threads.load(S), [1]))
        self.assertEqual(self.prompted(), first)


class QueueStop(QueueNotice):
    """The Stop sends a turn that leaves a due task unstarted back, once per task."""

    def blocked(self, *says, running=()):
        out = self.stop(*running)
        self.assertEqual(out.get("decision"), "block")
        self.assertLess(len(out["reason"]), 400)
        for text in says + (threads.RULE_POINTER,):
            self.assertIn(text, out["reason"])
        self.assertEqual(self.stop(*running, stop_hook_active=True), {})  # the second Stop
        self.user("something else")
        self.assertEqual(self.stop(*running), {})  # a later turn, the same task

    def passes(self, *running):
        self.assertEqual(self.stop(*running), {})

    def ready(self):
        """Thread 2's task waits for thread 1, which this turn closes."""
        self.user("do it")
        self.declare("1", "alpha")
        self.declare("2", "--task", "write docs", "--after", "1")
        self.declare("1", "--done")

    def test_blocked_for_a_finished_thread(self):
        self.ready()
        self.user("next")  # whichever thread the turn worked on
        self.blocked("2 write docs (ready: thread 1, alpha, finished)", "`plaude-thread 2`", "--close",
                     "--hold", "--wait")
        self.assertTrue(threads.load(S)["threads"]["1"]["free"])  # rung by the next Stop

    def test_blocked_for_a_parked_thread(self):
        self.user("do it")
        self.declare("1", "alpha")
        self.declare("2", "--task", "write docs", "--after", "1")
        self.declare("1", "--wait", "a key")
        self.blocked("2 write docs (thread 1, alpha, is parked)")

    def test_blocked_for_a_thread_that_is_gone(self):
        self.waiting()
        self.record(lambda entries: entries["1"].update(piece="other"))
        self.blocked("2 write docs (thread 1, alpha, is gone)", running=("w1",))

    def test_blocked_for_a_node_that_is_done(self):
        self.env["PLANS_DIR"] = self.config
        self.node("live")
        self.user("do it")
        self.declare("2", "--task", "write docs", "--after", "p-a")
        self.node("done")
        self.user("next")
        self.blocked("2 write docs (ready: p-a is done)")

    def test_blocked_for_a_plain_task_on_a_touched_thread_only(self):
        self.user("do it")
        self.stored("2", "write docs")
        self.user("something else")
        self.passes()
        self.declare("2", "beta")
        self.blocked("2 write docs (nothing runs there)")

    def test_idle_threads_and_due_tasks_share_one_block(self):
        self.ready()
        self.declare("3", "gamma")
        self.blocked("thread(s) 3 (gamma)", "2 write docs (ready", "`--done`")

    def test_every_way_to_pass(self):
        ways = {"started": lambda: (self.declare("2", "beta"), self.launch("w2")),
                "closed": lambda: self.declare("2", "--close", "write docs"),
                "held": lambda: self.declare("2", "--task", "write docs", "--hold", "later"),
                "parked": lambda: self.declare("2", "--wait", "a key"),
                "waits": lambda: (self.declare("4", "delta"), self.launch("w4"), self.declare(
                    "2", "--task", "write docs", "--after", "4"))}
        for name, way in ways.items():
            with self.subTest(name):
                if os.path.exists(threads.state_path(S)):
                    os.remove(threads.state_path(S))
                self.ready()
                way()
                self.passes(*{"started": ["w2"], "waits": ["w4"]}.get(name, []))

    def test_not_blocked_while_the_wait_is_open_or_its_thread_works(self):
        self.waiting()
        self.passes("w1")
        self.user("next")
        self.declare("2", "beta")
        self.shell("b1")
        self.declare("1", "--done")
        self.passes("b1")  # thread 1 is finished, but a shell runs on 2

    def test_due_again_is_sent_back_again(self):
        self.ready()
        self.blocked()
        self.declare("2", "--wait", "a key")
        self.declare("2", "beta")
        self.assertEqual(self.stop()["decision"], "block")

    def test_not_enforced_with_sound_off_or_nobody_there(self):
        self.ready()
        for more in ({"PLAUDE_NOTIFY_SOUND": "0"}, {"CLAUDE_CODE_SESSION_ATTENDED": "0"}):
            saved, self.env = self.env, dict(self.env, **more)
            self.assertEqual(self.stop(), {})
            self.env = saved
        self.assertNotIn("sent", str(threads.load(S)["threads"]["2"]))

    def test_the_block_stays_short(self):
        for label in ("x", "w" * 40):
            for tasks in range(1, 10):
                for idle in range(10 - tasks):
                    record = threads.sanitize({"threads": {str(n): {
                        "label": label, "state": "open", "queue": [str(n) * 80] if n <= tasks
                        else []} for n in range(1, tasks + idle + 1)}})
                    queued = threads.send_back(record, extra=range(1, 10))
                    self.assertEqual(len(queued), tasks)
                    text = threads.block_reason(record, threads.idle(record), queued)
                    self.assertLess(len(text), 400, (label, tasks, idle))
                    for n in range(1, tasks + idle + 1):
                        self.assertRegex(text, r"(?m)(^|[ ,]){}\b".format(n))

    def test_a_workflow_ended_by_its_notice_is_missed_by_no_stop(self):
        self.declare("1", "alpha")  # no user prompt in what the hook reads
        self.launch("w1")
        self.passes("w1")
        self.prompted(self.notice("w1"))
        self.user(self.notice("w1"))
        self.assertIn("thread(s) 1 (alpha)", self.stop().get("reason", ""))

    def test_a_shell_of_the_running_turn_runs_on_its_thread(self):
        self.user("do it")
        self.declare("2", "beta")
        self.stored("2", "write docs")
        self.shell("b1")
        self.assertEqual(self.prompted(), "")
        self.assertEqual(threads.load(S)["tasks"], {"b1": 2})
        self.passes("b1")
        self.assertIn("write docs (nothing runs there)", self.prompted(self.notice("b1")))

    def test_a_shell_that_was_stopped_does_not(self):
        self.user("do it")
        self.declare("2", "beta")
        self.stored("2", "write docs")
        self.shell("b1")
        self.stop_task("b1")
        self.assertIn("write docs (nothing runs there)", self.prompted())


for _name in [n for n in dir(QueueNotice) if n.startswith("test_")]:
    setattr(QueueStop, _name, None)  # the parent's own tests run there


class WorkflowName(Session):
    """The agent list shows a workflow by its script's meta.name: checked, never rewritten."""

    def test_a_named_script_keeps_its_name_and_a_bare_one_is_refused(self):
        self.user("do it")
        self.declare("2", "beta")
        good = SCRIPT.replace("'docs", "'%s-docs" % TWO)
        path = os.path.join(self.config, "wf.js")
        for n, extra in enumerate(({}, {"resumeFromRunId": "wf_1"})):
            for script, want in ((SCRIPT, None), (good, 2)):
                for form in ("script", "scriptPath"):
                    with open(path, "w", encoding="utf-8") as handle:
                        handle.write(script.replace("'implementer'", "'%s-implementer'" % TWO))
                    given = dict(extra, **{form: path if form == "scriptPath" else script})
                    task = "w%d%s" % (n, form)
                    got = self.launch(task, **given)
                    if want is None:
                        self.assertIn("Workflow refused", str(got))
                        continue
                    self.assertEqual(got, want)
                    self.stop_task(task)
                    updated = self.out.get("updatedInput", given)
                    self.assertIn("name: '%s-docs-check'" % TWO, updated.get("script", good))
                    self.assertEqual(updated.get("scriptPath"), given.get("scriptPath"))


if __name__ == "__main__":
    unittest.main()

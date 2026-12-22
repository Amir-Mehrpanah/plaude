"""Replays of whole turns through the hooks as Claude Code calls them (payload plus
transcript, in the entry shapes Claude Code 2.1.355 writes): which thread a launch belongs
to in a turn Claude Code opened itself, when the idle-thread reminder is due, and the
thread's glyph in a workflow's name."""
import datetime
import importlib.util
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

    def launch(self, task="w1", **tool_input):
        """A Workflow call; the thread it was recorded on, or the refusal's text."""
        tool = self.call("Workflow")
        call = {"tool_name": "Workflow", "tool_use_id": tool,
                "tool_input": tool_input or {"script": SCRIPT}}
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
        self.hook(NAMED, {"hook_event_name": "PostToolUse", "tool_name": "TaskStop",
                          "tool_use_id": tool, "tool_input": {"task_id": task},
                          "tool_response": {"message": "Successfully stopped task: " + task,
                                            "task_id": task, "task_type": "local_workflow"}})
        self.result(tool)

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
        self.assertEqual(self.launch("w3"), 1)

    def test_an_agents_hand_back_names_its_thread(self):
        self.two_threads()
        self.hook(NOTIFY, {"hook_event_name": "SubagentStop", "agent_id": "w1",
                           "background_tasks": [{"id": "w2", "status": "running"}]})
        self.user('Another Claude session sent a message:\n<agent-message from="w1">done',
                  isMeta=True)
        self.assertEqual(self.launch("w3"), 1)

    def test_a_declaration_in_the_turn_wins(self):
        self.two_threads()
        self.user(self.notice("w1"))
        self.declare("3", "gamma")
        self.assertEqual(self.launch("w3"), 3)

    def test_the_thread_survives_the_stop_hooks_send_back(self):
        self.two_threads()
        self.user(self.notice("w1"))
        self.assertEqual(self.stop("w2")["decision"], "block")
        self.assertEqual(self.launch("w3"), 1)

    def test_an_unknown_task_falls_back_to_the_latest_declaration(self):
        self.two_threads()
        self.stop_task("w2")
        self.user("# Autonomous loop tick", isMeta=True)
        self.assertEqual(self.launch("w3"), 2)

    def test_an_unconsumed_older_declaration_is_no_declaration_of_this_turn(self):
        # interrupted before its Stop: the declaration of 2 is still in the record
        self.two_threads()
        self.user("# Autonomous loop tick", isMeta=True)
        self.declare("2", "beta")
        self.user("[Request interrupted by user]")
        self.user(self.notice("w1"))
        self.assertEqual(self.launch("w3"), 1)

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
        got = self.launch("w3")  # thread 2, where w2 still runs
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


class WorkflowGlyph(Session):
    """The agent list shows a workflow by its script's meta.name: the hook leads it with
    the thread's glyph."""

    def setUp(self):
        super().setUp()
        self.user("do it")
        self.declare("2", "beta")

    def named(self, script, task="w1"):
        self.assertEqual(self.launch(task, script=script), 2)
        self.stop_task(task)
        return self.out["updatedInput"]["script"]

    def test_the_glyph_leads_the_name(self):
        self.assertEqual(self.named(SCRIPT), SCRIPT.replace("'docs", "'%s-docs" % TWO))

    def test_braille_while_muted(self):
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertIn("name: '\u2803-docs-check'", self.named(SCRIPT))

    def test_a_glyph_already_there_is_replaced(self):
        for n, old in enumerate(("\u266b\u266a-", "\u2807-", TWO + "-", "\\u266b\\u266A-", "\\u2807-")):
            script = SCRIPT.replace("'docs", "'" + old + "docs")
            self.assertIn("name: '%s-docs-check'" % TWO, self.named(script, "w%d" % n), old)

    def test_only_the_name_of_meta_changes(self):
        head = "// name: 'c'\nexport const meta = { phases: [{ title: 'T', name: 'p' }], "
        tail = " }\nconst x = { name: 'y' }\nawait agent('x', { agentType: 'implementer' })\n"
        for n, (key, quote) in enumerate((("name", '"'), ("'name'", "'"), ("name", "`"))):
            got = self.named(head + key + ": " + quote + "docs" + quote + tail, "w%d" % n)
            self.assertEqual(got, head + key + ": " + quote + TWO + "-docs" + quote + tail)
        for n, value in enumerate(("title", "`a${1}`", "'a' + 'b'")):  # Claude Code's to refuse
            script = head + "name: " + value + tail
            self.launch("v%d" % n, script=script)
            self.assertNotIn(TWO, json.dumps(self.out["updatedInput"]["script"], ensure_ascii=False))
            self.stop_task("v%d" % n)

    def test_a_script_path_runs_inline_under_the_glyph(self):
        path = os.path.join(self.config, "wf.js")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(SCRIPT.replace("'implementer'", "plaudeType('implementer')"))
        self.assertIn("plaudeType", str(self.launch(scriptPath=path)))  # no helper: as before
        spec = importlib.util.spec_from_file_location("agent_named", NAMED)
        named = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(named)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(named.PLAUDE_TYPE_HELPER)
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
        self.assertEqual(self.launch(scriptPath=path, resumeFromRunId="wf_1"), 2)
        updated = self.out["updatedInput"]
        self.assertNotIn("scriptPath", updated)
        self.assertEqual(updated["script"], source.replace("'docs", "'%s-docs" % TWO))
        self.assertEqual(updated["resumeFromRunId"], "wf_1")

    def test_a_saved_name_and_a_bare_resume_stay(self):
        os.makedirs(os.path.join(self.config, "workflows"))
        shutil.copy(os.path.join(ROOT, "workflows", "plaude-step-loop.js"),
                    os.path.join(self.config, "workflows"))
        for n, given in enumerate(({"name": "plaude-step-loop"}, {"resumeFromRunId": "wf_1"})):
            self.assertEqual(self.launch("w%d" % n, **given), 2)
            self.stop_task("w%d" % n)
            updated = self.out["updatedInput"]
            self.assertEqual({k: v for k, v in updated.items() if k != "args"}, given)


if __name__ == "__main__":
    unittest.main()

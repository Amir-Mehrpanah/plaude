"""One session's queued task through the hook commands an install writes (every row of
hooks/hooktable.py that Claude Code would run for the event, side by side as it does) and the
real bin/plaude-thread: the prompt names the task when its wait is over, the Stop sends the
turn back once, and the launch takes it out of the queue."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

import test_thread_turns as turns

sys.path.insert(0, os.path.join(turns.ROOT, "hooks"))
import hooktable  # noqa: E402
import threads  # noqa: E402

TASK = "write the docs"
SET_DONE = ("import sys; p = sys.argv[1]; t = open(p).read(); "
            "open(p, 'w').write(t.replace('status: live', 'status: done'))")


class QueueEndToEnd(turns.Session):

    def setUp(self):
        turns.Session.setUp(self)
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        self.plans = os.path.join(home, "plans", "demo")
        os.makedirs(self.plans)
        wrapper = os.path.join(home, ".local", "bin", "plaude-python")
        os.makedirs(os.path.dirname(wrapper))
        with open(wrapper, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nexec '{}' \"$@\"\n".format(sys.executable))
        os.chmod(wrapper, 0o755)
        self.env.update(HOME=home, PLANS_DIR=self.plans, PLAUDE_NOTIFY_MIN_SECONDS="0",
                        PLAUDE_AUTOSYNC="0")
        self.table = hooktable.settings_hooks(turns.ROOT)

    def hook(self, script, payload):
        """Every installed command for the event; the answer of the one that has one.
        `script` is the parent's, not used: the table decides what runs."""
        payload = dict(payload, session_id=turns.S, transcript_path=self.path, cwd="/x/demo")
        started = []
        for group in self.table[payload["hook_event_name"]]:
            if re.fullmatch(group.get("matcher") or ".*", payload.get("tool_name", "")):
                started += [subprocess.Popen(["sh", "-c", item["command"]], env=self.env,
                                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.PIPE) for item in group["hooks"]]
        self.assertTrue(started, payload["hook_event_name"])
        answers = []
        for p in started:
            out, err = p.communicate(json.dumps(payload).encode(), timeout=20)
            self.assertEqual((p.returncode, err), (0, b""), p.args)
            if out.strip():
                answers.append(json.loads(out))
        self.assertLessEqual(len(answers), 1, answers)
        return answers[0].get("hookSpecificOutput", answers[0]) if answers else {}

    def thread(self, *args):
        """`plaude-thread args` as a Bash call of the turn; what it printed."""
        tool = self.call("Bash")
        out = subprocess.run([turns.THREAD] + list(args), env=self.env, check=True,
                             stdout=subprocess.PIPE, universal_newlines=True).stdout
        self.result(tool)
        return out

    def queue(self):
        return threads.load(turns.S)["threads"]["2"].get("queue", [])

    def rung(self):
        """The threads the last Stop rang."""
        with open(os.path.join(self.config, "plaude-logs", "notify.jsonl")) as handle:
            return [e for e in map(json.loads, handle) if e["event"] == "Stop"][-1]["threads"]

    def waiting(self, after="5"):
        """Thread 5 runs w5; thread 2's task waits for `after`; the turn ends."""
        self.user("do both")
        self.thread("5", "parser")
        self.assertEqual(self.launch("w5"), 5)
        self.thread("2", "docs", "--task", TASK, "--after", after)
        self.assertEqual(self.stop("w5"), {})
        self.assertIn("(waiting for ", self.thread("list"))

    def ended(self, task="w5"):
        """The task's notice opens a turn; what the prompt hooks add to it."""
        text = self.notice(task)
        said = self.prompted(text)
        self.user(text)
        return said

    def starts(self, why, said, rings, *running):
        """`said` names the task; the Stop is blocked once and names it; a launch on its
        thread starts it; the next Stop passes and rings `rings`."""
        line = "2 {} ({})".format(TASK, why)
        self.assertIn(line, said)
        out = self.stop(*running)
        self.assertEqual(out.get("decision"), "block")
        self.assertIn(line, out["reason"])
        self.assertEqual(self.queue(), [TASK])
        self.thread("2", "docs")
        self.assertEqual(self.launch("w2"), 2)
        self.assertEqual(self.queue(), [])
        self.assertEqual(self.stop("w2", *running, stop_hook_active=True), {})
        self.assertEqual(self.rung(), rings)
        self.assertNotIn(TASK, self.thread("list"))

    def test_a_workflows_end_starts_the_task(self):
        self.waiting()
        self.user("go on")
        self.assertNotIn("ready:", self.thread("5", "--done"))  # w5 still runs
        self.assertEqual(self.stop("w5"), {})
        self.assertEqual(self.rung(), [])
        self.starts("ready: thread 5, parser, finished", self.ended(), [5])

    def test_blocked_once_only(self):
        self.waiting()
        self.thread("5", "--done")
        self.ended()
        self.assertEqual(self.stop().get("decision"), "block")
        self.assertEqual(self.stop(stop_hook_active=True), {})
        self.user("something else")
        self.assertEqual(self.stop(), {})
        self.assertEqual(self.queue(), [TASK])

    def test_a_plan_node_set_done_by_another_process(self):
        node = os.path.join(self.plans, "00-demo-parser.md")
        with open(node, "w", encoding="utf-8") as handle:
            handle.write("---\nplan: 00-demo-parser\nstatus: live\n---\n")
        self.waiting("00-demo-parser")
        self.assertEqual(self.prompted("hi"), "")
        subprocess.run([sys.executable, "-c", SET_DONE, node], check=True)
        said = self.prompted("next")
        self.user("next")
        self.starts("ready: 00-demo-parser is done", said, [], "w5")

    def test_the_other_thread_is_parked(self):
        self.waiting()
        self.assertNotIn(TASK, self.ended())  # 5 is open: it may have a next step
        self.thread("5", "--wait", "a key")
        said = self.prompted("next")
        self.user("next")
        self.starts("thread 5, parser, is parked", said, [])

    def test_the_number_is_reused(self):
        self.waiting()
        self.ended()
        self.thread("5", "lexer")  # another piece of work, the first never finished
        self.assertEqual(self.launch("w6"), 5)
        said = self.prompted("next")
        self.user("next")
        self.starts("thread 5, parser, is gone", said, [], "w6")

    def test_the_number_is_reused_after_its_ring(self):
        self.waiting()
        self.thread("5", "--done")
        said = self.ended()
        self.assertEqual(self.stop().get("decision"), "block")
        self.assertEqual(self.stop(stop_hook_active=True), {})
        self.assertEqual(self.rung(), [5])
        self.user("next")
        self.thread("5", "lexer")
        self.assertEqual(self.launch("w6"), 5)
        self.assertIn("(ready: thread 5, parser, finished)", self.thread("list"))
        self.assertIn(TASK, said)
        self.thread("2", "docs")
        self.assertEqual(self.launch("w2"), 2)
        self.assertEqual(self.queue(), [])
        self.assertEqual(self.stop("w2", "w6"), {})

    def test_a_held_task_passes_the_stop(self):
        self.user("later")
        self.thread("2", "docs", "--task", TASK, "--hold", "after the release")
        self.assertEqual(self.stop(), {})
        self.assertIn("(held: after the release)", self.thread("list"))
        self.assertEqual(self.queue(), [TASK])


if __name__ == "__main__":
    unittest.main()

"""The per-thread view (hooks/threadview.py) and the declaration trail it reads
(hooks/threads.py `trail`): main-chat turns tagged to threads, each thread's agents."""
import datetime
import json
import os
import shutil
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

import hermetic  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "hooks"))
import threads  # noqa: E402
import threadchat  # noqa: E402
import threadview  # noqa: E402

SESSION = "sess-1"
T0 = 1_700_000_000.0


def stamp(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def prompt(uuid, t, text="do the thing"):
    return {"type": "user", "uuid": uuid, "timestamp": stamp(t),
            "message": {"role": "user", "content": text}}


def reply(uuid, t):
    return {"type": "assistant", "uuid": uuid, "timestamp": stamp(t),
            "message": {"role": "assistant", "content": [{"type": "text", "text": "ok"}]}}


def tool_result(uuid, t):
    return {"type": "user", "uuid": uuid, "timestamp": stamp(t),
            "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "tu", "content": "3"}]}}


def handback(uuid, t, task, marker=None):
    """A peer hand-back as Claude Code writes it: a meta user entry from another
    session (generic text)."""
    e = {"type": "user", "uuid": uuid, "timestamp": stamp(t) if t is not None else "garbage",
         "isMeta": True, "turnOrigin": "peer",
         "origin": {"kind": "peer", "from": task, "senderTaskId": task, "body": "report"},
         "message": {"role": "user", "content": "Another Claude session sent a message:\n"
                     '<agent-message from="{}">report</agent-message>'.format(task)}}
    if marker is not None:
        e.update(turnPromptId=uuid, turnPosition={"promptIndex": 1, "turnIndex": marker})
    return e


def launch(uuid, t, task):
    """An async Agent call's tool result as Claude Code writes it (generic text)."""
    return {"type": "user", "uuid": uuid, "timestamp": stamp(t),
            "toolUseResult": {"isAsync": True, "status": "async_launched", "agentId": task,
                              "description": "a job"},
            "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "tu-" + task, "content": [
                    {"type": "text", "text": "Async agent launched successfully.\n"
                     "agentId: {} (internal ID)".format(task)}]}]}}


def notification(uuid, t, task):
    return prompt(uuid, t, "<task-notification>\n<task-id>{}</task-id>\n"
                  "<status>completed</status>\n<summary>a job finished</summary>\n"
                  "</task-notification>".format(task))


def marked(entry, index):
    """A human prompt with Claude Code's turn markers."""
    entry = dict(entry, turnOrigin="human", origin={"kind": "human"},
                 turnPromptId=entry["uuid"], turnPosition={"promptIndex": index, "turnIndex": index})
    return entry


def system(t, subtype="turn_duration"):
    return {"type": "system", "subtype": subtype, "uuid": "sys" + str(t), "timestamp": stamp(t)}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.saved = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = self.tmp
        self.addCleanup(self.restore)
        self.proj = os.path.join(self.tmp, "projects", "-some-project")
        os.makedirs(self.proj)
        self.main = os.path.join(self.proj, SESSION + ".jsonl")

    def restore(self):
        if self.saved is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = self.saved

    def write(self, entries):
        with open(self.main, "w", encoding="utf-8") as handle:
            for e in entries:
                handle.write(json.dumps(e) + "\n")

    def declare(self, n, at, label=""):
        threads.declare(SESSION, n, label, now=at, since=at - 1)

    def stop(self):
        """A turn's Stop: its declarations are consumed, the trail stays."""
        with threads.locked(SESSION):
            data = threads.load(SESSION)
            threads.consume(data)
            threads.save(SESSION, data)


class Trail(Base):
    def test_declarations_persist_across_stops(self):
        self.declare(1, T0 + 1)
        self.stop()
        self.declare(2, T0 + 5)
        data = threads.load(SESSION)
        self.assertEqual(data["decls"], [[2, T0 + 5]])
        self.assertEqual(data["trail"], [[1, T0 + 1], [2, T0 + 5]])

    def test_trail_is_capped(self):
        for i in range(threads.MAX_TRAIL + 5):
            self.declare(1 + i % 3, T0 + i)
        trail = threads.load(SESSION)["trail"]
        self.assertEqual(len(trail), threads.MAX_TRAIL)
        self.assertEqual(trail[-1][1], T0 + threads.MAX_TRAIL + 4)

    def test_bad_trail_degrades_to_empty(self):
        self.assertEqual(threads.trail("x"), [])
        self.assertEqual(threads.trail([[0, 1.0], [3, "t"], [True, 1.0], [2, 4.0], [5]]),
                         [[2, 4.0]])


class Tagging(Base):
    def test_turns_follow_their_latest_declaration(self):
        self.write([prompt("p1", T0), reply("a1", T0 + 2),
                    prompt("p2", T0 + 10), reply("a2", T0 + 12),
                    prompt("p3", T0 + 20), reply("a3", T0 + 21),
                    prompt("p4", T0 + 30)])
        self.declare(1, T0 + 1, "docs")
        self.stop()
        self.declare(2, T0 + 11, "tests")
        self.stop()
        self.declare(1, T0 + 31)
        out = threadview.view(SESSION)
        self.assertEqual(out["transcript"], self.main)
        self.assertEqual([(t["uuid"], t["thread"]) for t in out["turns"]],
                         [("p1", 1), ("p2", 2), ("p3", None), ("p4", 1)])
        self.assertEqual(out["threads"]["1"]["turns"], ["p1", "p4"])
        self.assertEqual(out["threads"]["1"]["label"], "docs")
        self.assertEqual(out["threads"]["2"]["turns"], ["p2"])

    def test_switch_mid_turn_goes_to_the_later_thread(self):
        self.write([prompt("p1", T0), reply("a1", T0 + 2), tool_result("r1", T0 + 3),
                    reply("a2", T0 + 5), prompt("p2", T0 + 10)])
        self.declare(1, T0 + 1)
        self.declare(3, T0 + 4)
        out = threadview.view(SESSION)
        self.assertEqual([t["thread"] for t in out["turns"]], [3, None])
        self.assertEqual(out["threads"]["3"]["turns"], ["p1"])
        self.assertEqual(out["threads"]["1"]["turns"], [])
        self.assertEqual(len(out["turns"]), 2)  # tab 0 keeps every turn

    def test_notification_opens_its_own_turn(self):
        note = prompt("n1", T0 + 10, "<task-notification>agent done</task-notification>")
        self.write([prompt("p1", T0), note, reply("a", T0 + 12)])
        self.declare(1, T0 + 1)
        self.declare(2, T0 + 11)
        out = threadview.view(SESSION)
        self.assertEqual([(t["uuid"], t["kind"], t["thread"]) for t in out["turns"]],
                         [("p1", "prompt", 1), ("n1", "notification", 2)])

    def own(self, task_id, n):
        with threads.locked(SESSION):
            data = threads.load(SESSION)
            data["owners"][task_id] = n
            threads.save(SESSION, data)

    def launched(self, task_id, n, at):
        """The launch hook's record: the task joins thread n's work (agent-named.py)."""
        with threads.locked(SESSION):
            data = threads.load(SESSION)
            threads.attribute(data, [(task_id, at)], n)
            threads.save(SESSION, data)

    def test_undeclared_notification_goes_to_the_task_owner(self):
        note = prompt("n1", T0 + 10, "<task-notification>\n<task-id>ag7</task-id>\n"
                      "<status>completed</status></task-notification>")
        other = prompt("n2", T0 + 20, "<task-notification><task-id>zz</task-id></task-notification>")
        self.write([prompt("p1", T0), note, reply("a", T0 + 12), other])
        self.declare(1, T0 + 1)
        self.own("ag7", 4)
        out = threadview.view(SESSION)
        self.assertEqual([(t["uuid"], t["thread"]) for t in out["turns"]],
                         [("p1", 1), ("n1", 4), ("n2", None)])
        self.assertEqual(out["threads"]["4"]["turns"], ["n1"])

    def test_task_owner_beats_a_declaration_in_the_notification_turn(self):
        # answering the notification, the main chat moves on to thread 2's work
        note = prompt("n1", T0 + 10, "<task-notification><task-id>ag7</task-id></task-notification>")
        self.write([prompt("p1", T0), note])
        self.own("ag7", 4)
        self.declare(2, T0 + 11)
        out = threadview.view(SESSION)
        self.assertEqual([t["thread"] for t in out["turns"]], [None, 4])
        self.assertEqual(out["threads"]["4"]["turns"], ["n1"])
        self.assertEqual(out["threads"]["2"]["turns"], [])

    def test_unowned_notification_follows_its_declaration(self):
        self.write([prompt("p1", T0), notification("n1", T0 + 10, "elsewhere")])
        self.declare(2, T0 + 11)
        self.assertEqual([t["thread"] for t in threadview.view(SESSION)["turns"]], [None, 2])

    def test_launch_turn_goes_to_the_thread_it_launched_for(self):
        # the prompt declared 3 and launched for it; a later declaration of 9 in the
        # same turn (a side errand) does not take the turn away
        self.write([prompt("p1", T0), reply("a1", T0 + 2), launch("l1", T0 + 3, "agentL"),
                    reply("a2", T0 + 5), prompt("p2", T0 + 10)])
        self.declare(3, T0 + 1, "build")
        self.launched("agentL", 3, T0 + 3)
        self.declare(9, T0 + 4, "errand")
        out = threadview.view(SESSION)
        self.assertEqual([(t["uuid"], t["thread"]) for t in out["turns"]], [("p1", 3), ("p2", None)])
        self.assertEqual(out["threads"]["3"]["turns"], ["p1"])
        self.assertEqual(out["threads"]["9"]["turns"], [])

    def test_sidechain_launch_does_not_tag_the_turn(self):
        side = dict(launch("l1", T0 + 3, "agentL"), isSidechain=True)
        self.write([prompt("p1", T0), side])
        self.own("agentL", 3)
        self.declare(5, T0 + 4)
        self.assertEqual([t["thread"] for t in threadview.view(SESSION)["turns"]], [5])

    def test_harness_and_sidechain_entries_do_not_open_turns(self):
        side = dict(prompt("s1", T0 + 3), isSidechain=True)
        hook = prompt("h1", T0 + 4, "<system-reminder>x</system-reminder>")
        self.write([prompt("p1", T0), side, hook, tool_result("r", T0 + 5)])
        self.declare(2, T0 + 6)
        self.assertEqual([(t["uuid"], t["thread"]) for t in threadview.view(SESSION)["turns"]],
                         [("p1", 2)])


class Handbacks(Base):
    def own(self, task_id, n):
        with threads.locked(SESSION):
            data = threads.load(SESSION)
            data["owners"][task_id] = n
            threads.save(SESSION, data)

    def test_handback_opens_a_turn_tagged_to_its_sender(self):
        self.write([prompt("p1", T0), reply("a1", T0 + 1), system(T0 + 2),
                    handback("h1", T0 + 10, "agentA"), reply("a2", T0 + 11), system(T0 + 12)])
        self.declare(1, T0 + 0.5)
        self.own("agentA", 3)
        out = threadview.view(SESSION)
        self.assertEqual([(t["uuid"], t["kind"], t["thread"]) for t in out["turns"]],
                         [("p1", "prompt", 1), ("h1", "handback", 3)])

    def test_handback_from_another_threads_agent_keeps_its_owner(self):
        # a thread-4 agent hands back while the main chat is busy on thread 9: the
        # hand-back turn, and the thread-9 declaration made while answering it, stay
        # with thread 4 (tab 9 must not show it)
        self.write([prompt("p1", T0), reply("a1", T0 + 1),
                    handback("h1", T0 + 10, "agentA", marker=2), reply("a2", T0 + 11)])
        self.declare(9, T0 + 0.5, "errand")
        self.own("agentA", 4)
        self.declare(9, T0 + 10.5)
        out = threadview.view(SESSION)
        self.assertEqual([(t["uuid"], t["thread"]) for t in out["turns"]], [("p1", 9), ("h1", 4)])
        self.assertEqual(out["threads"]["9"]["turns"], ["p1"])
        self.assertEqual(out["threads"]["4"]["turns"], ["h1"])

    def test_handback_from_an_unknown_sender_follows_its_declaration(self):
        self.write([prompt("p1", T0), handback("h1", T0 + 10, "stranger")])
        self.declare(6, T0 + 11)
        self.assertEqual([t["thread"] for t in threadview.view(SESSION)["turns"]], [None, 6])

    def test_declaration_in_a_handback_turn_does_not_retag_the_prompt(self):
        self.write([prompt("p1", T0), handback("h1", T0 + 10, "agentA")])
        self.declare(1, T0 + 1)
        self.declare(2, T0 + 11)
        self.assertEqual([t["thread"] for t in threadview.view(SESSION)["turns"]], [1, 2])

    def test_markers_decide_the_boundaries(self):
        # with markers, an unmarked notification (it ran no turn) folds into the turn
        note = prompt("n1", T0 + 15, "<task-notification><task-id>agentA</task-id></task-notification>")
        self.write([marked(prompt("p1", T0), 1), reply("a", T0 + 1),
                    handback("h1", T0 + 10, "agentA", marker=2), note,
                    marked(prompt("p2", T0 + 20), 3)])
        self.own("agentA", 2)
        out = threadview.view(SESSION)
        self.assertEqual([(t["uuid"], t["kind"], t["thread"]) for t in out["turns"]],
                         [("p1", "prompt", None), ("h1", "handback", 2), ("p2", "prompt", None)])

    def test_unmarked_turns_before_the_first_marker_use_the_fallback(self):
        note = prompt("n1", T0 + 25, "<task-notification><task-id>agentA</task-id></task-notification>")
        self.write([prompt("p0", T0), handback("h0", T0 + 5, "agentA"), reply("a", T0 + 6),
                    marked(prompt("p1", T0 + 20), 1), note,
                    handback("h1", T0 + 30, "agentA", marker=2)])
        self.own("agentA", 2)
        out = threadview.view(SESSION)
        self.assertEqual([(t["uuid"], t["thread"]) for t in out["turns"]],
                         [("p0", None), ("h0", 2), ("p1", None), ("h1", 2)])

    def test_from_attribute_when_origin_lacks_the_task(self):
        e = handback("h1", T0 + 10, "agentB")
        e["origin"] = {"kind": "peer"}
        self.write([prompt("p1", T0), e])
        self.own("agentB", 5)
        self.assertEqual([t["thread"] for t in threadview.view(SESSION)["turns"]], [None, 5])

    def test_unparseable_opener_time_stays_its_own_turn(self):
        self.write([prompt("p1", T0), reply("a1", T0 + 1),
                    handback("h1", None, "agentA"), reply("a2", T0 + 12)])
        self.declare(1, T0 + 0.5)
        self.declare(4, T0 + 12.5)
        self.own("agentA", 3)
        out = threadview.view(SESSION)
        self.assertEqual([(t["uuid"], t["at"], t["thread"]) for t in out["turns"]],
                         [("p1", T0, 1), ("h1", T0 + 12, 3)])

    def test_unparseable_unowned_handback_takes_its_declaration(self):
        self.write([prompt("p1", T0), reply("a1", T0 + 1),
                    handback("h1", None, "stranger"), reply("a2", T0 + 12)])
        self.declare(1, T0 + 0.5)
        self.declare(4, T0 + 12.5)
        self.assertEqual([t["thread"] for t in threadview.view(SESSION)["turns"]], [1, 4])


class Agents(Base):
    def test_running_and_finished_agents_listed_with_transcripts(self):
        sub = os.path.join(self.proj, SESSION, "subagents")
        os.makedirs(sub)
        open(os.path.join(sub, "agent-a1.jsonl"), "w").close()
        self.write([prompt("p1", T0)])
        self.declare(1, T0 + 1)
        with threads.locked(SESSION):
            data = threads.load(SESSION)
            threads.attribute(data, [("a1", T0 + 2), ("a2", T0 + 3), ("sh1", T0 + 4)], 1)
            data["names"]["a1"] = "x-implementer"
            data["roles"]["a1"] = "implementer"
            threads.finish(data, ended=["a1"])
            threads.save(SESSION, data)
        got = threadview.view(SESSION)["threads"]["1"]["agents"]
        self.assertEqual([(a["id"], a["running"]) for a in got],
                         [("a1", False), ("a2", True), ("sh1", True)])
        self.assertEqual(got[0]["role"], "implementer")
        self.assertEqual(got[0]["transcript"], os.path.join(sub, "agent-a1.jsonl"))
        self.assertIsNone(got[1]["transcript"])


class Reuse(Base):
    def test_freed_number_declared_again_shows_only_the_new_topic(self):
        self.write([prompt("p1", T0), reply("a1", T0 + 2),
                    prompt("p2", T0 + 100), reply("a2", T0 + 102)])
        self.declare(1, T0 + 1, "old topic")
        with threads.locked(SESSION):
            data = threads.load(SESSION)
            threads.attribute(data, [("old1", T0 + 2)], 1)
            threads.consume(data)
            threads.played(data, 1, now=T0 + 50)
            threads.finish(data, ended=["old1"])
            threads.save(SESSION, data)
        self.assertTrue(threads.load(SESSION)["threads"]["1"].get("free"))
        threads.declare(SESSION, None, "new topic", now=T0 + 101, since=T0 + 100)
        got = threadview.view(SESSION)
        self.assertEqual([(t["uuid"], t["thread"]) for t in got["turns"]],
                         [("p1", None), ("p2", 1)])
        one = got["threads"]["1"]
        self.assertEqual(one["label"], "new topic")
        self.assertEqual(one["opened"], T0 + 101)
        self.assertEqual(one["turns"], ["p2"])
        self.assertEqual(one["agents"], [])

    def test_old_topics_launch_and_handback_stay_off_the_new_topic(self):
        # thread 1's old topic launched old1, which hands back after 1 was freed and
        # declared again: neither turn belongs to the new topic
        self.write([prompt("p1", T0), launch("l1", T0 + 2, "old1"), reply("a1", T0 + 3),
                    prompt("p2", T0 + 100), reply("a2", T0 + 102),
                    handback("h1", T0 + 110, "old1"), reply("a3", T0 + 111)])
        self.declare(1, T0 + 1, "old topic")
        with threads.locked(SESSION):
            data = threads.load(SESSION)
            threads.attribute(data, [("old1", T0 + 2)], 1)
            threads.consume(data)
            threads.played(data, 1, now=T0 + 50)
            threads.finish(data, ended=["old1"])
            threads.save(SESSION, data)
        threads.declare(SESSION, None, "new topic", now=T0 + 101, since=T0 + 100)
        got = threadview.view(SESSION)
        self.assertEqual([(t["uuid"], t["thread"]) for t in got["turns"]],
                         [("p1", None), ("p2", 1), ("h1", None)])
        self.assertEqual(got["threads"]["1"]["turns"], ["p2"])


class Missing(Base):
    def test_no_record_no_transcript(self):
        out = threadview.view("nobody")
        self.assertEqual(out, {"session": "nobody", "transcript": None, "turns": [],
                               "threads": {}})

    def test_old_record_without_trail_tags_nothing(self):
        self.write([prompt("p1", T0), prompt("p2", T0 + 10)])
        path = threads.state_path(SESSION)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            json.dump({"threads": {"1": {"label": "old", "last": T0}},
                       "decls": [[1, T0 + 1]], "owners": {"a9": 1}}, handle)
        out = threadview.view(SESSION)
        self.assertEqual([t["thread"] for t in out["turns"]], [None, None])
        self.assertEqual(out["threads"]["1"]["turns"], [])
        self.assertEqual([a["id"] for a in out["threads"]["1"]["agents"]], ["a9"])

    def test_corrupt_record_and_lines(self):
        with open(self.main, "w") as handle:
            handle.write("not json\n" + json.dumps(prompt("p1", T0)) + "\n[1]\n")
        path = threads.state_path(SESSION)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write("{broken")
        out = threadview.view(SESSION)
        self.assertEqual([t["uuid"] for t in out["turns"]], ["p1"])
        self.assertEqual(out["threads"], {})


class Chats(Base):
    """hooks/threadchat.py: which chats a row is in, and the agents' messages under it."""

    def model(self, *entries, typed=None):
        self.write(entries)
        return threadchat.model(SESSION, self.main, typed)

    def note(self, uuid, t, parent, n):
        return {"type": "attachment", "uuid": uuid, "parentUuid": parent, "timestamp": stamp(t),
                "attachment": {"type": "hook_additional_context", "content": [
                    "[plaude] The user typed this in the chat of thread {} (\"x\"); hint".format(n)]}}

    def test_a_waiting_threads_question(self):
        threads.declare(SESSION, 1, "docs", now=T0 + 1, mark=threads.WAIT, reason="which file?")
        threads.declare(SESSION, 2, "tests", now=T0 + 11, mark=threads.WAIT)
        # the reply that asks, written after --wait ran, is in the thread's chat
        got = self.model(prompt("p1", T0), reply("a1", T0 + 2), prompt("p2", T0 + 10))
        self.assertEqual(got["waiting"], {"1": "which file?", "2": ""})
        self.assertEqual((got["rows"]["a1"], got["foot"]["1"]), ([1], "a1"))
        threads.declare(SESSION, 1, now=T0 + 20)  # worked on again
        self.assertEqual(self.model()["waiting"], {"2": ""})

    def test_rows_follow_the_declaration(self):
        self.declare(1, T0 + 1, "docs")
        got = self.model(prompt("p1", T0), reply("a1", T0 + 2), prompt("p2", T0 + 10))
        self.assertEqual([got["rows"][r] for r in ("p1", "a1", "p2")], [[1], [1], []])
        self.assertEqual((got["last"], got["current"], got["foot"]), ("p2", [], {"1": "a1"}))

    def test_a_typed_message_stays_where_it_was_typed(self):
        # typed in thread 1's chat, and Claude declares thread 2 for it: in both chats
        self.declare(2, T0 + 2, "tests")
        got = self.model(prompt("p1", T0), self.note("n1", T0, "p1", 1), reply("a1", T0 + 3))
        self.assertEqual((got["rows"]["p1"], got["rows"]["a1"], got["current"]),
                         ([2, 1], [2, 1], [2, 1]))

    def test_what_claude_code_adds_to_a_message_does_not_hide_its_thread(self):
        def added(uuid, parent, kind):
            return {"type": "attachment", "uuid": uuid, "parentUuid": parent, "timestamp": stamp(T0),
                    "attachment": {"type": kind}}
        source = dict(prompt("i1", T0, "[Image: source: x]"), isMeta=True, parentUuid="p1")
        got = self.model(prompt("p1", T0), source, added("f1", "i1", "file"),
                         added("h1", "f1", "hook_success"), self.note("n1", T0, "h1", 1),
                         reply("a1", T0 + 1), added("q1", "a1", "queued_command"),
                         added("f2", "q1", "file"), self.note("n2", T0, "f2", 2), prompt("p2", T0 + 9))
        self.assertEqual([got["rows"][r] for r in ("p1", "a1", "p2")], [[1], [1], []])
        self.assertEqual(threadchat.marks(threadchat.read(self.main)), {"p1": 1, "q1": 2})

    def test_a_row_id_leaves_out_the_block_number(self):
        # after a message of several blocks Claude Code's row ids end in the block's number
        self.declare(1, T0 + 1, "docs")
        got = self.model(prompt("39f7b37f-3110-41ce-9f4a-021489ee586e", T0))
        self.assertEqual((got["rows"]["39f7b37f-3110-41ce-9f4a"], got["foot"]),
                         ([1], {"1": "39f7b37f-3110-41ce-9f4a"}))

    def test_the_mods_mark_counts_for_its_own_row_alone(self):
        got = self.model(prompt("p1", T0, "go on"), prompt("p2", T0 + 10, "go on"),
                         prompt("p3", T0 + 20, "go on"), typed={"p1": 1, "p2": 2, "p3": 0})
        self.assertEqual([got["rows"][r] for r in ("p1", "p2", "p3")], [[1], [2], []])

    def test_a_message_queued_in_a_busy_turn(self):
        self.declare(2, T0 + 1, "tests")
        queued = {"type": "attachment", "uuid": "q1", "timestamp": stamp(T0 + 3),
                  "attachment": {"type": "queued_command", "prompt": "also this"}}
        got = self.model(prompt("p1", T0), reply("a1", T0 + 2), queued,
                         self.note("n1", T0 + 3, "q1", 1), reply("a2", T0 + 4))
        self.assertEqual([got["rows"][r] for r in ("p1", "a1", "q1", "a2")],
                         [[2], [2], [2, 1], [2, 1]])

    def mark(self, uuid, t, parent, row, n):
        return {"type": "system", "subtype": "informational", "content": "", "uuid": uuid,
                "parentUuid": parent, "timestamp": stamp(t), "pluginRow": {
                    "plugin": "thread-chat", "name": "thread-chat.typed", "data": {"row": row, "thread": n}}}

    def test_a_command_and_its_reply_stay_where_they_were_typed(self):
        # a command for Claude opens a turn; its mark comes rows later
        got = self.model(marked(prompt("p1", T0, "<command-message>foo</command-message>"), 1),
                         reply("a1", T0 + 1), self.mark("m1", T0, "a1", "p1", 1),
                         marked(prompt("p2", T0 + 10), 2))
        self.assertEqual([got["rows"][r] for r in ("p1", "a1", "p2")], [[1], [1], []])

    def test_a_local_commands_output_is_where_it_was_typed_alone(self):
        self.declare(2, T0 + 1, "tests")

        def local(uuid, parent, text):
            return {"type": "system", "subtype": "local_command", "uuid": uuid, "parentUuid": parent,
                    "timestamp": stamp(T0 + 3), "content": text}
        got = self.model(prompt("p1", T0), local("c1", "p1", "<command-name>/context</command-name>"),
                         local("o1", "c1", "<local-command-stdout>table</local-command-stdout>"),
                         self.mark("m1", T0 + 3, "o1", "c1", 1), dict(reply("a1", T0 + 4), parentUuid="m1"))
        self.assertEqual([got["rows"][r] for r in ("c1", "o1", "a1")], [[1], [1], [2]])

    def test_a_forked_skills_report_stays_where_the_skill_was_typed(self):
        launch = {"type": "system", "subtype": "local_command", "uuid": "o1", "parentUuid": "f1",
                  "timestamp": stamp(T0 + 1), "content": '<local-command-stdout>Running</local-command-stdout>'
                  '\n<forked-skill-launch>{"agentId":"ag1","skillName":"s"}</forked-skill-launch>'}
        note = "<task-notification><task-id>{}</task-id></task-notification>"
        got = self.model(prompt("f1", T0, "/s x"), launch, self.mark("m1", T0 + 1, "o1", "f1", 1),
                         prompt("t1", T0 + 5, note.format("ag1")), reply("a1", T0 + 6),
                         prompt("t2", T0 + 9, note.format("other")))
        self.assertEqual([got["rows"][r] for r in ("f1", "o1", "t1", "a1", "t2")],
                         [[1], [1], [1], [1], []])

    def test_the_reply_to_a_bash_line_stays_where_it_was_typed(self):
        # the turn's opener is the output, which hangs on the mark
        got = self.model(marked(prompt("p0", T0), 1), prompt("b1", T0 + 5, "<bash-input>ls</bash-input>"),
                         self.mark("m1", T0 + 5, "b1", "b1", 1),
                         marked(dict(prompt("o1", T0 + 6, "<bash-stdout>x</bash-stdout>"), parentUuid="m1"), 2),
                         reply("a1", T0 + 7))
        self.assertEqual([got["rows"][r] for r in ("p0", "o1", "a1")], [[], [1], [1]])

    def test_agents_messages_name_their_thread(self):
        sub = os.path.join(self.proj, SESSION, "subagents")
        os.makedirs(sub)
        with open(os.path.join(sub, "agent-a1.jsonl"), "w") as handle:
            for e in (prompt("x", T0 + 3, "do it"), reply("y", T0 + 4)):
                handle.write(json.dumps(dict(e, isSidechain=True)) + "\n")
        self.declare(1, T0 + 1, "docs")
        with threads.locked(SESSION):
            data = threads.load(SESSION)
            threads.attribute(data, [("a1", T0 + 2)], 1)
            data["names"]["a1"] = "x-implementer"
            threads.save(SESSION, data)
        got = self.model(prompt("p1", T0), reply("a", T0 + 2))
        self.assertEqual([(b["thread"], b["kind"], b["name"], b["text"]) for b in got["tail"]["a"]],
                         [(1, "prompt", "x-implementer", "do it"), (1, "text", "x-implementer", "ok")])


if __name__ == "__main__":
    unittest.main()

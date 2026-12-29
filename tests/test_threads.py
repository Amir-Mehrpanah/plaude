"""Thread state (hooks/threads.py), bin/plaude-thread, the notify.py Stop and
SubagentStop paths (per-completion sounds, the enforced declaration), id reuse, the
status cue and the SessionStart injection of the thread-sounds micro skill."""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "hooks"))
import threads  # noqa: E402
import threadsound  # noqa: E402
import notify  # noqa: E402
import threadview  # noqa: E402

HOOK = os.path.join(ROOT, "hooks", "notify.py")
THREAD = os.path.join(ROOT, "bin", "plaude-thread")
MUTE = os.path.join(ROOT, "bin", "plaude-mute")
SETTLE = 0.8  # the detached play queue: python start, then the stub player
ON, OFF = "[\u266a]", "[\u2801]"  # the empty cue: sound on, muted (braille thread 1)


def tmux_sockdir():
    """tmux's socket dir under the suite's TMUX_TMPDIR, made 0700 as tmux demands (it
    refuses to use a dir others can read: a default-umask 0755 one fails the server)."""
    sockdir = os.path.join(os.environ["TMUX_TMPDIR"], "tmux-%d" % os.getuid())
    os.makedirs(sockdir, mode=0o700, exist_ok=True)
    os.chmod(sockdir, 0o700)
    return sockdir


# a thread run's selected-thread conditional (hooks/threads.py render_cells)
SEL_RE = r"#\{\?#\{==:" + re.escape(threads.SEL_FORMAT) + r",\d\},#\[.*?\],\}"


def bare(text):
    """A band format without its click ranges and selected-thread styles, '####' (a '#'
    under the status line's #{E:...}, as '#{l:####}') back to '##': the drawing alone."""
    text = re.sub(r"#\[(?:range=user\|plaude_(?:mute|t\d)|norange)\]", "", text)
    text = re.sub(SEL_RE, "", text)
    out, opened = [], False
    for token in re.split(r"(#\[[a-z]+\])", text):
        if token == "#[default]":
            if not opened:
                continue  # it closed only a selected-thread style
            opened = False
        elif re.fullmatch(r"#\[[a-z]+\]", token):
            opened = True
        out.append(token)
    return "".join(out).replace("#{l:####}", "##")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.config = os.path.join(self.tmp, "cfg")
        self.cache = os.path.join(self.tmp, "cache")
        os.makedirs(self.config)
        self.src = os.path.join(self.tmp, "src.wav")
        threadsound.write_wav(self.src, 1, 8000, [int(20000 * (1 - i / 800.0)) for i in range(800)])
        self.saved = {k: os.environ.get(k) for k in (
            "CLAUDE_CONFIG_DIR", "XDG_CACHE_HOME", "PLAUDE_THREAD_SOUND_FILE",
            "PLAUDE_THREAD_STEP_MS", "PLAUDE_THREAD_GAP_MS")}
        os.environ.update(CLAUDE_CONFIG_DIR=self.config, XDG_CACHE_HOME=self.cache,
                          PLAUDE_THREAD_SOUND_FILE=self.src)
        os.environ.pop("PLAUDE_THREAD_STEP_MS", None)
        os.environ.pop("PLAUDE_THREAD_GAP_MS", None)
        self.addCleanup(self.restore)

    def restore(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class Records(Base):
    def test_per_session_and_consumed(self):
        threads.declare("s1", 4, "widget docs")
        threads.declare("s2", 2)
        record = threads.load("s1")
        self.assertEqual(threads.declared(record), 4)
        threads.consume(record)
        self.assertIsNone(threads.declared(record))  # consumed: the next turn is undeclared
        self.assertEqual(threads.declared(threads.load("s2")), 2)
        self.assertEqual(threads.load("s1")["threads"]["4"]["label"], "widget docs")

    def test_label_assignment_and_reuse_past_nine(self):
        for i in range(9):
            self.assertEqual(threads.declare("s", None, "t%d" % i, now=100 + i), i + 1)
        self.assertEqual(threads.declare("s", None, "T3", now=200), 4)  # same label
        self.assertEqual(threads.declare("s", None, "t0", now=201), 1)
        # all nine taken: the least recently active (t1, number 2) is reused
        self.assertEqual(threads.declare("s", None, "tenth", now=202), 2)
        self.assertEqual(threads.load("s")["threads"]["2"]["label"], "tenth")


class Command(Base):
    def run_cmd(self, *args, **env):
        e = dict(os.environ, CLAUDE_CODE_SESSION_ID="sess-1")
        e.update(env)
        return subprocess.run([sys.executable, THREAD] + list(args), env=e,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True)

    def test_declare_by_env_session(self):
        done = self.run_cmd("3", "the docs")
        self.assertEqual((done.returncode, done.stdout.split("\n")[0], done.stderr), (0, "3", ""))
        self.assertEqual(threads.load("sess-1")["current"], 3)
        self.assertEqual(self.run_cmd("list").stdout, "3  \u266b\u266a the docs\n")
        self.assertEqual(self.run_cmd("notes").stdout.split("\n")[0], "1")
        self.run_cmd("--session", "other", "7")
        self.assertEqual(threads.load("other")["current"], 7)

    def test_muted_declares_silently(self):
        # muted, the thread is still declared (its agents are named in braille)
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        done = self.run_cmd("5", "x")
        self.assertEqual((done.returncode, done.stdout.split("\n")[0], done.stderr), (0, "5", ""))
        self.assertEqual(threads.load("sess-1")["current"], 5)
        self.assertEqual(self.run_cmd("list").stdout, "5  \u28c7 x\n")

    def test_no_session_says_so(self):
        done = self.run_cmd("5", CLAUDE_CODE_SESSION_ID="")
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("no session id", done.stderr)
        self.assertEqual(self.run_cmd("list", CLAUDE_CODE_SESSION_ID="").returncode, 0)
        done = self.run_cmd("5", CLAUDE_CODE_SESSION_ID="", PLAUDE_AUTOSYNC_CHILD="1",
                            CLAUDE_CODE_SESSION_ATTENDED="0")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def launch(self, *args):
        """The lines a declaration prints after the number."""
        done = self.run_cmd(*args)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout.splitlines()[1:]

    def test_a_declaration_prints_its_launch(self):
        import threadagents
        threadagents.write(os.path.join(self.config, "agents"))
        command = "plaude-thread workflow 4 <saved name | path | run id> <task-name>"
        for muted, glyph in ((False, "\u266b\u266b"), (True, "\u2847")):
            if muted:
                open(os.path.join(self.config, "plaude-muted"), "w").close()
            for args in (("4", "docs"), ("4",), ("docs",)):
                with self.subTest(muted=muted, args=args):
                    lines = self.launch(*args)
                    self.assertEqual((lines[0], lines[2:]), (glyph, [command]))
                    self.assertEqual(json.loads(lines[1]), {"plaudeTypes": {
                        r: "\u266b\u266b-" + r for r in threadagents.ROLES}})
        for flags in (("--task", "x", "--hold", "y"), ("--close", "x"), ("--wait", "x"), ("--done",)):
            self.assertEqual(self.launch("4", "docs", *flags), [], flags)

    def test_a_missing_type_says_run_install(self):
        import threadagents
        lines = self.launch("4", "docs")  # none installed: the plain roles, as the hook has it
        self.assertEqual(json.loads(lines[1])["plaudeTypes"]["writer"], "writer")
        self.assertIn("install.sh", lines[3])
        agents = os.path.join(self.config, "agents")
        threadagents.write(agents)
        self.assertEqual(len(self.launch("4", "docs")), 3)
        os.remove(os.path.join(agents, "\u266b\u266b-writer.md"))
        self.assertIn("install.sh", self.launch("4", "docs")[3])
        self.assertEqual(len(self.launch("9", "last")), 3)

    def test_an_inherited_autosync_variable(self):
        for env, declares in (
                ({"CLAUDE_CODE_SESSION_ATTENDED": "1", "CLAUDE_CODE_ENTRYPOINT": "cli"}, True),
                ({"CLAUDE_CODE_SESSION_ATTENDED": "0", "CLAUDE_CODE_ENTRYPOINT": "cli"}, False),
                ({"CLAUDE_CODE_SESSION_ATTENDED": "", "CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}, False)):
            with self.subTest(env=env):
                shutil.rmtree(os.path.join(self.config, "plaude-threads"), True)
                done = self.run_cmd("5", "x", PLAUDE_AUTOSYNC_CHILD="1", **env)
                self.assertEqual((done.returncode, done.stderr), (0, ""))
                self.assertEqual(bool(done.stdout), declares)
                self.assertEqual(threads.load("sess-1").get("current"), 5 if declares else None)

    def test_an_unwritable_record_says_so(self):
        with open(os.path.join(self.config, "plaude-threads"), "w"):
            pass  # a file where the records' directory goes
        done = self.run_cmd("5", "x")
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("cannot write the thread record", done.stderr)

    def test_usage_errors(self):
        self.assertEqual(self.run_cmd().returncode, 2)
        self.assertEqual(self.run_cmd("12").returncode, 2)
        self.assertEqual(self.run_cmd("3", "--done", "--wait").returncode, 2)
        self.assertEqual(self.run_cmd("--done").returncode, 2)

    def test_unknown_flag_refused(self):
        for args in (("--lst",), ("-l",), ("3", "--dnoe"), ("3", "docs", "--bogus"),
                     ("--list", "docs"), ("3", "--wait", "--bogus"),
                     ("3", "--task", "text", "--bogus"), ("3", "--session", "other")):
            with self.subTest(args=args):
                done = self.run_cmd(*args)
                self.assertEqual((done.returncode, done.stdout), (2, ""))
                self.assertIn("unknown argument -", done.stderr)
                self.assertIn("usage: plaude-thread", done.stderr)
                self.assertEqual(threads.load("sess-1")["threads"], {})
        # a flag's own text may start with a dash
        self.assertEqual(self.run_cmd("3", "docs", "--task", "--list is broken",
                                      "--hold", "x").returncode, 0)
        self.assertEqual(self.run_cmd("3", "--wait", "--force: approve it?").returncode, 0)
        self.assertEqual(threads.load("sess-1")["threads"]["3"]["reason"],
                         "--force: approve it?")

    def test_dashed_list(self):
        self.assertEqual(self.run_cmd("--list").stdout, "")
        self.assertEqual(threads.load("sess-1")["threads"], {})
        self.run_cmd("3", "the docs")
        done = self.run_cmd("--list")
        self.assertEqual((done.returncode, done.stdout), (0, self.run_cmd("list").stdout))
        self.assertIn("the docs", done.stdout)

    def test_done_and_wait_flags(self):
        self.assertEqual(self.run_cmd("3", "the docs").stdout.split("\n")[0], "3")
        self.assertEqual(threads.load("sess-1")["threads"]["3"]["state"], threads.OPEN)
        self.assertEqual(self.run_cmd("3", "--wait").stdout, "3\n")
        record = threads.load("sess-1")
        self.assertEqual((record["threads"]["3"]["state"], record["threads"]["3"]["reason"]),
                         (threads.WAIT, ""))
        self.assertEqual(self.run_cmd("the", "docs", "--done").stdout, "3\n")  # by label
        record = threads.load("sess-1")
        self.assertEqual(record["threads"]["3"]["state"], threads.DONE)
        self.assertNotIn("reason", record["threads"]["3"])
        self.assertEqual(record["threads"]["3"]["label"], "the docs")
        self.assertEqual(threads.completed(record), [3])


class StopHook(Base):
    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        self.snd = os.path.join(self.tmp, "snd")
        for name in ("canberra-gtk-play", "notify-send"):
            path = os.path.join(self.bin, name)
            with open(path, "w") as h:
                h.write('#!/bin/sh\nprintf "%s %s\\n" "{}" "$*" >> "{}"\n'.format(name, self.snd))
            os.chmod(path, stat.S_IRWXU)

    def stop(self, sound="1", hook_env=None, via=(), **payload):
        data = dict({"hook_event_name": "Stop", "cwd": "/x/p", "session_id": "sess-9"}, **payload)
        env = dict(os.environ, PATH=self.bin, PLAUDE_NOTIFY_SOUND=sound)
        # The suite itself may run inside a headless session: start from an attended one.
        env.pop("CLAUDE_CODE_SESSION_ATTENDED", None)
        env.pop("CLAUDE_CODE_ENTRYPOINT", None)
        env.update(hook_env or {})
        p = subprocess.run(list(via) + [sys.executable, HOOK], input=json.dumps(data), env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.out = json.loads(p.stdout) if p.stdout else None
        time.sleep(SETTLE)
        lines = []
        if os.path.exists(self.snd):
            with open(self.snd) as handle:
                lines = handle.read().splitlines()
        if os.path.exists(self.snd):
            os.remove(self.snd)
        self.lines = lines
        self.popups = [l for l in lines if l.startswith("notify-send")]
        return [l for l in lines if l.startswith("canberra")]

    def transcript(self, prompt_at, *extra):
        """A transcript whose last user prompt was at epoch `prompt_at`; `extra` entries
        (dicts) follow it."""
        def stamp(t):
            return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".000Z"
        path = os.path.join(self.tmp, "t.jsonl")
        with open(path, "w") as h:
            h.write(json.dumps({"type": "user", "timestamp": stamp(prompt_at),
                                "message": {"content": "do the thing"}}) + "\n")
            for entry in extra:
                h.write(json.dumps(entry) + "\n")
        return path

    def prompt(self, event="UserPromptSubmit", sound="1", session="sess-9", env=None):
        """The notify hook on UserPromptSubmit (or SessionStart): its additionalContext."""
        data = {"hook_event_name": event, "cwd": "/x/p", "session_id": session,
                "prompt": "next"}
        hook_env = dict(os.environ, PATH=self.bin, PLAUDE_NOTIFY_SOUND=sound)
        hook_env.pop("CLAUDE_CODE_SESSION_ATTENDED", None)
        hook_env.pop("CLAUDE_CODE_ENTRYPOINT", None)
        hook_env.update(env or {})
        p = subprocess.run([sys.executable, HOOK], input=json.dumps(data), env=hook_env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        if not p.stdout:
            return None
        out = json.loads(p.stdout)["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], event)
        return out["additionalContext"]

    def test_reply_only_turn_with_older_idle_threads_is_not_blocked(self):
        # threads left open in earlier turns; this turn only replies: no block, no label
        threads.declare("sess-9", 2, "red widgets", now=time.time() - 3600)
        threads.declare("sess-9", 5, "blue gadgets", now=time.time() - 1800)
        played = self.stop(transcript_path=self.transcript(time.time() - 60))
        # neither done nor waiting: logged, never rung (no sound, no pop-up)
        self.assertEqual((self.out, played, self.popups), (None, [], []))
        with open(os.path.join(self.config, "plaude-logs", "notify.jsonl")) as handle:
            entry = json.loads(handle.read().splitlines()[-1])
        self.assertEqual((entry["event"], entry["idle"]), ("Stop", [2, 5]))
        # the next turn: still idle, not blocked, still silent
        played = self.stop(transcript_path=self.transcript(time.time() - 60))
        self.assertEqual((self.out, played, self.popups), (None, [], []))
        # the next prompt carries the reminder, with the commands that close them
        text = self.prompt()
        self.assertIn(threads.MARKER, text)
        self.assertIn("2 (red widgets), 5 (blue gadgets)", text)
        self.assertIn("plaude-thread <N> --done", text)
        self.assertIn("plaude-thread <N> --wait", text)
        self.assertIn("blue gadgets", self.prompt("SessionStart"))
        # sound off (PLAUDE_NOTIFY_SOUND=0), or another session: nothing is said
        self.assertIsNone(self.prompt(sound="0"))
        self.assertIsNone(self.prompt(session="other"))
        # declared again and left idle in a later turn: back once, later only logged
        threads.declare("sess-9", 2, "red widgets")
        self.stop(transcript_path=self.transcript(time.time() - 60))
        self.assertEqual(self.out["decision"], "block")
        self.assertIn("thread(s) 2 (red widgets)", self.out["reason"])
        self.assertNotIn("5 (blue", self.out["reason"].split("\n")[0])
        self.stop(stop_hook_active=True, transcript_path=self.transcript(time.time() - 60))
        self.assertIsNone(self.out)
        played = self.stop(transcript_path=self.transcript(time.time() - 1))
        self.assertEqual((self.out, played, self.popups), (None, [], []))
        # closed: the reminder is gone for it
        threads.declare("sess-9", 2, "red widgets", mark=threads.DONE)
        threads.declare("sess-9", 5, "blue gadgets", mark=threads.WAIT)
        self.stop(transcript_path=self.transcript(time.time() - 60))
        self.assertIsNone(self.prompt())

    def test_no_nudge_with_sound_off_or_unattended(self):
        threads.declare("sess-9", 2, "red widgets", now=time.time() - 3600)
        for sound, hook_env in (("0", {}), ("1", {"CLAUDE_CODE_SESSION_ATTENDED": "0"}),
                                ("1", {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"})):
            played = self.stop(sound=sound, hook_env=hook_env,
                               transcript_path=self.transcript(time.time() - 60))
            self.assertEqual((self.out, played, self.popups), (None, [], []), hook_env)
        self.assertIsNone(self.prompt(sound="0"))
        self.assertIsNone(self.prompt(env={"CLAUDE_CODE_SESSION_ATTENDED": "0"}))
        self.assertIsNone(self.prompt(env={"CLAUDE_CODE_ENTRYPOINT": "sdk-py"}))
        self.assertIn("red widgets", self.prompt())  # attended, sound on: said

    def test_block_reason_names_only_what_is_missing(self):
        threads.declare("sess-9", 2, "red widgets", now=time.time() - 3600)
        threads.declare("sess-9", 5, "blue gadgets", now=time.time() - 1800)
        record = threads.load("sess-9")
        reason = threads.block_reason(record, [2])
        self.assertIn("thread(s) 2 (red widgets).", reason)
        self.assertIn("`plaude-thread 2 --done`", reason)
        self.assertIn("`plaude-thread 2 --wait ", reason)
        self.assertNotIn("blue gadgets", reason)
        self.assertEqual(reason.split("\n")[1:], [threads.RULE_POINTER])
        both = threads.block_reason(record, [2, 5])
        self.assertIn("thread(s) 2 (red widgets), 5 (blue gadgets).", both)
        self.assertIn("`plaude-thread <N> --done`", both)
        undeclared = threads.block_reason(threads.sanitize({}))
        self.assertIn("declared no thread", undeclared)
        self.assertIn("`plaude-thread <N> <short label>`", undeclared)
        self.assertEqual(undeclared.split("\n")[1:], [threads.UNDECLARED_POINTER])
        self.assertIn('Rule: "Thread" in', undeclared)

    def test_every_block_reason_is_under_400_characters(self):
        for label in ("x", "{0} {braces}", "w" * threads.LABEL_MAX, "w" * 1000):
            record = {"threads": {str(n): {"label": label} for n in range(1, 10)}}
            for count in range(threads.MAX_THREADS + 1):
                stalled = list(range(1, count + 1))
                reason = threads.block_reason(record, stalled)
                self.assertLess(len(reason), 400, (label, count))
                self.assertTrue(reason.startswith(threads.MARKER))
                for n in stalled:  # every one is named, with or without its label
                    self.assertRegex(reason.split("\n")[0], r"[ ,]{}\b".format(n))

    def test_own_task_ended_this_turn_left_idle_blocks(self):
        # a thread opened in an earlier turn whose task ended during this turn and that
        # was left open (finish() stamps `ended`): this turn worked on it
        now = time.time()
        threads.declare("sess-9", 4, "teal tools", now=now - 600)
        record = threads.load("sess-9")
        record["decls"] = []
        record["threads"]["4"]["ended"] = now - 10
        threads.save("sess-9", record)
        self.stop(transcript_path=self.transcript(now - 60))
        self.assertEqual(self.out["decision"], "block")
        self.assertIn("thread(s) 4 (teal tools)", self.out["reason"])
        self.stop(stop_hook_active=True, transcript_path=self.transcript(now - 60))
        self.assertIsNone(self.out)  # once
        # ended before the turn: an older thread, never blocked
        record = threads.load("sess-9")
        record["threads"]["4"]["ended"] = now - 600
        threads.save("sess-9", record)
        self.stop(transcript_path=self.transcript(now - 60))
        self.assertIsNone(self.out)
        # finish() stamps the thread of a task that ends
        record = {"threads": {"6": {"last": now, "state": "wait"}}, "tasks": {"x": 6}}
        threads.finish(record, ended={"x"})
        self.assertGreaterEqual(record["threads"]["6"]["ended"], now)
        self.assertEqual(threads.touched(record, now - 1), [6])

    def test_nothing_recorded_is_not_blocked(self):
        # a turn that declared nothing and launched nothing leaves nothing to stall
        played = self.stop()
        self.assertIsNone(self.out)
        self.assertEqual(played, ["canberra-gtk-play -f " + self.src])  # the plain notice

    def test_done_this_turn_plays_n(self):
        transcript = self.transcript(time.time() - 60)
        threads.declare("sess-9", 6, "x", mark=threads.DONE)
        played = self.stop(transcript_path=transcript)
        self.assertIsNone(self.out)
        self.assertEqual(len(played), 1)
        self.assertRegex(played[0], r"^canberra-gtk-play -f .*/thread-6-[0-9a-f]{12}\.wav$")
        self.assertEqual(self.popups, ["notify-send -a Claude Code p \u00b7 thread 6 done x"])
        self.assertEqual(threads.active(threads.load("sess-9")), [])

    def test_open_thread_with_nothing_running_blocks(self):
        # declared, no work launched, not marked: it would stall silently
        threads.declare("sess-9", 3, "green gizmos")
        played = self.stop(transcript_path=self.transcript(time.time() - 60))
        self.assertEqual(self.out["decision"], "block")
        self.assertIn("3 (green gizmos)", self.out["reason"])
        self.assertEqual(played, [])
        # even a short turn: the stall is not about this turn's length
        threads.declare("sess-9", 3, "green gizmos")
        self.stop(transcript_path=self.transcript(time.time() - 2))
        self.assertEqual(self.out["decision"], "block")
        # re-entered: never blocks, never rings done; still on the band
        played = self.stop(stop_hook_active=True)
        self.assertEqual((self.out, played), (None, []))
        self.assertEqual(threads.active(threads.load("sess-9")), [3])

    def wait_cmd(self, *args):
        """Run plaude-thread in sess-9 with the logging stubs; returns (stdout, sounds)."""
        e = dict(os.environ, CLAUDE_CODE_SESSION_ID="sess-9", PATH=self.bin,
                 PLAUDE_NOTIFY_SOUND="1")
        out = subprocess.run([sys.executable, THREAD] + list(args), env=e, cwd=self.tmp,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             universal_newlines=True).stdout
        time.sleep(SETTLE)
        lines = []
        if os.path.exists(self.snd):
            with open(self.snd) as handle:
                lines = handle.read().splitlines()
            os.remove(self.snd)
        self.popups = [l for l in lines if l.startswith("notify-send")]
        return out, [l for l in lines if l.startswith("canberra")]

    def test_wait_plays_needs_you_at_once_and_stays(self):
        project = os.path.basename(self.tmp)
        out, played = self.wait_cmd("3", "green gizmos", "--wait", "approve the download")
        self.assertEqual(out, "3\n")
        self.assertEqual(len(played), 1)
        # the one agreed sound, once (never thread 3's done pattern): "needs you" is told
        # by the pop-up text and the band's "?" marker
        self.assertEqual(played, ["canberra-gtk-play -f " + self.src])
        self.assertEqual(self.popups, ["notify-send -u critical -a Claude Code "
                                       + project + " \u00b7 thread 3 needs you "
                                       "approve the download"])
        record = threads.load("sess-9")
        self.assertEqual((record["threads"]["3"]["state"], record["threads"]["3"]["reason"]),
                         (threads.WAIT, "approve the download"))
        with open(os.path.join(self.config, "plaude-logs", "notify.jsonl")) as handle:
            entry = json.loads(handle.read().splitlines()[-1])
        self.assertEqual((entry["event"], entry["threads"]), ("Wait", [3]))  # the number
        # the same reason again: silent; another reason: rings again
        self.assertEqual(self.wait_cmd("3", "--wait", "approve the download")[1], [])
        self.assertEqual(len(self.wait_cmd("3", "--wait", "answer a question")[1]), 1)
        # the turn's Stop rings nothing more; 3 waits, so it does not block either
        played = self.stop(transcript_path=self.transcript(time.time() - 60))
        self.assertEqual((self.out, played), (None, []))
        record = threads.load("sess-9")
        self.assertEqual(threads.active(record), [3])  # on the band, marked waiting
        self.assertEqual(threads.cue(record), "[\u266b\u266a ? green-gizmos]")
        # a later turn on another thread: 3 waits, so it neither blocks nor rings
        threads.declare("sess-9", 4, "teal tools", mark=threads.DONE)
        played = self.stop(transcript_path=self.transcript(time.time() - 60))
        self.assertIsNone(self.out)
        self.assertEqual(len(played), 1)
        self.assertRegex(played[0], r"thread-4-")
        # the user acted; the work resumes and only --done rings it
        threads.declare("sess-9", 3, "green gizmos", mark=threads.DONE)
        self.assertRegex(self.stop(transcript_path=self.transcript(time.time() - 60))[0],
                         r"thread-3-")
        # muted: --wait parks the thread, silently
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertEqual(self.wait_cmd("5", "--wait", "x"), ("5\n", []))
        self.assertEqual(threads.load("sess-9")["threads"]["5"]["state"], threads.WAIT)

    def test_previous_turn_declaration_does_not_count(self):
        threads.declare("sess-9", 3, "x", now=time.time() - 120)
        self.stop(transcript_path=self.transcript(time.time() - 60))
        self.assertIsNone(self.out)  # left idle by an earlier turn: logged, not blocked

    def test_declaration_consumed(self):
        threads.declare("sess-9", 6, "x", mark=threads.DONE)
        self.stop()
        self.assertIsNone(self.out)
        played = self.stop()  # the next turn, no new declaration: a reply, not blocked
        self.assertEqual((self.out, played), (None, []))
        self.assertEqual(threads.declared(threads.load("sess-9")), None)

    def test_reentered_never_blocks(self):
        threads.declare("sess-9", 4, "y", mark=threads.DONE)
        played = self.stop(stop_hook_active=True)
        self.assertIsNone(self.out)
        self.assertRegex(played[0], r"thread-4-")
        # not declared: silent (no thread is done), never the most recent thread's sound
        played = self.stop(stop_hook_active=True)
        self.assertEqual((self.out, played), (None, []))
        # nothing recorded at all (a session that never used threads): the plain sound
        played = self.stop(session_id="fresh", stop_hook_active=True)
        self.assertIsNone(self.out)
        self.assertEqual(played, ["canberra-gtk-play -f " + self.src])

    def test_block_then_reentry_full_cycle(self):
        long_ago = time.time() - 60
        threads.declare("sess-9", 3, "t")  # declared this turn, left idle: back once
        self.stop(transcript_path=self.transcript(long_ago))
        self.assertEqual(self.out["decision"], "block")
        threads.declare("sess-9", 3, "t", mark=threads.DONE)
        # the block reason lands in the transcript as a fresh user entry: not a prompt
        feedback = {"type": "user", "timestamp": time.strftime(
                        "%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
                    "message": {"content": "Stop hook feedback:\n" + threads.MARKER + " ..."}}
        played = self.stop(transcript_path=self.transcript(long_ago, feedback),
                           stop_hook_active=True)
        self.assertIsNone(self.out)
        self.assertRegex(played[0], r"thread-3-")
        self.assertNotIn("blocked", threads.load("sess-9"))

    def test_unattended_never_blocks(self):
        for hook_env in ({"CLAUDE_CODE_SESSION_ATTENDED": "0"},
                         {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"},
                         {"CLAUDE_CODE_ENTRYPOINT": "sdk-py", "CLAUDE_CODE_SESSION_ATTENDED": "1"},
                         {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli", "CLAUDE_CODE_SESSION_ATTENDED": "0"}):
            played = self.stop(hook_env=hook_env,
                               transcript_path=self.transcript(time.time() - 60))
            self.assertIsNone(self.out, hook_env)
            self.assertEqual(played, ["canberra-gtk-play -f " + self.src], hook_env)
            self.assertEqual(len(self.popups), 1)
        threads.declare("sess-9", 4, "y", mark=threads.DONE)
        played = self.stop(hook_env={"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"})
        self.assertIsNone(self.out)
        self.assertRegex(played[0], r"thread-4-")  # a done thread still plays
        # attended interactive sessions are still enforced
        threads.declare("sess-9", 7, "z")
        self.stop(hook_env={"CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDE_CODE_SESSION_ATTENDED": "1"})
        self.assertEqual(self.out["decision"], "block")

    def test_harness_entries_are_not_turn_starts(self):
        now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
        injected = [{"type": "user", "timestamp": now, "message": {"content": text}}
                    for text in ("<task-notification>\n<task-id>a1</task-id> done"
                                 "</task-notification>",
                                 "<system-reminder>x</system-reminder>",
                                 "[Request interrupted by user]")]
        injected.append({"type": "user", "timestamp": now, "message": {"content": [
            {"type": "text", "text": "<task-notification>shell done</task-notification>"}]}})
        path = self.transcript(time.time() - 60, *injected)
        notify = __import__("importlib").import_module("notify")
        self.assertLess(notify.turn_start(path), time.time() - 50)
        # declared after the real prompt but before the notifications: it counts (from a
        # notification, the turn would read as short or the declaration as stale)
        threads.declare("sess-9", 2, "x", now=time.time() - 30, mark=threads.DONE)
        played = self.stop(transcript_path=path)
        self.assertIsNone(self.out)
        self.assertRegex(played[0], r"thread-2-")
        # a real prompt typed after them is the turn start
        typed = {"type": "user", "timestamp": now, "message": {"content": "next please"}}
        path = self.transcript(time.time() - 60, *(injected + [typed]))
        self.assertGreater(notify.turn_start(path), time.time() - 10)

    def test_bad_record_fields_degrade_to_no_declaration(self):
        path = threads.state_path("sess-9")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        bad = [{"current": 3, "at": "bogus", "threads": {"3": {"label": "x", "last": "bogus"}}},
               {"current": "seven", "at": time.time(), "threads": ["odd"]},
               {"current": 3, "at": None, "blocked": "yes", "threads": {"x": 1, "4": "odd"}},
               {"current": [3], "at": {}, "threads": "odd"},
               {"threads": {"2": {"state": "bogus", "opened": "x", "reason": 5}}}]
        for record in bad:
            with open(path, "w") as h:
                json.dump(record, h)
            self.stop()
            self.assertIsNone(self.out, record)  # no declaration: a reply, not blocked
            with open(path, "w") as h:
                json.dump(record, h)
            self.stop(stop_hook_active=True)  # never loops, never fails
            self.assertIsNone(self.out, record)

    def test_short_turn_not_blocked(self):
        played = self.stop(transcript_path=self.transcript(time.time() - 2))
        self.assertEqual((self.out, played, self.popups), (None, [], []))

    def test_short_turn_done_inline_is_freed_silently(self):
        # opened and done within a short turn: the user watched it
        threads.declare("sess-9", 2, "quick answer", mark=threads.DONE)
        played = self.stop(transcript_path=self.transcript(time.time() - 2))
        self.assertEqual((self.out, played, self.popups), (None, [], []))
        self.assertEqual(threads.live(threads.load("sess-9")), [])
        self.assertEqual(threads.lingering(threads.load("sess-9")), [])  # never rang: no blink
        # opened in an earlier turn, done in a short one: rings
        threads.declare("sess-9", 3, "long work", now=time.time() - 600)
        record = threads.load("sess-9")
        record["tasks"]["agent-x"] = 3
        threads.save("sess-9", record)
        self.stop(transcript_path=self.transcript(time.time() - 300),
                  background_tasks=self.running("agent-x"))
        threads.declare("sess-9", 3, "long work", mark=threads.DONE)
        played = self.stop(transcript_path=self.transcript(time.time() - 2), background_tasks=[])
        self.assertIsNone(self.out)
        self.assertRegex(played[0], r"thread-3-")

    def test_sound_disabled_or_muted_not_blocked(self):
        self.stop(sound="0")
        self.assertIsNone(self.out)
        self.assertEqual(len(self.popups), 1)
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertEqual(self.stop(), [])
        self.assertIsNone(self.out)

    def test_no_session_not_blocked(self):
        self.assertEqual(self.stop(session_id=None), ["canberra-gtk-play -f " + self.src])
        self.assertIsNone(self.out)

    def test_skips_keep_rules(self):
        threads.declare("sess-9", 3)
        self.assertEqual(self.stop(agent_id="a1"), [])
        self.assertIsNone(self.out)  # a subagent is never blocked
        self.assertEqual(threads.load("sess-9")["current"], 3)  # nor consumes
        self.assertEqual(self.stop(hook_event_name="SubagentStop", agent_id="a1"), [])
        self.assertIsNone(self.out)
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertEqual(self.stop(), [])

    def launch(self, task_id, shell=False, at=None):
        """The user entry Claude Code writes when a background agent (or shell) starts."""
        result = ({"stdout": "", "backgroundTaskId": task_id} if shell else
                  {"isAsync": True, "status": "async_launched", "agentId": task_id})
        return {"type": "user",
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(at)),
                "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_x",
                                         "content": "Async agent launched successfully."}]},
                "toolUseResult": result}

    def running(self, *ids):
        return [{"id": i, "type": "subagent", "status": "running"} for i in ids]

    def start_on_thread_2(self, agent="alpha", mark=None):
        """A turn that declares thread 2 (with `mark`) and launches `agent`, still
        running: silent, not blocked (thread 2 has work)."""
        threads.declare("sess-9", 2, "red widgets", mark=mark)
        played = self.stop(transcript_path=self.transcript(time.time() - 60,
                                                           self.launch(agent)),
                           background_tasks=self.running(agent))
        self.assertEqual((played, self.popups, self.out), ([], [], None))
        self.assertEqual(threads.load("sess-9")["tasks"], {agent: 2})
        self.assertNotIn("current", threads.load("sess-9"))  # consumed

    def start_alpha_on_thread_2(self):
        self.start_on_thread_2("alpha", threads.DONE)

    def test_other_threads_work_does_not_silence(self):
        self.start_on_thread_2()
        threads.declare("sess-9", 3, "blue gadgets", mark=threads.DONE)
        played = self.stop(transcript_path=self.transcript(time.time() - 60),
                           background_tasks=self.running("alpha"))
        self.assertIsNone(self.out)
        self.assertRegex(played[0], r"thread-3-")
        self.assertEqual(len(self.popups), 1)

    def test_agent_end_rings_only_when_the_queue_empties(self):
        # A thread runs several agents one after another (collect, write, review): the
        # orchestrator's own open task keeps an agent's end from ringing it.
        threads.declare("sess-9", 2, "red widgets", task="write it up")
        self.start_on_thread_2("collect")
        self.assertEqual(self.subagent_stop("collect", self.running("collect")), [])
        self.assertEqual(self.popups, [])
        record = threads.load("sess-9")
        self.assertEqual((record["tasks"], threads.active(record), threads.live(record)),
                         ({}, [2], [2]))  # still on the band in the gap
        path = self.transcript(time.time() - 60)
        threads.declare("sess-9", 2, "red widgets")  # the turn its notification wakes
        self.assertEqual(self.stop(transcript_path=path, background_tasks=[]), [])
        self.assertIn("2 write it up (nothing runs there)", self.out["reason"])
        threads.declare("sess-9", 2, close="write it up")  # its queue empties: rings once
        played = self.stop(transcript_path=path, background_tasks=[])
        self.assertEqual(len(played), 1)
        self.assertRegex(played[0], r"thread-2-")
        record = threads.load("sess-9")
        self.assertEqual((threads.active(record), threads.live(record)), ([], []))
        self.assertEqual(self.subagent_stop("collect", []), [])
        threads.declare("sess-9", 2, "red widgets")  # the report: neither rings nor revives
        self.assertEqual(self.stop(transcript_path=path, background_tasks=[]), [])
        self.assertIsNone(self.out)

    def test_done_while_its_agent_runs_rings_when_it_ends(self):
        self.start_alpha_on_thread_2()  # declared --done before the launch
        played = self.subagent_stop("alpha", self.running("alpha"))
        self.assertIsNone(self.out)
        self.assertEqual(len(played), 1)
        self.assertRegex(played[0], r"thread-2-")
        self.assertEqual(self.popups, ["notify-send -a Claude Code "
                                       "p \u00b7 thread 2 done red widgets"])
        record = threads.load("sess-9")
        self.assertEqual((record["tasks"], record["done"]), ({}, ["alpha"]))
        self.assertEqual(threads.live(record), [])  # the number is free again
        self.assertEqual(self.subagent_stop("alpha", []), [])  # never twice
        # marked done in a later sub-turn while the agent still runs: silent until it ends
        self.setUp_clean()
        self.start_on_thread_2("beta")
        threads.declare("sess-9", 2, "red widgets", mark=threads.DONE)
        self.assertEqual(self.stop(transcript_path=self.transcript(time.time() - 60),
                                   background_tasks=self.running("beta")), [])
        self.assertIsNone(self.out)
        self.assertRegex(self.subagent_stop("beta", [])[0], r"thread-2-")

    def test_other_threads_agent_end_never_rings_an_inline_done_thread(self):
        # Regression: thread 2's agent runs; this turn marks thread 3 done for inline
        # work; thread 2's agent ends before the turn's Stop. Its end rang thread 3
        # mid-turn (bypassing the short-turn rule); only the Stop may ring thread 3.
        self.start_on_thread_2("alpha")
        threads.declare("sess-9", 2, task="review")  # thread 2 is not finished by alpha
        threads.declare("sess-9", 3, "demo", mark=threads.DONE)
        self.assertEqual(self.subagent_stop("alpha", []), [])
        self.assertEqual(self.popups, [])
        self.assertEqual(threads.completed(threads.load("sess-9")), [3])  # still owed
        played = self.stop(transcript_path=self.transcript(time.time() - 60),
                           background_tasks=[], stop_hook_active=True)
        self.assertEqual(len(played), 1)
        self.assertRegex(played[0], r"thread-3-")
        # in a short turn the Stop frees it silently, as for any inline done thread
        self.setUp_clean()
        self.start_on_thread_2("beta")
        threads.declare("sess-9", 2, task="review")
        threads.declare("sess-9", 3, "demo", mark=threads.DONE)
        self.assertEqual(self.subagent_stop("beta", []), [])
        played = self.stop(transcript_path=self.transcript(time.time() - 2),
                           background_tasks=[], stop_hook_active=True)
        self.assertEqual((played, self.popups), ([], []))
        self.assertEqual(threads.live(threads.load("sess-9")), [2])  # 3 freed, unheard

    def test_done_thread_rings_at_its_own_agents_end_only(self):
        # thread 2 marked done while its agent runs, thread 3 with its own agent and an
        # own task open: thread 3's agent ending rings nothing; thread 2's rings 2 alone
        self.start_on_thread_2("alpha")
        threads.declare("sess-9", 3, "demo", task="review")
        self.stop(transcript_path=self.transcript(time.time() - 60, self.launch("gamma")),
                  background_tasks=self.running("alpha", "gamma"))
        threads.declare("sess-9", 2, "red widgets", mark=threads.DONE)
        self.assertEqual(self.stop(transcript_path=self.transcript(time.time() - 60),
                                   background_tasks=self.running("alpha", "gamma")), [])
        self.assertEqual(self.subagent_stop("gamma", self.running("alpha", "gamma")), [])
        played = self.subagent_stop("alpha", self.running("alpha"))
        self.assertEqual(len(played), 1)
        self.assertRegex(played[0], r"thread-2-")
        self.assertEqual(threads.live(threads.load("sess-9")), [3])

    def test_launch_seen_again_keeps_its_thread(self):
        self.start_on_thread_2()
        # a later sub-turn (task notification, same user prompt) finishes thread 3: the
        # window still holds alpha's launch, which stays thread 2's
        threads.declare("sess-9", 3, "blue gadgets", mark=threads.DONE)
        played = self.stop(transcript_path=self.transcript(time.time() - 60,
                                                           self.launch("alpha")),
                           background_tasks=self.running("alpha"))
        self.assertRegex(played[0], r"thread-3-")
        self.assertEqual(threads.load("sess-9")["tasks"], {"alpha": 2})

    def test_unattributed_work(self):
        # running work no turn of this session launched: not this turn's, not blocked
        self.stop(transcript_path=self.transcript(time.time() - 60),
                  background_tasks=self.running("stranger") + [{"status": "running"}])
        self.assertIsNone(self.out)
        threads.declare("sess-9", 4, "green gizmos", mark=threads.DONE)
        played = self.stop(transcript_path=self.transcript(time.time() - 60),
                           background_tasks=self.running("stranger"), stop_hook_active=True)
        self.assertRegex(played[0], r"thread-4-")
        # an undeclared turn that just launched work waits on it: silent, never blocked
        played = self.stop(transcript_path=self.transcript(time.time() - 60,
                                                           self.launch("gamma", shell=True)),
                           background_tasks=self.running("gamma"))
        self.assertEqual((played, self.out), ([], None))
        self.assertEqual(threads.load("sess-9")["tasks"]["gamma"], 0)
        # unattributed, it silences no later turn
        threads.declare("sess-9", 5, "gray gears", mark=threads.DONE)
        played = self.stop(transcript_path=self.transcript(time.time() - 60),
                           background_tasks=self.running("gamma"))
        self.assertRegex(played[0], r"thread-5-")

    def test_one_turn_launches_for_two_threads(self):
        # declare 4, launch red; declare 6, launch blue; finish thread 3 last
        now = time.time()
        threads.declare("sess-9", 4, "red widgets", now=now - 100)
        threads.declare("sess-9", 6, "blue gadgets", now=now - 80)
        threads.declare("sess-9", 3, "green gizmos", now=now - 60, mark=threads.DONE)
        path = self.transcript(now - 120, self.launch("red", at=now - 90),
                               self.launch("blue", shell=True, at=now - 70))
        played = self.stop(transcript_path=path, background_tasks=self.running("red", "blue"))
        self.assertIsNone(self.out)
        self.assertEqual(len(played), 1)
        self.assertRegex(played[0], r"thread-3-")  # neither launch is thread 3's
        self.assertEqual(threads.load("sess-9")["tasks"], {"red": 4, "blue": 6})
        self.assertEqual(threads.load("sess-9")["decls"], [])  # consumed
        self.assertEqual(threads.active(threads.load("sess-9")), [4, 6])
        # a later sub-turn on thread 4 while red runs: silent, not blocked
        threads.declare("sess-9", 4, "red widgets")
        self.assertEqual(self.stop(transcript_path=path,
                                   background_tasks=self.running("red", "blue")), [])
        self.assertEqual((self.popups, self.out), ([], None))

    def test_launch_before_any_declaration_falls_back_to_final(self):
        now = time.time()
        threads.declare("sess-9", 7, "teal tools", now=now - 50)
        path = self.transcript(now - 120, self.launch("early", at=now - 90))
        self.assertEqual(self.stop(transcript_path=path,
                                   background_tasks=self.running("early")), [])
        self.assertEqual((self.out, self.popups), (None, []))  # its own thread: a wait
        self.assertEqual(threads.load("sess-9")["tasks"], {"early": 7})

    def test_finished_launch_not_recorded(self):
        threads.declare("sess-9", 2, "red widgets", mark=threads.DONE)
        path = self.transcript(time.time() - 60, self.launch("quick"))
        done = [{"id": "quick", "type": "subagent", "status": "completed"}]
        played = self.stop(transcript_path=path, background_tasks=done)
        self.assertRegex(played[0], r"thread-2-")
        self.assertEqual(threads.load("sess-9")["tasks"], {})

    def test_thread_at(self):
        data = {"decls": [[4, 100.0], [6, 200.0], [3, 300.0]]}
        self.assertEqual([threads.thread_at(data, t, final=3)
                          for t in (50, 100, 150, 250, 350, None)], [3, 4, 4, 6, 3, 3])
        self.assertEqual(threads.thread_at(data, 150, since=120, final=3), 3)
        self.assertEqual(threads.sanitize({"decls": [[4, 1.0], ["x", 2], [5], "odd"]})["decls"],
                         [[4, 1.0]])
        self.assertEqual(threads.sanitize({"decls": "odd"})["decls"], [])

    def test_unrenderable_falls_back_to_plain(self):
        os.environ["PLAUDE_THREAD_SOUND_FILE"] = os.path.join(self.tmp, "missing.oga")
        threads.declare("sess-9", 5, mark=threads.DONE)
        # a missing source falls back to the freedesktop file, played by path
        self.assertEqual(self.stop(), ["canberra-gtk-play -f "
                                       "/usr/share/sounds/freedesktop/stereo/complete.oga"])

    def test_pw_play_only(self):
        os.remove(os.path.join(self.bin, "canberra-gtk-play"))
        path = os.path.join(self.bin, "pw-play")
        with open(path, "w") as h:
            h.write('#!/bin/sh\nprintf "%s\\n" "pw-play $*" >> "{}"\n'.format(self.snd))
        os.chmod(path, stat.S_IRWXU)
        threads.declare("sess-9", 2, mark=threads.DONE)
        self.stop()
        self.assertIsNone(self.out)
        players = [l for l in self.lines if l.startswith("pw-play")]
        self.assertEqual(len(players), 1)
        self.assertRegex(players[0], r"^pw-play .*/thread-2-[0-9a-f]{12}\.wav$")
        threads.declare("sess-9", 3, "y")
        self.stop()
        self.assertEqual(self.out["decision"], "block")  # enforced without canberra too


    # --- completion sounds --------------------------------------------------------------

    def subagent_stop(self, agent, tasks=None):
        payload = {"hook_event_name": "SubagentStop", "agent_id": agent,
                   "agent_type": "general-purpose", "stop_hook_active": False}
        if tasks is not None:
            payload["background_tasks"] = tasks
        return self.stop(**payload)

    def two_threads_running(self):
        """One turn: declare 2 done, launch agent alpha; declare 3 done, launch shell
        beta; finish thread 4 inline (declared done last). Rings 4 only."""
        now = time.time()
        threads.declare("sess-9", 2, "red widgets", now=now - 100, mark=threads.DONE)
        threads.declare("sess-9", 3, "blue gadgets", now=now - 80, mark=threads.DONE)
        threads.declare("sess-9", 4, "green gizmos", now=now - 60, mark=threads.DONE)
        path = self.transcript(now - 120, self.launch("alpha", at=now - 90),
                               self.launch("beta", shell=True, at=now - 70))
        played = self.stop(transcript_path=path, background_tasks=self.running("alpha", "beta"))
        self.assertEqual(len(played), 1)
        self.assertRegex(played[0], r"thread-4-")
        self.assertEqual(threads.load("sess-9")["tasks"], {"alpha": 2, "beta": 3})
        return path

    def test_untracked_agents_change_nothing(self):
        threads.declare("sess-9", 2, "red widgets")
        with open(threads.state_path("sess-9")) as handle:
            before = handle.read()
        self.assertEqual(self.subagent_stop("foreground-agent", []), [])
        self.assertEqual(self.popups, [])
        with open(threads.state_path("sess-9")) as handle:
            self.assertEqual(handle.read(), before)
        self.assertEqual(self.stop(hook_event_name="SubagentStop", session_id="nobody",
                                   agent_id="x"), [])

    def test_two_threads_finishing_ring_twice_in_sequence(self):
        self.two_threads_running()
        # alpha ends; its payload no longer lists the shell beta either: both threads end
        played = self.subagent_stop("alpha", [])
        self.assertEqual(len(played), 2)
        self.assertRegex(played[0], r"thread-2-")
        self.assertRegex(played[1], r"thread-3-")
        self.assertEqual([p.split(" \u00b7 ")[1] for p in self.popups],
                         ["thread 2 done red widgets", "thread 3 done blue gadgets"])
        # nothing rings twice: the next Stop and SubagentStop see nothing new
        self.assertEqual(self.subagent_stop("alpha", []), [])
        threads.declare("sess-9", 3, "blue gadgets")
        self.assertEqual(self.stop(transcript_path=self.transcript(time.time() - 60),
                                   background_tasks=[]), [])

    def test_concurrent_agent_ends_ring_each_thread_once(self):
        self.two_threads_running()
        # beta is an agent here too; both end at once, each hook seeing the other running
        data = threads.load("sess-9")
        env = dict(os.environ, PATH=self.bin, PLAUDE_NOTIFY_SOUND="1")
        procs = []
        for me, other in (("alpha", "beta"), ("beta", "alpha")):
            payload = {"hook_event_name": "SubagentStop", "cwd": "/x/p", "session_id": "sess-9",
                       "agent_id": me, "background_tasks": self.running(me, other)}
            procs.append(subprocess.Popen([sys.executable, HOOK], stdin=subprocess.PIPE,
                                          env=env, universal_newlines=True))
            procs[-1].stdin.write(json.dumps(payload))
            procs[-1].stdin.close()
        for proc in procs:
            self.assertEqual(proc.wait(), 0)
        time.sleep(SETTLE + 0.5)
        with open(self.snd) as handle:
            lines = handle.read().splitlines()
        sounds = sorted(l for l in lines if l.startswith("canberra"))
        self.assertEqual(len(sounds), 2, lines)
        self.assertRegex(sounds[0], r"thread-2-")
        self.assertRegex(sounds[1], r"thread-3-")
        self.assertEqual(data["tasks"], {"alpha": 2, "beta": 3})
        self.assertEqual(threads.load("sess-9")["tasks"], {})

    def test_shell_end_is_silent_until_done(self):
        # thread 5 launches a shell and waits on it: silent
        threads.declare("sess-9", 5, "gray gears")
        path = self.transcript(time.time() - 60, self.launch("sh1", shell=True))
        self.assertEqual(self.stop(transcript_path=path, background_tasks=self.running("sh1")), [])
        # no hook fires when the shell ends; the turn its notification wakes sees it gone
        # and calls the thread done: thread 5's queue is empty, so it rings there
        threads.declare("sess-9", 5, "gray gears", mark=threads.DONE)
        played = self.stop(transcript_path=path, background_tasks=[])
        self.assertIsNone(self.out)
        self.assertEqual(len(played), 1)
        self.assertRegex(played[0], r"thread-5-")

    def test_older_cli_without_task_list_never_ends_a_shell(self):
        threads.declare("sess-9", 5, "gray gears")
        path = self.transcript(time.time() - 60, self.launch("sh1", shell=True))
        self.stop(transcript_path=path, background_tasks=self.running("sh1"))
        self.assertEqual(self.subagent_stop("other-agent"), [])  # no background_tasks
        self.assertEqual(threads.load("sess-9")["tasks"], {"sh1": 5})


    # --- reports, mute, launches over before their Stop ---------------------------------

    def test_report_turn_neither_revives_nor_rerings(self):
        for label in ("red widgets", "red widgets done"):
            self.setUp_clean()
            prompt = time.time() - 60
            self.start_alpha_on_thread_2()
            self.assertRegex(self.subagent_stop("alpha", [])[0], r"thread-2-")
            # the turn the task notification wakes (same user prompt) reports thread 2
            threads.declare("sess-9", 2, label, since=prompt)
            self.assertEqual(threads.live(threads.load("sess-9")), [], label)
            self.assertEqual(self.stop(transcript_path=self.transcript(prompt),
                                       background_tasks=[]), [], label)
            self.assertEqual((self.out, self.popups), (None, []), label)
            record = threads.load("sess-9")
            self.assertEqual(threads.live(record), [], label)  # not stuck in the cue
            self.assertEqual(threads.cue(record), ON)
            # so new topics get the freed number: 1 (never used), then 2
            self.assertEqual(threads.declare("sess-9", None, "fresh topic", since=prompt), 1)
            # once its 10 s hold has passed (threads.SLOT_HOLD_SECONDS)
            self.assertEqual(threads.declare("sess-9", None, "other topic", since=prompt,
                                             now=time.time() + 11), 2)

    def setUp_clean(self):
        for name in os.listdir(self.config):
            shutil.rmtree(os.path.join(self.config, name), True)

    def test_new_topic_on_a_rung_number_in_a_later_turn_rings(self):
        self.start_alpha_on_thread_2()
        self.assertRegex(self.subagent_stop("alpha", [])[0], r"thread-2-")
        prompt = int(time.time()) + 1  # a new user prompt; transcript stamps are whole seconds
        time.sleep(prompt - time.time() + 0.05)
        threads.declare("sess-9", 2, "other topic", since=prompt, mark=threads.DONE)
        self.assertEqual(threads.live(threads.load("sess-9")), [2])  # live again, in the cue
        played = self.stop(transcript_path=self.transcript(prompt), background_tasks=[],
                           hook_env={"PLAUDE_NOTIFY_MIN_SECONDS": "0"})
        self.assertEqual(len(played), 1)
        self.assertRegex(played[0], r"thread-2-")
        self.assertEqual(threads.live(threads.load("sess-9")), [])  # rang: free again

    def test_report_turn_launching_new_work_revives(self):
        now = time.time()
        prompt = now - 120
        self.start_alpha_on_thread_2()
        self.subagent_stop("alpha", [])
        threads.declare("sess-9", 2, "red widgets", now=now - 50, since=prompt)  # report
        path = self.transcript(prompt, self.launch("beta", at=now - 40))
        self.assertEqual(self.stop(transcript_path=path, background_tasks=self.running("beta")),
                         [])  # its own work runs: a wait
        self.assertEqual(threads.live(threads.load("sess-9")), [2])
        threads.declare("sess-9", 2, "red widgets", mark=threads.DONE)  # done; beta runs
        # revived: its own done sound plays when beta, its queue, ends
        self.assertRegex(self.subagent_stop("beta", [])[0], r"thread-2-")

    def test_report_by_command_reads_the_transcript(self):
        self.start_alpha_on_thread_2()
        self.subagent_stop("alpha", [])
        project = os.path.join(self.config, "projects", "-x-p")
        os.makedirs(project)
        shutil.copy(self.transcript(time.time() - 60), os.path.join(project, "sess-9.jsonl"))
        e = dict(os.environ, CLAUDE_CODE_SESSION_ID="sess-9", PATH=self.bin)
        done = subprocess.run([sys.executable, THREAD, "2", "red widgets", "--done"], env=e,
                              stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(done.stdout, "2\n")
        self.assertEqual(threads.live(threads.load("sess-9")), [])  # a report
        # a new user prompt after the ring: the same command starts a new topic
        prompt = int(time.time()) + 1
        time.sleep(prompt - time.time() + 0.05)
        shutil.copy(self.transcript(prompt), os.path.join(project, "sess-9.jsonl"))
        subprocess.run([sys.executable, THREAD, "2", "next topic"], env=e,
                       stdout=subprocess.PIPE)
        self.assertEqual(threads.live(threads.load("sess-9")), [2])

    def test_muted_completion_is_processed_silently(self):
        self.start_alpha_on_thread_2()
        flag = os.path.join(self.config, "plaude-muted")
        open(flag, "w").close()
        self.assertEqual(self.subagent_stop("alpha", []), [])
        self.assertEqual(self.popups, [])
        record = threads.load("sess-9")
        self.assertEqual((record["tasks"], threads.live(record)), ({}, []))
        os.remove(flag)
        # no late ring after unmuting
        self.assertEqual(self.subagent_stop("other-agent", []), [])
        threads.declare("sess-9", 4, "green gizmos", mark=threads.DONE)
        played = self.stop(transcript_path=self.transcript(time.time() - 60),
                           background_tasks=[])
        self.assertEqual(len(played), 1)
        self.assertRegex(played[0], r"thread-4-")

    def test_launch_over_before_its_stop_rings_its_thread(self):
        # declare 2 done, launch quick (it ends inside the turn: its SubagentStop finds it
        # untracked); declare 3 done last. The Stop rings 2 and 3, each once.
        now = time.time()
        threads.declare("sess-9", 2, "red widgets", now=now - 100, mark=threads.DONE)
        self.assertEqual(self.subagent_stop("quick", []), [])
        threads.declare("sess-9", 3, "blue gadgets", now=now - 60, mark=threads.DONE)
        path = self.transcript(now - 120, self.launch("quick", at=now - 90))
        done = [{"id": "quick", "type": "subagent", "status": "completed"}]
        played = self.stop(transcript_path=path, background_tasks=done)
        self.assertIsNone(self.out)
        self.assertEqual(len(played), 2)
        self.assertRegex(played[0], r"thread-2-")
        self.assertRegex(played[1], r"thread-3-")
        record = threads.load("sess-9")
        self.assertEqual((record["tasks"], record["done"], threads.live(record)),
                         ({}, ["quick"], []))
        # seen again by a later sub-turn: never twice
        threads.declare("sess-9", 3, "blue gadgets")
        self.assertEqual(self.stop(transcript_path=path, background_tasks=done), [])


class Reuse(Base):
    def test_freed_ids_are_reused_lowest_first(self):
        threads.declare("s", None, "alpha docs")
        threads.declare("s", None, "beta tests")
        threads.declare("s", None, "gamma data")
        record = threads.load("s")
        threads.played(record, 2)
        threads.played(record, 1)
        threads.save("s", record)
        self.assertEqual(threads.live(threads.load("s")), [3])
        self.assertEqual(threads.listing(threads.load("s")), ["3  gamma data"])
        later = time.time() + 11  # a later prompt, past the 10 s hold of the freed slots
        self.assertEqual(threads.declare("s", None, "delta", since=later, now=later), 1)
        self.assertEqual(threads.declare("s", None, "beta tests", since=later, now=later), 2)
        self.assertEqual(threads.declare("s", None, "epsilon", since=later, now=later), 4)
        self.assertEqual(threads.live(threads.load("s")), [1, 2, 3, 4])

    def test_explicit_number_reassigns(self):
        threads.declare("s", 3, "old topic")
        record = threads.load("s")
        threads.played(record, 3, now=time.time())
        threads.save("s", record)
        self.assertIn("3", threads.load("s")["sounded"])
        threads.declare("s", 3, "new topic", since=time.time() + 1)  # a later user turn
        record = threads.load("s")
        self.assertEqual(record["threads"]["3"]["label"], "new topic")
        self.assertEqual(threads.live(record), [3])
        # a new topic on the number: its done sound is not the old one's
        self.assertNotIn("3", record["sounded"])
        # declared again in the turn it rang (a report, any label): stays free, keeps
        # the record that it rang and its label
        threads.played(record, 3)
        threads.save("s", record)
        prompt = time.time() - 60
        for label in ("", "new topic", "renamed"):
            self.assertEqual(threads.declare("s", 3, label, since=prompt), 3)
            record = threads.load("s")
            self.assertEqual(threads.live(record), [])
            self.assertGreaterEqual(record["sounded"]["3"], prompt)
            self.assertEqual(record["threads"]["3"]["label"], "new topic")
            self.assertEqual(record["current"], 3)  # still a declaration for the Stop
        # a label-only declaration of another topic in that turn is a new topic
        threads.declare("s", 1, "one")
        threads.declare("s", 2, "two")
        self.assertEqual(threads.declare("s", None, "third topic", since=prompt,
                                         now=time.time() + 11), 3)  # after 3's 10 s hold
        self.assertEqual(threads.live(threads.load("s")), [1, 2, 3])

    def test_past_nine_live_the_least_recent_is_reused(self):
        for i in range(9):
            threads.declare("s", None, "t%d" % i, now=100 + i)
        self.assertEqual(threads.declare("s", None, "tenth", now=200), 1)

    def test_long_labels_are_cut(self):
        threads.declare("s", 1, "x" * 100)
        self.assertEqual(len(threads.load("s")["threads"]["1"]["label"]), threads.LABEL_MAX)


class Cue(Base):
    def test_cue_strings(self):
        self.assertEqual(threads.cue({}), ON)
        self.assertEqual(threads.cue({}, True), OFF)
        record = threads.sanitize({"threads": {
            "1": {"label": "Collecting data!"}, "3": {"label": "cleaning tests and more"},
            "2": {"label": "gone", "free": True}, "4": {}},
            "decls": [[1, 1.0], [2, 1.0], [3, 1.0], [4, 1.0]]})
        self.assertEqual(threads.cue(record, label_width=16),
                         "[\u266acollecting-data, \u266b\u266acleaning-tests-a, \u266b\u266b\u2026]")
        self.assertEqual(threads.cue(record, True, label_width=16),
                         "[\u2801collecting-data, \u2807cleaning-tests-a, \u2847\u2026]")
        # no label width given (no tmux band): the whole topic
        self.assertIn("\u266b\u266acleaning-tests-and-more,", threads.cue(record, width=200))
        self.assertEqual(threads.slug("  --A/b  c-- "), "a-b-c")

    def test_glyph_encoding(self):
        # ids as notes: as many \u266b (2) as fit, plus \u266a for an odd id; braille muted
        self.assertEqual([threads.glyph(n) for n in range(1, 6)],
                         ["\u266a", "\u266b", "\u266b\u266a", "\u266b\u266b",
                          "\u266b\u266b\u266a"])
        self.assertEqual([threads.glyph(n, True) for n in range(1, 10)],
                         ["\u2801", "\u2803", "\u2807", "\u2847", "\u28c7", "\u28e7",
                          "\u28f7", "\u28ff", "\u28ff\u2801"])
        record = threads.sanitize({"threads": {str(n): {"label": "t%d" % n}
                                               for n in range(1, 6)},
                                   "decls": [[n, 1.0] for n in range(1, 6)]})
        self.assertEqual(threads.cue(record), "[\u266at1, \u266bt2, \u266b\u266at3, "
                                              "\u266b\u266bt4, \u266b\u266b\u266at5]")
        self.assertEqual(threads.cue(record, True),
                         "[\u2801t1, \u2803t2, \u2807t3, \u2847t4, \u28c7t5]")
        self.assertEqual((threads.cue({}), threads.cue({}, True)), (ON, OFF))
        # monochrome text glyphs only: no emoji, no variation selector
        for text in (threads.cue(record), threads.cue(record, True)):
            self.assertFalse([c for c in text if ord(c) >= 0x1F000 or 0xFE00 <= ord(c) <= 0xFE0F])

    def test_finished_thread_leaves_the_cue(self):
        # declared in this turn: shown; the Stop rings it and ends the turn: gone at once
        record = threads.sanitize({})
        record["threads"]["2"] = {"label": "docs", "last": 1.0}
        record["decls"], record["current"], record["at"] = [[2, 1.0]], 2, 1.0
        self.assertEqual(threads.cue(record), "[\u266bdocs]")
        threads.played(record, 2)
        self.assertEqual(threads.cue(record), ON)
        # declared but the turn ended without ringing (a short turn): gone as well
        record["threads"]["3"] = {"label": "notes", "last": 1.0}
        record["decls"] = [[3, 2.0]]
        threads.consume(record)
        self.assertEqual(threads.cue(record), ON)

    def test_blink_starts_at_the_done_ring_not_an_agent_end(self):
        threads.declare("s", 2, "alpha", now=100)
        record = threads.load("s")
        record["tasks"]["agent-1"] = 2
        record["threads"]["2"]["settled"] = True  # --done while its agent runs
        threads.consume(record)
        self.assertEqual(threads.finish(record, ended={"agent-1"}), [2])  # its queue empties
        self.assertEqual((threads.completed(record), threads.lingering(record)),
                         ([2], []))  # finished, not rung yet: not lingering, plainly shown
        self.assertEqual(bare(threads.band(record, now=200, style="blink")[0]), "[\u266balpha]")
        threads.played(record, 2, now=300)  # ring() frees it: the blink starts here
        self.assertEqual(threads.lingering(record), [2])
        text, moving = threads.band(record, linger=True, now=305, style="blink")
        self.assertEqual((bare(text), moving), ("[#[blink]\u266balpha#[default]]", False))
        self.assertEqual(threads.cue(record, now=305), ON)  # the plain cue: gone at once
        self.assertTrue(threads.seen(record))  # the user's next prompt
        self.assertEqual(threads.cue(record, linger=True, now=306), ON)

    def test_declared_thread_stays_until_done_rings(self):
        # from its declaration, across turn ends and the gaps between its agents, until
        # its done sound: on the band
        threads.declare("s", 2, "docs", now=100)
        for _ in range(2):
            with threads.locked("s"):
                record = threads.load("s")
                threads.consume(record)  # a turn ends with nothing running
                threads.save("s", record)
            self.assertEqual(threads.cue(threads.load("s")), "[\u266bdocs]")
        threads.declare("s", 2, "docs", mark=threads.WAIT)
        self.assertEqual(threads.cue(threads.load("s")), "[\u266b ? docs]")  # marked waiting
        threads.declare("s", 2, "docs", mark=threads.DONE)
        record = threads.load("s")
        self.assertEqual((threads.cue(record), threads.completed(record)), ("[\u266bdocs]", [2]))
        threads.played(record, 2)
        self.assertEqual((threads.cue(record), threads.completed(record)), (ON, []))

    def test_thread_with_running_agent_stays(self):
        record = threads.sanitize({"threads": {"4": {"label": "build", "last": 1.0,
                                                     "settled": True}},
                                   "tasks": {"agent-1": 4}})
        threads.consume(record)  # the launching turn has ended
        self.assertEqual(threads.cue(record), "[\u266b\u266bbuild]")
        self.assertEqual(threads.finish(record, ended={"agent-1"}), [4])
        threads.played(record, 4)
        self.assertEqual(threads.cue(record), ON)

    def test_report_does_not_bring_it_back(self):
        threads.declare("s", 2, "docs", now=100)
        with threads.locked("s"):
            record = threads.load("s")
            threads.played(record, 2, now=200)
            threads.consume(record)
            threads.save("s", record)
        threads.declare("s", 2, "docs", now=300, since=150)  # the turn reporting it
        record = threads.load("s")
        self.assertTrue(record["threads"]["2"].get("free"))
        self.assertEqual(threads.cue(record), ON)

    def test_old_format_record_shows_nothing_stale(self):
        # as an older hook left it: every thread ever declared, none marked free, no
        # declaration pending; only the thread whose agent still runs is active
        old = {"threads": {str(n): {"label": "topic %d" % n, "last": 1.0e9 + n}
                           for n in range(1, 9)},
               "tasks": {"a80": 2}, "decls": [], "done": [], "sounded": {}}
        record = threads.sanitize(old)
        self.assertEqual(threads.live(record), list(range(1, 9)))  # numbering unchanged
        self.assertEqual(threads.active(record), [2])
        self.assertEqual(threads.cue(record), "[\u266btopic-2]")
        del old["tasks"]
        self.assertEqual(threads.cue(threads.sanitize(old)), ON)

    def test_cue_width_cap(self):
        labels = ["a very long topic label number %d" % n for n in range(1, 10)]
        record = threads.sanitize({"threads": {str(n): {"label": labels[n - 1]}
                                               for n in range(1, 10)},
                                   "decls": [[n, 1.0] for n in range(1, 10)]})
        for width in (200, 120, 80, 60, 40, 25, 12, 5, 1):
            text = threads.cue(record, width=width)
            self.assertLessEqual(len(text), width, (width, text))
        self.assertEqual(threads.cue(record, width=1000).count(","), 8)  # all fit
        # too long: it marches, labels whole at the label width, nothing dropped
        few = threads.sanitize({"threads": {"1": {"label": "x" * 30}, "2": {"label": "y" * 30}},
                                "decls": [[1, 1.0], [2, 1.0]]})
        self.assertEqual(threads.cue(few, width=26, label_width=16, now=0),
                         "[\u266a" + "x" * 16 + ", \u266b" + "y" * 5)
        self.assertLessEqual(len(threads.cue(record)), threads.CUE_WIDTH)  # default cap
        out = self.sh(sys.executable, os.path.join(ROOT, "hooks", "threads.py"), "cue",
                      "--width", "20")
        self.assertLessEqual(len(out), 20)

    def test_sync_fits_the_cue_to_the_band(self):
        import socket
        sockdir = tmux_sockdir()
        sockpath = os.path.join(sockdir, "plaude-widthtest-%d" % os.getpid())
        server = socket.socket(socket.AF_UNIX)
        server.bind(sockpath)
        self.addCleanup(os.remove, sockpath)
        self.addCleanup(server.close)
        stubs = os.path.join(self.tmp, "stubs")
        os.makedirs(stubs)
        log = os.path.join(self.tmp, "tmux.log")
        with open(os.path.join(stubs, "tmux"), "w") as h:
            h.write('#!/bin/sh\n[ "$2" = "{0}" ] || exit 0\ncase "$3" in\n'
                    '  show-options) case "$5" in @plaude_project) echo proj ;;\n'
                    '    @plaude_config_dir) echo "{2}" ;; @plaude_tools_dir) echo "{3}" ;;\n'
                    '    @plaude_label_width) echo 16 ;; @plaude_linger) echo 10 ;;\n'
                    '    @plaude_linger_style) echo blink ;; status-left-length) echo 10 ;;\n'
                    '    *) echo 160 ;; esac ;;\n'
                    '  list-clients) printf "a\\nb\\n" ;;\n'
                    '  display-message) case "$6" in a) echo "90 10 0 1 1" ;; *) echo "50 10 0 1 1" ;; esac ;;\n'
                    '  set-option) printf "%s\\t%s\\n" "$6" "$*" >> "{1}" ;;\nesac\n'.format(
                        sockpath, log, os.path.realpath(self.config), os.path.realpath(ROOT)))
        os.chmod(os.path.join(stubs, "tmux"), stat.S_IRWXU)
        os.environ["TMUX"] = sockpath + ",1,0"  # session w runs on that server
        self.addCleanup(os.environ.pop, "TMUX", None)
        for n in range(1, 10):
            threads.declare("w", n, "a rather long topic label %d" % n)
        e = dict(os.environ, PATH=stubs + os.pathsep + os.environ["PATH"])
        e.pop("CLAUDE_CODE_SESSION_ID", None)
        subprocess.run(["sh", MUTE, "sync"], env=e, stdout=subprocess.PIPE)
        with open(log, encoding="utf-8") as h:
            value, args = h.read().splitlines()[-1].split("\t", 1)
        value = bare(value)
        self.assertEqual(len(value), 39, value)  # narrowest client (50) less 10 of status-left and 1 trailing cell
        self.assertIn("@plaude_tick 1", args)  # too long: it marches, so it ticks
        loop = threads.cue(threads.load("w"), project="proj", label_width=16, width=1000)
        self.assertTrue(loop.startswith("[proj: "))  # led by the server's project
        self.assertIn(value.strip(), (loop + "   ") * 2)  # a window on the whole band

    def test_band_between_half_and_full_room_is_shown_whole(self):
        import socket
        sockdir = tmux_sockdir()
        sockpath = os.path.join(sockdir, "plaude-fulltest-%d" % os.getpid())
        server = socket.socket(socket.AF_UNIX)
        server.bind(sockpath)
        self.addCleanup(os.remove, sockpath)
        self.addCleanup(server.close)
        stubs = os.path.join(self.tmp, "stubs")
        os.makedirs(stubs)
        log = os.path.join(self.tmp, "tmux.log")
        with open(os.path.join(stubs, "tmux"), "w") as h:
            h.write('#!/bin/sh\n[ "$2" = "{0}" ] || exit 0\ncase "$3" in\n'
                    '  show-options) case "$5" in @plaude_project) echo proj ;;\n'
                    '    @plaude_config_dir) echo "{2}" ;; @plaude_tools_dir) echo "{3}" ;;\n'
                    '    @plaude_label_width) echo 16 ;; @plaude_linger) echo 10 ;;\n'
                    '    @plaude_linger_style) echo blink ;; @plaude_band_width) echo 0 ;; status-left-length) echo 10 ;;\n'
                    '    *) echo 160 ;; esac ;;\n'
                    '  list-clients) printf "a\\n" ;;\n'
                    '  display-message) echo "100 0 0 1 1" ;;\n'
                    '  set-option) printf "%s\\t%s\\n" "$6" "$*" >> "{1}" ;;\nesac\n'.format(
                        sockpath, log, os.path.realpath(self.config), os.path.realpath(ROOT)))
        os.chmod(os.path.join(stubs, "tmux"), stat.S_IRWXU)
        os.environ["TMUX"] = sockpath + ",1,0"  # session w runs on that server
        self.addCleanup(os.environ.pop, "TMUX", None)
        threads.declare("w", 1, "first topic here")
        threads.declare("w", 2, "second topic here")
        threads.declare("w", 3, "third topic")
        whole = threads.cue(threads.load("w"), project="proj", label_width=16, width=1000)
        self.assertTrue(50 < len(whole) <= 86, whole)  # over half of 100, within room
        e = dict(os.environ, PATH=stubs + os.pathsep + os.environ["PATH"])
        e.pop("CLAUDE_CODE_SESSION_ID", None)
        subprocess.run(["sh", MUTE, "sync"], env=e, stdout=subprocess.PIPE)
        with open(log, encoding="utf-8") as h:
            value, args = h.read().splitlines()[-1].split("\t", 1)
        self.assertEqual(bare(value).strip(), whole)  # shown whole
        self.assertNotIn("@plaude_tick 1", args)  # not marching

    def test_cue_fallback_respects_width(self):
        for width in range(4):
            self.assertLessEqual(len(threads.cue({}, width=width)), max(1, width))
            self.assertLessEqual(len(threads.cue({}, True, width=width)), max(1, width))

    def test_band_format_with_project(self):
        # the tmux band: the project, then only the threads being worked on
        record = threads.sanitize({"threads": {
            "1": {"label": "docs"}, "2": {"label": "release check"},
            "3": {"label": "api tests"}, "4": {"label": "finished", "free": True},
            "5": {"label": "old topic"}},
            "decls": [[1, 1.0], [2, 1.0], [3, 1.0], [4, 1.0]]})
        self.assertEqual(threads.cue(record, project="demo", width=80),
                         "[demo: \u266adocs, \u266brelease-check, "
                         "\u266b\u266aapi-tests]")
        self.assertEqual(threads.cue(record, True, project="demo", width=80),
                         "[demo: \u2801docs, \u2803release-check, \u2807api-tests]")
        self.assertEqual(threads.cue({}, project="demo"), "[demo]")
        self.assertEqual(threads.cue({}, True, project="demo"), "[demo]")  # glyph swap only
        for width in (60, 30, 12, 4):
            self.assertLessEqual(len(threads.cue(record, project="demo", width=width)), width)
        threads.declare("s", 2, "docs")
        self.assertEqual(self.sh("sh", MUTE, "--icon", "", "proj"), "[proj: \u266bdocs]")
        self.assertEqual(self.sh("sh", MUTE, "--icon"), "[\u266bdocs]")

    def test_sync_reaches_only_the_suites_tmux_dir(self):
        # hermetic.py: TMUX_TMPDIR is a temp dir and TMUX is unset, for every test
        self.assertTrue(os.environ["TMUX_TMPDIR"].startswith(os.environ["PLAUDE_TEST_HERMETIC"]))
        self.assertNotIn("TMUX", os.environ)
        import socket
        sockdir = tmux_sockdir()
        sockpath = os.path.join(sockdir, "plaude-threadtest-%d" % os.getpid())
        server = socket.socket(socket.AF_UNIX)
        server.bind(sockpath)
        self.addCleanup(os.remove, sockpath)
        self.addCleanup(server.close)
        stubs = os.path.join(self.tmp, "stubs")
        os.makedirs(stubs)
        log = os.path.join(self.tmp, "tmux.log")
        with open(os.path.join(stubs, "tmux"), "w") as h:
            h.write('#!/bin/sh\necho "$2" >> "{}"\n'.format(log))
        os.chmod(os.path.join(stubs, "tmux"), stat.S_IRWXU)
        e = dict(os.environ, CLAUDE_CODE_SESSION_ID="s",
                 PATH=stubs + os.pathsep + os.environ["PATH"])
        subprocess.run([sys.executable, THREAD, "2", "x"], env=e, stdout=subprocess.PIPE)
        # the sync is detached and takes the sockets in turn: those other tests left in the
        # suite's dir come first, so wait for this one, not for the first line of the log
        reached, deadline = [], time.time() + 20
        while sockpath not in reached and time.time() < deadline:
            time.sleep(0.05)
            if os.path.exists(log):
                with open(log) as h:
                    reached = h.read().splitlines()
        self.assertIn(sockpath, reached)
        time.sleep(0.3)  # anything it would reach after this one
        with open(log) as h:
            reached = h.read().splitlines()
        self.assertTrue(all(r.startswith(sockdir + os.sep) for r in reached), reached)

    def sh(self, *cmd, **env):
        e = dict(os.environ, **env)
        e.pop("CLAUDE_CODE_SESSION_ID", None)
        return subprocess.run(list(cmd), env=e, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, universal_newlines=True).stdout.strip()

    def test_cue_commands(self):
        self.assertEqual(self.sh("sh", MUTE, "--icon"), ON)
        threads.declare("old", 1, "older session")
        os.utime(threads.state_path("old"), (time.time() - 60, time.time() - 60))
        threads.declare("s", 2, "cleaning tests")
        cue = "[\u266bcleaning-tests]"
        self.assertEqual(self.sh(sys.executable, THREAD, "--session", "s", "cue"), cue)
        self.assertEqual(self.sh(sys.executable, THREAD, "--session", "old", "cue"),
                         "[\u266aolder-session]")
        self.assertEqual(self.sh("sh", MUTE, "--icon"), cue)  # the most recent session
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertEqual(self.sh("sh", MUTE, "--icon"), "[\u2803cleaning-tests]")
        self.assertEqual(self.sh(sys.executable, THREAD, "--session", "s", "cue"),
                         "[\u2803cleaning-tests]")
        # a stale record shows no map
        os.utime(threads.state_path("s"), (0, 0))
        os.utime(threads.state_path("old"), (0, 0))
        self.assertEqual(self.sh("sh", MUTE, "--icon"), OFF)

    def test_mute_fallback_without_threads(self):
        # plaude-mute with no hooks/threads.py beside it (a lone copy) cannot read what
        # runs: it draws `?`, never the empty band (which would claim nothing runs),
        # muted or not
        lone = os.path.join(self.tmp, "lone", "bin")
        os.makedirs(lone)
        shutil.copy(MUTE, lone)
        script = os.path.join(lone, "plaude-mute")
        self.assertEqual(self.sh("sh", script, "--icon"), "[?]")
        self.assertEqual(self.sh("sh", script, "--icon", "60", "demo"), "[demo: ?]")
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertEqual(self.sh("sh", script, "--icon"), "[?]")

    def test_statusline_never_shows_the_cue(self):
        # Regression: the cue belongs on the plaude tmux band only. Claude's status line
        # stays the one line it was before threads existed, live threads or not.
        if not shutil.which("jq") or not shutil.which("bash"):
            self.skipTest("no jq or bash")
        threads.declare("s", 4, "collecting data")
        threads.declare("s", 1, "docs")
        payload = json.dumps({"session_id": "s", "cwd": self.tmp, "model": {"display_name": "M"},
                              "context_window": {"remaining_percentage": 40}})
        for muted in (False, True):
            if muted:
                open(os.path.join(self.config, "plaude-muted"), "w").close()
            out = subprocess.run(["bash", os.path.join(ROOT, "statusline-command.sh")],
                                 input=payload, env=dict(os.environ), stdout=subprocess.PIPE,
                                 universal_newlines=True).stdout
            self.assertNotIn("\u266a", out)
            self.assertNotIn("\u266b", out)
            self.assertNotIn("[-", out)
            self.assertNotIn("collecting", out)
            self.assertEqual(len(out.splitlines()), 1, out)  # one line, as before
            self.assertIn("Context left: 40%", out)


class Band(Base):
    """The tmux band: a thread that rang lingers, marked, until the user's next prompt; a
    band longer than its room marches; labels are cut to @plaude_label_width."""

    def rung(self, now=100.0):
        record = threads.sanitize({"threads": {"1": {"label": "alpha", "last": 1.0},
                                               "2": {"label": "beta", "last": 1.0}},
                                   "decls": [[1, 1.0]]})
        threads.played(record, 2, now=now)
        return record

    def test_rung_thread_blinks_until_the_next_prompt(self):
        record = self.rung()
        kw = dict(project="demo", width=80, linger=True, style="blink")
        blinking = ("[demo: \u266aalpha, #[blink]\u266bbeta#[default]]", False)
        drawn = lambda t: (lambda out: (bare(out[0]), out[1]))(threads.band(record, now=t, **kw))
        # still (no tick needed: the terminal blinks it), however long the user is away
        self.assertEqual(drawn(100.0), blinking)
        self.assertEqual(drawn(100000.0), blinking)
        # plain (no style): the entry is there, unmarked
        self.assertEqual(threads.cue(record, project="demo", width=80, linger=True, now=101.0),
                         "[demo: \u266aalpha, \u266bbeta]")
        # without linger (the plain cue): gone at once, as before
        self.assertEqual(threads.band(record, now=100.0, project="demo", width=80),
                         ("[demo: \u266aalpha]", False))
        # the user's next prompt: gone
        self.assertTrue(threads.seen(record))
        self.assertFalse(threads.seen(record))
        self.assertEqual(drawn(100.0), ("[demo: \u266aalpha]", False))

    def test_ring_is_recorded_and_survives_reload(self):
        threads.declare("s", 2, "beta", now=50.0)
        with threads.locked("s"):
            record = threads.load("s")
            threads.played(record, 2)
            threads.consume(record)
            threads.save("s", record)
        record = threads.load("s")
        self.assertEqual(threads.active(record), [])
        self.assertEqual(threads.lingering(record), [2])
        self.assertIs(record["threads"]["2"].get("blink"), True)
        # a new topic on the number is active, not lingering
        threads.declare("s", 2, "gamma", since=time.time() + 1)
        record = threads.load("s")
        self.assertNotIn("rang", record["threads"]["2"])
        self.assertNotIn("blink", record["threads"]["2"])
        self.assertEqual(threads.lingering(record), [])

    def test_fits_and_stays_put(self):
        record = self.rung()
        record["threads"]["2"].pop("blink")
        texts = {threads.band(record, project="demo", width=40, now=t) for t in range(10)}
        self.assertEqual(texts, {("[demo: \u266aalpha]", False)})

    def test_marches_one_cell_per_second_without_breaking_styles(self):
        record = self.rung()
        record["threads"]["3"] = {"label": "a long topic gamma", "last": 1.0}
        record["decls"].append([3, 1.0])
        full = threads.cue(record, project="demo", width=500, linger=True, now=100.0)
        loop = full + " " * threads.MARQUEE_GAP
        base = len(loop) * (100 // len(loop) + 1)  # a second whose step is 0
        width = 12
        frames = [threads.band(record, project="demo", width=width, linger=True,
                               style="blink", now=base + t) for t in range(len(loop) + 1)]
        self.assertTrue(all(moving for _, moving in frames))
        plain = [threads.cue(record, project="demo", width=width, linger=True, now=base + t)
                 for t in range(len(loop) + 1)]
        for t, text in enumerate(plain):
            self.assertEqual(len(text), width)
            self.assertEqual(text, (loop * 2)[t % len(loop):t % len(loop) + width])
        self.assertEqual(plain[0], full[:width])
        self.assertEqual(plain[1], full[1:width + 1])  # one cell left per second
        frames = [(bare(text), moving) for text, moving in frames]
        for text, _ in frames:
            # every mark opens and closes, none cut, and the cells are the plain frame's
            self.assertEqual(text.count("#[blink]"), text.count("#[default]"))
            self.assertNotRegex(text, r"#\[[^\]]*$")
            opened = False
            for tag in re.findall(r"#\[(blink|default)\]", text):
                self.assertNotEqual(opened, tag == "blink")
                opened = tag == "blink"
        stripped = [re.sub(r"#\[[a-z]+\]", "", text) for text, _ in frames]
        self.assertEqual(stripped, plain)
        # the frames that show part of the rung entry mark it
        self.assertTrue(any("#[blink]\u266bbeta" in text for text, _ in frames))

    def test_hash_in_project_is_escaped(self):
        record = self.rung()
        # '####': the status line expands the band once more (#{E:@plaude_mute})
        self.assertEqual(bare(threads.cue(record, project="de#mo", width=80, style="blink")),
                         "[de##mo: \u266aalpha]")
        self.assertIn("de#{l:####}mo", threads.cue(record, project="de#mo", width=80, style=""))
        self.assertEqual(threads.cue(record, project="de#mo", width=80), "[de#mo: \u266aalpha]")

    def test_percent_in_project_and_label_is_escaped(self):
        # E: (#{E:@plaude_mute}) runs strftime: '%' as '%%', or p%H draws as the hour
        record = threads.sanitize({"threads": {"1": {"label": "50%off", "last": 1.0}},
                                   "decls": [[1, 1.0]]})
        text = threads.cue(record, project="p%H#(x)", width=80, style="")
        self.assertIn("[p%%H#{l:####}(x):", text)
        self.assertEqual(threads.tmux_text("a#%b"), "a#{l:####}%%b")
        self.assertEqual(threads.cue(record, project="p%H", width=80), "[p%H: \u266a50-off]")

    def test_label_width_lives_in_the_tmux_conf(self):
        with open(os.path.join(ROOT, "plaude.tmux.conf"), encoding="utf-8") as h:
            conf = h.read()
        self.assertRegex(conf, r"(?m)^set-option -g @plaude_label_width 16$")
        self.assertNotRegex(conf, r"(?m)^set-option -g @plaude_linger ")  # no timed linger
        self.assertRegex(conf, r"(?m)^set-option -g @plaude_linger_style blink$")
        self.assertRegex(conf, r"(?m)^set-option -g status-interval 1$")
        self.assertIn('#{?@plaude_tick,#(if [ -f "#{@plaude_mute_bin}" ]; then sh "#{@plaude_mute_bin}" tick', conf)
        # no label cap of its own in the code: the band passes the option
        with open(os.path.join(ROOT, "hooks", "threads.py"), encoding="utf-8") as h:
            code = h.read()
        self.assertNotIn("CUE_LABEL", code)
        with open(os.path.join(ROOT, "bin", "plaude-mute"), encoding="utf-8") as h:
            self.assertIn("@plaude_label_width", h.read())
        record = threads.sanitize({"threads": {"1": {"label": "abcdefghijklmnopqrstuvwxyz"}},
                                   "decls": [[1, 1.0]]})
        self.assertEqual(threads.cue(record, width=80, label_width=16),
                         "[\u266aabcdefghijklmnop]")
        self.assertEqual(threads.cue(record, width=80, label_width=15),
                         "[\u266aabcdefghijklmno]")

    def test_labels_keep_their_width_whatever_the_thread_count(self):
        # Regression: labels shrank (16 down to 10) as threads were added and the band
        # ran out of room; now each keeps the label width and the band marches instead.
        names = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta"]
        for count in (1, 3, 6):
            record = threads.sanitize({
                "threads": {str(n): {"label": names[n - 1] + " topic label long"}
                            for n in range(1, count + 1)},
                "decls": [[n, 1.0] for n in range(1, count + 1)]})
            want = [threads.glyph(n) + threads.slug(names[n - 1] + " topic label long")[:16]
                    for n in range(1, count + 1)]
            self.assertTrue(all(len(w) - len(threads.glyph(n)) == 16
                                for n, w in enumerate(want, 1)))
            full = threads.cue(record, project="demo", width=1000, label_width=16)
            self.assertEqual(full, "[demo: " + ", ".join(want) + "]")
            loop_len = len(full) + threads.MARQUEE_GAP
            for width in (25, 40):
                # the first cell of each second's frame, over one round, is the whole band
                seen = "".join(threads.cue(record, project="demo", width=width,
                                           label_width=16, now=t)[0]
                               for t in range(loop_len))
                if len(full) > width:
                    self.assertEqual(seen, full + " " * threads.MARQUEE_GAP, (count, width))
                else:
                    self.assertEqual(threads.cue(record, project="demo", width=width,
                                                 label_width=16), full)

    def test_band_command(self):
        threads.declare("s", 2, "beta")
        with threads.locked("s"):
            record = threads.load("s")
            threads.played(record, 2)
            threads.consume(record)
            threads.save("s", record)
        cmd = [sys.executable, os.path.join(ROOT, "hooks", "threads.py"), "band",
               "--width", "80", "--project", "demo", "--label-width", "16"]
        run = lambda *extra: [bare(line) for line in subprocess.run(
            cmd + list(extra), stdout=subprocess.PIPE, universal_newlines=True).stdout.splitlines()]
        # line 3: the session drawn, for plaude-mute to find its pane
        self.assertEqual(run(), ["[demo: #[blink]\u266bbeta#[default]]", "0", "s"])
        self.assertEqual(run("--style", "reverse"),
                         ["[demo: #[reverse]\u266bbeta#[default]]", "0", "s"])
        with threads.locked("s"):
            record = threads.load("s")
            threads.seen(record)
            threads.save("s", record)
        self.assertEqual(run(), ["[demo]", "0", "s"])


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class BandOnTmux(Base):
    """The real mechanism, on an isolated tmux server read through a client attached
    inside another one: the lingering entry is drawn blinking, the ticks redraw it and
    end it on time, then stop."""

    def setUp(self):
        super().setUp()
        self.sockdir = os.path.join(os.environ["TMUX_TMPDIR"], "tmux-%d" % os.getuid())
        tag = "%d-%d" % (os.getpid(), int(time.time() * 1000) % 100000)
        self.inner = "plaude-bandtest-" + tag   # a plaude server: sync reaches it
        self.outer = "bandouter-" + tag         # the terminal it is seen in
        # PATH as the suite has it: its first plaude-mute is hermetic.py's decoy, so a
        # call back through PATH, not this checkout's script, shows in the log
        self.env = dict(os.environ, TERM="xterm-256color")
        self.env.pop("CLAUDE_CODE_SESSION_ID", None)
        # the sessions these tests declare run on the inner server
        os.environ["TMUX"] = os.path.join(self.sockdir, self.inner) + ",1,0"
        self.addCleanup(os.environ.pop, "TMUX", None)

    def tmux(self, name, *args):
        return subprocess.run(["tmux", "-L", name] + list(args), env=self.env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True)

    def option(self, name):
        return self.tmux(self.inner, "show-options", "-gqv", name).stdout.rstrip("\n")

    def wait(self, check, timeout=10.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if check():
                return True
            time.sleep(0.1)
        return check()

    def test_band_follows_mute(self):
        """Muted, a thread declared through plaude-thread is on the band in braille; the
        toggle's own sync brings the notes back, and muting again the dots."""
        conf = os.path.join(ROOT, "plaude.tmux.conf")
        self.assertEqual(self.tmux(self.inner, "-f", conf, "new-session", "-d", "-s", "demo",
                                   "-x", "80", "-y", "10").returncode, 0)
        self.addCleanup(self.tmux, self.inner, "kill-server")
        self.tmux(self.inner, "set-option", "-g", "@plaude_project", "demo")
        mute = os.path.join(ROOT, "bin", "plaude-mute")
        toggle = lambda: subprocess.run(["sh", mute], env=self.env, stdout=subprocess.PIPE,
                                        universal_newlines=True).stdout.strip()
        self.assertEqual(toggle(), "muted")
        env = dict(self.env, CLAUDE_CODE_SESSION_ID="band-s", TMUX=os.environ["TMUX"])
        self.assertEqual(subprocess.run([sys.executable, THREAD, "3", "gamma"], env=env,
                                        stdout=subprocess.PIPE, universal_newlines=True
                                        ).stdout.split("\n")[0], "3")
        band = lambda: bare(self.option("@plaude_mute"))
        self.assertTrue(self.wait(lambda: band() == "[demo: \u2807gamma]"), band())
        self.assertEqual(toggle(), "unmuted")
        self.assertEqual(band(), "[demo: \u266b\u266agamma]")
        self.assertEqual(toggle(), "muted")
        self.assertEqual(band(), "[demo: \u2807gamma]")

    def test_rung_thread_blinks_until_the_next_prompt(self):
        log = os.environ.get("PLAUDE_TEST_NOTIFY_LOG", "")
        # what earlier tests logged: their servers have no @plaude_mute_bin
        before = os.path.getsize(log) if os.path.exists(log) else 0
        conf = os.path.join(ROOT, "plaude.tmux.conf")
        self.assertEqual(self.tmux(self.inner, "-f", conf, "new-session", "-d", "-s", "demo",
                                   "-x", "80", "-y", "10").returncode, 0)
        self.addCleanup(self.tmux, self.inner, "kill-server")
        self.tmux(self.inner, "set-option", "-g", "@plaude_project", "demo")
        # as plaude sets it at its start; without it the bar calls the plaude-mute on PATH
        self.tmux(self.inner, "set-option", "-g", "@plaude_mute_bin", MUTE)
        inner_sock = os.path.join(self.sockdir, self.inner)
        self.assertEqual(self.tmux(self.outer, "-f", os.devnull, "new-session", "-d", "-s", "o",
                                   "-x", "100", "-y", "6",
                                   "env -u TMUX tmux -S %s attach -t demo" % inner_sock
                                   ).returncode, 0)
        self.addCleanup(self.tmux, self.outer, "kill-server")
        self.assertTrue(self.wait(lambda: self.tmux(self.inner, "list-clients").stdout.strip()))
        # a thread that just rang, as the notify hook leaves it, then its sync
        threads.declare("s", 2, "beta")
        with threads.locked("s"):
            record = threads.load("s")
            threads.played(record, 2)
            threads.consume(record)
            threads.save("s", record)
        subprocess.run(["sh", os.path.join(ROOT, "bin", "plaude-mute"), "sync"], env=self.env)
        self.assertEqual(bare(self.option("@plaude_mute")), "[demo: #[blink]\u266bbeta#[default]]")
        self.assertEqual(self.option("@plaude_mute_bin"),
                         os.path.realpath(os.path.join(ROOT, "bin", "plaude-mute")))
        # still: the terminal blinks it, no tick runs
        self.assertEqual(self.option("@plaude_tick"), "")
        # drawn blinking (SGR 5) on the status line of the attached client
        screen = lambda: self.tmux(self.outer, "capture-pane", "-e", "-p", "-t", "o").stdout
        self.assertTrue(self.wait(lambda: "\x1b[5m\u266bbeta" in screen(), 5), screen())
        time.sleep(1.5)  # time alone does not end it
        self.assertEqual(bare(self.option("@plaude_mute")), "[demo: #[blink]\u266bbeta#[default]]")
        # the user's next prompt: the UserPromptSubmit hook clears it and redraws the band
        data = {"hook_event_name": "UserPromptSubmit", "cwd": "/x/demo", "session_id": "s",
                "prompt": "next"}
        p = subprocess.run([sys.executable, HOOK], input=json.dumps(data), env=self.env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(self.wait(lambda: bare(self.option("@plaude_mute")) == "[demo]", 8),
                        self.option("@plaude_mute"))
        self.assertTrue(self.wait(lambda: "beta" not in screen(), 3), screen())
        if os.path.exists(log):
            with open(log, encoding="utf-8") as handle:
                handle.seek(before)
                self.assertNotIn("plaude-mute(PATH)", handle.read())


SEL = "bg=bright#{s/.*bg=//;s/,.*//:status-style}"  # plaude.tmux.conf's @plaude_sel_style


def owned_runs(text):
    """[(range or None, drawn text)] of a band format: each run of cells under one click
    range, in order (styles and the selected-thread conditionals dropped)."""
    runs, current = [], None
    for token in re.split(r"(#\[[^\]]*\]|" + SEL_RE + ")", text):
        if token.startswith("#[range=user|"):
            current = token[len("#[range=user|"):-1]
        elif token == "#[norange]":
            current = None
        elif token.startswith("#[") or token.startswith("#{?"):
            continue
        elif token:
            if runs and runs[-1][0] == current:
                runs[-1] = (current, runs[-1][1] + token)
            else:
                runs.append((current, token))
    return runs


class BandClick(Base):
    """The band's click ranges: the project head mutes, thread n's entry is plaude_t<n>
    (its chat, plaude-mute click), the rest none; the thread the claude shows
    (@plaude_sel) is drawn in @plaude_sel_style."""

    def record(self):
        record = threads.sanitize({"threads": {"1": {"label": "alpha", "last": 1.0},
                                               "2": {"label": "beta", "last": 1.0},
                                               "3": {"label": "gamma", "last": 1.0}},
                                   "decls": [[1, 1.0], [3, 1.0]]})
        threads.played(record, 2, now=100.0)
        return record

    def test_each_entry_is_its_own_range(self):
        text, _ = threads.band(self.record(), project="demo", width=80, linger=True,
                               style="blink", sel_style=SEL, now=100.0)
        self.assertEqual(owned_runs(text), [
            ("plaude_mute", "[demo:"), (None, " "),  # closed a cell early: see below
            ("plaude_t1", "\u266aalpha"), (None, ", "),
            ("plaude_t2", "\u266bbeta"), (None, ", "),
            ("plaude_t3", "\u266b\u266agamma"), (None, "]")])
        # every thread run, and only those, says how to draw it when selected
        for n in (1, 2, 3):
            self.assertEqual(text.count("#{?#{==:%s,%d},#[%s],}"
                                        % (threads.SEL_FORMAT, n, SEL)), 1)
        self.assertEqual(text.count("@plaude_sel"), 3)
        # the lingering one still blinks, inside its range
        self.assertIn("#[blink]\u266bbeta#[default]#[norange]", text)

    def test_range_closed_a_cell_early_before_the_next_range(self):
        # tmux 3.4 counts the cell past a range's end as the range's: the head's
        # range ends before its last cell, so the first glyph cell is the thread's
        text, _ = threads.band(self.record(), project="demo", width=80, linger=True,
                               style="blink", now=100.0)
        self.assertTrue(text.startswith("#[range=user|plaude_mute][demo:#[norange] "
                                        "#[range=user|plaude_t1]\u266aalpha#[norange],"),
                        text)

    def test_no_sel_style_no_conditionals(self):
        text, _ = threads.band(self.record(), project="demo", width=80, linger=True,
                               style="blink", now=100.0)
        self.assertNotIn("@plaude_sel", text)
        self.assertNotIn("range", threads.cue(self.record(), project="demo", width=80))

    def test_unowned_entry_has_no_range(self):
        record = self.record()
        record["tasks"] = {"t-x": None}
        record["running"] = ["t-x"]
        if not threads.unowned(record):
            self.skipTest("no unowned task in this record shape")
        runs = owned_runs(threads.band(record, project="demo", width=80, linger=True,
                                       style="blink", now=100.0)[0])
        self.assertEqual(runs[-1], (None, ", ?]"))

    def test_waiting_mark_is_coloured_inside_its_range(self):
        record = self.record()
        record["threads"]["3"].update(state=threads.WAIT)
        draw = lambda **kw: threads.band(record, project="demo", linger=True, style="blink",
                                         sel_style=SEL, **kw)[0]
        text = draw(width=80, now=100.0)
        mark, selected = threads.mark_style(3, SEL), "#{?#{==:%s,3},#[%s],}" % (
            threads.SEL_FORMAT, SEL)
        # the "?" alone in its colour, then the selected style again for what follows
        self.assertIn("\u266b\u266a #[default]%s%s?#[default]%s gamma#[default]"
                      % (selected, mark, selected), text)
        self.assertEqual(owned_runs(text)[-2], ("plaude_t3", "\u266b\u266a ? gamma"))
        self.assertEqual(text.count("#[fg="), 1)
        self.assertNotIn("#[", threads.cue(record, project="demo", width=80))
        self.assertNotIn("@plaude_sel_style", threads.mark_style(3, None))
        width = 9
        plain = lambda t: threads.cue(record, project="demo", width=width, linger=True, now=t)
        seen = 0
        for t in range(60):
            text = draw(width=width, now=t)
            self.assertEqual("".join(d for _, d in owned_runs(text)), plain(t))
            self.assertEqual(text.count("#[fg="), plain(t).count("?"), text)
            seen += plain(t).count("?")
        self.assertTrue(seen)

    def test_cut_entries_keep_their_range_while_marching(self):
        record = self.record()
        full = threads.cue(record, project="demo", width=500, linger=True, now=100.0)
        loop = full + " " * threads.MARQUEE_GAP
        entries = {"plaude_mute": "[demo: ", "plaude_t1": "\u266aalpha",
                   "plaude_t2": "\u266bbeta", "plaude_t3": "\u266b\u266agamma"}
        width, cut = 9, set()
        for t in range(len(loop)):
            text, moving = threads.band(record, project="demo", width=width, linger=True,
                                        style="blink", sel_style=SEL, now=t)
            self.assertTrue(moving)
            runs = owned_runs(text)
            self.assertEqual("".join(drawn for _, drawn in runs),
                             threads.cue(record, project="demo", width=width, linger=True,
                                         now=t))
            # ranges never nest or dangle: opened and closed in turn, closed at the end
            tags = re.findall(r"#\[(range=user\|\w+|norange)\]", text)
            self.assertEqual(tags[-1], "norange", text)
            for before, after in zip(tags, tags[1:]):
                self.assertFalse(before.startswith("range") and after.startswith("range"),
                                 text)
            for name, drawn in runs:
                if name is None:
                    self.assertNotRegex(drawn, r"[a-z]", text)
                    continue
                self.assertIn(drawn, entries[name], (t, text))
                if name != "plaude_mute" and drawn != entries[name]:
                    cut.add(name)
                    # a cut entry keeps its selected style too
                    self.assertIn(threads.SEL_FORMAT + ",%s" % name[len("plaude_t"):],
                                  text)
        self.assertEqual(cut, {"plaude_t1", "plaude_t2", "plaude_t3"})

    def test_byte_budget(self):
        record = threads.sanitize({
            "threads": {str(n): {"label": "a rather long topic label %d" % n, "last": 1.0}
                        for n in range(1, 10)},
            "decls": [[n, 1.0] for n in range(1, 10)]})
        for width in (40, 1000):
            text, _ = threads.band(record, project="a-project-name", width=width,
                                   linger=True, style="blink", sel_style=SEL, label_width=16)
            self.assertLess(len(text.encode("utf-8")), 4096, len(text.encode("utf-8")))
        for name in re.findall(r"#\[range=user\|(\w+)\]", text):
            self.assertLessEqual(len(name), 15)  # tmux 3.4 keeps 15 bytes of a user range
        self.assertEqual(len(re.findall(r"plaude_t\d", text)), 9)

    def test_seen_one_thread(self):
        record = self.record()
        record["threads"]["3"]["blink"] = True
        self.assertTrue(threads.seen(record, 2))
        self.assertNotIn("blink", record["threads"]["2"])
        self.assertIs(record["threads"]["3"].get("blink"), True)  # only the clicked one
        self.assertFalse(threads.seen(record, 2))

    def test_band_keeps_the_thread_shown(self):
        record = self.record()
        threads.seen(record)  # 2 rang and was seen: off the band, but for its chat
        draw = lambda **kw: threads.band(record, project="demo", width=80, linger=True,
                                         style="blink", sel_style=SEL, **kw)[0]
        self.assertNotIn("plaude_t2", draw())
        self.assertIn("#[range=user|plaude_t2]", draw(shown=[2]))
        self.assertNotIn("#[blink]", draw(shown=[2]))
        self.assertNotIn("plaude_t7", draw(shown=[7]))  # no such thread
        self.assertEqual(draw(shown=[3]), draw())  # active: there once
        threads.played(record, 2)  # it finishes while shown: it blinks as ever
        self.assertIn("#[blink]", draw(shown=[2]))
        self.assertEqual(threads.parse_shown("a=2,3 b=x c="), {"a": [2, 3], "b": [], "c": []})

    def test_seen_command_clears_the_clicked_threads_blink(self):
        threads.declare("s", 2, "beta")
        threads.declare("s", 3, "gamma", mark=threads.WAIT)  # waiting: no blink
        with threads.locked("s"):
            record = threads.load("s")
            threads.played(record, 2)
            threads.save("s", record)
        cmd = [sys.executable, os.path.join(ROOT, "hooks", "threads.py"), "seen"]
        run = lambda *a: subprocess.run(cmd + list(a), stdout=subprocess.PIPE,
                                        universal_newlines=True).stdout.strip()
        self.assertEqual(run("3", "--session", "s"), "0")  # nothing blinks to stop
        self.assertEqual(threads.lingering(threads.load("s")), [2])
        self.assertEqual(run("2"), "1")  # no session: the one the band shows
        self.assertEqual(threads.lingering(threads.load("s")), [])
        self.assertEqual(run("2"), "0")
        self.assertEqual(run("x"), "0")

    def test_conf_wires_the_click(self):
        with open(os.path.join(ROOT, "plaude.tmux.conf"), encoding="utf-8") as h:
            conf = h.read()
        self.assertRegex(conf, r"(?m)^set-option -g mouse on$")
        self.assertIn("set-option -g @plaude_sel_style '%s'" % SEL, conf)
        self.assertIn("#{E:@plaude_mute}", conf)
        binding = [line for line in conf.splitlines()
                   if line.startswith("bind-key -n MouseDown1Status")]
        self.assertEqual(len(binding), 1)
        self.assertIn('if-shell -F "#{m:plaude_*,#{mouse_status_range}}"', binding[0])
        self.assertEqual(binding[0].count(
            'click \\"#{mouse_status_range}\\" \\"#{socket_path}\\" \\"#{window_id}\\"'), 2)
        self.assertTrue(binding[0].endswith('"select-window -t="'))
        self.assertNotRegex(conf, r"(?m)^bind-key -n (Double|Triple|M-)")


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class BandClickOnTmux(Base):
    """A real click on a real status line: thread 2's entry asks the window's claude
    for its chat (@plaude_req) and stops its blink; the head still mutes; the selected
    thread is drawn in the bright shade of the band's colour."""

    tmux, option, wait = BandOnTmux.tmux, BandOnTmux.option, BandOnTmux.wait

    def setUp(self):
        Base.setUp(self)
        self.sockdir = os.path.join(os.environ["TMUX_TMPDIR"], "tmux-%d" % os.getuid())
        tag = "%d-%d" % (os.getpid(), int(time.time() * 1000) % 100000)
        self.inner = "plaude-clicktest-" + tag   # a plaude server: sync reaches it
        self.outer = "clickouter-" + tag
        self.env = dict(os.environ, TERM="xterm-256color")
        self.env.pop("CLAUDE_CODE_SESSION_ID", None)
        # the sessions these tests declare run on the inner server
        os.environ["TMUX"] = os.path.join(self.sockdir, self.inner) + ",1,0"
        self.addCleanup(os.environ.pop, "TMUX", None)

    def test_click_asks_for_the_chat_and_stops_the_blink(self):
        conf = os.path.join(ROOT, "plaude.tmux.conf")
        self.assertEqual(self.tmux(self.inner, "-f", conf, "new-session", "-d", "-s", "demo",
                                   "-x", "80", "-y", "10", "sleep 600").returncode, 0)
        self.addCleanup(self.tmux, self.inner, "kill-server")
        self.assertEqual(self.option("mouse"), "on")
        self.tmux(self.inner, "set-option", "-g", "@plaude_project", "demo")
        self.tmux(self.inner, "set-option", "-t", "demo", "status-style", "fg=white,bg=blue")
        # claude's pane, as mods/thread-chat leaves it: on thread 3's chat
        self.tmux(self.inner, "set-option", "-p", "-t", "demo", "@plaude_sel", "3")
        threads.declare("s", 2, "beta")
        threads.declare("s", 3, "gamma")
        with threads.locked("s"):
            record = threads.load("s")
            threads.played(record, 2)
            threads.save("s", record)
        subprocess.run(["sh", MUTE, "sync"], env=self.env)
        self.assertIn("#[range=user|plaude_t2]", self.option("@plaude_mute"))
        inner_sock = os.path.join(self.sockdir, self.inner)
        self.assertEqual(self.tmux(self.outer, "-f", os.devnull, "new-session", "-d", "-s", "o",
                                   "-x", "80", "-y", "10",
                                   "env -u TMUX tmux -S %s attach -t demo" % inner_sock
                                   ).returncode, 0)
        self.addCleanup(self.tmux, self.outer, "kill-server")
        self.assertTrue(self.wait(lambda: self.tmux(self.inner, "list-clients").stdout.strip()))
        screen = lambda: self.tmux(self.outer, "capture-pane", "-e", "-p", "-t", "o").stdout
        # thread 3, the selected one, in brightblue (SGR 104) on the blue band
        self.assertTrue(self.wait(lambda: "\x1b[104m\u266b\u266agamma" in screen(), 5),
                        screen())
        row = lambda: self.tmux(self.outer, "capture-pane", "-p", "-t", "o"
                                ).stdout.splitlines()[-1]
        self.assertTrue(self.wait(lambda: "beta" in row(), 5), row())
        req = lambda: self.tmux(self.inner, "display", "-p", "-t", "demo",
                                "#{@plaude_req}").stdout.strip()

        def click(x, presses=1):  # x: 0-based column on the bottom row, as SGR's 1-based
            time.sleep(0.6)  # past tmux's double-click time: not one with the last click
            self.tmux(self.outer, "send-keys", "-t", "o", "-l",
                      "\x1b[<0;%d;10M\x1b[<0;%d;10m" % (x + 1, x + 1) * presses)

        line = row()
        # thread 3 (active: it stays): its first glyph cell, then its label
        for x in (line.index("\u266b\u266agamma"), line.index("gamma") + 2):
            self.tmux(self.inner, "set-option", "-p", "-u", "-t", "demo", "@plaude_req")
            click(x)
            self.assertTrue(self.wait(lambda: req() == "3", 5), (x, line, req()))
        self.assertEqual(threads.lingering(threads.load("s")), [2])  # 2 still blinks
        # the second press of a double click does nothing. Both presses go in one write,
        # so no delay here can part them; the handler, slower than the double-click time
        # as on a busy computer, logs each click it is run for
        log = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "clicks")
        slow = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "slow-mute")
        with open(slow, "w", encoding="utf-8") as h:
            h.write('echo "$2" >> "%s"\nsleep 0.5\nexec sh "%s" "$@"\n' % (log, MUTE))
        self.tmux(self.inner, "set-option", "-g", "@plaude_mute_bin", slow)
        self.tmux(self.inner, "set-option", "-p", "-u", "-t", "demo", "@plaude_req")
        click(x, presses=2)
        self.assertTrue(self.wait(lambda: req() == "3", 5), req())
        # thread 2, which rang and blinks: its chat, and seen
        click(line.index("beta"))
        self.assertTrue(self.wait(lambda: req() == "2", 5), (line, req()))
        with open(log, encoding="utf-8") as h:  # the double click before it: once
            self.assertEqual(h.read().split(), ["plaude_t3", "plaude_t2"])
        # seen: no longer blinking, so (not active, not lingering) it leaves the band
        self.assertTrue(self.wait(lambda: "beta" not in self.option("@plaude_mute"), 5),
                        self.option("@plaude_mute"))
        self.assertEqual(threads.lingering(threads.load("s")), [])
        # the head still mutes
        flag = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "plaude-muted")
        self.assertFalse(os.path.exists(flag))
        self.tmux(self.inner, "set-option", "-p", "-u", "-t", "demo", "@plaude_req")
        click(row().index("demo") + 1)
        self.assertTrue(self.wait(lambda: os.path.exists(flag), 5))
        self.assertEqual(req(), "")  # and asks for no chat

    def attach(self, session):
        """A client of the inner server's `session`, seen in an outer server's pane:
        (screen with SGR, bottom row)."""
        inner_sock = os.path.join(self.sockdir, self.inner)
        self.assertEqual(self.tmux(self.outer, "-f", os.devnull, "new-session", "-d", "-s", "o",
                                   "-x", "80", "-y", "10",
                                   "env -u TMUX tmux -S %s attach -t %s" % (inner_sock, session)
                                   ).returncode, 0)
        self.addCleanup(self.tmux, self.outer, "kill-server")
        self.assertTrue(self.wait(lambda: self.tmux(self.inner, "list-clients").stdout.strip()))
        screen = lambda: self.tmux(self.outer, "capture-pane", "-e", "-p", "-t", "o").stdout
        row = lambda: self.tmux(self.outer, "capture-pane", "-p", "-t", "o"
                                ).stdout.splitlines()[-1]
        return screen, row

    def click_at(self, x):
        time.sleep(0.6)  # past tmux's double-click time: a single click
        self.tmux(self.outer, "send-keys", "-t", "o", "-l",
                  "\x1b[<0;%d;10M\x1b[<0;%d;10m" % (x + 1, x + 1))

    def test_waiting_mark_shows_on_every_band_colour(self):
        conf = os.path.join(ROOT, "plaude.tmux.conf")
        self.assertEqual(self.tmux(self.inner, "-f", conf, "new-session", "-d", "-s", "demo",
                                   "-x", "80", "-y", "10", "sleep 600").returncode, 0)
        self.addCleanup(self.tmux, self.inner, "kill-server")
        self.tmux(self.inner, "set-option", "-g", "@plaude_project", "demo")
        threads.declare("s", 2, "beta", mark=threads.WAIT)
        subprocess.run(["sh", MUTE, "sync"], env=self.env)
        screen, _ = self.attach("demo")
        yellow, red = "38;5;226", "38;5;88"
        # band colour, its SGR background, the mark's colour unselected and selected
        for colour, sgr, plain, chosen in (
                ("green", 42, yellow, red), ("blue", 44, yellow, yellow),
                ("magenta", 45, yellow, yellow), ("cyan", 46, yellow, red),
                ("yellow", 43, red, red), ("red", 41, yellow, yellow)):
            self.tmux(self.inner, "set-option", "-t", "demo", "status-style",
                      "fg=%s,bg=%s" % ("black" if colour in ("green", "cyan", "yellow")
                                       else "white", colour))  # plantui.band_style()
            for sel, want, back in (("0", plain, sgr), ("2", chosen, sgr + 60)):
                self.tmux(self.inner, "set-option", "-p", "-t", "demo", "@plaude_sel", sel)

                def drawn():
                    """(mark's fg, its bg, the bg after it) as the client shows them."""
                    state, out = {}, []
                    for token in re.split(r"(\x1b\[[0-9;]*m)", screen().splitlines()[-1]):
                        if not token.startswith("\x1b"):
                            out.extend((c, dict(state)) for c in token)
                            continue
                        codes = token[2:-1].split(";")
                        while codes:
                            code = int(codes.pop(0) or 0)
                            if code == 0:
                                state.clear()
                            elif code in (38, 48):
                                state["fg" if code == 38 else "bg"] = "%d;%s;%s" % (
                                    code, codes.pop(0), codes.pop(0))
                            elif 30 <= code <= 39 or 90 <= code <= 97:
                                state["fg"] = str(code)
                            elif 40 <= code <= 49 or 100 <= code <= 107:
                                state["bg"] = str(code)
                    line = "".join(c for c, _ in out)
                    if " ? beta" not in line:
                        return None
                    at = line.index(" ? beta") + 1
                    return (out[at][1].get("fg"), out[at][1].get("bg"),
                            out[at + 2][1].get("bg"), out[at + 2][1].get("fg") == want)

                expected = (want, str(back), str(back), False)
                self.assertTrue(self.wait(lambda: drawn() == expected, 5),
                                (colour, sel, drawn(), expected, screen()))

    def test_click_goes_to_the_claude_of_the_session_the_band_draws(self):
        """Two sessions on one server: the band draws session s, whose claude runs
        in session `work`, while the client views `demo` (another Claude session). The
        highlight is work's chat, a click asks work's claude and shows it."""
        conf = os.path.join(ROOT, "plaude.tmux.conf")
        for name in ("demo", "work"):
            self.assertEqual(self.tmux(self.inner, "-f", conf, "new-session", "-d", "-s", name,
                                       "-x", "80", "-y", "10", "sleep 600").returncode, 0)
        self.addCleanup(self.tmux, self.inner, "kill-server")
        self.tmux(self.inner, "set-option", "-g", "@plaude_project", "demo")
        self.tmux(self.inner, "set-option", "-g", "status-style", "fg=white,bg=blue")
        pane = lambda name: self.tmux(self.inner, "display", "-p", "-t", name,
                                      "#{pane_id}").stdout.strip()
        work, demo = pane("work"), pane("demo")
        # as mods/thread-chat leaves them: demo's claude on thread 2 of another session,
        # work's on thread 3 of s
        for p, sid, sel in ((demo, "other", "2"), (work, "s", "3")):
            self.tmux(self.inner, "set-option", "-p", "-t", p, "@plaude_session", sid)
            self.tmux(self.inner, "set-option", "-p", "-t", p, "@plaude_sel", sel)
        threads.declare("s", 2, "beta")
        threads.declare("s", 3, "gamma")
        subprocess.run(["sh", MUTE, "sync"], env=self.env)
        self.assertEqual(self.option("@plaude_band_pane"), work)
        self.assertEqual(self.option("@plaude_band_sel"), "3")
        screen, row = self.attach("demo")
        # work's thread 3 is highlighted, not demo's 2
        self.assertTrue(self.wait(lambda: "\x1b[104m\u266b\u266agamma" in screen(), 5),
                        screen())
        self.assertNotIn("\x1b[104m\u266bbeta", screen())
        # the chat changes: the mod mirrors @plaude_sel into @plaude_band_sel
        self.tmux(self.inner, "set-option", "-p", "-t", work, "@plaude_sel", "2", ";",
                  "if-shell", "-F", "#{==:#{@plaude_band_pane},%s}" % work,
                  "set-option -g @plaude_band_sel 2")
        self.assertEqual(self.option("@plaude_band_sel"), "2")
        self.assertTrue(self.wait(lambda: "\x1b[104m\u266bbeta" in screen(), 5), screen())
        req = lambda p: self.tmux(self.inner, "display", "-p", "-t", p,
                                  "#{@plaude_req}").stdout.strip()
        line = row()
        # on main ("0", which tmux takes for false) a click reaches it all the same
        self.tmux(self.inner, "set-option", "-p", "-t", work, "@plaude_sel", "0")
        self.click_at(line.index("gamma"))
        self.assertTrue(self.wait(lambda: req(work) == "3", 5), (line, req(work)))
        self.assertEqual(req(demo), "")
        # and the client now shows work
        self.assertTrue(self.wait(lambda: self.tmux(
            self.inner, "list-clients", "-F", "#{client_session}").stdout.strip() == "work", 5))
        # work's claude gone (its pane options unset): back to the viewed window's
        for opt in ("@plaude_session", "@plaude_sel"):
            self.tmux(self.inner, "set-option", "-p", "-u", "-t", work, opt)
        subprocess.run(["sh", MUTE, "sync"], env=self.env)
        self.assertEqual(self.option("@plaude_band_pane"), "")
        self.assertEqual(self.option("@plaude_band_sel"), "")

    def test_a_finished_thread_stays_while_its_chat_is_shown(self):
        conf = os.path.join(ROOT, "plaude.tmux.conf")
        for name in ("demo", "tree"):
            self.assertEqual(self.tmux(self.inner, "-f", conf, "new-session", "-d", "-s", name,
                                       "-x", "80", "-y", "10", "sleep 600").returncode, 0)
        self.addCleanup(self.tmux, self.inner, "kill-server")
        self.tmux(self.inner, "set-option", "-g", "@plaude_project", "demo")
        pane = lambda **kw: [self.tmux(self.inner, "set-option", "-p", "-t", "demo",
                                       "@plaude_" + k, v) for k, v in kw.items()]
        req = lambda: self.tmux(self.inner, "display", "-p", "-t", "demo",
                                "#{@plaude_req}").stdout.strip()
        mute = lambda *a: subprocess.run(["sh", MUTE] + list(a), env=self.env)
        band = lambda: self.option("@plaude_mute")
        pane(session="s", sel="0", req="")
        threads.declare("s", 2, "beta")
        threads.declare("s", 3, "gamma")
        with threads.locked("s"):
            record = threads.load("s")
            threads.played(record, 2)
            threads.save("s", record)
        mute("sync")
        _, row = self.attach("demo")
        self.assertTrue(self.wait(lambda: "beta" in row(), 5), row())
        # clicked: seen, and it stays from the click on, before the claude acts on it
        self.click_at(row().index("beta"))
        self.assertTrue(self.wait(lambda: req() == "2", 5), row())
        self.assertTrue(self.wait(lambda: "#[blink]" not in band(), 5), band())
        self.assertEqual(threads.lingering(threads.load("s")), [])
        self.assertIn("plaude_t2", band())
        pane(req="", sel="2")  # the claude shows it
        mute("seen", "s", "2")
        self.assertIn("plaude_t2", band())
        # finishing (again) while shown it blinks, and the user's prompt leaves it there
        with threads.locked("s"):
            record = threads.load("s")
            threads.played(record, 2)
            threads.save("s", record)
        mute("sync")
        self.assertIn("#[blink]", band())
        # its chat shown, but the client is elsewhere: a click shows it, no way back asked
        self.tmux(self.inner, "switch-client", "-t", "tree")
        client = lambda: self.tmux(self.inner, "list-clients", "-F",
                                   "#{client_session}").stdout.strip()
        self.assertTrue(self.wait(lambda: client() == "tree", 5))
        self.click_at(row().index("beta"))
        self.assertTrue(self.wait(lambda: client() == "demo", 5), client())
        self.assertTrue(self.wait(lambda: "#[blink]" not in band(), 5), band())
        self.assertEqual(req(), "")
        self.assertIn("plaude_t2", band())
        # clicked again: back to main; left, it goes
        self.click_at(row().index("beta"))
        self.assertTrue(self.wait(lambda: req() == "2", 5), row())
        self.assertIn("plaude_t2", band())
        pane(req="", sel="0")
        mute("seen", "s", "2")
        self.assertNotIn("plaude_t2", band())
        self.assertIn("plaude_t3", band())

    def test_project_text_is_never_a_format(self):
        """A project name with '%' and '#(...)' draws as itself, from the band and from
        plaude-mute's own fallback (no hooks/threads.py beside it): never the hour,
        never a command run."""
        conf = os.path.join(ROOT, "plaude.tmux.conf")
        self.assertEqual(self.tmux(self.inner, "-f", conf, "new-session", "-d", "-s", "demo",
                                   "-x", "80", "-y", "10", "sleep 600").returncode, 0)
        self.addCleanup(self.tmux, self.inner, "kill-server")
        marker = os.path.join(self.tmp, "ran")
        project = "p%%H#(touch %s)" % marker
        self.tmux(self.inner, "set-option", "-g", "@plaude_project", project)
        self.tmux(self.inner, "set-option", "-g", "status-right-length", "200")
        threads.declare("s", 1, "alpha")
        subprocess.run(["sh", MUTE, "sync"], env=self.env)
        screen, row = self.attach("demo")
        self.assertTrue(self.wait(lambda: "[p%H#(touch" in row(), 5), row())
        # the fallback: a lone copy, marked as this server's install
        lone = os.path.join(self.tmp, "lone")
        os.makedirs(os.path.join(lone, "bin"))
        shutil.copy(MUTE, os.path.join(lone, "bin"))
        shutil.copy(os.path.join(os.path.dirname(MUTE), "plaude-findpython"), os.path.join(lone, "bin"))
        self.tmux(self.inner, "set-option", "-g", "@plaude_tools_dir", os.path.realpath(lone))
        subprocess.run(["sh", os.path.join(lone, "bin", "plaude-mute"), "sync"], env=self.env)
        self.assertTrue(self.option("@plaude_mute").endswith(": ?]"), self.option("@plaude_mute"))
        self.assertTrue(self.wait(lambda: "[p%H#(touch" in row() and ": ?]" in row(), 5),
                        row())
        time.sleep(1.2)  # a status-interval: a #(...) would have run by now
        self.assertFalse(os.path.exists(marker))

    def test_hash_in_project_draws_as_one_hash(self):
        """A '#' draws as one '#' wherever it stands: before a '[', before the band's own
        style tags, doubled, at the end of the name (the band's drawn row, both from the
        band and from plaude-mute's fallback)."""
        conf = os.path.join(ROOT, "plaude.tmux.conf")
        self.assertEqual(self.tmux(self.inner, "-f", conf, "new-session", "-d", "-s", "demo",
                                   "-x", "80", "-y", "10", "sleep 600").returncode, 0)
        self.addCleanup(self.tmux, self.inner, "kill-server")
        self.tmux(self.inner, "set-option", "-g", "status-right-length", "200")
        threads.declare("s", 1, "alpha")
        screen, row = self.attach("demo")
        for project in ("#[fg=red]x", "a#b", "ab#", "a##b", "a#[b"):
            self.tmux(self.inner, "set-option", "-g", "@plaude_project", project)
            subprocess.run(["sh", MUTE, "sync"], env=self.env)
            self.assertTrue(self.wait(lambda: "[%s:" % project in row(), 5), (project, row()))

    def test_drag_in_a_shell_pane_still_copies(self):
        """With the mouse on, a drag over a pane whose program does not take the mouse
        (a shell) selects in copy-mode, and letting go copies: to tmux's buffer and,
        as OSC 52, to the terminal's clipboard."""
        import fcntl
        import pty
        import select
        import struct
        import termios
        conf = os.path.join(ROOT, "plaude.tmux.conf")
        self.assertEqual(self.tmux(self.inner, "-f", conf, "new-session", "-d", "-s", "demo",
                                   "-x", "80", "-y", "10",
                                   "sh -c 'echo hello world; sleep 600'").returncode, 0)
        self.addCleanup(self.tmux, self.inner, "kill-server")
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 10, 80, 0, 0))
        client = subprocess.Popen(["tmux", "-L", self.inner, "attach", "-t", "demo"],
                                  stdin=slave, stdout=slave, stderr=slave, env=self.env,
                                  start_new_session=True)
        os.close(slave)
        self.addCleanup(os.close, master)
        self.addCleanup(client.wait)
        self.addCleanup(client.kill)
        seen = []

        def drain(seconds):
            deadline = time.time() + seconds
            while time.time() < deadline:
                if select.select([master], [], [], 0.05)[0]:
                    try:
                        seen.append(os.read(master, 65536))
                    except OSError:
                        return
        drain(1.5)
        del seen[:]
        for event in (b"\x1b[<0;1;1M", b"\x1b[<32;3;1M", b"\x1b[<32;5;1M", b"\x1b[<0;5;1m"):
            os.write(master, event)
            drain(0.1)
        drain(0.8)
        self.assertEqual(self.tmux(self.inner, "show-buffer").stdout, "hell")
        self.assertIn(b"\x1b]52;;aGVsbA==", b"".join(seen))  # base64 of "hell"
        self.assertEqual(self.tmux(self.inner, "display", "-p", "#{pane_in_mode}"
                                   ).stdout.strip(), "0")  # copy-mode left on release


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class BandPerServer(Base):
    """Two projects, each its own tmux server with a live session: each band shows, and a
    click on it changes, only the sessions of its own server."""

    def setUp(self):
        super().setUp()
        self.env = dict(os.environ)
        self.env.pop("CLAUDE_CODE_SESSION_ID", None)
        self.addCleanup(os.environ.pop, "TMUX", None)
        tag = "%d-%d" % (os.getpid(), int(time.time() * 1000) % 100000)
        self.sock = {}
        for name in ("ent", "thesis"):
            self.sock[name] = os.path.join(tmux_sockdir(), "plaude-%s-%s" % (name, tag))
            self.assertEqual(self.tmux(name, "-f", os.devnull, "new-session", "-d", "-s", "x",
                                       "sleep 600").returncode, 0)
            self.addCleanup(self.tmux, name, "kill-server")
            self.tmux(name, "set-option", "-g", "@plaude_project", name)

    def tmux(self, name, *args):
        return subprocess.run(["tmux", "-S", self.sock[name]] + list(args), env=self.env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True)

    def declare(self, server, session, n, label, rang=False):
        os.environ["TMUX"] = self.sock[server] + ",1,0"
        threads.declare(session, n, label)
        if rang:
            with threads.locked(session):
                record = threads.load(session)
                threads.played(record, n)
                threads.save(session, record)
        del os.environ["TMUX"]

    def mute(self, *args):
        subprocess.run(["sh", MUTE] + list(args), env=self.env, stdout=subprocess.PIPE)

    def band(self, name):
        return bare(self.tmux(name, "show-options", "-gqv", "@plaude_mute").stdout.strip())

    def edit(self, session, **fields):
        record = threads.load(session)
        for key, value in fields.items():
            record.pop(key, None)
            if value is not None:
                record[key] = value
        with open(threads.state_path(session), "w", encoding="utf-8") as handle:
            json.dump(record, handle)

    def test_each_band_shows_only_its_own_threads(self):
        self.declare("ent", "e", 1, "alpha")
        self.mute("sync")
        self.assertEqual((self.band("ent"), self.band("thesis")),
                         ("[ent: \u266aalpha]", "[thesis]"))  # no session there: the project
        self.declare("thesis", "t", 2, "beta")
        self.mute("sync")
        both = ("[ent: \u266aalpha]", "[thesis: \u266bbeta]")
        self.assertEqual((self.band("ent"), self.band("thesis")), both)
        for name in self.sock:
            self.mute("tick", self.sock[name])
        self.assertEqual((self.band("ent"), self.band("thesis")), both)
        # a change in one leaves the other alone; of two on a server the latest is drawn
        self.declare("ent", "e2", 3, "gamma")
        self.mute("sync")
        self.assertEqual((self.band("ent"), self.band("thesis")),
                         ("[ent: \u266b\u266agamma]", both[1]))
        icon = lambda name: subprocess.run(
            ["sh", MUTE, "--icon", "", name, "", self.sock[name]], env=self.env,
            stdout=subprocess.PIPE, universal_newlines=True).stdout.strip()
        self.assertEqual(icon("thesis"), both[1])
        # a save without $TMUX keeps the server
        threads.declare("t", 2, "beta")
        self.assertEqual(threads.load("t")["server"], self.sock["thesis"])

    def test_click_stops_the_blink_in_its_own_server_only(self):
        self.declare("ent", "e", 2, "alpha", rang=True)
        self.declare("thesis", "t", 2, "beta", rang=True)  # the latest of all
        window = self.tmux("ent", "display", "-p", "-t", "x", "#{window_id}").stdout.strip()
        # the viewed claude runs a session the band does not draw: it is not asked
        self.tmux("ent", "set-option", "-p", "-t", "x", "@plaude_session", "other")
        self.tmux("ent", "set-option", "-p", "-t", "x", "@plaude_sel", "0")
        lingering = lambda: [threads.lingering(threads.load(s)) for s in ("e", "t")]
        self.mute("sync")
        self.assertEqual(lingering(), [[2], [2]])
        self.mute("click", "plaude_t2", self.sock["ent"], window)
        self.assertEqual(lingering(), [[], [2]])
        self.assertEqual(self.tmux("ent", "display", "-p", "-t", "x",
                                   "#{@plaude_req}").stdout.strip(), "")
        # before any sync of this version named the drawn session: still its own server's
        self.tmux("thesis", "set-option", "-gu", "@plaude_band_session")
        self.declare("ent", "e", 2, "alpha", rang=True)
        self.mute("click", "plaude_t2", self.sock["thesis"], "")
        self.assertEqual(lingering(), [[2], []])

    @unittest.skipUnless(os.path.isdir("/proc/self"), "no /proc")
    def test_record_without_a_server(self):
        def process(**env):
            child = subprocess.Popen(["sleep", "600"], env=dict(self.env, **env))
            self.addCleanup(child.wait)
            self.addCleanup(child.kill)
            self.assertTrue(BandOnTmux.wait(self, lambda: open(
                "/proc/%d/comm" % child.pid).read().strip() == "sleep"))
            return [child.pid, threads._proc_start(child.pid)]
        self.declare("ent", "old", 1, "alpha")
        self.edit("old", server=None, proc=process())  # unknown: on no band
        self.mute("sync")
        self.assertEqual((self.band("ent"), self.band("thesis")), ("[ent]", "[thesis]"))
        # its process says where it runs
        proc = process(TMUX=self.sock["ent"] + ",1,0")
        self.edit("old", proc=proc)
        self.mute("sync")
        self.assertEqual((self.band("ent"), self.band("thesis")),
                         ("[ent: \u266aalpha]", "[thesis]"))
        # resumed on ent by a process that has not saved yet: not on its old server
        self.edit("old", server=self.sock["thesis"], proc=[proc[0], proc[1] + 1])
        os.makedirs(os.path.join(self.config, "sessions"))
        with open(os.path.join(self.config, "sessions", "1.json"), "w") as handle:
            json.dump({"pid": proc[0], "sessionId": "old", "procStart": str(proc[1])}, handle)
        self.mute("sync")
        self.assertEqual((self.band("ent"), self.band("thesis")),
                         ("[ent: \u266aalpha]", "[thesis]"))


class Liveness(Base):
    """The band shows only a session that still runs: the process its record names
    (`proc`, stamped by save()) or Claude Code's session registry."""

    def waiting(self, session, mtime, proc="self"):
        threads.declare(session, 2, "band threads only", mark=threads.WAIT)
        record = threads.load(session)
        self.assertEqual(record.get("proc"), [os.getpid(), threads._proc_start(os.getpid())])
        if proc == "self":
            pass
        elif proc is None:
            record.pop("proc", None)
        else:
            record["proc"] = proc
        with open(threads.state_path(session), "w", encoding="utf-8") as handle:
            json.dump(record, handle)
        os.utime(threads.state_path(session), (mtime, mtime))

    def test_ended_session_shows_nothing(self):
        now = time.time()
        me = os.getpid()
        # the newest record names an ended process (same pid, another start: reused)
        self.waiting("dead", now, proc=[me, threads._proc_start(me) + 1])
        self.assertEqual(threads.cue(threads.latest_record(), project="ent"), "[ent]")
        self.assertEqual(threads.session_band(project="ent")[0], "[ent]")
        # an older record of a live session is the one shown
        self.waiting("alive", now - 60)
        self.assertEqual(threads.latest_record(), threads.load("alive"))
        self.assertEqual(threads.cue(threads.latest_record(), project="ent"),
                         "[ent: \u266b ? band-threads-only]")

    def test_unstamped_record_relies_on_the_registry(self):
        self.waiting("reg", time.time(), proc=None)
        self.assertEqual(threads.latest_record(), {})
        folder = os.path.join(self.config, "sessions")
        os.makedirs(folder)
        me = os.getpid()
        entry = {"pid": me, "sessionId": "reg", "procStart": str(threads._proc_start(me))}
        with open(os.path.join(folder, "%d.json" % me), "w") as handle:
            json.dump(entry, handle)
        self.assertEqual(threads.latest_record().get("threads", {}).get("2", {}).get("state"),
                         threads.WAIT)
        entry["procStart"] = str(threads._proc_start(me) + 1)  # a reused pid: ended
        with open(os.path.join(folder, "%d.json" % me), "w") as handle:
            json.dump(entry, handle)
        self.assertEqual(threads.latest_record(), {})

    def test_cleared_session_in_same_process_is_not_live(self):
        self.waiting("old", time.time())
        self.assertEqual(threads.latest_record().get("threads", {}).get("2", {}).get("state"),
                         threads.WAIT)
        folder = os.path.join(self.config, "sessions")
        os.makedirs(folder)
        with open(os.path.join(folder, "%d.json" % os.getpid()), "w") as handle:
            json.dump({"pid": os.getpid(), "sessionId": "new"}, handle)
        self.assertEqual(threads.latest_record(), {})

    def test_quiet_play_does_not_blink(self):
        record = {"threads": {"2": {"last": 1}}, "sounded": {}}
        threads.played(record, 2, blink=False)
        self.assertFalse(record["threads"]["2"].get("blink"))
        self.assertEqual(threads.lingering(record), [])

    def test_session_process_override_and_dead_pid(self):
        saved = os.environ.get("PLAUDE_SESSION_PID")
        self.addCleanup(os.environ.__setitem__, "PLAUDE_SESSION_PID", saved or "")
        os.environ["PLAUDE_SESSION_PID"] = "0"
        self.assertIsNone(threads.session_process())
        os.environ["PLAUDE_SESSION_PID"] = str(os.getpid())
        self.assertEqual(threads.session_process(),
                         [os.getpid(), threads._proc_start(os.getpid())])
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait()
        self.assertFalse(threads.process_alive(child.pid))  # ended and reaped
        self.assertTrue(threads.process_alive(os.getpid(), threads._proc_start(os.getpid())))
        self.assertFalse(threads.process_alive(0))

    def test_prompt_clears_the_blink(self):
        threads.declare("p", 2, "beta")
        with threads.locked("p"):
            record = threads.load("p")
            threads.played(record, 2)
            threads.consume(record)
            threads.save("p", record)
        self.assertEqual(threads.lingering(threads.load("p")), [2])
        # an agent's prompt event changes nothing; the user's clears it
        for payload, want in (({"agent_id": "a1"}, [2]), ({}, [])):
            data = dict({"hook_event_name": "UserPromptSubmit", "cwd": "/x/p",
                         "session_id": "p", "prompt": "next"}, **payload)
            p = subprocess.run([sys.executable, HOOK], input=json.dumps(data),
                               env=dict(os.environ, PLAUDE_NOTIFY_SOUND="0"),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True)
            self.assertEqual((p.returncode, p.stderr), (0, ""))
            self.assertEqual(threads.lingering(threads.load("p")), want)

    def submit(self, session, prompt, **extra):
        data = dict({"hook_event_name": "UserPromptSubmit", "cwd": "/x/p",
                     "session_id": session, "prompt": prompt}, **extra)
        p = subprocess.run([sys.executable, HOOK], input=json.dumps(data),
                           env=dict(os.environ, PLAUDE_NOTIFY_SOUND="0"),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
        self.assertEqual((p.returncode, p.stderr), (0, ""))

    # The shapes Claude Code gives the turns it starts itself (from real transcripts,
    # content made neutral): a subagent's hand-back arrives as a peer message, a
    # background task's end as a task notification.
    HARNESS_SAMPLES = (
        'Another Claude session sent a message:\n<agent-message from="a3b3ae686e5370383">\n'
        '[Subagent hand-back] The text below is the final report of a subagent this '
        'session launched.\nDone: the widget renders.\n</agent-message>',
        '<task-notification>\n<task-id>a3b3ae686e5370383</task-id>\n<tool-use-id>'
        'toolu_01abc</tool-use-id>\n<output-file>/tmp/x.output</output-file>\n'
        '<status>completed</status>\n</task-notification>',
        '<system-reminder>\n<tools-used-before-summary>Read, Write</tools-used-before-summary>'
        '\n</system-reminder>',
        '[Your previous response had no visible output. Please continue and produce a '
        'user-visible response.]',
        'Stop hook feedback:\n[plaude thread sound] Before this turn ends, declare a thread.',
        '# Autonomous loop tick (dynamic pacing)\n\nRun the autonomous check using the loop '
        'instructions established earlier in this conversation.',
        "# Autonomous loop check\n\nYou're being invoked on a timer while the user is away.",
        '[2 prior /loop wakeups found nothing actionable; loop is healthy.]\n# Autonomous '
        'loop tick (dynamic pacing)',
        '[1 prior /loop wakeup found nothing actionable; loop is healthy.]',
        'Your claude.ai usage limit has reset. Continue the task you were working on when '
        'the limit was reached; do not repeat work that is already complete.',
        'Claude Code restarted in the middle of your last turn. Continue from where you '
        'left off.')
    # The user's own forms: typed text, a slash command (as typed and as expanded) and
    # pasted content.
    USER_SAMPLES = (
        "thanks, next",
        "/kw",
        "<command-message>kw</command-message>\n<command-name>/kw</command-name>",
        '\n\n<pasted_content id="7ac1">\nWhich statements about widgets hold?\n'
        '</pasted_content>')

    def ring(self, n):
        threads.declare("p", n, "beta")
        with threads.locked("p"):
            record = threads.load("p")
            threads.played(record, n)
            threads.consume(record)
            threads.save("p", record)

    def test_harness_prompts_keep_the_blink(self):
        # the turn a hand-back or task notice starts seconds after the ring is not the
        # user attending: the blink stays until the user's own prompt
        self.ring(2)
        for text in self.HARNESS_SAMPLES:
            self.assertFalse(notify.from_user({"prompt": text}), text[:40])
            self.submit("p", text)
            self.assertEqual(threads.lingering(threads.load("p")), [2], text[:40])
        self.submit("p", "thanks, next")
        self.assertEqual(threads.lingering(threads.load("p")), [])
        self.assertEqual(threads.active(threads.load("p")), [])  # gone from the band too

    def test_system_and_scheduled_frames_are_harness_text(self):
        for text in ("[SYSTEM NOTIFICATION - NOT USER INPUT]\nsomething finished",
                     "\n  [SCHEDULED TASK - AUTOMATED FIRING OF A CONFIGURED PROMPT]\nrun"):
            self.assertTrue(threads.harness_text(text), text[:40])
        self.assertFalse(threads.harness_text("please run the checks"))

    def test_every_user_form_clears_the_blink(self):
        for text in self.USER_SAMPLES:
            self.assertTrue(notify.from_user({"prompt": text}), text[:40])
            self.ring(2)
            self.submit("p", text)
            self.assertEqual(threads.lingering(threads.load("p")), [], text[:40])

    def test_scheduler_fires_keep_the_blink(self):
        # a /loop wakeup or scheduled task names itself in the hook input's `source`,
        # whatever its text: never the user
        self.ring(2)
        for source in ("loop_wakeup", "schedule_wakeup", "a-future-kind"):
            data = {"prompt": "check the widgets", "source": source}
            self.assertFalse(notify.from_user(data), source)
            self.submit("p", "check the widgets", source=source)
            self.assertEqual(threads.lingering(threads.load("p")), [2], source)
        self.assertTrue(notify.from_user({"prompt": "check the widgets", "source": ""}))

    def test_peer_prefix_is_shared(self):
        # one definition: the band's opener and the blink's attend check agree
        self.assertIs(threadview.PEER, threads.PEER)
        self.assertEqual(threadview.opener_kind(
            {"type": "user", "message": {"content": self.HARNESS_SAMPLES[0]}}), "handback")

    def test_wait_never_blinks_and_blinks_once_finished(self):
        threads.declare("p", 3, "gamma")
        fresh = []
        threads.declare("p", 3, "", mark=threads.WAIT, reason="approve the push",
                        changed=fresh)
        self.assertEqual(fresh, [True])  # still a new question: notified
        draw = lambda: threads.band(threads.load("p"), linger=True, style="blink")[0]
        self.assertNotIn("#[blink]", draw())
        self.submit("p", "yes, push")
        record = threads.load("p")
        self.assertNotIn("#[blink]", draw())
        self.assertEqual(threads.active(record), [3])  # still there, still waiting
        self.assertEqual(threads.cue(record), "[\u266b\u266a ? gamma]")
        threads.declare("p", 3, "", mark=threads.WAIT, reason="again")
        with threads.locked("p"):
            record = threads.load("p")
            threads.played(record, 3)  # finished while waiting
            threads.save("p", record)
        self.assertEqual(threads.lingering(threads.load("p")), [3])
        self.assertIn("#[blink]", draw())
        self.assertNotIn("?", bare(draw()))

    def test_agent_end_rings_only_a_settled_thread(self):
        # an emptied queue alone does not finish a thread the orchestrator still works on
        record = {"threads": {"4": {"label": "d"}}}
        self.assertFalse(threads.drain(record, 4))
        self.assertNotEqual(record["threads"]["4"].get("state"), threads.DONE)
        record["threads"]["4"]["settled"] = True
        self.assertTrue(threads.drain(record, 4))
        self.assertEqual(record["threads"]["4"].get("state"), threads.DONE)


class Injection(Base):
    def brief(self):
        env = dict(os.environ)
        env.pop("PLANS_DIR", None)
        done = subprocess.run([sys.executable, os.path.join(ROOT, "plantree.py"), "brief", "--hook"],
                              input=json.dumps({"cwd": self.tmp}), env=env,
                              stdout=subprocess.PIPE, universal_newlines=True)
        return json.loads(done.stdout) if done.stdout else None

    def test_injected_muted_or_not(self):
        # mute silences sounds only: launches still need a thread, so the skill loads
        answer = self.brief()
        text = answer["hookSpecificOutput"]["additionalContext"]
        self.assertIn('plaude-thread N "<label>"', text)
        self.assertIn("thread sounds", answer["systemMessage"])
        open(os.path.join(self.config, "plaude-muted"), "w").close()
        self.assertEqual(self.brief(), answer)

    def test_skill_is_micro(self):
        with open(os.path.join(ROOT, "templates", "thread-sounds.md"), encoding="utf-8") as h:
            self.assertLessEqual(len(h.read().strip().splitlines()), 6)
        with open(os.path.join(ROOT, "templates", "launch-rules.md"), encoding="utf-8") as h:
            text = h.read()
        self.assertLessEqual(len(text), 2000)  # inside Claude Code's 2 KB preview
        self.assertIn("## Before you launch any agent", text)  # threads.RULE_POINTER names
        self.assertIn("**Ending.**", text)                      # both
        self.assertIn("**Thread**", text)                       # UNDECLARED_POINTER


if __name__ == "__main__":
    unittest.main()

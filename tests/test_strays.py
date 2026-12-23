"""hooks/strays.py: which processes it stops. Tables are injected, or restricted to
processes the test itself started, so no other process can be signalled."""
import io
import json
import os
import signal
import subprocess
import sys
import time
import unittest

import notifyguard  # noqa: F401  (hermetic environment)

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hooks"))
import strays  # noqa: E402

SCOPE = "0::/u/tmux-spawn-x.scope"


def proc(pid, ppid, sid, argv=("grep",), start=100.0, uid=1, cgroup=SCOPE, session=None):
    return strays.Proc(pid, ppid, sid, start, uid, cgroup, list(argv), session)


def table(*procs):
    base = [proc(1, 0, 1, ["systemd"], cgroup="0::/init.scope"), proc(10, 1, 10, ["tmux"]),
            proc(20, 10, 20, ["claude"])]
    return {p.pid: p for p in base + list(procs)}


RECORD = {"agent": "a", "sid": 30, "start": 90.0}


def script(quoted, tail=""):
    """The argv of a Bash call's shell, `quoted` being the command as claude quotes it."""
    return ["bash", "-c", "source s && eval '%s'%s && pwd -P >| /tmp/claude-1-cwd" % (quoted, tail)]


def found(*procs):
    return sorted(p.pid for p in strays.members(table(*procs), RECORD, 20, "s"))


class Members(unittest.TestCase):
    def test_orphan_of_the_recorded_call(self):
        self.assertEqual(found(proc(31, 1, 30)), [31])

    def test_others_are_left(self):
        self.assertEqual(found(
            proc(31, 1, 31), proc(32, 1, 30, uid=2), proc(33, 1, 30, cgroup="0::/other.scope"),
            proc(34, 1, 30, session="other"), proc(35, 1, 30, start=80.0),
            proc(36, 1, 30, ["claude"]), proc(37, 36, 30), proc(38, 1, 30, ["tmux", "-L", "x"]),
            proc(39, 1, 30, ["python3", "/x/planwatch.py"]), proc(40, 1, 30, ["paplay"]),
            proc(41, 1, 30, ["node", "--chrome-native-host"])), [])

    def test_reused_sid(self):
        self.assertEqual(found(proc(30, 20, 30, start=200.0), proc(31, 30, 30, start=201.0)), [])

    def test_no_scope_does_nothing(self):
        t = {p.pid: p._replace(cgroup="0::/a.service") for p in table(proc(31, 1, 30)).values()}
        self.assertEqual(strays.members(t, RECORD, 20, "s"), [])

    def test_find_shell_needs_exactly_one(self):
        shell = proc(30, 20, 30, script("echo '\"'\"'hi'\"'\"'"))
        self.assertEqual(strays.find_shell(table(shell), 20, "echo 'hi'"), shell)
        twin = shell._replace(pid=50, sid=50)
        self.assertIsNone(strays.find_shell(table(shell, twin), 20, "echo 'hi'"))
        self.assertIsNone(strays.find_shell(table(shell), 20, "echo 'hi'", since=101.0))


    def test_find_shell_ignores_a_longer_command_containing_it(self):
        def find(argv):
            return strays.find_shell(table(proc(30, 20, 30, argv)), 20, "echo started")
        self.assertIsNotNone(find(script("echo started", " < /dev/null")))
        for longer in ("nohup sleep 47 & echo started", "echo started; nohup sleep 47 &",
                       "echo '\"'\"'&& eval '\"'\"'echo started"):
            self.assertIsNone(find(script(longer)), longer)


class Claim(unittest.TestCase):
    def claimed(self, windows, *procs):
        session = self.id()
        for call, (owner, start, end, old) in enumerate(windows):
            strays.write_window(session, str(call), {"owner": owner, "start": start, "end": end,
                                                     "old": old, "digest": ""})
        strays.claim(table(*procs), session, 20, 120.0)
        return {r["sid"]: r["agents"] for r in strays.records(session)}

    def test_quick_call_leftover_is_claimed_after_its_shell_died(self):
        self.assertEqual(self.claimed([("a", 99.9, 100.1, [1, 10, 20])], proc(31, 1, 30)),
                         {30: ["a"]})

    def test_parallel_agents_share_it(self):
        self.assertEqual(self.claimed([("a", 99, None, []), ("b", 99, 101, [])],
                                      proc(31, 1, 30)), {30: ["a", "b"]})

    def test_unsure_is_left(self):
        self.assertEqual(self.claimed(
            [("a", 99, 101, [50]), ("main", 109, None, []), ("b", 109, 111, [])],
            proc(31, 1, 30, start=110.0),  # the main session's call was running too
            proc(32, 1, 33, start=105.0),  # no call was running
            proc(51, 1, 50),               # its process session is older than the call
            proc(61, 20, 60),              # still claude's descendant
            proc(70, 1, 70)), {})          # leads its own session

    def test_background_call_is_recorded_by_its_live_shell(self):
        session = self.id()
        shell = proc(30, 20, 30, script("make"))
        strays.write_window(session, "c", {"owner": "a", "start": 99.0, "end": 101.0,
                                           "old": [], "digest": strays.digest("make")})
        strays.claim_background(table(shell), session, 20, "c", "make", 101.0)
        self.assertEqual([(r["sid"], r["agents"]) for r in strays.records(session)],
                         [(30, ["a"])])


class Sweep(unittest.TestCase):
    def setUp(self):
        self.session = self.id()
        os.makedirs(strays.state_dir(self.session), exist_ok=True)
        for agent, sid in (("a", 30), ("b", 40)):
            with open(os.path.join(strays.state_dir(self.session), "%d.json" % sid), "w") as out:
                out.write('{"agents": ["%s"], "sid": %d, "start": 90.0}' % (agent, sid))
        self.table = table(proc(31, 1, 30), proc(41, 1, 40))
        self.sent = []

    def sweep(self, now, **more):
        strays.sweep(self.table, self.session, 20, now, read=self.table.get,
                     kill=lambda pid, sig: self.sent.append((pid, sig)), grace=0, **more)
        return sorted({pid for pid, _ in self.sent})

    def test_ended_agent_only(self):
        self.assertEqual(self.sweep(110, ended="a"), [31])
        self.assertEqual(self.sent, [(31, signal.SIGTERM), (31, signal.SIGKILL)])

    def test_shared_waits_for_every_agent(self):
        strays.save(self.session, {"sid": 30, "start": 90.0, "agents": ["a", "c"]})
        self.assertEqual(self.sweep(110, ended="a"), [])
        self.assertEqual(self.sweep(110, ended="c"), [31])

    def test_age_limit(self):
        self.assertEqual(self.sweep(110), [])
        self.assertEqual(self.sweep(100 + strays.LIMIT), [31, 41])

    def test_reused_pid_gets_no_signal(self):
        strays.stop([self.table[31]], "x", read=lambda pid: proc(31, 1, 30, start=999.0),
                    kill=lambda *a: self.sent.append(a), grace=0)
        self.assertEqual(self.sent, [])


@unittest.skipUnless(os.path.isdir("/proc/self"), "needs /proc")
class Real(unittest.TestCase):
    def test_own_orphan_is_stopped(self):
        shell = subprocess.Popen(["bash", "-c", "sleep 30 >/dev/null & echo $!; read x"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 start_new_session=True)
        self.addCleanup(lambda: shell.poll() is None and os.killpg(shell.pid, signal.SIGKILL))
        child = int(shell.stdout.readline())
        time.sleep(0.2)
        record = {"agent": "a", "sid": shell.pid, "start": strays.read_proc(shell.pid).start}
        shell.communicate(b"\n", timeout=5)
        orphan = strays.read_proc(child)
        self.assertEqual(orphan.sid, record["sid"])
        me = orphan._replace(pid=os.getpid(), ppid=0, sid=os.getsid(0), argv=["claude"],
                             cgroup=SCOPE)
        only = {me.pid: me, child: orphan._replace(cgroup=SCOPE, session=None)}
        doomed = strays.members(only, record, me.pid, "s")
        self.assertEqual([p.pid for p in doomed], [child])
        strays.stop(doomed, "test", grace=0.1)
        time.sleep(0.2)
        self.assertIsNone(strays.read_proc(child))

    def test_hooked_calls_without_leftovers_start_nothing(self):
        session, spawned = self.id(), []
        for name, fake in (("start_reaper", lambda *a: spawned.append(a)),
                           ("process_table", table), ("claude_pid", lambda t: 20)):
            self.addCleanup(setattr, strays, name, getattr(strays, name))
            setattr(strays, name, fake)
        self.addCleanup(setattr, sys, "stdin", sys.stdin)
        for event in ("PreToolUse", "PostToolUse"):
            sys.stdin = io.StringIO(json.dumps({
                "session_id": session, "agent_id": "a", "hook_event_name": event,
                "tool_name": "Bash", "tool_use_id": "c", "tool_input": {"command": "true"}}))
            strays.main()
        self.assertIsNotNone(strays.windows(session, strays.uptime())["c"]["end"])
        self.assertEqual(spawned, [])

    def test_quick_call_that_is_over_before_anyone_looks(self):
        session = self.id()
        strays.open_window(session, "c", "a", "sleep 30 &", strays.uptime())
        shell = subprocess.Popen(["bash", "-c", "sleep 30 >/dev/null 2>&1 & echo $!"],
                                 stdout=subprocess.PIPE, start_new_session=True)
        child = int(shell.communicate(timeout=5)[0])
        def kill_child():
            now = strays.read_proc(child)
            if now and now.sid == shell.pid:
                os.kill(child, signal.SIGKILL)
        self.addCleanup(kill_child)
        time.sleep(0.2)
        orphan = strays.read_proc(child)._replace(cgroup=SCOPE, session=None)
        me = orphan._replace(pid=os.getpid(), ppid=0, sid=os.getsid(0), argv=["claude"])
        only = {me.pid: me, child: orphan}
        strays.claim(only, session, me.pid, strays.uptime())
        self.assertEqual([r["sid"] for r in strays.records(session)], [shell.pid])
        strays.sweep(only, session, me.pid, strays.uptime(), ended="a", grace=0.1)
        time.sleep(0.2)
        self.assertIsNone(strays.read_proc(child))


class Reap(unittest.TestCase):
    def test_stops_at_the_limit_and_ends_without_claude(self):
        session, sent = self.id(), []
        strays.save(session, {"sid": 30, "start": 90.0, "agents": ["a"]})
        left = table(proc(31, 1, 30))
        fakes = {"read_proc": left.get, "uptime": lambda: 100 + strays.LIMIT,
                 "process_table": lambda: {k: v for k, v in left.items() if k != 20},
                 "stop": lambda procs, why, **how: [left.pop(p.pid) and sent.append(p.pid)
                                                    for p in procs]}
        for name, fake in fakes.items():
            self.addCleanup(setattr, strays, name, getattr(strays, name))
            setattr(strays, name, fake)
        strays.reap(session, 20)  # returns: nothing left to wait for
        self.assertEqual((sent, strays.records(session)), ([31], []))


if __name__ == "__main__":
    unittest.main()

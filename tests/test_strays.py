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

    def test_runs_only_the_whole_command(self):
        self.assertTrue(strays.runs(script("echo '\"'\"'hi'\"'\"'"), "echo 'hi'"))
        self.assertTrue(strays.runs(script("echo started", " < /dev/null"), "echo started"))
        for longer in ("nohup sleep 47 & echo started", "echo started; nohup sleep 47 &",
                       "echo '\"'\"'&& eval '\"'\"'echo started"):
            self.assertFalse(strays.runs(script(longer), "echo started"), longer)


class Claim(unittest.TestCase):
    """Calls are (owner, command, start, end); shells are (sid, command, start)."""
    def claimed(self, calls, shells, *procs):
        self.runs = getattr(self, "runs", 0) + 1
        session = "%s-%d" % (self.id(), self.runs)
        for call, (owner, command, start, end) in enumerate(calls):
            strays.write_window(session, str(call), {"owner": owner, "command": command,
                                                     "start": start, "end": end})
        filed = [{"sid": sid, "start": start, "argv": script(command), "path": ""}
                 for sid, command, start in shells]
        strays.claim(table(*procs), session, 120.0, filed)
        return {r["sid"]: r["agents"] for r in strays.records(session)}

    def test_agents_returned_call(self):
        self.assertEqual(self.claimed([("a", "t", 99, 111)], [(30, "t", 99.5)],
                                      proc(31, 1, 30, start=110)), {30: ["a"]})

    def test_main_background_calls_late_child(self):
        self.assertEqual(self.claimed([("main", "bg", 99, 99.5), ("a", "t", 99, 111)],
                                      [(30, "bg", 99.2), (40, "t", 99.3)],
                                      proc(31, 1, 30, start=105)), {})

    def test_users_bang_command_during_an_agents_call(self):
        self.assertEqual(self.claimed([("a", "t", 99, None)], [(30, "mine", 100)],
                                      proc(31, 1, 30)), {})
        self.assertEqual(self.claimed([("a", "t", 99, 111)], [(30, "mine", 100)],
                                      proc(31, 1, 30)), {})
        # the same text: two shells for one call
        self.assertEqual(self.claimed([("a", "t", 99, 111)], [(30, "t", 100), (40, "t", 101)],
                                      proc(31, 1, 30), proc(41, 1, 40)), {})

    def test_denied_call_owns_nothing(self):
        self.assertEqual(self.claimed([("a", "t", 99, None)], [(30, "t", 100)],
                                      proc(31, 1, 30)), {})
        self.assertEqual(self.claimed([("a", "t", 99, None)], [], proc(31, 1, 30)), {})

    def test_same_command_in_the_main_session(self):
        for main in ((100, None), (100, 101), (60, 70)):
            self.assertEqual(self.claimed([("a", "t", 99, 111), ("main", "t") + main],
                                          [(30, "t", 100)], proc(31, 1, 30)), {}, main)

    def test_parallel_agents(self):
        self.assertEqual(self.claimed([("a", "x", 99, 111), ("b", "y", 99, 111)],
                                      [(30, "x", 100), (40, "y", 100)],
                                      proc(31, 1, 30), proc(41, 1, 40)),
                         {30: ["a"], 40: ["b"]})
        self.assertEqual(self.claimed([("a", "t", 99, 111), ("b", "t", 99, 111)],
                                      [(30, "t", 100)], proc(31, 1, 30)), {})

    def test_reused_sid(self):
        self.assertEqual(self.claimed([("a", "t", 99, 111)], [(30, "t", 100)],
                                      proc(30, 20, 30, start=200), proc(31, 30, 30, start=201)),
                         {})


class Filed(unittest.TestCase):
    """Claims in a row over shell files, as the hooks make them."""
    def setUp(self):
        self.session = self.id()
        os.makedirs(strays.shell_dir(self.session))

    def call(self, call, owner, start, end):
        strays.write_window(self.session, call, {"owner": owner, "command": "t",
                                                 "start": start, "end": end})

    def shell(self, sid, start):
        stat = "%d (bash) S 20 %d %d %s%d" % (sid, sid, sid, "0 " * 15,
                                              start * os.sysconf("SC_CLK_TCK"))
        with open(os.path.join(strays.shell_dir(self.session), str(sid)), "w") as out:
            out.write(stat + "\n" + "\0".join(script("t")) + "\0")

    def claim(self, now, *procs):
        strays.claim(table(*procs), self.session, now, strays.shells(self.session))
        return [r["sid"] for r in strays.records(self.session)]

    def test_hundreds_of_recent_calls_stay_fast(self):
        preamble = "#" * 1700 + "\n"  # as long as a real shell's script
        calls = 600
        filed, procs = [], []
        for i in range(calls):
            command = "t" if i % 2 else "echo %d" % i  # half repeat one command
            strays.write_window(self.session, "c%d" % i, {
                "owner": "a", "command": command, "start": 100 + i, "end": 100.5 + i})
            argv = script(command)
            filed.append({"sid": 1000 + i, "start": 100.2 + i, "path": "",
                          "argv": argv[:-1] + [preamble + argv[-1]]})
            if i % 20 < 2:
                procs.append(proc(5000 + i, 1, 1000 + i, start=101 + i))
        live = table(*procs)
        began = time.process_time()
        strays.claim(live, self.session, 800.0, filed)
        self.assertLess(time.process_time() - began, 1.5)
        self.assertEqual(len(strays.records(self.session)), len(procs))

    def test_users_bang_command_of_the_same_text_is_never_claimed(self):
        self.call("c", "a", 99, None)
        self.shell(30, 100)  # the user's, its child alive
        self.shell(40, 101)  # the agent's, exited
        left = proc(31, 1, 30, start=100)
        self.assertEqual(self.claim(105, left), [])
        self.call("c", "a", 99, 111)
        for now in (112, 113, 114):
            self.assertEqual(self.claim(now, left), [], now)

    def test_dead_shell_counts_while_its_call_is_filed(self):
        self.call("c", "a", 99, 111)
        self.shell(40, 101)
        self.assertEqual(self.claim(112), [])
        self.shell(30, 100)  # filed late
        self.assertEqual(self.claim(113, proc(31, 1, 30)), [])

    def test_disowned_stays_so_when_the_main_call_is_forgotten(self):
        self.call("m", "main", 99.5, 100.5)
        self.call("c", "a", 99, 600)
        self.shell(30, 100)
        left = proc(31, 1, 30, start=100)
        self.assertEqual(self.claim(610, left), [])
        self.assertEqual(self.claim(1350, left), [])
        self.assertEqual(sorted(strays.windows(self.session)), ["c"])

    def test_old_calls_are_judged_before_they_are_forgotten(self):
        self.call("m", "main", 99.5, 100.5)
        self.call("c", "a", 99, 600)
        self.shell(30, 100)
        left = proc(31, 1, 30, start=100)
        self.assertEqual(self.claim(1350, left), [])  # the first claim after a long silence
        self.assertEqual(self.claim(1360, left), [])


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
        self.assertIsNotNone(strays.windows(session)["c"]["end"])
        self.assertEqual(spawned, [])

    def test_incident_and_late_fork_through_the_env_line(self):
        session, env_file = self.id(), os.path.join(os.environ.get("TMPDIR") or "/tmp",
                                                    "strays-env-%d" % os.getpid())
        self.addCleanup(os.remove, env_file)
        strays.install(session, env_file)
        with open(env_file) as handle:
            line = handle.read()
        command = ('python3 -c "import subprocess\n'
                   'try: subprocess.run([\'bash\',\'-c\',\'sleep 30; :\'], timeout=0.3, env={},'
                   ' stdout=-3, stderr=-3)\n'
                   'except subprocess.TimeoutExpired: pass"; (sleep 0.3; sleep 30 &) >/dev/null 2>&1 &')
        strays.open_window(session, "c", "a", command, strays.uptime())
        full = line + "true && eval '%s' < /dev/null && pwd -P >| /dev/null" % command.replace(
            "'", "'\"'\"'")
        shell = subprocess.Popen(["bash", "-c", full], stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, start_new_session=True)
        def kill_group():
            try:
                os.killpg(shell.pid, signal.SIGKILL)
            except OSError:
                pass
        self.addCleanup(kill_group)
        self.assertEqual(shell.communicate(timeout=10), (b"", b""))
        self.assertEqual(shell.returncode, 0)
        window = strays.windows(session)["c"]
        strays.write_window(session, "c", dict(window, end=strays.uptime()))
        time.sleep(0.6)  # the late fork
        def own():
            return [p._replace(cgroup=SCOPE, session=None)
                    for p in strays.process_table().values() if p.sid == shell.pid]
        left = own()
        self.assertEqual([p.argv for p in left].count(["sleep", "30"]), 2)
        me = left[0]._replace(pid=os.getpid(), ppid=0, sid=os.getsid(0), argv=["claude"])
        only = {p.pid: p for p in left + [me]}
        strays.claim(only, session, strays.uptime(), strays.shells(session))
        strays.sweep(only, session, me.pid, strays.uptime(), ended="a", grace=0.1)
        time.sleep(0.2)
        self.assertEqual(own(), [])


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

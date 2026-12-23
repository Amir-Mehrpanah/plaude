"""hooks/strays.py: which processes it stops. Tables are injected, or restricted to
processes the test itself started, so no other process can be signalled."""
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


class Rivals(unittest.TestCase):
    def test_same_command_from_another_caller_is_not_attributed(self):
        strays.announce(self.id(), "make", "a")
        self.assertFalse(strays.contested(self.id(), "make", "a"))
        strays.announce(self.id(), "make", "main")
        self.assertTrue(strays.contested(self.id(), "make", "a"))


class Sweep(unittest.TestCase):
    def setUp(self):
        self.session = self.id()
        os.makedirs(strays.state_dir(self.session), exist_ok=True)
        for agent, sid in (("a", 30), ("b", 40)):
            with open(os.path.join(strays.state_dir(self.session), "%d.json" % sid), "w") as out:
                out.write('{"agent": "%s", "sid": %d, "start": 90.0}' % (agent, sid))
        self.table = table(proc(31, 1, 30), proc(41, 1, 40))
        self.sent = []

    def sweep(self, now, **more):
        strays.sweep(self.table, self.session, 20, now, read=self.table.get,
                     kill=lambda pid, sig: self.sent.append((pid, sig)), grace=0, **more)
        return sorted({pid for pid, _ in self.sent})

    def test_ended_agent_only(self):
        self.assertEqual(self.sweep(110, ended="a"), [31])
        self.assertEqual(self.sent, [(31, signal.SIGTERM), (31, signal.SIGKILL)])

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


if __name__ == "__main__":
    unittest.main()

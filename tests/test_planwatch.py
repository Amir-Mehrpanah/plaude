"""Tests for the `watch:` list key: parsing, drift lines, the resolved kind
table, project resolution and the events-file path.

Each test builds a throwaway tree under `tempfile.mkdtemp()` (see `Tree` in
`test_planrules`) and runs `plantree.py check` as a subprocess under the
interpreter running the tests.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantree  # noqa: E402
import planwatch  # noqa: E402
import test_planrules as base  # noqa: E402


class Watch(base.Tree):

    def tree(self):
        """The loaded plans of the scratch tree, as `plans` loads them."""
        plans, _progress, _unmarked = plantree.load(self.plans)
        return plans


class Parsing(Watch):

    def test_block_list_kept_in_order(self):
        path = self.write("a", "watch:\n  - wake LANDED\n  - quiet HOT\n  - gate Stop")
        self.assertEqual(plantree.parse_frontmatter(path)["watch"],
                         ["wake LANDED", "quiet HOT", "gate Stop"])

    def test_parse_item(self):
        self.assertEqual(planwatch.parse_item("wake  LANDED"), ("wake", "LANDED"))
        self.assertEqual(planwatch.parse_item("gate PreToolUse:Agent"),
                         ("gate", "PreToolUse:Agent"))
        self.assertEqual(planwatch.parse_item("wake"), ("wake", ""))
        self.assertEqual(planwatch.parse_item(""), ("", ""))

    def test_tree_without_watch_parses_as_before(self):
        path = self.write("a", "note: n\ntags:\n  - wake X")
        fields = plantree.parse_frontmatter(path)
        self.assertEqual(fields, base.old_parse_frontmatter(path))
        self.assertNotIn("watch", fields)

    def test_inline_watch_is_reported_by_the_existing_line(self):
        self.write("a", "watch: wake LANDED")
        self.assertEqual(self.drift(), ["  rule key needs a block list: a.md -> watch"])


class Drift(Watch):

    def test_clean_tree(self):
        self.script("g.sh")
        self.write("a", "check:\n  - manual ./g.sh\nwatch:\n  - wake LANDED\n"
                        "  - quiet HOT_2\n  - gate manual")
        self.assertEqual(self.drift(), ["plan tree is consistent"])

    def test_every_line(self):
        self.write("a", "watch:\n  - frob X\n  - wake\n  - quiet lower\n"
                        "  - gate nonsense\n  - gate Stop")
        self.write("b", "watch:\n  - wake BOTH\n  - quiet BOTH")
        self.assertEqual(self.drift(), [
            "  unknown watch verb: a.md -> frob",
            "  watch item without argument: a.md -> wake",
            "  bad event kind: a.md -> lower",
            "  unknown watch gate event: a.md -> nonsense",
            "  watch gate event has no check: Stop",
            "  watch kind both wake and quiet: BOTH (b.md, b.md)",
        ])

    def test_both_names_the_two_files(self):
        self.write("a", "watch:\n  - wake K")
        self.write("b", "watch:\n  - quiet K")
        self.assertEqual(self.drift(),
                         ["  watch kind both wake and quiet: K (a.md, b.md)"])

    def test_gate_event_checked_at_any_status(self):
        self.script("g.sh")
        self.write("a", "watch:\n  - gate Stop")
        path = self.write("b", "check:\n  - Stop ./g.sh")
        text = open(path).read().replace("status: live", "status: done")
        open(path, "w").write(text)
        self.assertEqual(self.drift(), ["plan tree is consistent"])

    def test_missing_check_reported_once_per_event(self):
        self.write("a", "watch:\n  - gate Stop\n  - gate Stop")
        self.assertEqual(self.drift(), ["  watch gate event has no check: Stop"])


class Kinds(Watch):

    def test_builtin_defaults(self):
        self.write("a", "watch:\n  - gate manual")
        self.assertEqual(planwatch.kinds(self.tree()), {
            "GATE_CHANGE": True, "MAIN_MOVED": True,
            "WATCH_START": False, "WATCH_STOP": False})

    def test_declarations_and_overrides(self):
        self.write("a", "watch:\n  - wake LANDED\n  - quiet MAIN_MOVED\n  - bogus X")
        self.write("b", "watch:\n  - quiet COOL\n  - wake WATCH_STOP\n  - wake bad")
        table = planwatch.kinds(self.tree())
        self.assertTrue(table["LANDED"])
        self.assertFalse(table["COOL"])
        self.assertFalse(table["MAIN_MOVED"])
        self.assertTrue(table["WATCH_STOP"])
        self.assertNotIn("bad", table)
        self.assertNotIn("X", table)

    def test_declared_on_a_finished_node_still_counts(self):
        path = self.write("a", "watch:\n  - wake LANDED")
        text = open(path).read().replace("status: live", "status: done")
        open(path, "w").write(text)
        self.assertTrue(planwatch.kinds(self.tree())["LANDED"])

    def test_gate_events_in_tree_order_deduplicated(self):
        self.write("a", "order: 2\nwatch:\n  - gate Stop\n  - gate manual")
        self.write("b", "order: 1\nwatch:\n  - gate manual\n  - gate nope\n"
                        "  - gate PreToolUse:Agent")
        self.assertEqual(planwatch.gate_events(self.tree()),
                         ["manual", "PreToolUse:Agent", "Stop"])


class Project(Watch):

    def test_named_wins(self):
        self.write("a", "")
        self.assertEqual(planwatch.project_of(self.tree(), "other"), "other")

    def test_the_one_shared_project(self):
        self.write("a", "")
        self.write("b", "")
        self.assertEqual(planwatch.project_of(self.tree(), None), "t")

    def test_several_projects_is_none(self):
        self.write("a", "")
        path = self.write("b", "")
        text = open(path).read().replace("project: t", "project: u")
        open(path, "w").write(text)
        self.assertIsNone(planwatch.project_of(self.tree(), None))

    def test_no_plans_is_none(self):
        self.assertIsNone(planwatch.project_of({}, None))

    def test_events_path_whole_tree(self):
        os.makedirs(os.path.join(self.plans, "t"))
        self.assertEqual(planwatch.events_path(self.plans, "t"),
                         os.path.join(self.plans, "t", ".plaude", "events"))

    def test_events_path_fenced_tree(self):
        fenced = os.path.join(self.plans, "t")
        os.makedirs(fenced)
        self.assertEqual(planwatch.events_path(fenced, "t"),
                         os.path.join(fenced, ".plaude", "events"))

    def test_events_path_flat_tree(self):
        self.assertEqual(planwatch.events_path(self.plans, "t"),
                         os.path.join(self.plans, ".plaude", "events"))


if __name__ == "__main__":
    unittest.main()


class Events(Watch):
    """`plans event` and `plans wait --after`."""

    def declare(self):
        self.write("a", "watch:\n  - wake LANDED\n  - quiet HOT")

    def events(self):
        return os.path.join(self.plans, ".plaude", "events")

    def lines(self):
        with open(self.events(), "rb") as handle:
            return handle.read().decode("utf-8").splitlines()

    def event(self, *args):
        return self.run_plans("event", *args)

    def wait(self, after, *extra):
        return self.run_plans("wait", "--no-watch", "--after", str(after), *extra)

    def clean_env(self):
        env = base.clean_environ()
        env.pop("PLANS_DIR", None)
        return env

    def test_writes_one_formatted_line_and_prints_its_number(self):
        self.declare()
        first = self.event("LANDED", "a", "b", "c")
        second = self.event("HOT")
        self.assertEqual((first.returncode, first.stdout), (0, "1\n"))
        self.assertEqual((second.returncode, second.stdout), (0, "2\n"))
        lines = self.lines()
        self.assertRegex(lines[0], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ LANDED a b c$")
        self.assertRegex(lines[1], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ HOT$")
        self.assertEqual(planwatch.line_kind(lines[0]), "LANDED")
        self.assertEqual(planwatch.line_kind(lines[1]), "HOT")

    def refused(self, result, text):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(text, result.stderr)
        self.assertFalse(os.path.exists(self.events()))

    def test_refusals(self):
        self.declare()
        self.refused(self.event("lower", "x"), "bad event kind")
        self.refused(self.event("MAIN_MOVED", "x"), "built-in")
        self.refused(self.event("LANDDED", "x"), "undeclared event kind")
        self.refused(self.event("LANDED", "a\nb"), "one line")
        self.refused(self.run_plans("event"), "usage")

    def test_unresolvable_project_refused(self):
        self.declare()
        path = self.write("b", "")
        with open(path) as handle:
            text = handle.read().replace("project: t", "project: u")
        with open(path, "w") as handle:
            handle.write(text)
        self.refused(self.event("LANDED"), "pass --project")
        result = self.event("--project", "t", "LANDED")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_concurrent_appends_are_whole_and_distinct(self):
        self.declare()
        cmd = [sys.executable, os.path.join(TOOLS, "plantree.py"),
               "--plans-dir", self.plans, "event", "LANDED"]
        procs = [subprocess.Popen(cmd + ["w%d" % i], stdout=subprocess.PIPE,
                                  env=self.clean_env(), stdin=subprocess.DEVNULL)
                 for i in range(8)]
        numbers = sorted(int(p.communicate()[0]) for p in procs)
        self.assertEqual(numbers, list(range(1, 9)))
        lines = self.lines()
        self.assertEqual(len(lines), 8)
        self.assertEqual(sorted(l.split(" ", 2)[2] for l in lines),
                         sorted("w%d" % i for i in range(8)))

    def test_wait_skips_quiet_and_returns_first_waking_line(self):
        self.declare()
        for args in (("HOT", "1"), ("HOT", "2"), ("LANDED", "x"), ("LANDED", "y")):
            self.event(*args)
        result = self.wait(0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"^3 \S+ LANDED x\n$")
        self.assertRegex(self.wait(3).stdout, r"^4 \S+ LANDED y\n$")

    def test_wait_reads_the_kind_field_only(self):
        self.declare()
        self.event("HOT", "LANDED")
        result = self.wait(0, "--timeout", "0")
        self.assertEqual((result.returncode, result.stdout), (1, "TIMEOUT 1\n"))

    def test_wait_timeout_reports_last_line_scanned(self):
        self.declare()
        self.event("HOT")
        self.event("HOT")
        result = self.wait(1, "--timeout", "0.6")
        self.assertEqual((result.returncode, result.stdout), (1, "TIMEOUT 2\n"))

    def test_missing_file_is_zero_lines(self):
        self.declare()
        result = self.wait(0, "--timeout", "0")
        self.assertEqual((result.returncode, result.stdout), (1, "TIMEOUT 0\n"))

    def test_after_past_the_end_refused(self):
        self.declare()
        self.event("LANDED")
        result = self.wait(2, "--timeout", "0")
        self.assertEqual(result.returncode, 2)
        self.assertIn("past the end", result.stderr)

    def test_wait_refusals(self):
        self.declare()
        self.assertEqual(self.run_plans("wait").returncode, 2)
        self.assertEqual(self.wait(-1, "--timeout", "0").returncode, 2)

    def test_partial_trailing_line_ignored_until_completed(self):
        self.declare()
        self.event("HOT")
        with open(self.events(), "ab") as handle:
            handle.write(b"2026-10-11T20:00:00Z LANDED half")
        result = self.wait(1, "--timeout", "0")
        self.assertEqual((result.returncode, result.stdout), (1, "TIMEOUT 1\n"))
        with open(self.events(), "ab") as handle:
            handle.write(b"\n")
        self.assertRegex(self.wait(1, "--timeout", "0").stdout, r"^2 \S+ LANDED half\n$")

    def test_wait_wakes_on_an_event_written_while_waiting(self):
        self.declare()
        self.event("HOT")
        proc = subprocess.Popen(
            [sys.executable, os.path.join(TOOLS, "plantree.py"), "--plans-dir", self.plans,
             "wait", "--no-watch", "--after", "1", "--timeout", "10"],
            stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, env=self.clean_env())
        time.sleep(0.7)
        self.event("LANDED", "late")
        out = proc.communicate(timeout=10)[0].decode()
        self.assertEqual(proc.returncode, 0)
        self.assertRegex(out, r"^2 \S+ LANDED late\n$")

    def test_gate_timeout_default_unchanged(self):
        self.script("g.sh")
        self.write("a", "check:\n  - manual ./g.sh")
        self.assertEqual(self.run_plans("gate", "manual").returncode, 0)


class Running(Watch):
    """`plans watch --ensure | --run | --stop`, with short intervals. Every
    test stops its watch in cleanup, through the lock, and checks it is gone. A
    killed test run does no cleanup, so each watch also gets a short lifetime."""

    LIFETIME = "60"

    def setUp(self):
        super().setUp()
        self.addCleanup(self.reap)
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.commit("first")
        self.write("a", "watch:\n  - wake LANDED")

    def git(self, *args):
        subprocess.run(["git", "-C", self.project] + list(args), check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, env=base.clean_environ())

    def commit(self, subject):
        self.git("commit", "-q", "--allow-empty", "-m", subject)

    def head(self):
        out = subprocess.run(["git", "-C", self.project, "rev-parse", "HEAD"], check=True,
                             stdout=subprocess.PIPE, env=base.clean_environ())
        return out.stdout.decode().strip()

    def lock(self):
        return os.path.join(self.plans, ".plaude", "watch.lock")

    def events(self):
        try:
            with open(os.path.join(self.plans, ".plaude", "events"), "rb") as handle:
                return handle.read().decode().splitlines()
        except IOError:
            return []

    def kinds(self):
        return [line.split(" ")[1] for line in self.events()]

    def ensure(self, *args, lifetime=LIFETIME, env=None):
        result = self.run_plans("watch", "--ensure", "--interval", "0.1",
                                "--lifetime", lifetime, *args, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def pid(self):
        return planwatch.lock_pid(self.lock(), patience=5)

    def alive(self, pid):
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True

    def until(self, test, patience=8.0):
        end = time.monotonic() + patience
        while time.monotonic() < end:
            if test():
                return True
            time.sleep(0.05)
        return test()

    def reap(self):
        if os.path.exists(self.lock()):
            self.run_plans("watch", "--stop")
            self.assertFalse(planwatch.lock_held(self.lock()), "a watch outlived its test")

    def test_ensure_prints_status_and_is_idempotent(self):
        first = self.ensure().stdout
        pid = self.pid()
        self.assertRegex(first, r"^watch {} \S+/events line \d+\n$".format(pid))
        second = self.ensure().stdout
        self.assertIn("watch {} ".format(pid), second)
        self.assertEqual(self.pid(), pid)
        self.assertTrue(self.until(lambda: self.kinds().count("WATCH_START") == 1))

    def test_parallel_ensures_leave_one_watch(self):
        procs = [subprocess.Popen(
            [sys.executable, os.path.join(TOOLS, "plantree.py"), "--plans-dir", self.plans,
             "watch", "--ensure", "--interval", "0.1", "--lifetime", self.LIFETIME],
            stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, env=base.clean_environ())
            for _ in range(4)]
        for proc in procs:
            proc.communicate(timeout=20)
            self.assertEqual(proc.returncode, 0)
        pid = self.pid()
        time.sleep(0.8)  # let any losing --run exit
        self.assertEqual(self.kinds().count("WATCH_START"), 1)
        self.assertEqual(self.pid(), pid)
        self.assertTrue(planwatch.lock_held(self.lock()))

    def test_idle_expiry_writes_watch_stop(self):
        self.ensure(lifetime="0.5")
        pid = self.pid()
        self.assertTrue(self.until(lambda: "WATCH_STOP" in self.kinds()))
        self.assertRegex(self.events()[-1], r"WATCH_STOP {} idle$".format(pid))
        self.assertTrue(self.until(lambda: not planwatch.lock_held(self.lock())))
        self.assertTrue(self.until(lambda: not self.alive(pid)))

    def test_ensure_extends_the_life(self):
        self.ensure(lifetime="1.5")
        for _ in range(4):
            time.sleep(0.6)
            self.ensure(lifetime="1.5")
        self.assertNotIn("WATCH_STOP", self.kinds())
        self.assertTrue(planwatch.lock_held(self.lock()))

    def baselined(self):
        """Whether the watch has sampled once: its first sample only baselines
        HEAD, and a commit made before it is never reported."""
        try:
            with open(os.path.join(self.plans, ".plaude", "watch.json"), "rb") as handle:
                return bool(json.loads(handle.read().decode()).get("main"))
        except (IOError, ValueError):
            return False

    def commit_wakes_wait(self, env=None):
        self.ensure(env=env)
        self.assertTrue(self.until(lambda: "WATCH_START" in self.kinds()))
        # Not a sleep: under load the first sample took longer than any fixed pause,
        # the commit landed before the baseline, and no MAIN_MOVED ever came.
        self.assertTrue(self.until(self.baselined, patience=30.0), "the watch never baselined")
        before = len(self.events())
        proc = subprocess.Popen(
            [sys.executable, os.path.join(TOOLS, "plantree.py"), "--plans-dir", self.plans,
             "wait", "--after", str(before), "--timeout", "10"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
            env=base.clean_environ())
        self.addCleanup(proc.kill)
        old = self.head()
        self.commit("second thing")
        out, err = proc.communicate(timeout=15)
        out = out.decode()
        self.assertEqual(proc.returncode, 0, "out={!r} err={!r} events={!r}".format(
            out, err.decode(), self.events()))
        new = self.head()
        top = os.path.realpath(self.project)
        self.assertRegex(out, r"^{} \S+ MAIN_MOVED {} {} -> {} second thing\n$".format(
            before + 1, top, old[:7], new[:7]))
        time.sleep(0.5)
        self.assertEqual(self.kinds().count("MAIN_MOVED"), 1)

    def slow_git(self):
        """An environment whose git takes 1.5 s."""
        shim = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, shim, True)
        path = os.path.join(shim, "git")
        with open(path, "w") as handle:
            handle.write('#!/bin/sh\nsleep 1.5\nexec {} "$@"\n'.format(shutil.which("git")))
        os.chmod(path, 0o755)
        return {"PATH": shim + os.pathsep + os.environ.get("PATH", "")}

    def test_commit_yields_one_main_moved_and_wakes_wait(self):
        self.commit_wakes_wait()

    def test_commit_after_a_slow_first_sample_still_wakes_wait(self):
        # A git that takes 1.5 s makes the first sample slower than the pause the
        # test used to rely on; this failed every time before the test waited for
        # the baseline.
        self.commit_wakes_wait(env=self.slow_git())

    def test_commit_right_after_watch_start_is_reported(self):
        # Deterministic: a git that takes 1.5 s, and a commit the moment WATCH_START
        # appears, before any loop sample could have run. The baseline used to be
        # taken after WATCH_START, so this commit became the baseline and no
        # MAIN_MOVED followed `plans wait --after <WATCH_START line>`.
        self.ensure(env=self.slow_git())
        self.assertTrue(self.until(lambda: "WATCH_START" in self.kinds(), patience=30.0))
        before = len(self.events())
        self.assertEqual(self.kinds()[before - 1], "WATCH_START")
        old = self.head()
        self.commit("right after start")
        new = self.head()
        proc = subprocess.run(
            [sys.executable, os.path.join(TOOLS, "plantree.py"), "--plans-dir", self.plans,
             "wait", "--after", str(before), "--timeout", "20"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
            env=base.clean_environ())
        out = proc.stdout.decode()
        self.assertEqual(proc.returncode, 0, "out={!r} err={!r} events={!r}".format(
            out, proc.stderr.decode(), self.events()))
        self.assertRegex(out, r"MAIN_MOVED \S+ {} -> {} right after start\n$".format(
            old[:7], new[:7]))

    def test_move_while_stopped_is_reported_on_restart(self):
        self.ensure()
        self.assertTrue(self.until(lambda: os.path.exists(
            os.path.join(self.plans, ".plaude", "watch.json"))))
        old = self.head()
        self.assertIn("stopped", self.run_plans("watch", "--stop").stdout)
        self.commit("while away")
        new = self.head()
        self.ensure()
        self.assertTrue(self.until(lambda: "MAIN_MOVED" in self.kinds()))
        moved = [line for line in self.events() if " MAIN_MOVED " in line]
        self.assertEqual(len(moved), 1)
        self.assertTrue(moved[0].endswith("{} -> {} while away".format(old[:7], new[:7])))

    def test_stop_cleans_up_and_none_running_is_fine(self):
        none = self.run_plans("watch", "--stop")
        self.assertEqual((none.returncode, none.stdout), (0, "no watch is running\n"))
        self.ensure()
        pid = self.pid()
        stopped = self.run_plans("watch", "--stop")
        self.assertEqual(stopped.returncode, 0)
        self.assertFalse(planwatch.lock_held(self.lock()))
        self.assertTrue(self.until(lambda: not self.alive(pid)))
        self.assertRegex(self.events()[-1], r"WATCH_STOP {} SIGTERM$".format(pid))

    def test_stop_during_a_slow_baseline_skips_the_first_sample(self):
        self.ensure(env=self.slow_git())
        pid = self.pid()
        self.assertEqual(self.run_plans("watch", "--stop").stdout,
                         "stopped watch {}\n".format(pid))

    def test_stop_right_after_a_restart_finds_the_new_watch(self):
        self.ensure()
        old = self.pid()
        self.run_plans("watch", "--stop")
        # In process, so nothing but ensure itself gives the new watch time to start.
        line = planwatch.ensure(self.plans, "t", 0.1, float(self.LIFETIME))
        stopped = planwatch.stop(self.plans, "t")
        self.assertNotIn("watch {} ".format(old), line)
        self.assertEqual(stopped, "stopped " + " ".join(line.split(" ")[:2]))

    def test_run_exits_at_once_when_the_lock_is_held(self):
        self.ensure()
        pid = self.pid()
        result = self.run_plans("watch", "--run")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.pid(), pid)

    def test_watch_needs_exactly_one_mode(self):
        self.assertEqual(self.run_plans("watch").returncode, 2)
        self.assertEqual(self.run_plans("watch", "--ensure", "--stop").returncode, 2)

    def test_wait_starts_the_watch_and_prints_only_its_contract(self):
        result = self.run_plans("wait", "--after", "0", "--timeout", "0")
        # `wait` takes no --lifetime: age the keepalive to leave this watch LIFETIME too
        aged = time.time() - planwatch.LIFETIME + float(self.LIFETIME)
        os.utime(os.path.join(self.plans, ".plaude", "watch.keepalive"), (aged, aged))
        self.assertTrue(planwatch.lock_held(self.lock()))
        self.assertRegex(result.stdout, r"^TIMEOUT \d+\n$")
        self.assertEqual(result.returncode, 1)

    # -- GATE_CHANGE ------------------------------------------------------

    def gated(self, script_body, status="live"):
        """A plan `g` declaring `gate Stop` and a Stop check that exits by the
        flag file `flag` (0 when it is absent)."""
        self.flag = os.path.join(self.root, "flag")
        self.ran = os.path.join(self.root, "ran")
        script = os.path.join(self.root, "check.sh")
        shebang, rest = script_body.split("\n", 1)
        with open(script, "w") as handle:
            handle.write("{}\necho x >> {}\n{}".format(shebang, self.ran,
                                                     rest.replace("FLAG", self.flag)))
        os.chmod(script, 0o755)
        path = self.write("g", "watch:\n  - gate Stop\ncheck:\n  - Stop " + script)
        if status != "live":
            with open(path) as handle:
                text = handle.read().replace("status: live", "status: " + status)
            with open(path, "w") as handle:
                handle.write(text)

    def changes(self):
        return [line.split(" ", 1)[1] for line in self.events() if " GATE_CHANGE " in line]

    def runs(self):
        """How many times the gated check has run (one line per run)."""
        try:
            with open(self.ran) as handle:
                return len(handle.readlines())
        except IOError:
            return 0

    def more_samples(self, count=3):
        """Wait until the check runs `count` more times: at least `count - 1` whole
        samples finish, which a fixed pause only hoped for."""
        start = self.runs()
        self.assertTrue(self.until(lambda: self.runs() >= start + count),
                        "the watch stopped sampling")

    def test_gate_change_once_per_flip(self):
        self.gated('#!/bin/sh\nif [ -e FLAG ]; then echo blocked by flag; exit 1; fi\n')
        self.ensure()
        self.assertTrue(self.until(lambda: len(self.changes()) == 1))
        self.assertEqual(self.changes(), ["GATE_CHANGE Stop GO"])
        self.more_samples()  # several more samples, no more lines
        self.assertEqual(len(self.changes()), 1)
        open(self.flag, "w").close()
        self.assertTrue(self.until(lambda: len(self.changes()) == 2))
        self.assertEqual(self.changes()[1], "GATE_CHANGE Stop NO-GO blocked by flag")
        os.remove(self.flag)
        self.assertTrue(self.until(lambda: len(self.changes()) == 3))
        self.more_samples()
        self.assertEqual(self.changes()[2], "GATE_CHANGE Stop GO")
        self.assertEqual(len(self.changes()), 3)

    def test_gate_change_wakes_wait(self):
        self.gated('#!/bin/sh\n[ -e FLAG ] && exit 1\nexit 0\n')
        self.ensure()
        self.assertTrue(self.until(lambda: len(self.changes()) == 1))
        result = self.run_plans("wait", "--after", "0", "--timeout", "0")
        self.assertEqual(result.returncode, 0)
        self.assertIn(" GATE_CHANGE Stop GO", result.stdout)

    def test_inactive_plans_check_is_not_run(self):
        # a finished plan's check does not run, so the sample is GO even though
        # its check would fail
        open(os.path.join(self.root, "flag"), "w").close()
        self.gated('#!/bin/sh\n[ -e FLAG ] && exit 1\nexit 0\n', status="done")
        self.ensure()
        self.assertTrue(self.until(lambda: len(self.changes()) == 1))
        self.assertEqual(self.changes(), ["GATE_CHANGE Stop GO"])
        self.assertEqual(self.runs(), 0)

    def test_restart_announces_the_current_state_once(self):
        self.gated('#!/bin/sh\nexit 0\n')
        self.ensure()
        self.assertTrue(self.until(lambda: len(self.changes()) == 1))
        self.run_plans("watch", "--stop")
        self.ensure()
        self.assertTrue(self.until(lambda: len(self.changes()) == 2))
        self.more_samples()
        self.assertEqual(self.changes(), ["GATE_CHANGE Stop GO"] * 2)

    def test_hanging_check_is_no_go_with_the_timeout_reason(self):
        self.gated('#!/bin/sh\nsleep 30\n')
        self.ensure("--timeout", "0.5")
        self.assertTrue(self.until(lambda: len(self.changes()) == 1, patience=10))
        self.assertRegex(self.changes()[0], r"^GATE_CHANGE Stop NO-GO .*timed out after 0\.5s")

    def test_gate_verdict_without_a_verdict_line(self):
        plans = self.plans
        self.write("h", "check:\n  - Stop true")
        self.assertEqual(planwatch.gate_verdict(plans, "Stop", 5), ("GO", ""))

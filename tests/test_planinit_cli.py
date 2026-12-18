"""Tests for `plans init`, the CLI over planinit.py.

Every test runs the CLI as a subprocess under sys.executable, against a temp git
repo, a temp plans dir and a temp CLAUDE_CONFIG_DIR with a fresh statusline file (so
the quota gate reads a file and never starts `claude -p`). The `--write` path runs
under `pty.fork`, since it needs a TTY on stdin. Nothing touches the real repo,
~/.claude or ~/.claude/plans.
"""

import json
import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import planinit  # noqa: E402

PLANTREE = os.path.join(TOOLS, "plantree.py")

ROOT = """---
plan: demo
project: demo
status: {status}
order: 1
title: Demo
cwd: {cwd}
{extra}---

# Demo

body: untouched
"""

ANSWERS = ["prepush=yes", "test_cmd=true"]
# With a TTY every question not answered by --answer is asked, so a pty run that is
# not testing the dialog answers them all.
REST = ["quota_max=80", "hold_secs=600", "implementer_model=sonnet",
        "verifier_model=sonnet", "gate=", "wake=", "quiet=", "land_test=true",
        "land_target=main", "land_remote=origin"]


def flags(*pairs):
    out = []
    for pair in pairs:
        out += ["--answer", pair]
    return out


class Base(unittest.TestCase):

    def setUp(self):
        self.base = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base)
        self.repo = os.path.join(self.base, "repo")
        os.makedirs(self.repo)
        self.git(self.repo, "init", "-q")
        self.plans = os.path.join(self.base, "plans")
        os.makedirs(self.plans)
        self.config = os.path.join(self.base, "config")
        os.makedirs(os.path.join(self.config, "agents"))
        os.makedirs(os.path.join(self.config, "statusline"))
        shutil.copy(os.path.join(TOOLS, "agents", "planner.md"),
                    os.path.join(self.config, "agents", "planner.md"))
        with open(os.path.join(self.config, "statusline", "s.json"), "w") as handle:
            json.dump({"rate_limits": {"seven_day": {"used_percentage": 5}}}, handle)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith("GIT_") and k != "PLANS_DIR"}
        self.env["CLAUDE_CONFIG_DIR"] = self.config
        self.put("demo", status="live")

    def git(self, cwd, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        return subprocess.run(["git"] + list(args), cwd=cwd, env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True)

    def put(self, name, status="live", cwd=None, extra=""):
        path = os.path.join(self.plans, name + ".md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(ROOT.format(status=status, cwd=cwd or self.repo, extra=extra)
                         .replace("plan: demo", "plan: " + name))
        return path

    def root(self, name="demo"):
        with open(os.path.join(self.plans, name + ".md"), encoding="utf-8") as handle:
            return handle.read()

    def cli(self, *args, **kwargs):
        stdin = kwargs.get("stdin", "")
        command = [sys.executable, PLANTREE, "init", "--plans-dir", self.plans,
                   "--cwd", self.repo] + list(args)
        return subprocess.run(command, input=stdin, env=self.env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True, timeout=120)

    def plans_cmd(self, *args):
        return subprocess.run([sys.executable, PLANTREE] + list(args) +
                              ["--plans-dir", self.plans], stdin=subprocess.DEVNULL,
                              env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=120)

    def pty_run(self, args, typed="", timeout=60, fill=True):
        """Run the CLI with a pseudo-terminal on stdin and stdout, feeding `typed`
        at once; `(exit status, output)`."""
        args = list(args)
        if fill:
            given = set(a.split("=")[0] for a in args)
            args += flags(*[r for r in REST if r.split("=")[0] not in given])
        if "--tree-repo" not in args:
            # an empty URL keeps the tree local without asking (the question comes last)
            args += ["--tree-repo", ""]
        command = [sys.executable, PLANTREE, "init", "--plans-dir", self.plans,
                   "--cwd", self.repo] + args
        pid, fd = pty.fork()
        if pid == 0:
            os.execve(sys.executable, command, self.env)
        if typed:
            os.write(fd, typed.encode())
        # Not read to EOF: a daemon the run starts (the event watch) may keep the
        # pty's slave open long after init has exited.
        out, end, status = b"", time.time() + timeout, None
        while time.time() < end:
            if status is None:
                done, code = os.waitpid(pid, os.WNOHANG)
                if done:
                    status = code
            if select.select([fd], [], [], 0.2 if status is None else 0.3)[0]:
                try:
                    chunk = os.read(fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                out += chunk
            elif status is not None:
                break
        if status is None:
            os.kill(pid, 9)
            status = os.waitpid(pid, 0)[1]
            out += b"\n[killed after timeout]"
        os.close(fd)
        return os.WEXITSTATUS(status), out.decode("utf-8", "replace").replace("\r\n", "\n")

    def land_config(self, key):
        got = self.git(self.repo, "config", "--local", "--get", "plaude.land." + key)
        return got.stdout.strip() if got.returncode == 0 else None


class Print(Base):

    def test_full_non_interactive_print_writes_nothing_and_shows_the_diff(self):
        before = self.root()
        result = self.cli(*flags(*ANSWERS))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.root(), before)
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".gitignore")))
        self.assertIsNone(self.land_config("test"))
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".claude")))
        out = result.stdout
        self.assertIn("project demo, root demo (live)", out)
        self.assertIn("+  - 'git:pre-push true'", out)
        self.assertIn("+check:", out)
        self.assertIn("would ask to add .claude/worktrees/", out)
        self.assertIn("plaude.land.test: set to true", out)
        self.assertIn("plaude.land.target: set to main", out)
        self.assertIn("--print: nothing written.", out)
        self.assertIn("no project fence", out)
        self.assertIn("Bash(plans record:*)", out)
        self.assertNotIn("Bash(plaude-land", out)

    def test_print_example_output(self):
        result = self.cli(*flags("prepush=no", "test_cmd=true", "gate=true"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("round tasks run implement-only", result.stdout)
        self.assertIn("plans probe hold --for 600 -- true", result.stdout)

    def test_write_without_a_tty_is_refused(self):
        before = self.root()
        result = self.cli("--write", "--yes", *flags(*ANSWERS))
        self.assertEqual(result.returncode, 2)
        self.assertIn("needs a terminal", result.stderr)
        self.assertIn("--print", result.stderr)
        self.assertEqual(self.root(), before)
        self.assertIsNone(self.land_config("test"))

    def test_print_and_write_together_are_refused(self):
        self.assertEqual(self.cli("--print", "--write", *flags(*ANSWERS)).returncode, 2)

    def test_missing_prepush_answer_is_refused_under_print(self):
        result = self.cli("--print", *flags("test_cmd=true"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("no answer for prepush", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_bad_answer_is_refused_with_the_validators_wording(self):
        result = self.cli(*flags("prepush=yes", "test_cmd=true", "quota_max=500"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("quota_max: 500 is outside 1..100", result.stderr)
        result = self.cli(*flags("prepush=maybe", "test_cmd=true"))
        self.assertIn("prepush: 'maybe' is not a valid yesno", result.stderr)
        result = self.cli(*flags("prepush=no", "test_cmd=no-such-command-xyz"))
        self.assertIn("does not resolve to an executable", result.stderr)
        result = self.cli(*flags("prepush=no", "test_cmd=true", "wake=lower"))
        self.assertIn("is not an event KIND", result.stderr)
        result = self.cli(*flags("prepush=no", "test_cmd=true", "land_target=two words"))
        self.assertEqual(result.returncode, 2)

    def test_unknown_answer_key_is_refused(self):
        result = self.cli(*flags("prepush=no", "test_cmd=true", "bogus=1"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("no such question: bogus", result.stderr)
        self.assertEqual(self.cli("--answer", "prepush").returncode, 2)

    def test_two_matching_roots_need_root_non_interactively(self):
        self.put("demo-two", status="live")
        result = self.cli(*flags(*ANSWERS))
        self.assertEqual(result.returncode, 2)
        self.assertIn("pass --root ID", result.stderr)
        self.assertIn("demo, demo-two", result.stderr)
        picked = self.cli("--root", "demo-two", *flags(*ANSWERS))
        self.assertEqual(picked.returncode, 0, picked.stderr)
        self.assertIn("root demo-two (live)", picked.stdout)
        wrong = self.cli("--root", "nope", *flags(*ANSWERS))
        self.assertEqual(wrong.returncode, 2)

    def test_no_matching_root_names_the_roots_and_says_a_root_needs_cwd(self):
        other = os.path.join(self.base, "elsewhere")
        os.makedirs(other)
        result = self.cli("--cwd", other, *flags(*ANSWERS))
        self.assertEqual(result.returncode, 2)
        self.assertIn("demo (cwd: {})".format(self.repo), result.stderr)
        self.assertIn("needs a `cwd:`", result.stderr)

    def test_a_backlog_root_is_reported_as_gates_off_and_left_backlog(self):
        self.put("demo", status="backlog")
        result = self.cli(*flags(*ANSWERS))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Root status is backlog: every gate init adds stays off", result.stdout)
        self.assertIn("status: backlog", self.root())
        code, out = self.pty_run(["--write", "--yes"] + flags(*ANSWERS))
        self.assertEqual(code, 0, out)
        self.assertIn("status: backlog", self.root())
        self.assertIn("git:pre-push true", self.root())

    def test_no_project_flag_needs_a_single_project(self):
        path = os.path.join(self.plans, "other.md")
        with open(path, "w") as handle:
            handle.write("---\nplan: other\nproject: other\nstatus: live\norder: 2\n"
                         "title: o\n---\n")
        result = self.cli(*flags(*ANSWERS))
        self.assertEqual(result.returncode, 2)
        self.assertIn("--project", result.stderr)
        self.assertEqual(self.cli("--project", "demo", *flags(*ANSWERS)).returncode, 0)

    def test_stdin_is_not_read_for_answers_without_a_tty(self):
        result = self.cli(*flags(*ANSWERS), stdin="no\nno\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("git:pre-push true", result.stdout)


class Conflicts(Base):

    def test_a_second_pre_push_command_refuses_the_whole_write(self):
        self.put("demo", extra="check:\n  - git:pre-push tests/run.sh\n")
        before = self.root()
        result = self.cli(*flags("prepush=yes", "test_cmd=true"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("REFUSED", result.stdout)
        self.assertIn("git:pre-push true", result.stdout)
        self.assertIn("conflicts with: git:pre-push tests/run.sh", result.stdout)
        self.assertNotIn("+  - ", result.stdout)
        code, out = self.pty_run(["--write", "--yes"] + flags("prepush=yes", "test_cmd=true"))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.root(), before)
        self.assertIsNone(self.land_config("test"))
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".gitignore")))

    def test_every_conflict_is_listed(self):
        self.put("demo", extra="check:\n  - git:pre-push tests/run.sh\n"
                               "roles:\n  - implementer model=opus\n")
        result = self.cli(*flags("prepush=yes", "test_cmd=true"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("check: git:pre-push true", result.stdout)
        self.assertIn("roles: implementer model=sonnet", result.stdout)

    def test_the_same_pre_push_command_is_not_a_conflict(self):
        self.put("demo", extra="check:\n  - git:pre-push true\n")
        result = self.cli(*flags("prepush=yes", "test_cmd=true"))
        self.assertEqual(result.returncode, 0, result.stderr)


class Write(Base):

    def test_the_tree_is_shared_through_the_empty_repo_given_as_tree_repo(self):
        remote = os.path.join(self.base, "tree.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", remote], check=True)
        args = ["--write", "--yes"] + flags(*ANSWERS)
        given = set(a.split("=")[0] for a in args)
        args += flags(*[r for r in REST if r.split("=")[0] not in given])
        code, out = self.pty_run(args + ["--tree-repo", remote], fill=False)
        self.assertEqual(code, 0, out)
        self.assertIn("shared " + self.plans, out)
        files = subprocess.run(["git", "-C", remote, "ls-tree", "--name-only", "main"],
                               stdout=subprocess.PIPE, universal_newlines=True).stdout
        self.assertIn("demo.md", files.split())
        shown = subprocess.run(["git", "-C", remote, "show", "main:demo.md"],
                               stdout=subprocess.PIPE, universal_newlines=True).stdout
        self.assertIn("git:pre-push true", shown)

    def test_write_yes_under_a_pty_writes_everything_and_check_is_clean(self):
        code, out = self.pty_run(["--write", "--yes"] + flags(*ANSWERS))
        self.assertEqual(code, 0, out)
        text = self.root()
        self.assertIn("git:pre-push true", text)
        self.assertIn("body: untouched", text)
        self.assertEqual(self.land_config("test"), "true")
        self.assertEqual(self.land_config("target"), "main")
        self.assertEqual(self.land_config("remote"), "origin")
        with open(os.path.join(self.repo, ".gitignore")) as handle:
            self.assertEqual(handle.read(), ".claude/worktrees/\n")
        self.assertTrue(os.path.exists(os.path.join(self.repo, ".claude", "settings.json")))
        self.assertIn("plan tree is consistent", out)
        self.assertIn("GATES a spawn would see now", out)
        check = self.plans_cmd("check")
        self.assertEqual((check.returncode, check.stdout.strip()),
                         (0, "plan tree is consistent"))
        gate = self.plans_cmd("gate", "PreToolUse:Agent", "--cwd", self.repo)
        self.assertEqual(gate.returncode, 0, gate.stdout + gate.stderr)

    def test_a_second_run_adds_nothing(self):
        self.assertEqual(self.pty_run(["--write", "--yes"] + flags(*ANSWERS))[0], 0)
        first = self.root()
        result = self.cli(*flags(*ANSWERS))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("0 line(s) to add", result.stdout)
        self.assertIn("no change", result.stdout)
        self.assertIn("already git-ignored", result.stdout)
        self.assertIn("plaude.land.test: kept true", result.stdout)
        code, out = self.pty_run(["--write", "--yes"] + flags(*ANSWERS))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.root(), first)

    def test_a_declined_confirmation_writes_nothing(self):
        code, out = self.pty_run(["--write"] + flags(*ANSWERS), typed="n\nn\nn\n")
        self.assertEqual(code, 0, out)
        self.assertNotIn("git:pre-push", self.root())
        self.assertIn("root file not written", out)
        self.assertIn("spawns stay NO-GO", out)
        self.assertIn("git config not written", out)
        self.assertIsNone(self.land_config("test"))
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".gitignore")))

    def test_the_dialog_asks_in_sidecar_order_and_enter_takes_the_suggestion(self):
        typed = "\n" * 4 + "true\n" + "yes\n" + "\n" * 3 + "\n" * 3 + "y\ny\ny\n"
        code, out = self.pty_run(["--write"], typed=typed, fill=False)
        self.assertEqual(code, 0, out)
        order = [out.index(name) for name in
                 ("quota_max", "hold_secs", "implementer_model", "verifier_model",
                  "test_cmd", "prepush", "gate (empty", "wake (empty", "quiet (empty",
                  "land_test", "land_target", "land_remote")]
        self.assertEqual(order, sorted(order))
        self.assertIn("[80]", out)
        self.assertIn("suggested: true", out)
        self.assertIn("--max 80", self.root())
        self.assertEqual(self.land_config("test"), "true")

    def test_the_dialog_reads_a_list_and_asks_again_on_a_bad_answer(self):
        typed = ("200\n85\n\n\n\n" "nope-xyz\ntrue\n" "\nmaybe\nn\n"
                 "true\nfalse\n\n" "CI_FAIL\n\n" "\n" "\n\n\n" "y\ny\ny\n")
        code, out = self.pty_run(["--write"], typed=typed, fill=False)
        self.assertEqual(code, 0, out)
        self.assertIn("quota_max: 200 is outside 1..100", out)
        self.assertIn("does not resolve to an executable", out)
        self.assertIn("an answer is required", out)
        text = self.root()
        self.assertIn("--max 85", text)
        self.assertIn("wake CI_FAIL", text)
        self.assertIn("-- true", text)
        self.assertIn("-- false", text)
        self.assertNotIn("git:pre-push", text)

    def test_several_roots_are_asked_among_with_no_suggestion(self):
        self.put("demo-two", status="live")
        typed = "9\ndemo-two\n"
        code, out = self.pty_run(["--write", "--yes"] + flags(*ANSWERS), typed=typed)
        self.assertEqual(code, 0, out)
        self.assertIn("Several roots", out)
        self.assertIn("not one of: demo, demo-two", out)
        self.assertIn("git:pre-push true", self.root("demo-two"))
        self.assertNotIn("git:pre-push", self.root("demo"))

    def test_an_existing_land_config_is_kept_on_enter(self):
        self.git(self.repo, "config", "plaude.land.test", "true")
        self.git(self.repo, "config", "plaude.land.target", "trunk")
        typed = "y\n" * 3
        code, out = self.pty_run(["--write"] + flags("prepush=no", "test_cmd=true",
                                                      "gate=", "wake=", "quiet="),
                                 typed="\n" * 7 + typed, fill=False)
        self.assertEqual(code, 0, out)
        self.assertIn("set: trunk, Enter keeps", out)
        self.assertEqual(self.land_config("target"), "trunk")
        self.assertEqual(self.land_config("remote"), "origin")


class NoPrepushLands(Base):
    """Owed from step 3: a prepush=no project, after init, has plaude.land.test set,
    so plaude-land does not refuse for want of it."""

    def test_plaude_land_works_after_init_with_prepush_no(self):
        remote = os.path.join(self.base, "origin.git")
        self.git(self.base, "init", "-q", "--bare", remote)
        self.git(self.repo, "symbolic-ref", "HEAD", "refs/heads/main")
        self.git(self.repo, "config", "user.name", "t")
        self.git(self.repo, "config", "user.email", "t@example.com")
        self.git(self.repo, "remote", "add", "origin", remote)
        with open(os.path.join(self.repo, "a.txt"), "w") as handle:
            handle.write("a\n")
        self.git(self.repo, "add", "a.txt")
        self.assertEqual(self.git(self.repo, "commit", "-q", "-m", "a").returncode, 0)
        self.assertEqual(self.git(self.repo, "push", "-q", "origin", "main").returncode, 0)
        self.git(self.repo, "checkout", "-q", "-b", "feature")
        with open(os.path.join(self.repo, "b.txt"), "w") as handle:
            handle.write("b\n")
        self.git(self.repo, "add", "b.txt")
        self.git(self.repo, "commit", "-q", "-m", "b")
        before = subprocess.run([os.path.join(TOOLS, "bin", "plaude-land")], cwd=self.repo,
                                env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, universal_newlines=True)
        self.assertIn("plaude.land.test is unset", before.stdout)

        code, out = self.pty_run(["--write", "--yes"] + flags("prepush=no", "test_cmd=true"))
        self.assertEqual(code, 0, out)
        self.assertNotIn("git:pre-push", self.root())
        self.assertEqual(self.land_config("test"), "true")
        self.git(self.repo, "add", ".gitignore")
        self.git(self.repo, "commit", "-q", "-m", "ignore")
        landed = subprocess.run([os.path.join(TOOLS, "bin", "plaude-land")], cwd=self.repo,
                                env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, universal_newlines=True)
        self.assertRegex(landed.stdout.strip().splitlines()[-1],
                         r"^LANDED [0-9a-f]+ -> origin/main$", landed.stdout + landed.stderr)


class Wiring(unittest.TestCase):

    def test_init_is_a_plans_subcommand(self):
        result = subprocess.run([sys.executable, PLANTREE, "init", "--help"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn("plans init", result.stdout)
        self.assertIn("--answer", result.stdout)


if __name__ == "__main__":
    unittest.main()

"""hooks/plans-fence.py: a fenced session's file tools and Bash cannot reach another
project's plans; an unfenced session is unchanged."""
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
from unittest import mock

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "plans-fence.py")
spec = importlib.util.spec_from_file_location("plans_fence", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


class Hook(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        self.config = os.path.join(self.home, "cfg")
        self.root = os.path.join(self.config, "plans")
        self.demo = os.path.join(self.root, "demo")
        self.other = os.path.join(self.root, "other")
        for d in (self.demo, self.other):
            os.makedirs(d)
            open(os.path.join(d, "x.md"), "w").close()
        open(os.path.join(self.root, "scratch-plan.md"), "w").close()
        self.env = {"HOME": self.home, "CLAUDE_CONFIG_DIR": self.config}

    def decide(self, tool, fence=True, cwd=None, agent=None, **tool_input):
        env = dict(self.env)
        if fence:
            env["PLANS_DIR"] = self.demo
        ev = {"tool_name": tool, "tool_input": tool_input, "cwd": cwd or self.home}
        if agent:
            ev["agent_type"] = agent
        with mock.patch.dict(os.environ, env):
            if not fence:
                os.environ.pop("PLANS_DIR", None)
            return hook.decide(ev)

    def test_read_of_other_project_denied(self):
        self.assertEqual(self.decide("Read", file_path=os.path.join(self.other, "x.md")), "deny")
        self.assertEqual(self.decide("Read", agent="planner",
                                     file_path=os.path.join(self.other, "x.md")), "deny")

    def test_read_via_dotdot_and_symlink_denied(self):
        self.assertEqual(self.decide("Read", file_path=os.path.join(
            self.demo, "..", "other", "x.md")), "deny")
        link = os.path.join(self.demo, "sneak")
        os.symlink(self.other, link)
        self.assertEqual(self.decide("Read", file_path=os.path.join(link, "x.md")), "deny")

    def test_grep_glob_on_root_or_other_denied(self):
        self.assertEqual(self.decide("Grep", pattern="x", path=self.root), "deny")
        self.assertEqual(self.decide("Grep", pattern="x", path=self.other), "deny")
        self.assertEqual(self.decide("Glob", pattern="*/x.md", path=self.root), "deny")
        self.assertEqual(self.decide("Glob", pattern=self.root + "/*/x.md"), "deny")
        self.assertEqual(self.decide("Grep", pattern="x", cwd=self.other), "deny")

    def test_bash_reaching_other_project_denied(self):
        for command in ("cat ~/cfg/plans/other/x.md",
                        "grep -r foo " + self.root,
                        "ls $HOME/cfg/plans/*",
                        "plans --plans-dir " + self.root + " --project demo check",
                        "plans --plans-dir=" + self.other + " check",
                        "cat ../other/x.md"):
            cwd = self.demo if command.startswith("cat ../") else None
            self.assertEqual(self.decide("Bash", command=command, cwd=cwd), "deny", command)

    def test_own_tree_and_elsewhere_pass(self):
        self.assertIsNone(self.decide("Read", file_path=os.path.join(self.demo, "x.md")))
        self.assertIsNone(self.decide("Grep", pattern="x", path=self.demo))
        self.assertIsNone(self.decide("Read", file_path="/etc/hostname"))
        self.assertIsNone(self.decide("Read", file_path=os.path.join(self.root, "scratch-plan.md")))
        self.assertIsNone(self.decide("Bash", command="plans check"))
        self.assertIsNone(self.decide("Bash", command="cat $PLANS_DIR/x.md && ls /tmp"))
        self.assertIsNone(self.decide("Edit", file_path=os.path.join(self.demo, "x.md")))

    def test_unfenced_session_unchanged(self):
        self.assertIsNone(self.decide("Read", fence=False,
                                      file_path=os.path.join(self.other, "x.md")))
        self.assertIsNone(self.decide("Bash", fence=False, command="grep -r x " + self.root))

    def test_cli_denies_and_fails_open_on_bad_input(self):
        env = dict(os.environ, PLANS_DIR=self.demo, **self.env)
        ev = {"tool_name": "Read", "tool_input": {"file_path": os.path.join(self.other, "x.md")}}
        r = subprocess.run([sys.executable, HOOK], input=json.dumps(ev).encode(),
                           stdout=subprocess.PIPE, env=env)
        out = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual((r.returncode, out["permissionDecision"]), (0, "deny"))
        r = subprocess.run([sys.executable, HOOK], input=b"not json",
                           stdout=subprocess.PIPE, env=env)
        self.assertEqual((r.returncode, r.stdout), (0, b""))


class FencedHome(unittest.TestCase):
    """A real-looking `~/.claude` with two projects, the session fenced to alpha, and
    the helpers; no tests of its own, so the classes below each run only theirs."""

    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        self.config = os.path.join(self.home, ".claude")
        self.root = os.path.join(self.config, "plans")
        self.alpha = os.path.join(self.root, "alpha")
        self.beta = os.path.join(self.root, "beta")
        for d, name in ((self.alpha, "a1.md"), (self.beta, "b1.md")):
            os.makedirs(d)
            open(os.path.join(d, name), "w").close()
        open(os.path.join(self.root, "scratch-plan.md"), "w").close()
        open(os.path.join(self.config, "settings.json"), "w").close()
        self.project = os.path.join(self.home, "work", "alpha")
        os.makedirs(self.project)
        self.env = {"HOME": self.home, "CLAUDE_CONFIG_DIR": self.config,
                    "PLANS_DIR": self.alpha}

    def decide(self, tool, cwd=None, **tool_input):
        ev = {"tool_name": tool, "tool_input": tool_input, "cwd": cwd or self.project}
        with mock.patch.dict(os.environ, self.env):
            return hook.decide(ev)

    def bash(self, command, cwd=None):
        return self.decide("Bash", cwd=cwd, command=command)

    def assertDenied(self, *commands, cwd=None):
        for command in commands:
            self.assertEqual(self.bash(command, cwd), "deny", command)

    def assertPasses(self, *commands, cwd=None):
        for command in commands:
            self.assertIsNone(self.bash(command, cwd), command)


class Bypasses(FencedHome):
    """The verifier's bypasses, under a real-looking `~/.claude`, and the calls a
    fenced session makes every day that must keep passing."""

    def test_nested_command_strings(self):
        self.assertDenied('bash -c "cat ~/.claude/plans/beta/b1.md"',
                          "sh -c 'cat ~/.claude/plans/beta/b1.md'",
                          "eval 'cat  $HOME/.claude/plans/beta/b1.md'",
                          'bash -c "cd ~/.claude/plans && cat beta/b1.md"',
                          "env -S 'cat ~/.claude/plans/beta/b1.md' true",
                          "bash <<EOF\ncat ~/.claude/plans/beta/b1.md\nEOF",
                          "cat <<'EOF' | sh\ncat ~/.claude/plans/beta/b1.md\nEOF",
                          "cat ~/.claude/plans/beta/b1.md;echo",
                          "echo x&&cat ~/.claude/plans/beta/b1.md")

    def test_globs_and_braces(self):
        self.assertDenied("cat ~/.claude/plan?/beta/b1.md",
                          "cat ~/.claude/*/beta/b1.md",
                          "cat ~/.claude/p*s/b*/b1.md",
                          "cat ~/.claude/plans/*/b1.md",
                          "cat ~/.claude/[p]lans/beta/b1.md",
                          "cat ~/.claude/{plans,x}/beta/b1.md",
                          "cat ~/.claude/plans/{alpha,beta}/*.md",
                          "cat ~/.claude/**/b1.md",
                          "cat ~/.c*/plans/beta/b1.md",
                          "ls ~/.claude/plan*")
        self.assertEqual(self.decide("Glob", pattern="**/*.md", path=self.config), "deny")
        self.assertEqual(self.decide("Glob", pattern="*/beta/*.md", path=self.config), "deny")
        self.assertEqual(self.decide("Glob", pattern=self.config + "/pl*/*/b1.md"), "deny")

    def test_search_from_ancestors(self):
        self.assertDenied("grep -r secret ~/.claude",
                          "grep -rn secret $HOME/.claude/",
                          "rg secret ~/.claude",
                          "find ~/.claude -name '*.md'",
                          "tar czf /tmp/x.tgz ~/.claude",
                          "du -a ~/.claude",
                          "ls -R ~/.claude",
                          "ls -laR ~/.claude",
                          "cp -r ~/.claude /tmp/copy",
                          "git -C ~/.claude log -p",
                          "grep -r secret .", cwd=self.config)
        self.assertDenied("grep -r secret ~/.claude")
        event = {"tool_name": "Bash", "tool_input": {"command": "grep -r secret ~/.claude"},
                 "cwd": self.project}
        with mock.patch.dict(os.environ, self.env):
            self.assertIn("drop the cd: use git -C <repo> or absolute paths", hook.judge(event))
        self.assertEqual(self.decide("Grep", pattern="x", path=self.config), "deny")
        self.assertEqual(self.decide("Grep", pattern="x", cwd=self.config), "deny")

    def test_lifting_the_fence(self):
        self.assertDenied("env -u PLANS_DIR plans check",
                          "env -uPLANS_DIR plans check",
                          "env --unset=PLANS_DIR plans check",
                          "env -i plans check",
                          "env - plans check",
                          "unset PLANS_DIR; plans check",
                          "export -n PLANS_DIR",
                          "PLANS_DIR=" + self.root + " plans check",
                          "PLANS_DIR=~/.claude/plans/beta plans check",
                          "PLANS_DIR= plans check",
                          "export PLANS_DIR=" + self.beta,
                          "env PLANS_DIR=/tmp plans check",
                          "sh -c 'unset PLANS_DIR && plans check'")
        self.assertPasses("PLANS_DIR=" + self.alpha + " plans check",
                          "PLANS_DIR=$PLANS_DIR plans check",
                          "env -u OTHER plans check",
                          "env FOO=1 plans check")

    def test_cd_is_followed(self):
        self.assertDenied("cd ~/.claude && cat plans/beta/b1.md",
                          "cd ~ && cat .claude/plans/beta/b1.md",
                          "cd ~/.claude; ls plans",
                          "cd " + self.alpha + " && cat ../beta/b1.md",
                          "pushd ~/.claude/plans/alpha >/dev/null; cat ../beta/b1.md")
        self.assertPasses("cd ~/.claude && cat settings.json",
                          "cd " + self.alpha + " && cat a1.md")

    def test_false_positives(self):
        self.assertPasses("plans check",
                          "plans --project alpha check",
                          "plans --plans-dir " + self.alpha + " tree",
                          "plans --plans-dir=$PLANS_DIR check",
                          "plans status live a1",
                          "cat $PLANS_DIR/a1.md && ls /tmp",
                          "cat ~/.claude/plans/alpha/*.md",
                          "grep -rn x " + self.alpha,
                          "cat ~/.claude/plans/scratch-plan.md",
                          "ls ~/.claude/plans/*.md",
                          "cat ~/.claude/settings.json",
                          "cat ~/.claude/*.json",
                          "ls ~/.claude",
                          "ls -la ~/.claude",
                          "grep -rn TODO src/ && git status",
                          "find . -name '*.py' | xargs grep -l fence",
                          "grep -r foo ~/work",
                          "python3 -m unittest discover -s tests -q 2>&1 | tail -5",
                          "git commit -m 'deny reads of ~/.claude/plans/beta/b1.md'",
                          "git commit -m \"$(cat <<'EOF'\nfence: ~/.claude/plans and "
                          "~/.claude/plans/beta are denied\nEOF\n)\"",
                          "cat > notes.txt <<EOF\nsee ~/.claude/plans/beta\nEOF",
                          "echo done")
        for args in ({"file_path": os.path.join(self.alpha, "a1.md")},
                     {"file_path": os.path.join(self.root, "scratch-plan.md")},
                     {"file_path": "/etc/hostname"}):
            self.assertIsNone(self.decide("Read", **args), args)
        self.assertIsNone(self.decide("Write", file_path=os.path.join(self.alpha, "new.md"),
                                      content="x"))
        self.assertIsNone(self.decide("Grep", pattern="x", path=self.alpha))
        self.assertIsNone(self.decide("Grep", pattern="x"))
        self.assertIsNone(self.decide("Glob", pattern="**/*.py"))
        self.assertIsNone(self.decide("Glob", pattern="*.json", path=self.config))
        self.assertIsNone(self.decide("Glob", pattern="*.md", path=self.alpha))


    def test_lift_behind_wrapper_options(self):
        self.assertDenied("timeout -s KILL 5 env -u PLANS_DIR plans check",
                          "stdbuf -o L env -i plans check",
                          "xargs -a /dev/null env -u PLANS_DIR plans check",
                          "nice -n 5 env --unset PLANS_DIR plans check",
                          "timeout 5 env FOO=1 - plans check",
                          "command -p unset -v PLANS_DIR",
                          "builtin declare +x PLANS_DIR",
                          "exec -c plans check")
        self.assertPasses("timeout -s KILL 5 env -u OTHER plans check",
                          "stdbuf -o L env FOO=1 plans check",
                          "exec plans check")

    def test_heredoc_bodies(self):
        body = "\ncat ~/.claude/plans/beta/b1.md\nEOF"
        self.assertDenied("cat <<'EOF' | sh" + body,
                          "cat <<'EOF' | tee /tmp/x" + body,
                          "cat <<'EOF' > >(sh)" + body,
                          "x=$(cat <<'EOF'" + body + "\n) | sh",
                          "cat <<EOF > notes.txt\n$(cat ~/.claude/plans/beta/b1.md)\nEOF",
                          "cat <<EOF\n`cat ~/.claude/plans/beta/b1.md`\nEOF",
                          "git commit -F - <<EOF\n$(cat ~/.claude/plans/beta/b1.md)\nEOF",
                          "python3 - <<'EOF'" + body)
        self.assertPasses("git commit -F - <<'EOF'\nfence: ~/.claude/plans/beta is denied\nEOF",
                          "git commit --file=- <<'EOF'\nsee ~/.claude/plans/beta\nEOF",
                          "cat <<'EOF' > notes.txt\nsee ~/.claude/plans/beta $(x)\nEOF",
                          "cat > notes.txt <<EOF\nsee ~/.claude/plans/beta\nEOF")

    def test_outward_symlink_in_fence(self):
        link = os.path.join(self.alpha, "door")
        os.symlink(self.config, link)
        for command in ("grep -R secret " + self.alpha,
                        "find -L ~/.claude/plans/alpha -name '*.md'",
                        "rg -L secret $PLANS_DIR",
                        "cp -rL $PLANS_DIR /tmp/copy",
                        "tar -hczf /tmp/x.tgz " + self.alpha,
                        "grep -R secret ~"):
            self.assertEqual(self.bash(command), "deny", command)
        with mock.patch.dict(os.environ, self.env):
            reason = hook.denial({"tool_name": "Bash", "cwd": self.project,
                                  "tool_input": {"command": "grep -R x " + self.alpha}})
        self.assertIn(link, reason)
        self.assertDenied("grep -R secret", "cd $PLANS_DIR && rg -L x", cwd=self.alpha)
        self.assertEqual(self.decide("Grep", pattern="x", path=self.alpha), "deny")
        self.assertEqual(self.decide("Grep", pattern="x", cwd=self.alpha), "deny")
        self.assertEqual(self.decide("Glob", pattern="**/*.md", path=self.alpha), "deny")
        self.assertPasses("plans check", "plans --plans-dir $PLANS_DIR tree",
                          "git -C $PLANS_DIR status", "cat $PLANS_DIR/a1.md",
                          "grep -r foo ~/work", "ls -la $PLANS_DIR")
        self.assertPasses("cat a1.md", cwd=self.alpha)
        self.assertIsNone(self.decide("Glob", pattern="*.md", path=self.alpha))
        os.remove(link)
        os.symlink(os.path.join(self.alpha, "a1.md"), link)  # inward: harmless
        self.assertPasses("grep -R secret " + self.alpha)

    def test_pathological_glob_is_fast(self):
        start = time.monotonic()
        self.assertPasses("ls /*/*/*/*/*/*/zzz", "ls ~/*/*/*/*/*/*/*/zzz")
        self.assertLess(time.monotonic() - start, 0.5)


class Causes(FencedHome):
    """The fourth round: lexing, quoting, bare recursive readers, the time budget,
    extglob and Grep's hidden-directory search, each fixed at its cause."""

    def test_comments_do_not_hide_commands(self):
        b1 = self.beta + "/b1.md"
        self.assertDenied("# note\ncat " + b1, "true # x\ncat " + b1,
                          "echo a#b; cat " + b1, "curl http://h/x#frag; cat " + b1)
        self.assertPasses("echo '# not a comment' a#b  # cat " + b1)

    def test_ansi_c_and_locale_quoting_decoded(self):
        self.assertDenied("cat $'" + self.beta + "/b1.md'",
                          "cat $'" + self.root + "/b\\x65ta/b1.md'",
                          'cat $"' + self.beta + '/b1.md"')

    def test_bare_recursive_reader_in_config_dir_denied(self):
        for cwd in (self.config, self.root):
            self.assertDenied("grep -r secret", "rg -uuu x", "ls -R", "find",
                              "grep -rn foo --include=*.md", cwd=cwd)
        self.assertDenied("cd ~/.claude && grep -r secret")
        self.assertPasses("ls", "git status", "cat settings.json", "grep x settings.json",
                          cwd=self.config)
        self.assertPasses("grep -r x", "rg x", cwd=self.project)

    def test_budget_fails_closed(self):
        many = os.path.join(self.home, "many")
        os.makedirs(many)
        for k in range(300):
            open(os.path.join(many, "f{}".format(k)), "w").close()
        command = "ls " + " ".join([many + "/*"] * 2000)
        with mock.patch.object(hook, "BUDGET", 0.5):
            start = time.monotonic()
            with mock.patch.dict(os.environ, self.env):
                reason = hook.denial({"tool_name": "Bash", "cwd": self.project,
                                      "tool_input": {"command": command}})
            self.assertLess(time.monotonic() - start, 5)
        self.assertIn("Split it", reason)
        self.assertPasses("ls " + many + "/*")

    def test_extglob(self):
        r = "~/.claude/plans/"
        self.assertDenied("cat " + r + "+(b)eta/b1.md", "ls " + r + "!(alpha)",
                          "cat " + r + "@(beta|zz)/b1.md", "cat " + r + "?(b)eta/b1.md",
                          "cat " + r + "*(b)eta/b1.md")
        self.assertPasses("cat " + r + "+(a)lpha/a1.md")

    def test_grep_tool_above_config_dir(self):
        # Claude Code's Grep runs ripgrep with --hidden: ~ reaches ~/.claude/plans
        self.assertEqual(self.decide("Grep", pattern="x", path=self.home), "deny")
        self.assertEqual(self.decide("Grep", pattern="x", cwd=self.home), "deny")
        self.assertEqual(self.decide("Grep", pattern="x", path=self.home, glob="*.md"), "deny")
        self.assertEqual(self.decide("Grep", pattern="x", path=self.home,
                                     glob="!*.py"), "deny")
        self.assertIsNone(self.decide("Grep", pattern="x", path=self.home, glob="*.py"))
        self.assertIsNone(self.decide("Grep", pattern="x", path=self.project))

    def test_quoted_lift_text_is_data(self):
        self.assertPasses("grep -rn 'env -u PLANS_DIR' tests/",
                          'git log --grep "unset PLANS_DIR"')
        self.assertDenied("bash -c 'env -u PLANS_DIR plans check'",
                          "env -u PLANS_DIR plans check")


class FromHome(FencedHome):
    """Paths read from home without a `cd`: `env -C`, and code that names home."""

    def denied(self, *commands, cwd=None):
        for command in commands:
            with self.subTest(command=command):
                self.assertDenied(command, cwd=cwd)

    def test_env_chdir(self):
        b1 = " cat .claude/plans/beta/b1.md"
        self.denied("env -C ~" + b1, "env -C~" + b1, "env --chdir=$HOME" + b1,
                    "env --chdir ~" + b1, "env --ch ~" + b1,
                    "timeout -s KILL 5 /usr/bin/env FOO=1 -vC ~" + b1,
                    "bash -c 'env -C ~" + b1 + "'",
                    "env -C ~/.claude grep -r secret",
                    "env -C $PLANS_DIR cat ../beta/b1.md")
        # a plain read that only mentions `env -C` is judged from where it runs
        self.denied("grep env -C /tmp ../beta/b1.md", cwd=self.alpha)
        self.assertPasses("env -C /tmp make", "env -C ~/work grep -rn foo .",
                          "env --chdir=/tmp FOO=1 python3 -m unittest -q",
                          "env -C $PLANS_DIR cat a1.md", "env FOO=1 grep -C 3 x README.md")

    def test_code(self):
        self.denied(
            "python3 -c \"import os; "
            "open(os.path.expanduser('~') + '/.claude/plans/beta/b1.md')\"",
            "python3 -c \"print((Path.home() / '.claude' / 'plans' / 'beta').stat())\"",
            "python3 -c 'os.listdir(os.path.join(os.environ[\"HOME\"], \".claude\", \"plans\"))'",
            "python3 -c \"open(f'{Path.home()}/.claude/plans/beta/b1.md')\"",
            "python3 - <<'EOF'\nroot = Path.home() / '.claude'\n"
            "print(list(root.rglob('*.md')))\nEOF",
            "node -e 'fs.readFileSync(`${os.homedir()}/.claude/plans/beta/b1.md`)'",
            "perl -e 'open F, \"$ENV{HOME}/.claude/plans/beta/b1.md\"'",
            "timeout -s KILL 5 python3.11 -c \"open(Path.home() / '.claude/plans/beta/b1.md')\"")
        self.assertPasses(
            "python3 -c 'print(1)'", "python3 -m unittest -v", "python3 build.py --home /tmp",
            "python3 -c \"print(Path.home() / 'work' / 'alpha')\"",
            "python3 -c \"json.load(open(os.path.join(os.path.expanduser('~'), "
            "'.claude', 'settings.json')))\"",
            "python3 -c \"(Path.home() / '.claude' / 'plans' / 'alpha' / 'a1.md').read_text()\"",
            "python3 - <<'EOF'\nprint(Path.home() / 'work')\nEOF",
            "node -e 'console.log(require(\"os\").homedir())'",
            "git commit -m \"python3: Path.home() / '.claude' / 'plans' / 'beta'\"",
            "cat > x.py <<'EOF'\nprint(Path.home() / '.claude' / 'plans' / 'beta')\nEOF",
            "grep -rn \"Path.home() / '.claude'\" python")


if __name__ == "__main__":
    unittest.main()

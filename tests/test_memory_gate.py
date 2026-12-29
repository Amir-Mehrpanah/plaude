"""Pipe tests for hooks/memory-gate.py: each case runs the hook as Claude Code does."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks"))
import rules  # noqa: E402

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "memory-gate.py")
# a config dir that is never created; HOME is its parent, so ~/.claude is the same dir
HOME = os.path.join(tempfile.gettempdir(), "memory-gate-test")
CONFIG = os.path.join(HOME, ".claude")
MEMORY = CONFIG + "/projects/-home-u-proj/memory/"


NOTE = "---\nname: {}\ndescription: what it says\nmetadata:\n  type: user\n---\n\nThe fact.\n"


def run_hook(tool, cwd="/home/u/proj", **tool_input):
    event = {"tool_name": tool, "tool_input": tool_input, "cwd": cwd}
    out = answer(event)
    return out["permissionDecision"] if out else "pass"


def answer(event):
    """The hook's hookSpecificOutput for an event, None when it is silent."""
    r = subprocess.run([sys.executable, HOOK], input=json.dumps(event).encode(),
                       stdout=subprocess.PIPE, env=dict(os.environ, CLAUDE_CONFIG_DIR=CONFIG, HOME=HOME))
    r.check_returncode()
    return json.loads(r.stdout.decode())["hookSpecificOutput"] if r.stdout else None


class MemoryGate(unittest.TestCase):

    def test_file_tools_into_memory_ask(self):
        self.assertEqual(run_hook("Write", file_path=MEMORY + "note.md",
                                  content=NOTE.format("note")), "ask")
        self.assertEqual(run_hook("Edit", file_path=MEMORY + "note.md",
                                  old_string="a", new_string="b"), "ask")

    def test_write_elsewhere_passes(self):
        self.assertEqual(run_hook("Write", file_path="/home/u/proj/MEMORY.md", content="x"), "pass")
        self.assertEqual(run_hook("Write", file_path="/home/u/.claude/projects/p/x.md",
                                  content="x"), "pass")

    def test_bash_write_into_memory_is_denied(self):
        for command in ("echo x >> " + MEMORY + "MEMORY.md",
                        "cat <<'EOF' | tee " + MEMORY + "n.md\nx\nEOF",
                        "sed -i 's/a/b/' " + MEMORY + "MEMORY.md"):
            with self.subTest(command):
                self.assertEqual(run_hook("Bash", command=command), "deny")

    def test_bash_read_passes(self):
        for command in ("cat " + MEMORY + "MEMORY.md",
                        "ls " + MEMORY + " 2>/dev/null",
                        "echo x > /tmp/notes.md"):
            with self.subTest(command):
                self.assertEqual(run_hook("Bash", command=command), "pass")

    def check(self, want, *commands):
        """Each command, with @ standing for the memory directory, gets `want`."""
        for command in commands:
            command = command.replace("@", MEMORY)
            with self.subTest(command):
                self.assertEqual(run_hook("Bash", command=command), want)

    def test_every_real_write_is_denied(self):
        self.check(
            "deny",
            "echo x > @n.md", "echo x >> '@n.md'", "echo x >| @n.md", "make &> @n.md",
            "echo x | tee -a @n.md", "sed -i.bak s/a/b/ @n.md", "sed -n 'w @n.md' f",
            "cp /tmp/n.md @", "cp -t @ /tmp/n.md", "mv /tmp/n.md @n.md", "mv @n.md /tmp/",
            "touch @n.md", "ln -s /tmp/x @n.md", "sort -o @n.md f", "find @ -delete",
            "sudo tee @n.md < /tmp/x", "ls @ && rm @n.md", "awk '{print > \"@n.md\"}' f",
            "echo \"$(echo x > @n.md)\"", "echo `rm @n.md`", "(cat /tmp/x) > @n.md",
            "if true; then echo x > @n.md; fi", "cat /tmp/x |& tee @n.md")

    def test_script_that_writes_there_is_denied(self):
        self.check(
            "deny",
            "python3 -c \"open('@n.md', 'w').write('x')\"",
            "python3 - <<'EOF'\nopen('@n.md', 'w').write('x')\nEOF",
            "bash -c 'echo x > @n.md'", "echo 'rm @n.md' | bash", "bash <<< 'rm @n.md'",
            "echo 'rm @n.md' | (bash)", "python3 save.py @n.md", "OUT=@n.md python3 save.py",
            "cat > /tmp/w.py <<'EOF'\nopen('@n.md', 'w')\nEOF\npython3 /tmp/w.py",
            "echo 'rm @n.md' > /tmp/w.txt; bash /tmp/w.txt")

    def test_option_value_is_no_script_file(self):
        code = " <<'EOF'\nrm @n.md\nEOF"
        self.check("deny", *(run + code for run in (
            "bash -o pipefail", "bash +o pipefail", "bash -O extglob",
            "python3 -X utf8 -", "python3 -W ignore -", "python3 -m code")))
        self.check("deny", "python3 -u hooks/x.py" + code, "bash -x hooks/x.sh" + code,
                   "cat @n.md; python3 -m unittest test_x")
        self.check("pass", "python3 hooks/x.py" + code, "bash hooks/x.sh" + code)

    def test_stdin_device_is_no_script_file(self):
        self.check("deny", *("%s <<'EOF'\nrm @n.md\nEOF" % run for run in (
            "bash /dev/stdin", "python3 /dev/fd/0", "python3 -u /dev/stdin",
            "bash /proc/self/fd/0", "bash /dev/std?n")))

    def test_interpreter_behind_a_path_named_wrapper_is_denied(self):
        code = " <<'EOF'\nrm @n.md\nEOF"
        self.check("deny", *(run + code for run in (
            "/usr/bin/env bash", "/usr/bin/env -i A=1 python3", "/usr/bin/sudo bash",
            "/usr/bin/nice bash", "/usr/bin/timeout 5 bash", "/opt/wrap python3 -")))
        self.check("deny", "echo 'rm @n.md' | /usr/bin/env bash",
                   "echo 'rm @n.md' | /usr/bin/sudo bash", "F=@/env; rm $F")
        self.check("deny", "/usr/bin/env python3 hooks/x.py" + code)
        self.check("pass", "hooks/x.py" + code)

    def test_expansion_is_no_script_file(self):
        code = " <<'EOF'\nrm @n.md\nEOF"
        self.check("deny", *(run + code for run in (
            "bash <(cat)", "python3 $X", "python3 -u \"$HOOK\"", "bash $(echo /dev/stdin)",
            "bash $D/stdin", "python3 $X.py", "python3 \"$D/hooks/x.py\"")))
        self.check("deny", "cat @n.md; python3 \"$HOOK\"")

    def test_gh_is_denied(self):
        self.check("deny", "cd @ && gh pr checkout 5", "cd @ && gh pr merge 5",
                   "cd @ && gh issue develop 5 --checkout",
                   "cd @ && gh pr view 5", "cd @ && gh issue list",
                   "gh pr create --body 'rm @n.md'", "gh issue comment 5 --body 'rm @n.md'")

    def test_sed_is_denied(self):
        self.check("deny", "sed '1e rm @n.md' f", "sed 's/.*/rm @n.md/e' f",
                   "cat @n.md | sed 1e", "sed -n 1,5p @n.md")

    def test_script_form_is_exact(self):
        code = " <<'EOF'\nrm @n.md\nEOF"
        self.check(
            "deny",
            "python3 hooks/x.py n.md" + code, "x.py" + code, "bash @x.sh <<'EOF'\nx\nEOF",
            "cd @ && python3 /tmp/x.py <<'EOF'\nx\nEOF", "cat @n.md; python3 hooks/x.py",
            "python3 hooks/x.py <<EOF\n@ $(rm x)\nEOF", "python3 hooks/x.py" + code + "\nrm x",
            "python3 hooks/x.py <<'EOF'\n@", "cat @n.md | python3 hooks/x.py",
            "echo @ | python3 hooks/x.py &", "echo @ | python3 hooks/x.py || rm x")
        self.check(
            "pass",
            "cat <<'EOF' | python3 hooks/x.py\nrm @n.md\nEOF",
            "printf '%s\\n' \"{\\\"p\\\": \\\"@n.md\\\"}\" | hooks/x.py 2>&1 | head -5",
            "python3 hooks/x.py" + code + "\necho '@' | bash ./x.sh; ls /tmp")

    def test_options_that_write_or_run_are_denied(self):
        self.check("deny", "diff -l @a.md @b.md", "diff --paginate @a.md @b.md",
                   "git log --ext-diff @", "git diff --out=@n.md", "git -c a.b=c log @",
                   "git commit --amend -m '@'", "git commit -m x @n.md",
                   "cat @n.md >/dev/null/../x", "ca\"\\t\" @n.md")
        self.check("pass", "diff -u @a.md @b.md", "git log --oneline -3 @n.md",
                   "jq '.a | .b' @x.json", "ls ~/.claude/projects/p/memory",
                   "stat @n.md >/dev/null 2>&1")

    def test_indirect_write_is_denied(self):
        self.check(
            "deny",
            "F=@n.md; echo x > $F", "F=@n.md; rm \"$F\"", "cd @ && echo x > n.md",
            "D=@; cd $D; rm n.md", "ls @ | xargs rm", "for f in @*; do rm $f; done",
            "ls @* | while read f; do rm $f; done", "cd @.. && echo x > memory/n.md",
            "f() { echo x > $1; }; f @n.md", "cat x > @'n.md")
        self.assertEqual(run_hook("Bash", cwd=MEMORY, command="echo x > MEMORY.md"), "deny")

    def test_git_inside_memory_only_reads(self):
        self.check(
            "deny",
            "cd @ && git add -A && git commit -m x", "cd @ && git push", "cd @ && git checkout .",
            "git -C @ commit -am x", "git -C @ reset --hard", "git -C /repo -C @ add n.md",
            "D=@; git -C $D commit -am x", "GIT_DIR=@.git git commit -m x",
            "git -C @ diff --output=n.md", "cd @ && git diff --output=n.md",
            "cd @ && git commit -m x", "cd /repo | cd @; git commit -m x",
            "git -C @ diff", "git -C @ show HEAD",
            "cd @ && git -C /repo commit -m x", "git -C /repo commit -m 'rm @n.md'",
            "git -C ../repo commit -m 'rm @n.md'", "M='rm @n.md'; git commit -m \"$M\"")
        self.check(
            "pass",
            "cd @ && git status && git log -3", "cd @ && git diff", "cd @; git show HEAD",
            "cd /repo && git commit -m 'rm @n.md'",
            "cd /repo && git commit -F - <<'EOF'\nit's asked on > @n.md\nEOF")
        self.assertEqual(run_hook("Bash", cwd=MEMORY, command="cd /repo; git commit -m x"), "deny")
        for command, want in (("git commit -am x", "deny"), ("git clean -fd", "deny"),
                              ("git status", "pass"), ("git log", "pass")):
            with self.subTest(command):
                self.assertEqual(run_hook("Bash", cwd=MEMORY, command=command), want)

    def test_path_as_text_or_test_input_passes(self):
        self.check(
            "pass",
            "echo '{\"file_path\": \"@n.md\"}' | python3 hooks/memory-gate.py",
            "python3 hooks/memory-gate.py <<'EOF' > /dev/null\n{\"command\": \"rm @n.md\"}\nEOF",
            "git commit -m 'ask on > @n.md'", "grep -rn 'tee @' hooks")

    def test_text_outside_the_listed_forms_is_denied(self):
        self.check(
            "deny",
            "echo '{\"file_path\": \"@n.md\"}' | python3 hooks/memory-gate.py > /tmp/out",
            "E='{\"p\": \"@n.md\"}'; echo \"$E\" | python3 hooks/memory-gate.py",
            "git add -A && git commit -m 'rm @n.md' && git push",
            "git commit -m \"$(cat <<'EOF'\nit's asked on > @n.md\nEOF\n)\"",
            "grep -rn 'tee @' hooks > /tmp/hits", "echo 'echo x > @n.md'",
            "cat > /tmp/notes.md <<'EOF'\nmemory is in @\nEOF",
            "make > build.log 2>&1 # not @")

    def test_reading_memory_while_writing_elsewhere_is_denied(self):
        self.check(
            "deny",
            "cat @n.md > /tmp/copy.md", "cat @n.md | tee /tmp/copy.md", "cp @n.md /tmp/n.md",
            "cat @n.md; rm /tmp/x", "sed -n 1,5p @n.md > /tmp/x", "grep -l x @* | xargs cat")
        self.check("pass", "cd @ && ls -la && cat n.md 2>/dev/null")

    def test_reads_with_globs_pass(self):
        self.check(
            "pass",
            "cat @*.md", "cat ~/.claude/projects/-home-u-proj/memory/*.md",
            "ls -la @ && cat @*.md 2>/dev/null", "head -n 5 @a*.md @b?.md | grep -i '^name'",
            "cat @[a-c]*.md; wc -l @*", "grep -l x @*.md\ncat @n.md | head -3 2>&1",
            "cat ~/.claude/projects/*/memory/MEMORY.md", "cat ~/.claude/projects/p/mem*/x.md",
            "cd @ && cat *.md", "diff @a*.md @b.md", "jq . @*.json")
        for cwd in (MEMORY, "/", CONFIG + "/projects/-other"):
            with self.subTest(cwd):
                self.assertEqual(run_hook("Bash", cwd=cwd, command="cat " + MEMORY + "*.md"), "pass")

    def test_a_glob_hides_nothing(self):
        self.check(
            "deny",
            "c?t @n.md", "/bin/r* @n.md", "* @n.md", "[c]at @n.md", "rm @*.md", "rm @n?.md",
            "rm ~/.claude/projects/p/mem*/n.md", "rm ~/.claude/proj*/p/[^x]emory/n.md",
            "echo x > ~/.claude/projects/p/m?mory/n.md", "rm -r ~/.claude/projects/p/*",
            "diff * @n.md", "diff ''* @n.md", "diff [-]l @n.md", "diff --pag* @a.md @b.md",
            "git diff --out* @n.md", "git diff * @n.md", "git log [-]* @", "cat @*.md > /tmp/x",
            "cd ~/.claude/projects/p/mem* && git commit -m x", "cat @*.md | python3 x*.py",
            "cd /ho*/x && echo '@' | python3 x.py", "echo @* | python3 x.py", "cat @{a,b}.md")

    def test_delete_form_asks(self):
        self.check("ask", "rm @n.md", "rm @a.md '@b.md'", "rm ~/.claude/projects/p/memory/n.md\n")
        self.check("deny", "rm -rf @", "rm @", "rm -f @n.md", "rm @n.md /tmp/x", "rm @../x",
                   "rm @n.md && ls", "cat @n.md; rm @n.md", "rm $X @n.md", "rm @n.md &")
        self.assertEqual(run_hook("Bash", cwd=MEMORY, command="rm n.md"), "deny")

    def test_file_tools_ask_however_the_path_is_written(self):
        for tool in ("Edit", "Write", "MultiEdit"):
            for path in (MEMORY + "n.md", MEMORY + "../x/../memory/n.md",
                         CONFIG + "/projects/p/x/../memory/n.md",
                         "~/.claude/projects/p/memory/n.md"):
                for text, want in ((NOTE.format("n"), "ask"), ("x", "deny")):
                    edit = {"old_string": "", "new_string": text}
                    self.assertEqual(run_hook(tool, file_path=path, content=text, edits=[edit],
                                              **edit), want)
        self.assertEqual(run_hook("NotebookEdit", notebook_path=MEMORY + "n.ipynb"), "deny")
        self.assertEqual(run_hook("Read", file_path=MEMORY + "n.md"), "pass")

    def test_commands_off_memory_are_silent(self):
        self.check("pass", "rm -rf build/*", "for f in *; do echo $f; done > /tmp/x",
                   "cp ~/projects/foo/* /tmp", "python3 memory.py > out", "rm ~/.claude/plans/p/*",
                   "python3 memory_report.py ~/.claude/projects/p/x.jsonl > /tmp/x",
                   "cat ~/.claude/projects/p/*.jsonl | python3 -c 'x'")

    def test_refusal_is_two_short_lines(self):
        event = {"tool_name": "Bash", "tool_input": {"command": "tee " + MEMORY + "n.md"}}
        self.assertEqual(answer(event)["permissionDecisionReason"], rules.MEMORY_REASON)
        self.assertEqual(len(rules.MEMORY_REASON.splitlines()), 2)
        self.assertLess(len(rules.MEMORY_REASON), 200)

    def test_every_subagent_is_told_the_rule(self):
        out = answer({"hook_event_name": "SubagentStart", "agent_type": "implementer"})
        self.assertEqual(out, {"hookEventName": "SubagentStart",
                               "additionalContext": rules.MEMORY_RULE})
        self.assertIn(rules.RULES["memory"], rules.MEMORY_RULE)
        self.assertIn(rules.RULES["layout"], rules.MEMORY_RULE)
        self.assertIn(rules.RULES["own"], rules.MEMORY_RULE)


class OnDisk(unittest.TestCase):
    """The layout and the config-dir limit, on a throwaway home."""

    def setUp(self):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.home = os.path.realpath(base.name)
        self.config = self.home + "/.claude"
        self.memory = self.config + "/projects/p/memory/"
        self.repo = self.home + "/projects/foo/memory/"
        os.makedirs(self.memory)
        os.makedirs(self.repo)

    def put(self, name, text):
        with open(self.memory + name, "w", encoding="utf-8") as handle:
            handle.write(text)

    def hook(self, *args, stdin=""):
        env = dict(os.environ, HOME=self.home, CLAUDE_CONFIG_DIR=self.config)
        r = subprocess.run([sys.executable, HOOK] + list(args), input=stdin.encode(),
                           stdout=subprocess.PIPE, env=env)
        r.check_returncode()
        return r.stdout.decode()

    def call(self, tool, cwd=None, **tool_input):
        """(decision, reason) of the hook."""
        out = self.hook(stdin=json.dumps({"tool_name": tool, "tool_input": tool_input,
                                          "cwd": cwd or self.home}))
        out = json.loads(out)["hookSpecificOutput"] if out else {}
        return out.get("permissionDecision", "pass"), out.get("permissionDecisionReason", "")

    def write(self, name, text):
        return self.call("Write", file_path=self.memory + name, content=text)

    def refused(self, got, part):
        self.assertEqual(got[0], "deny", got)
        self.assertIn(part, got[1])
        self.assertLess(len(got[1]), 200)
        self.assertEqual(len(got[1].splitlines()), 1)

    def test_valid_notes_ask(self):
        good = NOTE.format("my-note")
        for text in (good, good.replace("my-note", '"my-note"').replace("user", "'project'"),
                     good.replace("  type", "  node_type: memory\n  originSessionId: a-1\n"
                                  "  modified: 2026-12-29T10:00:00Z\n  type"),
                     good.replace("metadata", "extra: 1\nmetadata"),
                     good.replace("what it says", "one: two, [three](x)")):
            for name in ("my-note.md", "my_note.md"):
                with self.subTest(name + text):
                    self.assertEqual(self.write(name, text)[0], "ask")

    def test_invalid_notes_name_only_what_is_wrong(self):
        good = NOTE.format("n")
        for text, want in (
                ("x", "frontmatter"), (good.replace("name: n", "name: other"), "`name: n`"),
                (good.replace("name: n\n", ""), "`name: n`"),
                (good.replace("what it says", ""), "`description:`"),
                (good.replace("what it says", '""'), "`description:`"),
                (good.replace("what it says", "|\n  two\n  lines"), "`description:`"),
                (good.replace("type: user", "type: note"), "`type:`"),
                (good.replace("metadata:\n  type", "type"), "`type:`"),
                (good.replace("The fact.\n", ""), "body")):
            with self.subTest(text):
                got = self.write("n.md", text)
                self.refused(got, want)
                self.assertNotIn(";", got[1])

    def test_other_places_are_denied(self):
        for name in ("n.txt", "Big.md", "a b.md", "sub/n.md"):
            with self.subTest(name):
                self.refused(self.write(name, NOTE.format("n")), "<name>.md")
        self.refused(self.call("NotebookEdit", notebook_path=self.memory + "n.ipynb"), "notebook")

    def test_index_lines_and_links(self):
        self.put("a.md", NOTE.format("a"))
        line = "- [A](a.md) — hook\n"
        self.assertEqual(self.write("MEMORY.md", line + "\n" + line)[0], "ask")
        for text, want in (("# Memory\n" + line, "line 1 "), (line + "- [A](a.md)\n", "line 2 "),
                           ("---\nname: x\n---\n" + line, "frontmatter"),
                           (line + "- [B](b.md) — hook\n", "b.md does not exist"),
                           ("- [A](sub/a.md) — hook\n", "line 1 ")):
            with self.subTest(text):
                self.refused(self.write("MEMORY.md", text), want)

    def test_an_old_dangling_link_blocks_no_edit(self):
        self.put("a.md", NOTE.format("a"))
        self.put("MEMORY.md", "- [Old](gone.md) — hook\n")
        for new, want in (("a.md", "ask"), ("b.md", "deny")):
            self.assertEqual(self.call("Edit", file_path=self.memory + "MEMORY.md",
                                       old_string="hook\n",
                                       new_string="hook\n- [N](%s) — hook\n" % new)[0], want)

    def test_edits_are_judged_on_the_result(self):
        self.put("n.md", NOTE.format("n"))
        path = self.memory + "n.md"
        self.assertEqual(self.call("Edit", file_path=path, old_string="fact",
                                   new_string="x")[0], "ask")
        self.refused(self.call("Edit", file_path=path, old_string="type: user",
                               new_string="type: x"), "`type:`")
        self.assertEqual(self.call("Edit", file_path=path, old_string="absent",
                                   new_string="type: x")[0], "ask")
        broken = {"old_string": "name: n", "new_string": "name: x"}
        mended = {"old_string": "name: x", "new_string": "name: n"}
        self.refused(self.call("MultiEdit", file_path=path, edits=[broken]), "`name: n`")
        self.assertEqual(self.call("MultiEdit", file_path=path, edits=[broken, mended])[0], "ask")
        self.assertEqual(self.call("MultiEdit", file_path=path, edits=["x"])[0], "ask")

    def test_check_lists_and_changes_nothing(self):
        self.put("a.md", NOTE.format("a"))
        self.put("b.md", NOTE.format("x"))
        self.put("MEMORY.md", "- [A](a.md) — hook\n- [G](gone.md) — hook\n")
        before = {n: os.stat(self.memory + n).st_mtime_ns for n in os.listdir(self.memory)}
        self.assertEqual(self.hook("--check").splitlines(), [
            "p: MEMORY.md links gone.md, which does not exist", "p: b.md: set `name: b`",
            "p: b.md: not in MEMORY.md", "1 memory folders, 3 files, 3 problems"])
        self.assertEqual(before, {n: os.stat(self.memory + n).st_mtime_ns
                                  for n in os.listdir(self.memory)})

    def bash(self, want, *commands, cwd=None):
        for command in commands:
            with self.subTest(command):
                self.assertEqual(self.call("Bash", cwd=cwd, command=command)[0], want)

    def test_a_like_named_folder_elsewhere_is_free(self):
        self.assertEqual(self.call("Write", file_path=self.repo + "x", content="x")[0], "pass")
        self.bash("pass", "echo x > ~/projects/foo/memory/n.md", "rm -rf " + self.repo,
                  "sed -i 's/a/b/' \"$HOME/projects/foo/memory/n.md\"",
                  "cd ~/projects/foo/memory && make", "sed -i s/a/b/ ~/projects/*/memory/*.md",
                  "sed -i 's/a b/c/' projects/foo/memory/n.md",
                  "touch /srv/x/.claude/projects/p/memory/n.md")
        self.bash("pass", "echo x > n.md", cwd=self.repo)

    def test_the_config_dir_stays_covered(self):
        os.symlink(self.config, self.home + "/link")
        os.symlink(self.config, self.home + "/my link")
        os.symlink(self.memory, self.repo + "in")
        self.bash("deny", "echo x > ~/.claude/projects/p/memory/n.md",
                  "echo x > $HOME/.claude/projects/p/memory/n.md",
                  "echo x > ${HOME}/.claude/projects/p/memory/n.md",
                  "echo x > .claude/projects/p/memory/n.md",
                  "cd ~/.claude && echo x > projects/p/memory/n.md",
                  "cd .claude; rm -r projects/p/memory", "make -C .claude projects/p/memory/n.md",
                  "echo x > ~/link/projects/p/memory/n.md",
                  "echo x > ~/'my link'/projects/p/memory/n.md",
                  "echo x > ~/my\\ link/projects/p/memory/n.md",
                  "echo x > ~/projects/foo/memory/in/n.md", "touch ~/projects/foo/memory/*/n.md",
                  "echo x > ~/projects/foo/memory/../../../.claude/projects/p/memory/n.md",
                  "echo x > $D/projects/p/memory/n.md", "echo x > $(pwd)/projects/p/memory/n.md",
                  "echo x > `pwd`/projects/p/memory/n.md", "touch ~/.cl*/projects/p/memory/n.md",
                  "ln -s ~/.claude /tmp/l; echo x > /tmp/l/projects/p/memory/n.md",
                  "echo x > ~/projects/foo/memory/n.md; echo x > ~/.claude/projects/p/memory/n")
        self.bash("deny", "echo x > projects/p/memory/n.md", cwd=self.home + "/link")
        self.bash("deny", "echo x > n.md", cwd=self.home + "/link/projects/p/memory")
        self.assertEqual(self.call("Write", file_path=self.home + "/link/projects/p/memory/n.md",
                                   content="x")[0], "deny")


class Global(OnDisk):
    """The MEMORY.md in the config dir: the user's rules for all projects."""

    RULES = "- Write in plain language.\n\n- See [the guide](x.md) before a release.\n"

    def setUp(self):
        super().setUp()
        self.path = self.config + "/MEMORY.md"

    def fill(self, text):
        with open(self.path, "wb") as handle:
            handle.write(text if isinstance(text, bytes) else text.encode())

    def start(self, script="memory-gate.py", event="SubagentStart", **env):
        """The context a hook adds at a start; "" for none."""
        env = dict(os.environ, HOME=self.home, CLAUDE_CONFIG_DIR=self.config, **env)
        r = subprocess.run([sys.executable, os.path.join(os.path.dirname(HOOK), script)],
                           input=json.dumps({"hook_event_name": event, "cwd": self.home,
                                             "session_id": "s1"}).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        out = json.loads(r.stdout.decode())["hookSpecificOutput"] if r.stdout else {}
        self.assertEqual(out.get("hookEventName", event), event)
        return out.get("additionalContext", "")

    def test_rules_ask(self):
        for text in (self.RULES, ""):
            self.assertEqual(self.call("Write", file_path=self.path, content=text)[0], "ask")
        self.assertEqual(self.call("Write", file_path="~/.claude/MEMORY.md", cwd="/srv/other",
                                   content=self.RULES)[0], "ask")
        self.fill(self.RULES)
        edit = {"old_string": "plain", "new_string": "simple"}
        self.assertEqual(self.call("Edit", file_path=self.path, **edit)[0], "ask")
        self.assertEqual(self.call("MultiEdit", file_path=self.path, edits=[edit])[0], "ask")

    def test_a_bad_layout_is_denied_with_the_fix(self):
        for text, want in (
                ("---\nname: x\n---\n" + self.RULES, "no frontmatter"), ("# Rules\n", "line 1 "),
                (self.RULES + "a rule\n", "line 4 "), ("-\n", "line 1 "),
                ("- [T](t.md) — hook\n", "no link"), ("- [[t]] says it\n", "no link"),
                ("- https://example.com/rules\n", "no link"), ("- rule one\n  goes on\n", "line 2 ")):
            with self.subTest(text):
                got = self.call("Write", file_path=self.path, content=text)
                self.refused(got, want)
                self.assertIn("`- <rule>`", got[1])
        self.refused(self.call("NotebookEdit", notebook_path=self.path), "Edit or Write")

    def test_commands(self):
        self.fill(self.RULES)
        self.bash("pass", "cat ~/.claude/MEMORY.md", "grep -n plain ~/.claude/*.md | head -3",
                  "cd ~/.claude && cat MEMORY.md", "git commit -m 'load ~/.claude/MEMORY.md'")
        self.bash("ask", "rm ~/.claude/MEMORY.md", "rm " + self.path,
                  "rm ~/.claude/MEMORY.md ~/.claude/projects/p/memory/n.md")
        self.bash("deny", "echo x >> ~/.claude/MEMORY.md", "tee " + self.path,
                  "sed -i s/a/b/ $HOME/.claude/MEMORY.md", "rm -f ~/.claude/MEMORY.md",
                  "rm ~/.claude/MEMORY.md && ls", "rm ~/.claude/MEMORY.md /tmp/x",
                  "cd ~/.claude && echo x > MEMORY.md", "D=~/.claude; echo x > $D/MEMORY.md",
                  "echo x > $CLAUDE_CONFIG_DIR/MEMORY.md", "rm ~/.claude/MEM*.md",
                  "cp /tmp/x ~/.claude/./MEMORY.md", "echo x > .claude/MEMORY.md")
        self.bash("deny", "echo x > MEMORY.md", "rm MEMORY.md", cwd=self.config)

    def test_other_files_are_free(self):
        self.bash("pass", "echo x > MEMORY.md", "echo x > repo/.claude/MEMORY.md",
                  "echo x > ~/.claude/OTHER.md", "ls ~/.claude/* | sort",
                  "cd docs && echo x > MEMORY.md", "sed -i s/a/b/ ~/.claude/settings.json")
        self.assertEqual(self.call("Write", file_path=self.home + "/repo/.claude/MEMORY.md",
                                   content="x")[0], "pass")

    def test_a_config_dir_of_another_name(self):
        self.config = self.home + "/conf"
        os.makedirs(self.config)
        self.bash("deny", "echo x > ~/conf/MEMORY.md")
        self.bash("ask", "rm ~/conf/MEMORY.md")
        self.bash("pass", "cat ~/conf/MEMORY.md")

    def test_agents_and_sessions_get_the_text_once(self):
        self.fill(self.RULES)
        agent, session = self.start(), self.start("notify.py", "SessionStart")
        self.assertTrue(agent.startswith(rules.MEMORY_RULE))
        self.assertEqual(agent[len(rules.MEMORY_RULE):], session)
        self.assertTrue(session.startswith("**The user's rules for all projects**"))
        self.assertIn(self.RULES, session)
        run = {"PLAUDE_AUTOSYNC_CHILD": "1", "CLAUDE_CODE_SESSION_ATTENDED": "0"}
        self.assertEqual(self.start("notify.py", "SessionStart", **run), session)
        self.assertEqual(self.start("notify.py", "UserPromptSubmit"), "")
        # of all hooks of the session's start, one gives it
        sys.path.insert(0, os.path.join(os.path.dirname(HOOK)))
        import hooktable
        said = ""
        for hook in hooktable.HOOKS:
            if hook.event == "SessionStart":
                r = subprocess.run(
                    [sys.executable, os.path.join(os.path.dirname(HOOK), "..", hook.script)]
                    + hook.args.split(), stdout=subprocess.PIPE,
                    input=json.dumps({"hook_event_name": "SessionStart", "session_id": "s1",
                                      "cwd": self.home}).encode(),
                    env=dict(os.environ, HOME=self.home, CLAUDE_CONFIG_DIR=self.config))
                said += r.stdout.decode()
        self.assertEqual(said.count("Write in plain language."), 1)

    def test_nothing_to_say(self):
        for text in (None, "", " \n\n"):
            if text is not None:
                self.fill(text)
            self.assertEqual(self.start(), rules.MEMORY_RULE)
            self.assertEqual(self.start("notify.py", "SessionStart"), "")

    def test_a_broken_file_breaks_no_hook(self):
        self.fill(b"- a rule \xff\x00 here\n")
        self.assertIn("- a rule", self.start())
        self.assertIn("- a rule", self.start("notify.py", "SessionStart"))
        os.remove(self.path)
        os.makedirs(self.path)
        self.assertEqual(self.start(), rules.MEMORY_RULE)
        self.assertEqual(self.start("notify.py", "SessionStart"), "")

    def test_a_long_file_is_cut_at_a_line_and_says_so(self):
        for text in ("- a rule of some length\n" * 400, "- " + "long " * 2000):
            self.fill(text)
            got = self.start("notify.py", "SessionStart")
            self.assertLess(len(got), 4300)
            self.assertIn("(Cut at 4000 characters", got.splitlines()[-1])
            if text.count("\n") > 1:
                self.assertEqual(set(got.splitlines()[1:-1]), {"- a rule of some length"})
            self.assertLess(len(self.start()), 9000)

    def test_check_covers_it(self):
        self.fill("- [T](t.md) — hook\n")
        self.assertEqual(self.hook("--check").splitlines(), [
            "all projects: MEMORY.md: write MEMORY.md line 1 as `- <rule>`, the rule itself and "
            "no link", "1 memory folders, 1 files, 1 problems"])
        self.fill(self.RULES)
        self.assertEqual(self.hook("--check"), "1 memory folders, 1 files, 0 problems\n")


for _name in [n for n in dir(OnDisk) if n.startswith("test_")]:
    setattr(Global, _name, None)  # run in OnDisk


class OwnProject(unittest.TestCase):
    """Writes stay in the session's own project; reads do not."""

    REFUSED = ("deny", rules.OTHER_REASON)

    def setUp(self):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.home = os.path.realpath(base.name)
        self.repo = self.home + "/my.repo"
        self.tree = self.repo + "/.claude/worktrees/w"
        os.makedirs(self.repo + "/sub")
        self.own, self.other = self.memory(self.repo), self.memory(self.home + "/thesis")

    def folder(self, start):
        return self.home + "/.claude/projects/" + re.sub("[^a-zA-Z0-9]", "-", start)

    def memory(self, start):
        return self.folder(start) + "/memory/"

    def put(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def call(self, tool, start=None, cwd=None, env=None, event=None, **tool_input):
        """(decision, reason) in a session started in `start` (the repo)."""
        start = start or self.repo
        event = dict({"tool_name": tool, "tool_input": tool_input, "cwd": cwd or start,
                      "transcript_path": self.folder(start) + "/s1.jsonl"}, **event or {})
        full = dict(os.environ, HOME=self.home, CLAUDE_CONFIG_DIR=self.home + "/.claude")
        full.pop("CLAUDE_PROJECT_DIR", None)
        full.update(env or {})
        r = subprocess.run([sys.executable, HOOK], input=json.dumps(event).encode(),
                           stdout=subprocess.PIPE, env=full)
        r.check_returncode()
        out = json.loads(r.stdout.decode())["hookSpecificOutput"] if r.stdout else {}
        return out.get("permissionDecision", "pass"), out.get("permissionDecisionReason", "")

    def write(self, memory, **how):
        return self.call("Write", file_path=memory + "n.md", content=NOTE.format("n"), **how)

    def test_file_tools(self):
        edit = {"old_string": "", "new_string": NOTE.format("n")}
        for tool, args in (("Write", {"content": NOTE.format("n")}), ("Edit", edit),
                           ("MultiEdit", {"edits": [edit]})):
            with self.subTest(tool):
                self.assertEqual(self.call(tool, file_path=self.own + "n.md", **args)[0], "ask")
                self.assertEqual(self.call(tool, file_path=self.other + "n.md", **args),
                                 self.REFUSED)

    def test_rm(self):
        own, other = self.own + "n.md", self.other + "n.md"
        self.assertEqual(self.call("Bash", command="rm " + own)[0], "ask")
        for paths in ([other], [own, other], [other, own]):
            with self.subTest(paths):
                self.assertEqual(self.call("Bash", command="rm " + " ".join(paths)), self.REFUSED)

    def test_reads_of_another_project_pass(self):
        self.assertEqual(self.call("Bash", command="cat " + self.other + "*.md")[0], "pass")
        self.assertEqual(self.call("Read", file_path=self.other + "n.md")[0], "pass")

    def test_a_subagent_or_a_moved_shell_keeps_the_sessions_project(self):
        how = {"cwd": self.home + "/thesis", "env": {"CLAUDE_PROJECT_DIR": self.repo},
               "event": {"agent_id": "a1", "agent_type": "implementer"}}
        self.assertEqual(self.write(self.own, **how)[0], "ask")
        self.assertEqual(self.write(self.other, **how), self.REFUSED)

    def test_worktrees_and_subfolders_share_the_main_checkouts(self):
        git = self.repo + "/.git/worktrees/w"
        self.put(git + "/commondir", "../..\n")
        self.put(self.tree + "/.git", "gitdir: " + git + "\n")
        for start in (self.tree, self.repo + "/sub"):
            with self.subTest(start):
                self.assertEqual(self.write(self.own, start=start)[0], "ask")
                self.assertEqual(self.write(self.other, start=start), self.REFUSED)

    def test_the_transcript_tells_the_start_folder(self):
        self.put(self.folder(self.repo) + "/s1.jsonl",
                 '{"type": "mode"}\n' + json.dumps({"cwd": self.repo}) + "\n")
        self.assertEqual(self.write(self.own, cwd="/")[0], "ask")
        self.assertEqual(self.write(self.other, cwd="/"), self.REFUSED)

    def test_a_given_memory_folder_is_the_only_own_one(self):
        env = {"PLAUDE_MEMORY_DIR": self.other.rstrip("/")}
        for how in ({}, {"cwd": "/"}, {"event": {"transcript_path": None}}):
            with self.subTest(how):
                self.assertEqual(self.write(self.other, env=env, **how)[0], "ask")
                self.assertEqual(self.write(self.own, env=env, **how), self.REFUSED)
        self.assertEqual(self.call("Bash", env=env, command="rm " + self.own + "n.md"),
                         self.REFUSED)
        self.assertEqual(self.write(self.other, env={"PLAUDE_MEMORY_DIR": self.other})[0], "ask")

    def test_an_unfit_memory_folder_is_ignored(self):
        for value in ("", "thesis/memory", "~/.claude/projects/x/memory", "/srv/memory",
                      self.home + "/projects/x/memory", self.other + "sub",
                      self.other + "../..", self.folder(self.repo)):
            with self.subTest(value):
                env = {"PLAUDE_MEMORY_DIR": value}
                self.assertEqual(self.write(self.own, env=env)[0], "ask")
                self.assertEqual(self.write(self.other, env=env), self.REFUSED)

    def test_an_unknown_own_project_asks(self):
        for how in ({"event": {"transcript_path": None}}, {"cwd": "/"},
                    {"event": {"transcript_path": "/tmp/s1.jsonl"}}):
            with self.subTest(how):
                self.assertEqual(self.write(self.other, **how)[0], "ask")

    def test_the_refusal_is_one_short_line(self):
        self.assertEqual(len(rules.OTHER_REASON.splitlines()), 1)
        self.assertLess(len(rules.OTHER_REASON), 100)


if __name__ == "__main__":
    unittest.main()

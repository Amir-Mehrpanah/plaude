"""Pipe tests for hooks/memory-gate.py: each case runs the hook as Claude Code does."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "memory-gate.py")
# a config dir that is never created: the hook only reads the command's text
CONFIG = os.path.join(tempfile.gettempdir(), "memory-gate-test", ".claude")
MEMORY = CONFIG + "/projects/-home-u-proj/memory/"


def run_hook(tool, cwd="/home/u/proj", **tool_input):
    event = {"tool_name": tool, "tool_input": tool_input, "cwd": cwd}
    r = subprocess.run([sys.executable, HOOK], input=json.dumps(event).encode(),
                       stdout=subprocess.PIPE, env=dict(os.environ, CLAUDE_CONFIG_DIR=CONFIG))
    r.check_returncode()
    if not r.stdout:
        return "pass"
    return json.loads(r.stdout.decode())["hookSpecificOutput"]["permissionDecision"]


class MemoryGate(unittest.TestCase):

    def test_file_tools_into_memory_ask(self):
        self.assertEqual(run_hook("Write", file_path=MEMORY + "MEMORY.md", content="x"), "ask")
        self.assertEqual(run_hook("Edit", file_path=MEMORY + "note.md",
                                  old_string="a", new_string="b"), "ask")

    def test_write_elsewhere_passes(self):
        self.assertEqual(run_hook("Write", file_path="/home/u/proj/MEMORY.md", content="x"), "pass")
        self.assertEqual(run_hook("Write", file_path="/home/u/.claude/projects/p/x.md",
                                  content="x"), "pass")

    def test_bash_write_into_memory_asks(self):
        for command in ("echo x >> " + MEMORY + "MEMORY.md",
                        "cat <<'EOF' | tee " + MEMORY + "n.md\nx\nEOF",
                        "sed -i 's/a/b/' " + MEMORY + "MEMORY.md",
                        "rm " + MEMORY + "n.md"):
            with self.subTest(command):
                self.assertEqual(run_hook("Bash", command=command), "ask")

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

    def test_every_real_write_asks(self):
        self.check(
            "ask",
            "echo x > @n.md", "echo x >> '@n.md'", "echo x >| @n.md", "make &> @n.md",
            "echo x | tee -a @n.md", "sed -i.bak s/a/b/ @n.md", "sed -n 'w @n.md' f",
            "cp /tmp/n.md @", "cp -t @ /tmp/n.md", "mv /tmp/n.md @n.md", "mv @n.md /tmp/",
            "touch @n.md", "ln -s /tmp/x @n.md", "sort -o @n.md f", "find @ -delete",
            "sudo tee @n.md < /tmp/x", "ls @ && rm @n.md", "awk '{print > \"@n.md\"}' f",
            "echo \"$(echo x > @n.md)\"", "echo `rm @n.md`", "(cat /tmp/x) > @n.md",
            "if true; then echo x > @n.md; fi", "cat /tmp/x |& tee @n.md")

    def test_script_that_writes_there_asks(self):
        self.check(
            "ask",
            "python3 -c \"open('@n.md', 'w').write('x')\"",
            "python3 - <<'EOF'\nopen('@n.md', 'w').write('x')\nEOF",
            "bash -c 'echo x > @n.md'", "echo 'rm @n.md' | bash", "bash <<< 'rm @n.md'",
            "echo 'rm @n.md' | (bash)", "python3 save.py @n.md", "OUT=@n.md python3 save.py",
            "cat > /tmp/w.py <<'EOF'\nopen('@n.md', 'w')\nEOF\npython3 /tmp/w.py",
            "echo 'rm @n.md' > /tmp/w.txt; bash /tmp/w.txt")

    def test_option_value_is_no_script_file(self):
        code = " <<'EOF'\nrm @n.md\nEOF"
        self.check("ask", *(run + code for run in (
            "bash -o pipefail", "bash +o pipefail", "bash -O extglob",
            "python3 -X utf8 -", "python3 -W ignore -", "python3 -m code")))
        self.check("pass", "python3 -u hooks/x.py" + code, "bash -x hooks/x.sh" + code,
                   "cat @n.md; python3 -m unittest test_x")

    def test_stdin_device_is_no_script_file(self):
        self.check("ask", *("%s <<'EOF'\nrm @n.md\nEOF" % run for run in (
            "bash /dev/stdin", "python3 /dev/fd/0", "python3 -u /dev/stdin",
            "bash /proc/self/fd/0")))

    def test_interpreter_behind_a_path_named_wrapper_asks(self):
        code = " <<'EOF'\nrm @n.md\nEOF"
        self.check("ask", *(run + code for run in (
            "/usr/bin/env bash", "/usr/bin/env -i A=1 python3", "/usr/bin/sudo bash",
            "/usr/bin/nice bash", "/usr/bin/timeout 5 bash", "/opt/wrap python3 -")))
        self.check("ask", "echo 'rm @n.md' | /usr/bin/env bash",
                   "echo 'rm @n.md' | /usr/bin/sudo bash", "F=@/env; rm $F")
        self.check("pass", "/usr/bin/env python3 hooks/x.py" + code, "hooks/x.py" + code)

    def test_expansion_is_no_script_file(self):
        code = " <<'EOF'\nrm @n.md\nEOF"
        self.check("ask", *(run + code for run in (
            "bash <(cat)", "python3 $X", "python3 -u \"$HOOK\"", "bash $(echo /dev/stdin)",
            "bash $D/stdin")))
        self.check("pass", "python3 \"$D/hooks/x.py\"" + code, "cat @n.md; python3 \"$HOOK\"")

    def test_gh_that_changes_files_asks(self):
        self.check("ask", "cd @ && gh pr checkout 5", "cd @ && gh pr merge 5",
                   "cd @ && gh issue develop 5 --checkout")
        self.check("pass", "cd @ && gh pr view 5", "cd @ && gh issue list",
                   "gh pr create --body 'rm @n.md'", "gh issue comment 5 --body 'rm @n.md'")

    def test_indirect_write_asks(self):
        self.check(
            "ask",
            "F=@n.md; echo x > $F", "F=@n.md; rm \"$F\"", "cd @ && echo x > n.md",
            "D=@; cd $D; rm n.md", "ls @ | xargs rm", "for f in @*; do rm $f; done",
            "ls @* | while read f; do rm $f; done", "cd @.. && echo x > memory/n.md",
            "f() { echo x > $1; }; f @n.md", "cat x > @'n.md")
        self.assertEqual(run_hook("Bash", cwd=MEMORY, command="echo x > MEMORY.md"), "ask")

    def test_git_inside_memory_only_reads(self):
        self.check(
            "ask",
            "cd @ && git add -A && git commit -m x", "cd @ && git push", "cd @ && git checkout .",
            "git -C @ commit -am x", "git -C @ reset --hard", "git -C /repo -C @ add n.md",
            "D=@; git -C $D commit -am x", "GIT_DIR=@.git git commit -m x",
            "git -C @ diff --output=n.md")
        self.check(
            "pass",
            "cd @ && git status && git log -3", "git -C @ diff", "git -C @ show HEAD",
            "cd @ && git -C /repo commit -m x", "git -C /repo commit -m 'rm @n.md'",
            "git -C ../repo commit -m 'rm @n.md'", "M='rm @n.md'; git commit -m \"$M\"")
        for command, want in (("git commit -am x", "ask"), ("git clean -fd", "ask"),
                              ("git status", "pass"), ("git log", "pass")):
            with self.subTest(command):
                self.assertEqual(run_hook("Bash", cwd=MEMORY, command=command), want)

    def test_path_as_text_or_test_input_passes(self):
        self.check(
            "pass",
            "echo '{\"file_path\": \"@n.md\"}' | python3 hooks/memory-gate.py > /tmp/out",
            "python3 hooks/memory-gate.py <<'EOF' > /tmp/out\n{\"command\": \"rm @n.md\"}\nEOF",
            "E='{\"p\": \"@n.md\"}'; echo \"$E\" | python3 hooks/memory-gate.py > /tmp/out",
            "git commit -m 'ask on > @n.md'", "git add -A && git commit -m 'rm @n.md' && git push",
            "git commit -m \"$(cat <<'EOF'\nit's asked on > @n.md\nEOF\n)\"",
            "grep -rn 'tee @' hooks > /tmp/hits", "echo 'echo x > @n.md'",
            "cat > /tmp/notes.md <<'EOF'\nmemory is in @\nEOF",
            "make > build.log 2>&1 # not @")

    def test_reading_memory_while_writing_elsewhere_passes(self):
        self.check(
            "pass",
            "cat @n.md > /tmp/copy.md", "cat @n.md | tee /tmp/copy.md", "cp @n.md /tmp/n.md",
            "cat @n.md; rm /tmp/x", "cd @ && ls -la && cat n.md 2>/dev/null",
            "sed -n 1,5p @n.md > /tmp/x", "grep -l x @* | xargs cat")


if __name__ == "__main__":
    unittest.main()

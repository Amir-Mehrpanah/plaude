"""Pipe tests for hooks/memory-gate.py: each case runs the hook as Claude Code does."""
import json
import os
import subprocess
import sys
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "memory-gate.py")
MEMORY = "/home/u/.claude/projects/-home-u-proj/memory/"


def run_hook(tool, **tool_input):
    event = {"tool_name": tool, "tool_input": tool_input}
    r = subprocess.run([sys.executable, HOOK], input=json.dumps(event).encode(),
                       stdout=subprocess.PIPE)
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


if __name__ == "__main__":
    unittest.main()

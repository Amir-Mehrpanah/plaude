"""Pipe tests for hooks/orchestrator-no-edits.py: each case runs the hook as Claude Code does."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "orchestrator-no-edits.py")
GATE = os.path.join(os.path.dirname(HOOK), "memory-gate.py")
SUB = {"agent_id": "a123", "agent_type": "workflow-subagent"}


def edit(path="/home/u/x.py", **extra):
    return dict(extra, tool_name="Edit", tool_input={"file_path": path, "old_string": "a", "new_string": "b"})


def bash(command, **extra):
    return dict(extra, tool_name="Bash", tool_input={"command": command})


def web(tool, **extra):
    return dict(extra, tool_name=tool, tool_input={"query": "q", "url": "https://example.com"})


CASES = [
    ("Edit from main", edit(), None, "deny"),
    ("Edit from subagent", edit(**SUB), None, "allow"),
    ("Write from main", {"tool_name": "Write", "tool_input": {"file_path": "/home/u/y", "content": ""}}, None, "deny"),
    ("sed -i from main", bash("sed -i 's/a/b/' f.tex"), None, "deny"),
    ("sed -n -i from main", bash("sed -n -i.bak 's/a/b/p' f.tex"), None, "deny"),
    ("perl -pi from main", bash("perl -pi -e 's/a/b/' f"), None, "deny"),
    ("redirect to file", bash("echo hi > notes.txt"), None, "deny"),
    ("append to file", bash("ls >> out.log"), None, "deny"),
    ("tee to file", bash("echo hi | tee -a f.txt"), None, "deny"),
    ("here-doc into file", bash("cat > f.py <<'EOF'\nx = 1 > 0\nEOF"), None, "deny"),
    ("sed -i from subagent", bash("sed -i 's/a/b/' f", **SUB), None, "allow"),
    ("git commit from main", bash("git add -A && git commit -m 'fix > thing' && git push"), None, "allow"),
    ("redirect to /tmp", bash("python3 run.py > /tmp/out.txt 2>&1"), None, "allow"),
    ("redirect to /dev/null", bash("make >/dev/null 2>&1; echo $?"), None, "allow"),
    ("tee to /tmp", bash("pytest | tee /tmp/log"), None, "allow"),
    ("read-only pipeline", bash("grep -n foo f | awk '$1 > 3' | sed 's/a/b/'"), None, "allow"),
    ("here-doc to a script", bash("python3 - <<'EOF'\nprint(1 > 0)\nEOF"), None, "allow"),
    ("here-string", bash("grep x <<< \"$v\"\necho done"), None, "allow"),
    ("sed then grep -i", bash("sed 's/a/b/' f | grep -i x"), None, "allow"),
    ("systemctl", bash("systemctl --user restart review-desk"), None, "allow"),
    ("desk env var set", edit(), {"CLAUDE_ALLOW_DIRECT_EDITS": "1"}, "allow"),
    ("WebSearch from main", web("WebSearch"), None, "deny"),
    ("WebFetch from main", web("WebFetch"), None, "deny"),
    ("WebSearch from subagent", web("WebSearch", **SUB), None, "allow"),
    ("WebFetch from subagent", web("WebFetch", **SUB), None, "allow"),
    ("WebSearch out of scope", web("WebSearch"), {"CLAUDE_ALLOW_DIRECT_EDITS": "1"}, "allow"),
    ("WebFetch out of scope", web("WebFetch"), {"CLAUDE_ALLOW_DIRECT_EDITS": "1"}, "allow"),
    ("malformed input", "{not json", None, "allow"),
    ("non-object input", "[1, 2]", None, "allow"),
]


class OrchestratorNoEdits(unittest.TestCase):

    def setUp(self):
        self.config = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.config)

    def run_hook(self, payload, env=None, field="permissionDecision", hook=HOOK):
        stdin = payload if isinstance(payload, str) else json.dumps(payload)
        full = {k: v for k, v in os.environ.items() if k != "CLAUDE_ALLOW_DIRECT_EDITS"}
        full["CLAUDE_CONFIG_DIR"] = self.config
        full.update(env or {})
        r = subprocess.run([sys.executable, hook], input=stdin.encode(), stdout=subprocess.PIPE,
                           env=full)
        self.assertEqual(r.returncode, 0)
        if not r.stdout:
            return "allow"
        return json.loads(r.stdout.decode())["hookSpecificOutput"][field]

    def test_cases(self):
        for name, payload, env, want in CASES:
            with self.subTest(name):
                self.assertEqual(self.run_hook(payload, env), want)

    def test_web_refusal_names_the_agent(self):
        for tool in ("WebSearch", "WebFetch"):
            reason = self.run_hook(web(tool), field="permissionDecisionReason")
            self.assertIn("`researcher`", reason)
            self.assertLess(len(reason), 160)

    def test_memory_dir_under_config_dir_passes(self):
        memory = os.path.join(self.config, "projects", "-home-u-proj", "memory", "note.md")
        os.makedirs(os.path.dirname(memory))
        write = {"tool_name": "Write", "tool_input": {"file_path": memory, "content": ""}}
        self.assertEqual(self.run_hook(write), "allow")
        other = os.path.join(self.config, "projects", "-home-u-proj", "x.md")
        write["tool_input"]["file_path"] = other
        self.assertEqual(self.run_hook(write), "deny")

    def test_global_rules_file_is_left_to_the_memory_gate(self):
        def calls(path):
            return ({"tool_name": "Write", "tool_input": {"file_path": path, "content": "- Be brief.\n"}},
                    edit(path))
        config, link = os.path.join(self.config, ".claude"), os.path.join(self.config, "link")
        env = {"HOME": self.config, "CLAUDE_CONFIG_DIR": config}
        os.mkdir(config)
        os.symlink(config, link)
        for folder in (config, "~/.claude", link):
            for call in calls(folder + "/MEMORY.md"):
                with self.subTest(folder, tool=call["tool_name"]):
                    self.assertEqual(self.run_hook(call, env), "allow")
                    self.assertEqual(self.run_hook(call, env, hook=GATE), "ask")
            for name in ("settings.json", "CLAUDE.md", "skills/MEMORY.md"):
                for call in calls(folder + "/" + name):
                    with self.subTest(folder, name=name, tool=call["tool_name"]):
                        self.assertEqual(self.run_hook(call, env), "deny")
        for call in calls("/home/u/proj/MEMORY.md"):
            self.assertEqual(self.run_hook(call, env), "deny")

    def test_bash_write_to_memory_names_the_tool(self):
        # text only, never created; outside /tmp, where the hook allows writes
        memory = "/home/u/.claude/projects/-home-u-proj/memory"
        hint, field = "auto-memory: use Write or Edit", "permissionDecisionReason"
        for command in ("echo x >> @/MEMORY.md", 'echo x > "@/n.md"', "echo x | tee -a @/n.md",
                        "sed -i 's/a/b/' @/n.md", "sed -n -i.bak 's/a/b/p' @/n.md",
                        "perl -i -pe 's/a/b/' @/n.md", "cd @ && echo x > n.md"):
            with self.subTest(command):
                self.assertIn(hint, self.run_hook(bash(command.replace("@", memory)), field=field))
        for command in ("echo x > notes.txt", "cat @/n.md > notes.txt",
                        "sed 's/a/b/' @/n.md > notes.txt"):
            with self.subTest(command):
                self.assertNotIn(hint, self.run_hook(bash(command.replace("@", memory)), field=field))

    def test_autosync_run_edits_its_tree_only(self):
        # the plan autosync run (a main session): file tools inside PLANS_DIR, nothing else
        tree = os.path.join(self.config, "plans", "demo")
        os.makedirs(tree)
        env = {"PLAUDE_AUTOSYNC_CHILD": "1", "PLANS_DIR": tree}
        self.assertEqual(self.run_hook(edit(os.path.join(tree, "01-docs.md")), env), "allow")
        self.assertEqual(self.run_hook(edit(os.path.join(tree, "..", "other", "x.md")), env),
                         "deny")
        self.assertEqual(self.run_hook(edit("/home/u/x.py"), env), "deny")
        self.assertEqual(self.run_hook(bash("echo x > n.md"), env), "deny")
        # the same edit outside an autosync run is the orchestrator's: refused
        self.assertEqual(self.run_hook(edit(os.path.join(tree, "01-docs.md")),
                                       {"PLANS_DIR": tree}), "deny")


if __name__ == "__main__":
    unittest.main()

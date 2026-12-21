"""Tests for hooks/autosync_approver.py, the autosync run's permission handler.

Claude Code holds every file under its config directory as sensitive: no allow rule
approves an edit there, only a person or the --permission-prompt-tool handler. The
handler approves Edit and Write inside the plan tree and nothing else.

The unit tests need nothing. LiveRun drives a real `claude` through autosync.run_planner
on a scratch tree under the real config directory, the case that was refused; it runs
only when PLAUDE_LIVE_CLAUDE_CONFIG names that directory (signed in) and `claude` is on
PATH, because the suite's HOME and config are temp dirs with no sign-in and the run
costs a model call.
"""
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (hermetic environment, stub notifier)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APPROVER = os.path.join(ROOT, "hooks", "autosync_approver.py")
sys.path.insert(0, os.path.join(ROOT, "hooks"))
import autosync  # noqa: E402
import autosync_approver  # noqa: E402


class Decide(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.tree = os.path.join(self.tmp, "plans", "demo")
        os.makedirs(self.tree)

    def allowed(self, tool, path, tree=None):
        verdict = autosync_approver.decide(tree or self.tree, tool, {"file_path": path})
        return verdict["behavior"] == "allow"

    def test_edit_and_write_inside_the_tree_are_approved_unchanged(self):
        path = os.path.join(self.tree, "a.md")
        for tool in ("Edit", "Write"):
            given = {"file_path": path, "old_string": "x", "new_string": "y"}
            self.assertEqual(autosync_approver.decide(self.tree, tool, given),
                             {"behavior": "allow", "updatedInput": given})
        self.assertTrue(self.allowed("Write", os.path.join(self.tree, "sub", "new.md")))

    def test_everything_else_is_refused(self):
        outside = os.path.join(self.tmp, "plans", "other", "a.md")
        self.assertFalse(self.allowed("Edit", outside))
        self.assertFalse(self.allowed("Edit", self.tree))            # the tree itself
        self.assertFalse(self.allowed("Edit", self.tree + "2/a.md"))  # a prefix sibling
        self.assertFalse(self.allowed("Edit", os.path.join(self.tree, "..", "x.md")))
        self.assertFalse(self.allowed("Edit", "plans/demo/a.md"))     # relative
        self.assertFalse(self.allowed("Edit", None))
        for tool in ("Bash", "Read", "NotebookEdit", "MultiEdit", "mcp__plaude_autosync__approve"):
            self.assertFalse(self.allowed(tool, os.path.join(self.tree, "a.md")), tool)
        verdict = autosync_approver.decide(self.tree, "Bash", {"command": "rm -rf /"})
        self.assertEqual(verdict["behavior"], "deny")
        self.assertTrue(verdict["message"])
        self.assertEqual(autosync_approver.decide(self.tree, "Edit", "junk")["behavior"],
                         "deny")

    def test_a_symlink_out_of_the_tree_is_refused(self):
        os.makedirs(os.path.join(self.tmp, "elsewhere"))
        os.symlink(os.path.join(self.tmp, "elsewhere"), os.path.join(self.tree, "link"))
        self.assertFalse(self.allowed("Write", os.path.join(self.tree, "link", "a.md")))

    def test_a_tree_named_through_a_symlink_still_matches(self):
        alias = os.path.join(self.tmp, "alias")
        os.symlink(self.tree, alias)
        self.assertTrue(self.allowed("Edit", os.path.join(self.tree, "a.md"), tree=alias))
        self.assertTrue(self.allowed("Edit", os.path.join(alias, "a.md")))


class Server(unittest.TestCase):
    """The stdio MCP server the run starts, spoken to as Claude Code does."""

    def talk(self, tree, messages):
        lines = "".join(json.dumps(m) + "\n" for m in messages)
        done = subprocess.run([sys.executable, APPROVER, tree], input=lines,
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return [json.loads(line) for line in done.stdout.splitlines()]

    def test_a_nul_path_is_denied_and_the_server_keeps_answering(self):
        tree = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tree, True)

        def call(ident, path):
            return {"jsonrpc": "2.0", "id": ident, "method": "tools/call", "params": {
                "name": "approve", "arguments": {"tool_name": "Edit",
                                                 "input": {"file_path": path}}}}
        bad = os.path.join(tree, "a\x00b.md")
        self.assertEqual(autosync_approver.decide(tree, "Edit", {"file_path": bad})["behavior"],
                         "deny")
        replies = self.talk(tree, [call(1, bad), call(2, os.path.join(tree, "ok.md"))])
        self.assertEqual([r["id"] for r in replies], [1, 2])
        verdicts = [json.loads(r["result"]["content"][0]["text"]) for r in replies]
        self.assertEqual([v["behavior"] for v in verdicts], ["deny", "allow"])

    def test_an_unexpected_failure_gets_an_error_reply_not_a_dead_server(self):
        import io
        out = io.StringIO()
        real = autosync_approver.answer
        calls = []

        def flaky(tree, message):
            calls.append(message)
            if len(calls) == 1:
                raise RuntimeError("boom")
            return real(tree, message)
        autosync_approver.answer = flaky
        try:
            autosync_approver.serve("/tmp", io.StringIO(
                '{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
                '{"jsonrpc":"2.0","id":2,"method":"ping"}\n'), out)
        finally:
            autosync_approver.answer = real
        replies = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertIn("error", replies[0])
        self.assertEqual(replies[1]["result"], {})

    def test_handshake_list_and_verdicts(self):
        tree = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tree, True)
        inside = {"file_path": os.path.join(tree, "a.md"), "content": "x"}

        def call(ident, tool, given):
            return {"jsonrpc": "2.0", "id": ident, "method": "tools/call", "params": {
                "name": "approve", "arguments": {"tool_name": tool, "input": given,
                                                 "tool_use_id": "t"}}}
        replies = self.talk(tree, [
            {"jsonrpc": "2.0", "id": "probe", "method": "server/discover", "params": {}},
            {"jsonrpc": "2.0", "id": 0, "method": "initialize",
             "params": {"protocolVersion": "2025-11-25", "capabilities": {}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            call(2, "Write", inside),
            call(3, "Bash", {"command": "plans sync"}),
            call(4, "Edit", {"file_path": "/etc/passwd"})])
        self.assertEqual([r["id"] for r in replies], ["probe", 0, 1, 2, 3, 4])
        self.assertIn("error", replies[0])
        self.assertEqual(replies[1]["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(replies[1]["result"]["serverInfo"]["name"], "plaude_autosync")
        self.assertEqual([t["name"] for t in replies[2]["result"]["tools"]], ["approve"])
        verdicts = [json.loads(r["result"]["content"][0]["text"]) for r in replies[3:]]
        self.assertEqual(verdicts[0], {"behavior": "allow", "updatedInput": inside})
        self.assertEqual([v["behavior"] for v in verdicts[1:]], ["deny", "deny"])

    def test_the_run_names_this_server_as_its_handler(self):
        tree = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tree, True)
        argv = autosync.command(tree)
        name = argv[argv.index("--permission-prompt-tool") + 1]
        servers = json.loads(argv[argv.index("--mcp-config") + 1])["mcpServers"]
        self.assertEqual(name, "mcp__{}__approve".format(*servers))
        self.assertEqual(servers["plaude_autosync"]["args"][1], tree)
        self.assertTrue(os.path.samefile(servers["plaude_autosync"]["args"][0], APPROVER))
        self.assertNotIn("dontAsk", argv)
        self.assertNotIn("bypassPermissions", argv)


LIVE_CONFIG = os.environ.get("PLAUDE_LIVE_CLAUDE_CONFIG")


@unittest.skipUnless(LIVE_CONFIG and shutil.which("claude"),
                     "live run: set PLAUDE_LIVE_CLAUDE_CONFIG to a signed-in config dir "
                     "and put claude on PATH")
class LiveRun(unittest.TestCase):
    """A real headless planner run edits a node of a tree inside the config directory."""

    def setUp(self):
        config = os.path.realpath(os.path.expanduser(LIVE_CONFIG))
        self.tree = os.path.join(config, "zz-autosync-live-" + secrets.token_hex(3))
        os.makedirs(self.tree)
        self.addCleanup(shutil.rmtree, self.tree, True)
        self.node = os.path.join(self.tree, "zz-live-node.md")
        with open(self.node, "w") as handle:
            handle.write("---\nplan: zz-live-node\nproject: zz-live\nstatus: live\n"
                         "title: Live autosync probe\nnote: waiting for the probe\n---\n")
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        # HOME/.claude is the default: setting CLAUDE_CONFIG_DIR to it would move where
        # claude looks for .claude.json, so it is set only for another directory
        os.environ["HOME"] = os.path.dirname(config)
        if os.path.basename(config) == ".claude":
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = config
        os.environ.pop("PLANS_DIR", None)

    def test_the_planner_edits_a_node_and_is_not_refused(self):
        entries = [{"thread": 1, "label": "live probe", "event": "Stop", "session": "s",
                    "time": "now", "report": "Work on node `zz-live-node` finished: the "
                    "probe ran. Keep its status and set its note to exactly "
                    "`probe ran`."}]
        before = set(os.listdir(autosync.runs_dir())) if os.path.isdir(
            autosync.runs_dir()) else set()
        code = autosync.run_planner(self.tree, entries)
        logs = sorted(set(os.listdir(autosync.runs_dir())) - before)
        with open(os.path.join(autosync.runs_dir(), logs[-1])) as handle:
            output = handle.read()
        with open(self.node) as handle:
            text = handle.read()
        self.assertEqual(code, 0, output)
        self.assertIn("note: probe ran", text, output)
        self.assertNotIn("sensitive file", output)
        self.assertNotIn("is not matched by file permission checks", output)


if __name__ == "__main__":
    unittest.main()

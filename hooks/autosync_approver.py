#!/usr/bin/env python3
"""The plan autosync run's permission handler: approves the planner's file edits inside
its plan tree, refuses everything else.

Why it exists. Claude Code treats every file under its config directory (~/.claude, and
so ~/.claude/plans/<project>) as a sensitive file: an edit there needs approval from a
person or from the session's permission handler (--permission-prompt-tool), and no
allow rule, hook decision or permission mode short of bypassPermissions grants it. The
headless autosync run (hooks/autosync.py) has no person, so without a handler every
Edit and Write on a plan file was refused, while the same run on a tree outside
~/.claude edited freely.

So autosync.py starts the run with this file as its only MCP server and its `approve`
tool as --permission-prompt-tool. Claude Code calls it only for a call that would
otherwise prompt (allow rules and plaude's refusing hooks are judged first). It
approves exactly: Edit or Write whose file_path, symlinks resolved, lies inside TREE.
Every other request is refused with a reason, so the run's permissions stay
allowed_rules(tree) plus the edits the tree itself needs.

    python3 autosync_approver.py TREE    serve MCP on stdin/stdout (what the run starts)

The server speaks newline-delimited JSON-RPC 2.0, the MCP stdio transport, with the
three requests a client sends a tools-only server: initialize, tools/list, tools/call.
"""
import json
import os
import sys

NAME = "plaude_autosync"
TOOL = "approve"
PROMPT_TOOL = "mcp__{}__{}".format(NAME, TOOL)
FILE_TOOLS = ("Edit", "Write")


def inside(tree, path):
    """True when `path`, symlinks resolved, is a file strictly under `tree`."""
    if not isinstance(path, str) or not path or not os.path.isabs(path):
        return False
    root = os.path.realpath(tree)
    return os.path.realpath(path).startswith(root.rstrip(os.sep) + os.sep)


def decide(tree, tool_name, tool_input):
    """The handler's answer for one permission request, as Claude Code reads it."""
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    try:
        if tool_name in FILE_TOOLS and inside(tree, tool_input.get("file_path")):
            return {"behavior": "allow", "updatedInput": tool_input}
        root = os.path.realpath(tree)
    except (ValueError, OSError) as exc:
        return {"behavior": "deny", "message": "plan autosync: the path could not be "
                "resolved ({}); refused.".format(exc)}
    return {"behavior": "deny", "message": "plan autosync: only Edit and Write on files "
            "under {} are approved; {} was not.".format(root, tool_name)}


SCHEMA = {"type": "object", "properties": {
    "tool_name": {"type": "string"}, "input": {"type": "object"},
    "tool_use_id": {"type": "string"}}, "required": ["tool_name", "input"]}


def answer(tree, message):
    """The reply to one JSON-RPC message (None for a notification)."""
    if not isinstance(message, dict) or message.get("id") is None:
        return None
    ident, method = message["id"], message.get("method")
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion") or "2024-11-05",
                  "capabilities": {"tools": {}},
                  "serverInfo": {"name": NAME, "version": "1"}}
    elif method == "tools/list":
        result = {"tools": [{"name": TOOL, "inputSchema": SCHEMA, "description":
                             "plaude autosync permission handler"}]}
    elif method == "tools/call" and params.get("name") == TOOL:
        args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        verdict = decide(tree, args.get("tool_name"), args.get("input"))
        result = {"content": [{"type": "text", "text": json.dumps(verdict)}]}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": ident,
                "error": {"code": -32601, "message": "method not found"}}
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def serve(tree, stdin=sys.stdin, stdout=sys.stdout):
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue
        try:
            reply = answer(tree, message)
        except Exception as exc:  # one bad request must not end the server
            ident = message.get("id") if isinstance(message, dict) else None
            reply = None if ident is None else {
                "jsonrpc": "2.0", "id": ident,
                "error": {"code": -32603, "message": "internal error: {}".format(exc)}}
        if reply is not None:
            stdout.write(json.dumps(reply) + "\n")
            stdout.flush()


def main(argv):
    if len(argv) != 1:
        sys.stderr.write("usage: autosync_approver.py TREE\n")
        return 2
    serve(argv[0])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

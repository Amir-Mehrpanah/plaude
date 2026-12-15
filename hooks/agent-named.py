#!/usr/bin/env python3
"""PreToolUse hook (matcher "Agent|Workflow"): no agent is spawned with a generic name.

Agent: denied when tool_input.subagent_type is missing, empty, "general-purpose" or
"claude" (a missing type defaults to general-purpose). Any other type passes,
"fork" included.
Workflow: denied when the inline script (tool_input.script) or the file at
tool_input.scriptPath sets agentType to 'general-purpose' or 'claude'.
The reason lists the named types in ~/.claude/agents (CLAUDE_CONFIG_DIR honoured).
Any error fails open (exit 0, no output).
"""
import json
import os
import re
import sys

GENERIC = ("general-purpose", "claude")
SCRIPT_GENERIC = re.compile(r"""agentType\s*:\s*(['"`])(general-purpose|claude)\1""")


def named_types():
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    try:
        names = sorted(n[:-3] for n in os.listdir(os.path.join(home, "agents"))
                       if n.endswith(".md"))
    except OSError:
        names = []
    return names


def reason(what):
    names = named_types()
    have = ", ".join(names) if names else "none found in ~/.claude/agents"
    return ("Generic agents are not allowed: {}. Spawn a named role type instead "
            "(available: {}; built-ins Explore and Plan also pass).".format(what, have))


def check(data):
    tool = data.get("tool_name")
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    if tool == "Agent":
        kind = tool_input.get("subagent_type")
        kind = kind.strip() if isinstance(kind, str) else kind
        if not kind:
            return reason("no subagent_type (it defaults to general-purpose)")
        if kind in GENERIC:
            return reason("subagent_type " + repr(kind))
        return None
    if tool == "Workflow":
        script = tool_input.get("script")
        if not isinstance(script, str) or not script:
            path = tool_input.get("scriptPath")
            if not isinstance(path, str) or not path:
                return None
            with open(os.path.expanduser(path), encoding="utf-8") as f:
                script = f.read()
        m = SCRIPT_GENERIC.search(script)
        if m:
            return reason("the workflow script sets agentType " + repr(m.group(2)))
    return None


def main():
    data = json.load(sys.stdin)
    if not isinstance(data, dict):
        return
    why = check(data)
    if why:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": why}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)

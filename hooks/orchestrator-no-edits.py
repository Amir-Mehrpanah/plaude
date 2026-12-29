#!/usr/bin/env python3
"""PreToolUse hook: the orchestrating main session never edits files or uses the web itself.

The main session is the orchestrator (SessionStart loads the role); every file
edit, mechanical ones included, goes to an agent briefed through a workflow.

Who is who: hook input from a subagent (Agent tool or Workflow agent) carries
`agent_id` (and `agent_type`); a call without `agent_id` is the main session.
Subagents always pass. A main session started with CLAUDE_ALLOW_DIRECT_EDITS=1
in its environment (the review desk's `claude -p` sessions) passes too. The plan
autosync run (hooks/autosync.py: PLAUDE_AUTOSYNC_CHILD=1, a `claude -p --agent
planner` main session) passes for Edit/Write/MultiEdit/NotebookEdit on files inside
its PLANS_DIR only; everything else it does is judged like any main session's.

Denied in the main session:
  * Edit, Write, MultiEdit, NotebookEdit -- except files under
    ${CLAUDE_CONFIG_DIR:-~/.claude}/projects/*/memory/ (the memory system
    writes there) and the global MEMORY.md directly in that config dir (the
    user's rules for all projects); hooks/memory-gate.py asks the user about both;
  * Bash commands that write a file directly, by these simple patterns, read
    after quoted strings and here-doc bodies are removed:
      - `sed -i` / `sed --in-place`, `perl -i` (also -pi, -i.bak);
      - redirection `>`, `>>`, `>|`, `N>`, `&>` to a file, except /dev/*,
        /tmp/* and `>&N`;
      - `tee` with a file argument other than /dev/* or /tmp/*.
    A here-doc into a file is caught by its redirection or tee. Everything else
    passes (git, systemctl, scripts, tests, reads); the patterns do not try to
    catch every program that can write a file. The denial of a write aimed at
    auto-memory adds that Write or Edit is the tool for it;
  * WebSearch and WebFetch: an agent does both (agents/researcher.md).
Unparseable input passes (fail open).
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import memorylayout  # noqa: E402
import rules  # noqa: E402

ENV_EXEMPT = "CLAUDE_ALLOW_DIRECT_EDITS"
FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
PROJECTS = os.path.realpath(os.path.join(
    os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude"), "projects"))
REASON = ("The orchestrator never edits files itself, mechanical edits included. "
          "Brief an agent through a workflow to make this edit (a fully specified "
          "edit runs on sonnet); the orchestrator only runs commands.")
WEB_TOOLS = ("WebSearch", "WebFetch")
WEB_REASON = ("The orchestrator uses no WebSearch or WebFetch itself. "
              "Launch a `researcher` agent with the question; it does both.")
MEMORY_HINT = " auto-memory: use Write or Edit"
# a shell write aimed at projects/<project>/memory, or a cd into it
MEMORY_WRITE = re.compile(r"(?:>|\b(?:tee|cd)\s|\b(?:sed|perl)(?:\s[^;&|<>\n]*?)?\s-(?:[a-zA-Z]*i|-in-place))"
                          r"[^;&|<>\n]*?/projects/[^/\s]+/memory(?![\w.-])")

OK_TARGET = re.compile(r"^(/dev/|/tmp/)")
START = r"(?:^|[\s;&|(])"
INPLACE = re.compile(START + r"(?:sed\s+(?:[^\s;&|]+\s+)*?(?:-[a-zA-Z]*i|--in-place)"
                     r"|perl\s+(?:-[^\s;&|]+\s+)*?-[a-zA-Z]*i)")
# a redirection operator and its target: > >> >| N> N>> &> &>>
REDIRECT = re.compile(r"(?:\d|&)?>>?\|?\s*(&?[^\s;&|()<>]*)")
TEE = re.compile(START + r"tee((?:\s+[^\s;&|()<>]+)*)")


def memory_file(path):
    real = os.path.realpath(os.path.expanduser(path))
    if not real.startswith(PROJECTS + os.sep):
        return False
    parts = os.path.relpath(real, PROJECTS).split(os.sep)
    return len(parts) >= 3 and parts[1] == "memory"


def strip(command):
    """Drop here-doc bodies and the contents of quoted strings."""
    out, end = [], None
    for line in command.split("\n"):
        if end is not None:
            if line.strip() == end:
                end = None
            continue
        m = re.search(r"(?<!<)<<-?\s*['\"]?(\w+)['\"]?", line)     # not a <<< here-string
        if m:
            end = m.group(1)
            line = line[:m.start()] + line[m.end():]
        out.append(line)
    return re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "''", "\n".join(out))


def bash_writes(command):
    text = strip(command)
    if INPLACE.search(text):
        return True
    for m in REDIRECT.finditer(text):
        target = m.group(1)
        if not target or target.startswith("&") or text[m.end():m.end() + 1] == "(":
            continue                        # bare >, >&N, >(...) process substitution
        if not OK_TARGET.match(target):
            return True
    for m in TEE.finditer(text):
        files = [a for a in m.group(1).split() if not a.startswith("-")]
        if any(not OK_TARGET.match(f) for f in files):
            return True
    return False


def autosync_tree_file(path):
    """The plan autosync run editing a file inside its own PLANS_DIR."""
    if os.environ.get("PLAUDE_AUTOSYNC_CHILD", "").strip() in ("", "0"):
        return False
    tree = os.environ.get("PLANS_DIR")
    if not tree or not path:
        return False
    tree = os.path.realpath(os.path.expanduser(tree))
    return os.path.realpath(os.path.expanduser(path)).startswith(tree + os.sep)


def decide(event):
    if event.get("agent_id") or os.environ.get(ENV_EXEMPT) == "1":
        return None
    tool, args = event.get("tool_name"), event.get("tool_input") or {}
    if tool in WEB_TOOLS:
        return "deny"
    if tool in FILE_TOOLS:
        path = args.get("file_path") or args.get("notebook_path") or ""
        full = os.path.join(event.get("cwd") or "", os.path.expanduser(path))
        if path and (memory_file(path) or memorylayout.is_global(full)
                     or autosync_tree_file(path)):
            return None
        return "deny"
    if tool == "Bash" and bash_writes(args.get("command") or ""):
        return "deny"
    return None


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    if isinstance(event, dict) and decide(event):
        if event["tool_name"] in WEB_TOOLS:
            json.dump(rules.deny("web", WEB_REASON), sys.stdout)
            return
        reason = REASON
        if event.get("tool_name") == "Bash" and MEMORY_WRITE.search(
                re.sub(r"['\"]", "", event["tool_input"]["command"])):
            reason += MEMORY_HINT
        json.dump(rules.deny("files", reason), sys.stdout)


if __name__ == "__main__":
    main()

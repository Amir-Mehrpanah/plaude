"""Which phrase of the session briefing (planbrief.py) states the rule behind each refusal,
so no agent meets a rule first as a refusal. tests/test_rules_tied.py holds it: every deny
and block of the hooks names an id of RULES, every id is used, and its phrase is in the
briefing. The id never shows in the text the agent reads.

A hook writes its refusal with deny() or block(). A refusal made further down carries its
id there in a tied() text; deny() then takes its `.rules`. The one refusal the shell writes,
for a hook that cannot run, is the tied() text BROKEN of hooktable.py.
"""

RULES = {
    "thread": "Each launch needs a thread declared since the user's last message",
    "agent": "**One agent per thread**, live or ended: continue it with SendMessage",
    "nested": "launch no agents and no workflows",
    "role": "Launch a type the declaration printed, never general-purpose",
    "model": "Set `model`: haiku or sonnet for simple tasks",
    "workflow": "a direct `agent()` call with a literal `agentType`",
    "name": "Run `plaude-thread workflow N <saved name | path | run id> <task-name>`",
    "ending": "A turn that worked on a thread ends it with `plaude-thread N --done`",
    "queue": "It leaves no ready task, nor one on such a thread",
    "files": "You write none, with Edit/Write (except your memory files) or with Bash",
    "web": "You run no WebSearch or WebFetch",
    "memory": "Any other command on it is refused",
    "layout": "A write that breaks this layout is refused",
    "own": "Write only this project's memory",
    "hook": "A refusal that names a broken hook is not a rule",
    "fence": "read and write this project's plan tree only",
    "planner": "**Planner owns the tree**",
}

# The auto-memory rule: planbrief.py prints it to the main session, memory-gate.py to each
# subagent. MEMORY_REASON is the refusal, OTHER_REASON that of a write in another project's.
MEMORY_RULE = (
    "**Auto-memory** (`projects/*/memory/`). Read it with Read, Grep, Glob, or only `cat`, "
    "`ls`, `head`, `tail`, `wc`, `grep`, `jq`, `diff`, `stat`, `cd`. Write it with Edit or "
    "Write, delete with a lone `rm <full file paths>`: the user is asked. "
    "Write only this project's memory; `~/.claude/MEMORY.md` (lines `- <rule>`) is only for a rule "
    "the user says holds for all projects. Any other command on it is refused. A note is `<name>.md` directly there: frontmatter with `name:` (the file "
    "name, `_` as `-`), a one-line `description:` and, under `metadata:`, `type:` user, feedback, "
    "project or reference; then a body. The folder's `MEMORY.md` has only lines `- [Title](file.md) — hook`, "
    "added after their note. A write that breaks this layout is refused.\n")
MEMORY_REASON = (
    "Read auto-memory with Read, Grep, Glob, or only cat, ls, head, tail, wc, grep, jq, diff, "
    "stat, cd.\nWrite it with Edit or Write; delete with a lone `rm <full file paths>`.")
OTHER_REASON = "This memory belongs to another project: change it in a session of that project."


class Tied(str):
    """A refusal's text; `rules` is its id, or several joined by a space."""
    rules = ""


def tied(rule, text):
    out = Tied(text)
    out.rules = rule
    return out


def joined(whys):
    """The tied texts as one, with all their ids; None for none."""
    return tied(" ".join(w.rules for w in whys), " ".join(whys)) if whys else None


def deny(rule, reason):
    """The PreToolUse answer that refuses a call for `rule`."""
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def ask(reason):
    """The PreToolUse answer that lets the user decide."""
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "ask",
                                   "permissionDecisionReason": reason}}


def block(rule, reason):
    """The Stop answer that sends a turn back for `rule`."""
    return {"decision": "block", "reason": reason}

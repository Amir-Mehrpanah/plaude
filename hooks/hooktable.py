"""plaude's hook entries: the one table install.sh writes into settings.json and autosync
gives the planner run (hooks/autosync.py child_settings).

Each row is one group: (event, script relative to the checkout, args, timeout, matcher,
statusMessage, label, closed). The label is how install.sh names the hook in its output.
Every command fails open: a missing script or Python wrapper exits 0 with no output
(python's own exit 2 would read as "block" to Claude Code); only the briefing's says, from
sh, that the wrapper is missing (HOOKS_OFF). The one `closed` row, the thread
check before a launch, does the opposite: a script that is missing or does not exit 0 blocks
the call (exit 2) with one line on stderr. Keep it closed whatever changes in the commands.
"""
import collections
import json
import os
import re

import rules

# The wrapper install.sh writes (FP_WRAPPER in bin/plaude-findpython).
PYTHON = "~/.local/bin/plaude-python"

# The row that tells the user when the wrapper is missing: no Python hook can. Printed by
# sh from single quotes, so no apostrophe.
BRIEF = ("plantree.py", " brief --hook")
HOOKS_OFF = json.dumps({"systemMessage": (
    "plaude: all its hooks are off, the plans fence included: " + PYTHON
    + " is missing or not executable. Run install.sh from the plaude checkout.")})

EDITS = "Edit|Write|NotebookEdit|MultiEdit|Bash"

Hook = collections.namedtuple("Hook", "event script args timeout matcher status label closed",
                              defaults=(False,))

HOOKS = (
    # The planner hook: PreToolUse refuses and holds a guarded tree open; the two Post
    # events release it.
    Hook("PreToolUse", "hooks/planner-owns-plans.py", "", 30, EDITS, None,
         "the planner hook on PreToolUse"),
    Hook("PostToolUse", "hooks/planner-owns-plans.py", "", 30, EDITS, None,
         "the planner hook on PostToolUse"),
    Hook("PostToolUseFailure", "hooks/planner-owns-plans.py", "", 30, EDITS, None,
         "the planner hook on PostToolUseFailure"),
    # A fenced session (PLANS_DIR) and its agents read and write their own project's
    # plans only: file tools and Bash reaching another project's tree are refused.
    Hook("PreToolUse", "hooks/plans-fence.py", "", 10,
         "Read|Grep|Glob|Edit|Write|NotebookEdit|MultiEdit|Bash", None,
         "hook plans-fence.py"),
    # The main session hands every file edit, web search and web fetch to an agent.
    Hook("PreToolUse", "hooks/orchestrator-no-edits.py", "", 10, EDITS + "|WebSearch|WebFetch", None,
         "hook orchestrator-no-edits.py"),
    # Auto-memory (projects/*/memory/): standard reads pass, a file tool or a lone `rm`
    # gets "ask", but is denied in another project's, as is any other command there. So for
    # the config dir's MEMORY.md, the user's rules for all projects. SubagentStart tells each
    # agent so, with those rules; the briefing and notify.py tell the main session.
    Hook("PreToolUse", "hooks/memory-gate.py", "", 10, EDITS, None,
         "hook memory-gate.py"),
    Hook("SubagentStart", "hooks/memory-gate.py", "", 10, None, None,
         "hook memory-gate.py on SubagentStart"),
    # The one place agents are named: Agent and Workflow calls that would run
    # general-purpose (or claude, or no type) are refused; in the main session each launch
    # needs a declared thread, a model and runs as <thread glyph>-<name>, one agent per thread,
    # live or ended; more work there is a Workflow (a SendMessage that would resume an ended
    # agent onto a thread where another one is live or has run is refused too). Its Post events put the launched (or, by
    # SendMessage, resumed) agent on its thread's queue.
    Hook("PreToolUse", "hooks/agent-named.py", "", 10, "Agent|Workflow|SendMessage", None,
         "hook agent-named.py", closed=True),
    Hook("PostToolUse", "hooks/agent-named.py", "", 10, "Agent|Workflow|SendMessage", None,
         "hook agent-named.py on PostToolUse"),
    Hook("PostToolUseFailure", "hooks/agent-named.py", "", 10, "Agent|Workflow|SendMessage", None,
         "hook agent-named.py on PostToolUseFailure"),
    # A stopped agent leaves its thread and the band at once. A row of its own, with an
    # argument (the script ignores it) that tells it from the row above, so install.sh adds
    # it to settings that already have that one.
    Hook("PostToolUse", "hooks/agent-named.py", " stop", 10, "TaskStop", None,
         "hook agent-named.py on TaskStop"),
    # Every agent has a time limit, whatever tool it calls (no matcher).
    Hook("PreToolUse", "hooks/agent-time-limit.py", "", 10, None, None,
         "hook agent-time-limit.py"),
    # Stops what agents leave running (hooks/strays.py): at an agent's end, and at 10
    # minutes of age. SessionStart has every Bash call's shell file itself; PreToolUse and
    # PostToolUse file the call's owner and command.
    Hook("SessionStart", "hooks/strays.py", "", 10, None, None,
         "hook strays.py on SessionStart"),
    Hook("PreToolUse", "hooks/strays.py", "", 10, None, None, "hook strays.py"),
    Hook("PostToolUse", "hooks/strays.py", "", 20, "Bash", None,
         "hook strays.py on PostToolUse"),
    Hook("PostToolUseFailure", "hooks/strays.py", "", 20, "Bash", None,
         "hook strays.py on PostToolUseFailure"),
    Hook("SubagentStop", "hooks/strays.py", "", 20, None, None,
         "hook strays.py on SubagentStop"),
    Hook("Stop", "hooks/strays.py", "", 20, None, None, "hook strays.py on Stop"),
    Hook("UserPromptSubmit", "hooks/strays.py", "", 20, None, None,
         "hook strays.py on UserPromptSubmit"),
    # Desktop notification when a thread's queue empties (Stop; SubagentStop, the
    # earliest signal that a background agent ended) or Claude needs a decision (Notification);
    # `plaude-mute` silences it.
    Hook("Stop", "hooks/notify.py", "", 10, None, None, "hook notify.py on Stop"),
    Hook("SubagentStop", "hooks/notify.py", "", 10, None, None,
         "hook notify.py on SubagentStop"),
    Hook("Notification", "hooks/notify.py", "", 10, None, None,
         "hook notify.py on Notification"),
    # Keywords from /kw found verbatim in a prompt are handed to Claude with their
    # meaning and ref (hooks/kwmatch.py), so the user need not say "this is a keyword".
    Hook("UserPromptSubmit", "hooks/kwmatch.py", "", 10, None, None,
         "hook kwmatch.py on UserPromptSubmit"),
    # One SessionStart hook: the orchestrator role and the relay in every session, and
    # the project's orchestrator briefing in a plaude project's directory (planbrief.py).
    Hook("SessionStart", BRIEF[0], BRIEF[1], 20, None,
         "Loading the plaude briefing", "the orchestrator briefing on SessionStart"),
    # Idle threads (open, empty queue, neither done nor waiting) left from earlier turns
    # are named to Claude as context at the next prompt or session start, never as a Stop
    # block. SessionStart also gives the user's rules for all projects.
    Hook("UserPromptSubmit", "hooks/notify.py", "", 10, None, None,
         "hook notify.py on UserPromptSubmit"),
    Hook("SessionStart", "hooks/notify.py", "", 10, None, None,
         "hook notify.py on SessionStart"),
)


def needle(hook):
    """What recognises the hook in a settings file: the script's name, plus its first
    argument when it has one (`plantree.py brief`)."""
    words = hook.args.split()
    return os.path.basename(hook.script) + (" " + words[0] if words else "")


def old_commands(tools, script, args="", closed=False):
    """Every command an earlier install.sh wrote for `script`, unguarded and fail-open,
    with `tools` as given and with its `~` expanded: install.sh rewrites these. For a
    `closed` row and the briefing the silent wrapper command is an old one too."""
    out = []
    for base in (tools, os.path.expanduser(tools)):
        run = "python3 {}/{}{}".format(base, script, args)
        out += [run, "[ -f {}/{} ] || exit 0; {}".format(base, script, run)]
        if closed or (script, args) == BRIEF:
            out.append(_silent(base, script, args))
    return out


def is_old(command, tools, script, args="", closed=False):
    """Whether `command` is one of old_commands(), whichever Python it names: /usr/bin/python3
    or python3.11 reads as python3."""
    plain = re.sub(r"(^|; )(\S*/)?python(3(\.\d+)?)? ", r"\1python3 ", command or "", count=1)
    return bool({command, plain} & set(old_commands(tools, script, args, closed)))


# What a closed row's command says; the shell fills in $e, the cause.
BROKEN = rules.tied("hook", "plaude's broken hook: $e. Run plaude's install.sh, or remove this "
                            "row from settings.json to uninstall.")


def _silent(tools, script, args, missing="exit 0"):
    """The fail-open command; `missing` is what it does without the wrapper."""
    return ("[ -f {0}/{1} ] || exit 0; [ -x {2} ] || {4}; {2} {0}/{1}{3}"
            .format(tools, script, PYTHON, args, missing))


def command_for(tools, script, args="", closed=False):
    """The command for `script` under `tools`, run by the installed wrapper: fail-open, or
    for a `closed` row blocking when the script cannot answer. It never names the Python
    behind the wrapper, so changing that edits no settings."""
    if closed:
        # the script's own stderr (a traceback) is dropped: the refusal is one line
        return ('if [ ! -f {0}/{1} ]; then e="{0}/{1} is missing"; '
                'elif [ ! -x {2} ]; then e="{2} is missing"; '
                'elif {2} {0}/{1}{3} 2>/dev/null; then exit 0; '
                'else e="{0}/{1} failed (exit $?)"; fi; echo "{4}" >&2; exit 2'
                .format(tools, script, PYTHON, args, BROKEN))
    if (script, args) == BRIEF:
        return _silent(tools, script, args, "{ echo '" + HOOKS_OFF + "'; exit 0; }")
    return _silent(tools, script, args)


def entry(tools, hook):
    """The settings group for one row, as install.sh appends it."""
    item = collections.OrderedDict((("type", "command"),
                                    ("command", command_for(
                                        tools, hook.script, hook.args, hook.closed)),
                                    ("timeout", hook.timeout)))
    if hook.status:
        item["statusMessage"] = hook.status
    group = collections.OrderedDict()
    if hook.matcher:
        group["matcher"] = hook.matcher
    group["hooks"] = [item]
    return group


def settings_hooks(tools):
    """Every row as the `hooks` value of a settings file: {event: [group, ...]}."""
    out = collections.OrderedDict()
    for hook in HOOKS:
        out.setdefault(hook.event, []).append(entry(tools, hook))
    return out


def scripts(tools):
    """The absolute paths of every script the table runs."""
    return sorted({os.path.join(tools, hook.script) for hook in HOOKS})

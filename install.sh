#!/bin/bash
# Put plaude on this machine. Idempotent: run it again after a `git pull` and it
# will say "already linked" to everything it did last time.
#
# There is no packaging format here on purpose -- no pip, no venv, no wheel, no
# distro package. The install is two names on `$PATH`, a few files where
# Claude Code looks for them, and one directory per skill in ~/.claude/skills,
# and every one of those is a *symlink into this checkout*, so `git pull` is the update and nothing can drift from the tracked
# copy. That is the whole of it, and it is why this is a shell script and not a
# build system.
#
# It also merges templates/settings.json (portable preferences) into your
# settings.json, adding only what is missing and never overwriting your values.
#
# What it deliberately does not do:
#
#   * write your shell rc. It says what `$PATH` needs and leaves the file alone.
#   * touch anything host-local -- sessions, tmux state, folds, logs, the trash.
#     Those describe *this* machine and mean nothing on another one; see the list
#     it prints at the end.
#   * remove or replace a skill of yours in ~/.claude/skills: a name plaude does
#     not ship is never looked at, and the claude.ai sync's synced/ is never touched.
#   * write a project's `.claude/settings.json`. The plan-tree SessionStart hook
#     is per project, and lives in the project directory it fences.

set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
TOOLS="${PLAUDE_TOOLS:-$HOME/.claude/tools}"
CONFIG="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
BIN="$HOME/.local/bin"
SETTINGS="$CONFIG/settings.json"
BACKUP_SUFFIX=".before-plaude-install"

# The shims resolve their modules through `$PLAUDE_TOOLS`, defaulting to
# `~/.claude/tools`, so a checkout anywhere else would be installed and then not
# found. Rather than baking this checkout's path into the links -- which makes
# the tool depend on a directory nobody remembers choosing -- say so and stop.
if [ "$HERE" != "$TOOLS" ]; then
    printf 'This checkout is at %s, but plaude looks for its files in %s.\n\n' "$HERE" "$TOOLS" >&2
    printf 'Either clone it there:\n' >&2
    printf '    git clone git@github.com:Amir-Mehrpanah/plaude.git %s\n\n' "$TOOLS" >&2
    printf 'or point plaude at this one, in the same environment you run it from:\n' >&2
    printf '    export PLAUDE_TOOLS=%s\n' "$HERE" >&2
    exit 2
fi

say() { printf '  %-14s %s\n' "$1" "$2"; }

link() {
    # `$2` becomes a symlink to `$1`. An existing symlink already pointing there is
    # left alone; an existing *file* is compared before anything happens to it --
    # identical content is replaced by the link, and anything else is moved aside
    # rather than overwritten, because a file here may be one someone wrote.
    target="$1"
    path="$2"
    if [ -L "$path" ] && [ "$(readlink "$path")" = "$target" ]; then
        say "already" "$path"
        return
    fi
    if [ -e "$path" ] && [ ! -L "$path" ]; then
        if cmp -s "$path" "$target"; then
            rm -f "$path"
        else
            mv -f "$path" "$path$BACKUP_SUFFIX" || return 1
            say "kept a copy" "$path$BACKUP_SUFFIX"
        fi
    fi
    ln -sfn "$target" "$path" && say "linked" "$path"
}

# Any python3 will do for one JSON edit -- this is not the question of which
# interpreter plaude runs under, which the shim answers per exec and `plans
# doctor` reports. Keeping the two apart is the point: an installer that picked
# the interpreter would be a second policy to keep in step with the first.
PY=""
for candidate in $(type -a -P python3 2>/dev/null) /usr/bin/python3; do
    if [ -x "$candidate" ]; then
        PY="$candidate"
        break
    fi
done
if [ -z "$PY" ]; then
    printf 'No python3 found, and plaude is a python program.\n' >&2
    exit 2
fi

printf 'plaude -> %s\n\n' "$TOOLS"

mkdir -p "$BIN" "$CONFIG/agents" "$CONFIG/plans" "$CONFIG/workflows" || exit 1

link "$TOOLS/bin/plaude-shim"      "$BIN/plaude"           || exit 1
link "$TOOLS/bin/plaude-shim"      "$BIN/plans"            || exit 1
# The landing scripts worktree agents use; plain sh, so linked directly.
link "$TOOLS/bin/plaude-land"      "$BIN/plaude-land"      || exit 1
link "$TOOLS/bin/plaude-ff"        "$BIN/plaude-ff"        || exit 1
link "$TOOLS/bin/plaude-mute"      "$BIN/plaude-mute"      || exit 1
# The main session declares each turn's thread for the done sound (hooks/threads.py).
link "$TOOLS/bin/plaude-thread"    "$BIN/plaude-thread"    || exit 1
# Not optional and it fails silently: every seed string tells the session to use
# the planner agent, and the agent-named hook refuses generic agents, so the named
# role agents (implementer, verifier, auditor) must exist too. Every agents/*.md.
for agent in "$TOOLS"/agents/*.md; do
    link "$agent" "$CONFIG/agents/$(basename "$agent")" || exit 1
done
# The contract `STATUS_LINE_RE` and friends parse, and the writer of the
# per-session JSON that plaude prefers over scraping a pane.
link "$TOOLS/statusline-command.sh" "$CONFIG/statusline-command.sh" || exit 1
# Claude Code finds a saved workflow by name in ~/.claude/workflows/ when the project has
# none of its own (measured); one shared script serves every project.
link "$TOOLS/workflows/plaude-step-loop.js" "$CONFIG/workflows/plaude-step-loop.js" || exit 1
link "$TOOLS/workflows/plaude-round.js"     "$CONFIG/workflows/plaude-round.js"     || exit 1
# ~/.tmux-plaude.conf is the user's, and plaude's settings are not: the file
# `source-file`s this checkout's plaude.tmux.conf, so a `git pull` is the update,
# and whatever the user writes after that line overrides it (a later set-option or
# bind-key wins). An older install copied the whole default here once, and never
# updated it -- every later fix to the defaults missed that file. Such a copy is
# migrated: backed up with a timestamp, and rewritten to the source line plus only
# the lines that are no version of plaude's default (the user's own). A line that
# is a known default with its `-a` (append) flag dropped counts as a default too:
# that is the hand fix for the old appending status-right. Rerunning finds the
# source line and leaves the file alone.
"$PY" - "$HOME/.tmux-plaude.conf" "$TOOLS" <<'PYEOF'
import os
import re
import subprocess
import sys
import time

path, tools = sys.argv[1:3]
shipped = os.path.join(tools, "plaude.tmux.conf")
source = 'source-file -q "{}"'.format(shipped)
HEADER = """\
# Your plaude tmux settings. The next line loads plaude's own bindings and options
# from the checkout, so a `git pull` keeps them current -- do not copy them here.
# Anything you add after it overrides plaude's: a later set-option or bind-key wins.
# Plaude re-reads this file on every start, so an appending option (`set -a`,
# `set-hook -a`) added here grows on each start; set options whole.
"""
SOURCE_RE = re.compile(r"^\s*source-file\b.*plaude\.tmux\.conf")


def say(verb, what):
    print("  {:<14} {}".format(verb, what))


def normal(line):
    line = line.strip()
    # `set-option -ag x` and `set-option -g x` are the same default, appended or not.
    return re.sub(r"^(set-option|set)\s+-(\w*)a(\w*)\b", r"\1 -\2\3", line)


def defaults():
    """Every line any version of plaude.tmux.conf ever shipped."""
    texts = []
    try:
        revs = subprocess.run(["git", "-C", tools, "log", "--format=%H", "--", "plaude.tmux.conf"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              universal_newlines=True).stdout.split()
        for rev in revs:
            texts.append(subprocess.run(["git", "-C", tools, "show", rev + ":plaude.tmux.conf"],
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        universal_newlines=True).stdout)
    except OSError:
        pass
    with open(shipped, encoding="utf-8") as handle:
        texts.append(handle.read())
    return {normal(line) for text in texts for line in text.splitlines()}


def write(text):
    temp = path + ".plaude-install.tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(temp, path)


if not os.path.lexists(path):
    write(HEADER + source + "\n")
    say("wrote", path + " (sources " + shipped + ")")
    raise SystemExit(0)
with open(path, encoding="utf-8") as handle:
    old = handle.read()
lines = old.splitlines()
if any(SOURCE_RE.match(line) for line in lines):
    if source in lines:
        say("already", path)
        raise SystemExit(0)
    # The checkout moved: repoint the source line, keep everything else.
    write("".join((source if SOURCE_RE.match(line) else line) + "\n" for line in lines))
    say("repointed", path + " at " + shipped)
    raise SystemExit(0)
backup = path + ".before-plaude-" + time.strftime("%Y%m%d-%H%M%S")
with open(backup, "w", encoding="utf-8") as handle:
    handle.write(old)
known = defaults()
mine = [line for line in lines if line.strip() and normal(line) not in known]
text = HEADER + source + "\n"
if mine:
    text += "\n" + "\n".join(mine) + "\n"
write(text)
say("kept a copy", backup)
say("migrated", path + " (sources " + shipped + "; kept " + str(len(mine)) + " line(s) of yours)")
PYEOF

# Skills: one symlink per skill, ~/.claude/skills/<name> -> skills/<name>, so an edit
# made through either path lands in this checkout. Claude Code's claude.ai sync owns
# only skills/synced/, skills/.trash/ and skills/.staging/, and never a top-level
# name, so neither can overwrite the other. A name plaude does not ship is never
# looked at. A real directory of the same name is replaced only when its content
# equals the checkout's (moved to skills.before-plaude-install/); one that differs,
# or a link pointing elsewhere, is left in place and reported. A dangling link into
# skills/ (a skill this checkout no longer ships) is removed.
SKILLS="$CONFIG/skills"
SKILLS_ASIDE="$SKILLS$BACKUP_SUFFIX"
mkdir -p "$SKILLS" || exit 1
for src in "$TOOLS"/skills/*/; do
    src="${src%/}"
    name="$(basename "$src")"
    [ -f "$src/SKILL.md" ] || continue
    case "$name" in synced) continue ;; esac
    path="$SKILLS/$name"
    if [ -L "$path" ]; then
        if [ "$(readlink "$path")" = "$src" ]; then
            say "already" "$path"
            continue
        fi
        if [ -e "$path" ]; then
            say "kept" "$path -> $(readlink "$path"), not linked: remove it and rerun to use plaude's"
            continue
        fi
        rm -f "$path"
    elif [ -e "$path" ]; then
        if [ -d "$path" ] && diff -rq -x __pycache__ -x '*.pyc' -x node_modules "$path" "$src" >/dev/null 2>&1; then
            aside="$SKILLS_ASIDE/$name"
            [ -e "$aside" ] && aside="$aside.$$"
            mkdir -p "$SKILLS_ASIDE" && mv "$path" "$aside" || exit 1
            say "kept a copy" "$aside"
        else
            say "kept" "$path differs from $src, not linked: compare, remove it and rerun"
            continue
        fi
    fi
    ln -s "$src" "$path" && say "linked" "$path"
done
for path in "$SKILLS"/*; do
    [ -L "$path" ] && [ ! -e "$path" ] || continue
    case "$(readlink "$path")" in
        "$TOOLS/skills/"*) rm -f "$path" && say "removed" "$path (no longer shipped)" ;;
    esac
done

# The live checkout guard. Claude Code runs this checkout's hooks, plantree.py and
# skills, so a git operation that rewrites the working tree non-atomically -- a
# rebase or merge stopping on a conflict, a checkout of another branch, a bisect --
# breaks every session while it lasts. Those belong in a worktree; this checkout only
# fast-forwards. Installed only when this is the live checkout ($CONFIG/tools) and
# git's main worktree: a pre-rebase hook that refuses (git rebase, git pull
# --rebase), merge.ff=only and pull.ff=only for this worktree alone (an includeIf on
# its git dir, so linked worktrees can still merge), and a post-checkout hook that
# warns when a branch checkout or bisect leaves it off main (git has no hook before
# a checkout). A hook file of the same name that is not plaude's is left alone.
LIVE="$(cd "$CONFIG/tools" 2>/dev/null && pwd -P)"
GIT_DIR_HERE="$(cd "$TOOLS" && cd "$(git rev-parse --git-dir 2>/dev/null)" 2>/dev/null && pwd -P)"
GIT_COMMON="$(cd "$TOOLS" && cd "$(git rev-parse --git-common-dir 2>/dev/null)" 2>/dev/null && pwd -P)"
if [ -n "$GIT_DIR_HERE" ] && [ "$GIT_DIR_HERE" = "$GIT_COMMON" ] \
        && [ "$(cd "$TOOLS" && pwd -P)" = "$LIVE" ]; then
    GIT_HOOKS="$(cd "$TOOLS" && git rev-parse --git-path hooks)"
    case "$GIT_HOOKS" in /*) ;; *) GIT_HOOKS="$TOOLS/$GIT_HOOKS" ;; esac
    mkdir -p "$GIT_HOOKS" || exit 1
    for name in pre-rebase post-checkout; do
        dst="$GIT_HOOKS/$name"
        if [ -e "$dst" ] && ! grep -q 'plaude live-checkout guard' "$dst"; then
            say "kept" "$dst is not plaude's guard, not replaced: merge githooks/$name into it"
        elif cmp -s "$TOOLS/githooks/$name" "$dst"; then
            say "already" "$dst"
        else
            cp "$TOOLS/githooks/$name" "$dst" && chmod +x "$dst" && say "installed" "$dst"
        fi
    done
    FF_CONF="$GIT_DIR_HERE/plaude-live-checkout.config"
    git config -f "$FF_CONF" merge.ff only && git config -f "$FF_CONF" pull.ff only || exit 1
    FF_KEY="includeIf.gitdir:$GIT_DIR_HERE.path"
    if [ "$(git -C "$TOOLS" config --local --get "$FF_KEY")" = "$FF_CONF" ]; then
        say "already" "merge.ff=only in $TOOLS"
    else
        git -C "$TOOLS" config --local "$FF_KEY" "$FF_CONF" && say "set" "merge.ff=only, pull.ff=only in $TOOLS (main worktree only)"
    fi
fi

# These entries, each only if it is not already what it should be: `statusLine`;
# the planner hook on PreToolUse, PostToolUse and PostToolUseFailure -- the guard
# that keeps plan-tree edits with the planner agent and holds a locked tree open
# for its writes; a UserPromptSubmit hook that hands Claude any /kw keyword found
# in a prompt; a second PreToolUse hook that keeps file edits out of the main
# (orchestrating) session, so they go to agents; one SessionStart hook, `plans
# brief --hook`, that loads the orchestrator role and the relay into every session
# and, in a plaude project's directory, the project's orchestrator briefing; and the
# `permissions.allow` rules `Bash(plaude-land:*)` and
# `Bash(plaude-ff:*)`, `Bash(plaude-thread:*)` (the per-turn thread declaration) (plus `Workflow(plaude-step-loop)`, the one saved workflow plaude seeds, documented at code.claude.com/docs/en/workflows.md), appended after whatever the user already allows. Everything else in this file is the user's -- model, permissions,
# autoMode, their own hooks -- and a rewrite that "helpfully" normalised any of it
# would be a bug that ate settings. Each hook is recognised by its script's name,
# so an entry the user has since edited (another interpreter, a timeout) is left
# as they wrote it rather than duplicated. One exception: plaude's earlier
# SessionStart hook (orchestrator-session-start.sh, or an inline copy that runs
# `relay.py resolve orchestrator`) is replaced by the briefing, which now does its
# job, so the role is not loaded twice. Every hook command fails open: a missing
# script file exits 0 with no output (python's own exit 2 would read as "block"),
# and plaude's earlier unguarded entries are rewritten to that form.
STATUSLINE_PATH="$CONFIG/statusline-command.sh"
case "$STATUSLINE_PATH" in
    "$HOME"/*) STATUSLINE_PATH="~${STATUSLINE_PATH#$HOME}" ;;
esac
TOOLS_SHOWN="$TOOLS"
case "$TOOLS_SHOWN" in
    "$HOME"/*) TOOLS_SHOWN="~${TOOLS_SHOWN#$HOME}" ;;
esac
"$PY" - "$SETTINGS" "bash $STATUSLINE_PATH" "$BACKUP_SUFFIX" "$TOOLS_SHOWN" "$HERE/templates/settings.json" <<'PYEOF'
import collections
import json
import os
import shutil
import sys

path, statusline, suffix, tools, template_path = sys.argv[1:6]
try:
    with open(path, encoding="utf-8") as handle:
        settings = json.load(handle, object_pairs_hook=collections.OrderedDict)
except (IOError, OSError):
    settings = collections.OrderedDict()
except ValueError as exc:
    sys.stderr.write("  settings.json is not valid JSON, left alone: {}\n".format(exc))
    raise SystemExit(0)


def say(verb, what):
    print("  {:<14} {}".format(verb, what + " in " + path))


changed = False
want = collections.OrderedDict((("type", "command"), ("command", statusline)))
if settings.get("statusLine") == want:
    say("already", "statusLine")
else:
    settings["statusLine"] = want
    say("set", "statusLine")
    changed = True

hooks = settings.setdefault("hooks", collections.OrderedDict())


def plain_for(script, args=""):
    return "python3 {}/{}{}".format(tools, script, args)


def command_for(script, args=""):
    # Fail open: a hook whose file is missing (a checkout mid-rebase, a moved
    # checkout) exits 0 with no output instead of python's exit 2, which Claude Code
    # reads as "block" -- every tool call in every session would be refused.
    return "[ -f {0}/{1} ] || exit 0; python3 {0}/{1}{2}".format(tools, script, args)


def guard(event, script, args=""):
    """Rewrite plaude's own unguarded entry for `script` to the fail-open form; an
    entry the user edited (any other command) is left as written."""
    global changed
    for entry in entries(event, os.path.basename(script)):
        if entry.get("command") == plain_for(script, args):
            entry["command"] = command_for(script, args)
            say("guarded", "hook " + os.path.basename(script) + " on " + event
                + " (a missing file exits 0)")
            changed = True


def entries(event, needle):
    return [entry for group in hooks.get(event, []) for entry in group.get("hooks", [])
            if needle in (entry.get("command") or "")]


def append(event, command, timeout, matcher=None, status=None):
    entry = collections.OrderedDict((("type", "command"), ("command", command),
                                     ("timeout", timeout)))
    if status:
        entry["statusMessage"] = status
    group = collections.OrderedDict()
    if matcher:
        group["matcher"] = matcher
    group["hooks"] = [entry]
    hooks.setdefault(event, []).append(group)


EDITS = "Edit|Write|NotebookEdit|MultiEdit|Bash"

# The planner hook: PreToolUse refuses and holds a guarded tree open; the two Post
# events release it.
planner = "hooks/planner-owns-plans.py"
for event in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
    guard(event, planner)
    ours = entries(event, os.path.basename(planner))
    if ours and any(entry.get("timeout") == 10 for entry in ours):
        # 10 was this script's own old default: a shared tree's pull needs longer
        for entry in ours:
            if entry.get("timeout") == 10:
                entry["timeout"] = 30
        say("raised", "the planner hook's timeout to 30s on " + event)
        changed = True
    elif ours:
        say("already", "the planner hook on " + event)
    else:
        append(event, command_for(planner), 30, EDITS)
        say("added", "the planner hook on " + event)
        changed = True

# A fenced session (PLANS_DIR) and its agents read and write their own project's
# plans only: file tools and Bash reaching another project's tree are refused.
fence_hook = "hooks/plans-fence.py"
guard("PreToolUse", fence_hook)
if entries("PreToolUse", os.path.basename(fence_hook)):
    say("already", "hook plans-fence.py")
else:
    append("PreToolUse", command_for(fence_hook), 10,
           "Read|Grep|Glob|Edit|Write|NotebookEdit|MultiEdit|Bash")
    say("added", "hook plans-fence.py")
    changed = True

# The main session hands every file edit to an agent.
no_edits = "hooks/orchestrator-no-edits.py"
guard("PreToolUse", no_edits)
if entries("PreToolUse", os.path.basename(no_edits)):
    say("already", "hook orchestrator-no-edits.py")
else:
    append("PreToolUse", command_for(no_edits), 10, EDITS)
    say("added", "hook orchestrator-no-edits.py")
    changed = True

# No agent is spawned with a generic name: Agent and Workflow calls that would run
# general-purpose (or claude, or no type) are refused.
named = "hooks/agent-named.py"
guard("PreToolUse", named)
if entries("PreToolUse", os.path.basename(named)):
    say("already", "hook agent-named.py")
else:
    append("PreToolUse", command_for(named), 10, "Agent|Workflow")
    say("added", "hook agent-named.py")
    changed = True

# Every agent has a time limit, whatever tool it calls (no matcher).
limit = "hooks/agent-time-limit.py"
guard("PreToolUse", limit)
if entries("PreToolUse", os.path.basename(limit)):
    say("already", "hook agent-time-limit.py")
else:
    append("PreToolUse", command_for(limit), 10)
    say("added", "hook agent-time-limit.py")
    changed = True

# Desktop notification when a thread finishes (Stop; SubagentStop, the earliest signal
# that a background agent ended) or Claude needs a decision (Notification);
# `plaude-mute` silences it.
notify = "hooks/notify.py"
for event in ("Stop", "SubagentStop", "Notification"):
    guard(event, notify)
    if entries(event, os.path.basename(notify)):
        say("already", "hook notify.py on " + event)
    else:
        append(event, command_for(notify), 10)
        say("added", "hook notify.py on " + event)
        changed = True

# Keywords from /kw found verbatim in a prompt are handed to Claude with their
# meaning and ref (hooks/kwmatch.py), so the user need not say "this is a keyword".
kwmatch = "hooks/kwmatch.py"
guard("UserPromptSubmit", kwmatch)
if entries("UserPromptSubmit", os.path.basename(kwmatch)):
    say("already", "hook kwmatch.py on UserPromptSubmit")
else:
    append("UserPromptSubmit", command_for(kwmatch), 10)
    say("added", "hook kwmatch.py on UserPromptSubmit")
    changed = True

# One SessionStart hook: the orchestrator role and the relay in every session, and the
# project's orchestrator briefing in a plaude project's directory (planbrief.py).
# plaude's earlier SessionStart hook loaded only the role; the briefing replaces it.
starts = hooks.setdefault("SessionStart", [])
for group in list(starts):
    kept = [entry for entry in group.get("hooks", [])
            if not any(old in (entry.get("command") or "") for old in
                       ("orchestrator-session-start.sh", "relay.py resolve orchestrator"))]
    if len(kept) != len(group.get("hooks", [])):
        say("removed", "the old orchestrator SessionStart hook (the briefing loads the role)")
        changed = True
        if kept:
            group["hooks"] = kept
        else:
            starts.remove(group)
guard("SessionStart", "plantree.py", " brief --hook")
if entries("SessionStart", "plantree.py brief"):
    say("already", "the orchestrator briefing on SessionStart")
else:
    append("SessionStart", command_for("plantree.py") + " brief --hook", 20,
           status="Loading the plaude briefing")
    say("added", "the orchestrator briefing on SessionStart")
    changed = True

allow = settings.setdefault("permissions", collections.OrderedDict()).setdefault("allow", [])
for rule in ("Bash(plaude-land:*)", "Bash(plaude-ff:*)", "Workflow(plaude-step-loop)",
             "Bash(plaude-thread:*)"):
    if rule in allow:
        say("already", "allow " + rule)
    else:
        allow.append(rule)
        say("added", "allow " + rule)
        changed = True

# Portable preferences from templates/settings.json: add what is missing, keep the user's.
try:
    with open(template_path, encoding="utf-8") as handle:
        template = json.load(handle, object_pairs_hook=collections.OrderedDict)
except (IOError, OSError, ValueError):
    template = collections.OrderedDict()
for key, value in template.items():
    if key == "permissions":
        continue
    if key not in settings:
        settings[key] = value
        say("added", key)
        changed = True
    elif isinstance(value, dict) and isinstance(settings[key], dict):
        for name, item in value.items():
            if name in settings[key]:
                say("already", key + "." + name)
            else:
                settings[key][name] = item
                say("added", key + "." + name)
                changed = True
    else:
        say("already", key)
deny = settings.setdefault("permissions", collections.OrderedDict()).setdefault("deny", [])
for rule in template.get("permissions", {}).get("deny", []):
    if rule in deny:
        say("already", "deny " + rule)
    else:
        deny.append(rule)
        say("added", "deny " + rule)
        changed = True

if not changed:
    raise SystemExit(0)
if os.path.exists(path) and not os.path.exists(path + suffix):
    shutil.copy2(path, path + suffix)
    print("  {:<14} {}".format("kept a copy", path + suffix))
temp = path + ".plaude-install.tmp"
with open(temp, "w", encoding="utf-8") as handle:
    json.dump(settings, handle, indent=2, ensure_ascii=False)
    handle.write("\n")
os.replace(temp, path)
PYEOF

printf '\nNot touched, and never copied between machines -- each of these describes\n'
printf 'this host and is created fresh as it is needed:\n'
say "sessions" "$CONFIG/sessions/<pid>.json"
say "statusline" "$CONFIG/statusline/<session id>.json"
say "tree state" "<plans dir>/.plaude/ -- folds, queue, log, step-out markers"
say "trash" "<plans dir>/.trash/"
say "tmux" "the plan-<id> sessions, and the per-tree server they live on"

case ":$PATH:" in
    *":$BIN:"*) ;;
    *)
        printf '\n%s is not on your $PATH, so `plaude` and `plans` will not be found.\n' "$BIN"
        printf 'Add this to your shell rc yourself -- this script does not edit it:\n'
        printf '    export PATH="%s:$PATH"\n' "$BIN"
        ;;
esac

printf '\nA project directory carries its own .claude/settings.json to fence a session\n'
printf 'to one project tree; this installer does not write one. See the copy in\n'
printf '%s/.claude/settings.json.\n\n' "$TOOLS"

# PLAUDE_INSTALL_NO_DOCTOR=1 skips the closing check (the test suite runs install.sh many times).
[ "${PLAUDE_INSTALL_NO_DOCTOR:-}" = 1 ] && exit 0
exec "$PY" "$TOOLS/plantree.py" doctor

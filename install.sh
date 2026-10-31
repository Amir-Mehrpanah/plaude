#!/bin/bash
# Put plaude on this machine. Idempotent: run it again after a `git pull` and it
# will say "already linked" to everything it did last time.
#
# There is no packaging format here on purpose -- no pip, no venv, no wheel, no
# distro package. The install is two names on `$PATH` and three files where
# Claude Code looks for them, and every one of those is a *symlink into this
# checkout*, so `git pull` is the update and nothing can drift from the tracked
# copy. That is the whole of it, and it is why this is a shell script and not a
# build system.
#
# What it deliberately does not do:
#
#   * write your shell rc. It says what `$PATH` needs and leaves the file alone.
#   * touch anything host-local -- sessions, tmux state, folds, logs, the trash.
#     Those describe *this* machine and mean nothing on another one; see the list
#     it prints at the end.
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
# Not optional and it fails silently: every seed string tells the session to use
# the planner agent, and without this file they name one that is not there.
link "$TOOLS/agents/planner.md"    "$CONFIG/agents/planner.md" || exit 1
# The contract `STATUS_LINE_RE` and friends parse, and the writer of the
# per-session JSON that plaude prefers over scraping a pane.
link "$TOOLS/statusline-command.sh" "$CONFIG/statusline-command.sh" || exit 1
# Claude Code finds a saved workflow by name in ~/.claude/workflows/ when the project has
# none of its own (measured); one shared script serves every project.
link "$TOOLS/workflows/plaude-step-loop.js" "$CONFIG/workflows/plaude-step-loop.js" || exit 1
link "$TOOLS/workflows/plaude-round.js"     "$CONFIG/workflows/plaude-round.js"     || exit 1
# A copy, not a link: it is the user's to edit, and a `git pull` must not undo
# their bindings. So an existing one is never replaced.
if [ -e "$HOME/.tmux-plaude.conf" ]; then
    say "already" "$HOME/.tmux-plaude.conf"
else
    cp "$TOOLS/plaude.tmux.conf" "$HOME/.tmux-plaude.conf" && say "copied" "$HOME/.tmux-plaude.conf"
fi

# Four entries, each only if it is not already what it should be: `statusLine`,
# one hook on PreToolUse, PostToolUse and PostToolUseFailure -- the guard that keeps
# plan-tree edits with the planner agent -- and the two `permissions.allow` rules `Bash(plaude-land:*)` and
# `Bash(plaude-ff:*)` (plus `Workflow(plaude-step-loop)`, the one saved workflow plaude seeds, documented at code.claude.com/docs/en/workflows.md), appended after whatever the user already allows. Everything else in this file is the user's -- model, permissions,
# autoMode, their own hooks -- and a rewrite that "helpfully" normalised any of it
# would be a bug that ate settings. The hook is recognised by its script's name,
# so an entry the user has since edited (another interpreter, a timeout) is left
# as they wrote it rather than duplicated.
STATUSLINE_PATH="$CONFIG/statusline-command.sh"
case "$STATUSLINE_PATH" in
    "$HOME"/*) STATUSLINE_PATH="~${STATUSLINE_PATH#$HOME}" ;;
esac
HOOK_PATH="$TOOLS/hooks/planner-owns-plans.py"
case "$HOOK_PATH" in
    "$HOME"/*) HOOK_PATH="~${HOOK_PATH#$HOME}" ;;
esac
"$PY" - "$SETTINGS" "bash $STATUSLINE_PATH" "python3 $HOOK_PATH" "$BACKUP_SUFFIX" <<'PYEOF'
import collections
import json
import os
import shutil
import sys

path, statusline, hook, suffix = sys.argv[1:5]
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

script = os.path.basename(hook.split()[-1])
# PreToolUse refuses and holds a guarded tree open; the two Post events release it
for event in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
    groups = settings.setdefault("hooks", collections.OrderedDict()).setdefault(event, [])
    ours = [entry for group in groups for entry in group.get("hooks", [])
            if script in (entry.get("command") or "")]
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
        groups.append(collections.OrderedDict((
            ("matcher", "Edit|Write|NotebookEdit|MultiEdit|Bash"),
            ("hooks", [collections.OrderedDict((("type", "command"), ("command", hook),
                                                ("timeout", 30)))]))))
        say("added", "the planner hook on " + event)
        changed = True

# The orchestrator briefing: every session that starts in a plaude project's directory
# is told how plaude works there (planbrief.py); elsewhere it prints nothing.
brief = hook.rsplit("/hooks/", 1)[0] + "/plantree.py brief --hook"
starts = settings["hooks"].setdefault("SessionStart", [])
if any("plantree.py brief" in (entry.get("command") or "")
       for group in starts for entry in group.get("hooks", [])):
    say("already", "the orchestrator briefing on SessionStart")
else:
    starts.append(collections.OrderedDict((
        ("hooks", [collections.OrderedDict((("type", "command"), ("command", brief),
                                            ("timeout", 20),
                                            ("statusMessage", "Loading the plaude briefing")))]),)))
    say("added", "the orchestrator briefing on SessionStart")
    changed = True

allow = settings.setdefault("permissions", collections.OrderedDict()).setdefault("allow", [])
for rule in ("Bash(plaude-land:*)", "Bash(plaude-ff:*)", "Workflow(plaude-step-loop)"):
    if rule in allow:
        say("already", "allow " + rule)
    else:
        allow.append(rule)
        say("added", "allow " + rule)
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

exec "$PY" "$TOOLS/plantree.py" doctor

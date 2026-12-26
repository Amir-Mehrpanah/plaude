#!/bin/bash
# Put plaude on this machine. Idempotent: run it again after a `git pull` and it
# will say "already linked" to everything it did last time.
#
# There is no packaging format here on purpose -- no pip, no venv, no wheel, no
# distro package. The install is a few names on `$PATH`, a few files where
# Claude Code looks for them, and one directory per skill in ~/.claude/skills,
# and every one of those is a *symlink into this checkout*, so `git pull` is the update and nothing can drift from the tracked
# copy (~/.local/bin/plaude-python and plaude-tmux, which name this machine's Python and tmux, are written). That is the whole of it, and it is why this is a shell script and not a
# build system.
#
# It also offers the denied tools and the preferences of templates/settings.json, one
# question each: --with-denies and --with-preferences answer yes. Only what is missing is
# added, your values are never overwritten, and the answers are kept in plaude-offered.json.
# A statusLine that is not plaude's is replaced only on a yes or --with-statusline.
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

for flag in "$@"; do
    case "$flag" in
        --with-denies|--with-preferences|--with-statusline) ;;
        *) printf 'usage: install.sh [--with-denies] [--with-preferences] [--with-statusline]\n' >&2; exit 2 ;;
    esac
done
FLAGS="$*"
# Every question is asked on a terminal only.
if [ -t 0 ]; then ASK=1; else ASK=0; exec </dev/null; fi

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

# Move a file out of the way; an earlier copy is never overwritten.
aside() {
    copy="$1$BACKUP_SUFFIX"
    number=1
    while [ -e "$copy" ] || [ -L "$copy" ]; do
        number=$((number + 1))
        copy="$1$BACKUP_SUFFIX-$number"
    done
    mv "$1" "$copy" && say "kept a copy" "$copy"
}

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
            aside "$path" || return 1
        fi
    fi
    ln -sfn "$target" "$path" && say "linked" "$path"
}

# One Python for plaude, 3.10 or newer: chosen here, before anything is written, and
# named in the plaude-python wrapper every command runs through. The search is
# bin/plaude-findpython's. On a terminal a menu asks, and Enter keeps the saved choice;
# without one nothing is asked. $PLAUDE_PYTHON answers for both.
. "$HERE/bin/plaude-findpython" || exit 2

PROBE="import sys
v = sys.version_info
try:
    import curses
    c = 1
except Exception:
    c = 0
print('%d.%d.%d %d %d' % (tuple(v[:3]) + (c, v[:2] >= $FP_FLOOR)))"

# The seconds a Python may take to answer: a cold one on a network disk needs a few.
LIMIT=10

# limited COMMAND...: the last line it prints and its status, or 124 when it runs over
# LIMIT. No `timeout`: macOS has none. The timer ends the command even when this script was
# interrupted, and nobody waits for one that cannot be killed (a dead network disk).
limited() {
    {
        {
            "$@" </dev/null &
            pid=$!
            (
                trap '' PIPE
                PATH="$PATH:/usr/bin:/bin"
                sleep "$LIMIT" &
                nap=$!
                trap 'kill "$nap"; exit' TERM
                wait "$nap" || exit
                printf '\nlate\n'
                pkill -9 -P "$pid"
                kill -9 "$pid"
            ) </dev/null &
            timer=$!
            wait "$pid"
            code=$?
            kill "$timer"
            printf '\nend %s\n' "$code"
        } </dev/null 2>/dev/null &
    } | {
        last=""
        while IFS= read -r line; do
            case "$line" in
                '') ;;
                late) exit 124 ;;
                'end '*) printf '%s\n' "$last"; exit "${line#end }" ;;
                *) last="$line" ;;
            esac
        done
        exit 1
    }
}

# probe PATH: is it usable? Sets P_PATH (absolute, a version manager's shim resolved),
# P_VERSION, P_CURSES and P_CLEAN (0: it runs only with this shell's variables, which
# hooks do not have); P_WHY says why not.
probe() {
    P_PATH="$1" P_WHY="" P_VERSION="" P_CURSES=0 P_CLEAN=0 P_LATE=0
    if [ ! -e "$1" ]; then P_WHY="not there"; return 1; fi
    if [ ! -f "$1" ] || [ ! -x "$1" ]; then P_WHY="not a program"; return 1; fi
    if [ "$1" -ef "$WRAPPER" ]; then P_WHY="plaude's own wrapper"; return 1; fi
    if [ "$KIND" = tmux ]; then probe_tmux; return; fi
    # pyenv and asdf shims pick their Python by the current directory
    case "$1" in
        */shims/*)
            real="$(limited "$1" -c 'import sys; print(sys.executable or "")')"
            [ $? != 124 ] || { late; return 1; }
            [ -x "$real" ] && P_PATH="$real"
            ;;
    esac
    answer="$(limited "$P_PATH" -c "$PROBE")"
    case $? in
        0) ;;
        124) late; return 1 ;;
        *) answer="" ;;
    esac
    case "$answer" in
        [0-9]*.*' '[01]' '[01]) ;;
        *) P_WHY="will not run"; return 1 ;;
    esac
    P_VERSION="${answer%% *}"
    if [ "${answer##* }" = 0 ]; then P_WHY="$P_VERSION, below the 3.10 floor"; return 1; fi
    P_CURSES="${answer#* }" P_CURSES="${P_CURSES% *}"
    clean="$(limited env -i HOME="$HOME" PATH=/usr/bin:/bin "$P_PATH" -c "$PROBE")" \
        && [ "${clean##* }" = 1 ] && P_CLEAN=1
    return 0
}

# probe_tmux: the same for a tmux, P_PATH; its features are asked by `plans doctor`.
probe_tmux() {
    answer="$(limited "$P_PATH" -V)"
    case $? in
        0) ;;
        124) late; return 1 ;;
        *) answer="" ;;
    esac
    case "$answer" in "tmux "?*) ;; *) P_WHY="will not run"; return 1 ;; esac
    P_VERSION="$(printf '%s\n' "${answer#tmux }" | sed 's/ /-/g')" P_CURSES=1
    clean="$(limited env -i HOME="$HOME" PATH=/usr/bin:/bin "$P_PATH" -V)" \
        && [ "$clean" = "$answer" ] && P_CLEAN=1
    return 0
}

late() { P_LATE=1 P_WHY="no answer in $LIMIT s"; }

real_path() { readlink -f "$1" 2>/dev/null || printf '%s\n' "$1"; }

# add PATH: a usable program joins CHOICES ("version curses clean path" a line), a refused
# one REFUSED, once per real file. The path stays as found: a venv is its path.
add() {
    [ -n "$1" ] || return 0
    file="$(real_path "$1")"
    case "$NL$SEEN" in *"$NL$file$NL"*) return 0 ;; esac
    SEEN="$SEEN$file$NL"
    if ! probe "$1"; then
        # Said at once: it explains the wait, and why a saved one is not offered.
        [ "$P_LATE" = 0 ] || printf 'Skipped %s: %s\n' "$1" "$P_WHY" >&2
        [ "$P_WHY" = "plaude's own wrapper" ] || REFUSED="$REFUSED  $1  $P_WHY$NL"
        return 0
    fi
    if [ "$P_PATH" != "$1" ]; then
        file="$(real_path "$P_PATH")"
        case "$NL$SEEN" in *"$NL$file$NL"*) return 0 ;; esac
        SEEN="$SEEN$file$NL"
    fi
    COUNT=$((COUNT + 1))
    CHOICES="$CHOICES$P_VERSION $P_CURSES $P_CLEAN $P_PATH$NL"
    # The default: the saved choice, else the first with curses, else the first; never
    # one that needs this shell's variables.
    [ "$P_CLEAN" = 1 ] || return 0
    if [ "$DEFAULT" = 0 ] || { [ "$DEFAULT_RANK" = 0 ] && [ "$P_CURSES" = 1 ]; }; then
        DEFAULT="$COUNT" DEFAULT_RANK="$P_CURSES"
        [ "$1" = "$SAVED" ] && DEFAULT_RANK=1
    fi
    return 0
}

# choice N: the Nth line of CHOICES, as probe leaves it.
choice() {
    P_VERSION="" n=0
    while read -r version curses clean path; do
        n=$((n + 1))
        if [ "$n" = "$1" ]; then
            P_VERSION="$version" P_CURSES="$curses" P_CLEAN="$clean" P_PATH="$path"
        fi
    done <<END
$CHOICES
END
    [ -n "$P_VERSION" ]
}

# notes CURSES CLEAN: what is wrong with a usable one.
notes() {
    [ "$1" = 1 ] || printf ', no curses: plaude will not start'
    [ "$2" = 1 ] || printf ', only with this shell'\''s variables: hooks will fail'
}

# start_times: the milliseconds each of CHOICES takes to start, one a line, timed by the
# first of them (sh has no clock finer than a second).
start_times() {
    [ "$KIND" = Python ] || return 0
    choice 1 || return 0
    set --
    while read -r version curses clean path; do
        [ -n "$path" ] && set -- "$@" "$path"
    done <<END
$CHOICES
END
    "$P_PATH" -c 'import subprocess, sys, time
for path in sys.argv[1:]:
    best = None
    for _ in range(2):
        start = time.time()
        try:
            subprocess.call([path, "-c", "pass"], stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        except Exception:
            pass
        took = time.time() - start
        best = took if best is None else min(best, took)
    print("%d ms" % (best * 1000))' "$@" </dev/null 2>/dev/null
}

menu() {
    times="$(start_times)"
    if [ "$KIND" = tmux ]; then printf '\nWhich tmux runs plaude?\n\n'
    else printf 'Which Python runs plaude? (every key press starts it)\n\n'; fi
    n=0
    while read -r version curses clean path; do
        [ -n "$path" ] || continue
        n=$((n + 1))
        IFS= read -r took <&3 || took="?"
        [ "$KIND" = Python ] && took=", $took" || took=""
        mark=" "
        [ "$n" = "$DEFAULT" ] && mark="*"
        printf ' %s%2d  %s  %s%s%s\n' "$mark" "$n" "$path" "$version" "$took" \
            "$(notes "$curses" "$clean")"
    done <<END 3<<TIMES
$CHOICES
END
$times
TIMES
    [ "$COUNT" -gt 0 ] || printf '  none found\n'
    [ -z "$SAVED" ] || [ -x "$SAVED" ] || printf '\nThe saved one is gone: %s\n' "$SAVED"
    printf '\nNot listed? Load its module and run this again, or type its path.\n'
    while :; do
        if [ "$DEFAULT" = 0 ]; then
            printf 'Number or path: '
        else
            printf 'Number or path [%s]: ' "$DEFAULT"
        fi
        if ! read -r reply; then
            printf '\nNothing was written.\n' >&2
            exit 1
        fi
        [ -n "$reply" ] || reply="$DEFAULT"
        case "$reply" in
            *[!0-9]*) ;;
            *)
                [ "$reply" != 0 ] && choice "$reply" && return 0
                printf '  no such number\n'
                continue
                ;;
        esac
        case "$reply" in
            "~/"*) reply="$HOME/${reply#"~/"}" ;;
            /*) ;;
            *) reply="$PWD/$reply" ;;
        esac
        probe "$reply" && return 0
        printf '  %s: %s\n' "$reply" "$P_WHY"
    done
}

NL='
'
# pick KIND WRAPPER NAMED NAMES: the choice, as probe leaves it. NAMED is what the
# environment says, NAMES the file names to search for.
pick() {
KIND="$1" WRAPPER="$2" NAMED="$3" NAMES="$4"
SAVED="$(fp_saved "$WRAPPER")"
SEEN="" CHOICES="" REFUSED="" COUNT=0 DEFAULT=0 DEFAULT_RANK=0
# The wrapper named in the environment is the saved choice.
[ -n "$NAMED" ] && [ -n "$SAVED" ] && [ "$NAMED" -ef "$WRAPPER" ] && NAMED="$SAVED"
if [ -n "$NAMED" ]; then
    if ! probe "$NAMED"; then
        if [ "$KIND" = tmux ]; then
            printf '$PLAUDE_TMUX is %s: %s. Nothing was written.\n' "$NAMED" "$P_WHY" >&2
        else
            printf '$PLAUDE_PYTHON is %s: %s. plaude needs Python 3.10 or newer. Nothing was written.\n' \
                "$NAMED" "$P_WHY" >&2
        fi
        exit 2
    fi
else
    add "$SAVED"
    # Without a terminal the search can stop at the first full default.
    if [ "$ASK" = 1 ] || [ "$DEFAULT_RANK" = 0 ]; then
        set -f
        set -- $NAMES
        set +f
        found="$(fp_scan "$@")"
        while IFS= read -r path; do
            add "$path"
            [ "$ASK" = 1 ] || [ "$DEFAULT_RANK" = 0 ] || break
        done <<END
$found
END
    fi
    if [ "$KIND" = tmux ] && [ "$COUNT" = 0 ]; then
        # `plans` works without one: warned of below, never a reason to stop
        P_PATH="" P_VERSION="" P_CLEAN=1
    elif [ "$ASK" = 1 ]; then
        menu
    elif choice "$DEFAULT"; then
        :
    elif [ "$KIND" = tmux ]; then
        choice 1  # each needs this shell's variables, which is warned of
    else
        printf 'plaude needs Python 3.10 or newer, and none was found. Tried:\n%s' "$REFUSED" >&2
        while read -r version curses clean path; do
            [ -n "$path" ] && printf '  %s  %s%s\n' "$path" "$version" "$(notes "$curses" "$clean")" >&2
        done <<END
$CHOICES
END
        printf 'Install one, or set $PLAUDE_PYTHON to its path, and rerun. Nothing was written.\n' >&2
        exit 2
    fi
fi
}

pick Python "$FP_WRAPPER" "$(fp_named)" "$FP_NAMES"
PY="$P_PATH" PY_CURSES="$P_CURSES" PY_CLEAN="$P_CLEAN"
pick tmux "$FP_TMUX_WRAPPER" "$(fp_absolute "${PLAUDE_TMUX:-}")" tmux
TMUX_BIN="$P_PATH" TMUX_VERSION="$P_VERSION" TMUX_CLEAN="$P_CLEAN"

# The tmux used until now, when that changes: servers it started run on under it.
PREVIOUS=""
[ -f "$FP_TMUX_WRAPPER" ] && PREVIOUS="$(sed -n 's/^# previous: //p' "$FP_TMUX_WRAPPER")"
OLD="$SAVED"
[ -n "$OLD" ] || OLD="$(command -v tmux)"
if [ -n "$TMUX_BIN" ] && [ -n "$OLD" ] && [ "$(real_path "$OLD")" != "$(real_path "$TMUX_BIN")" ]; then
    PREVIOUS="$OLD"
    RUNNING=""
    for sock in "${TMUX_TMPDIR:-/tmp}/tmux-$(id -u)"/plaude*; do
        [ -S "$sock" ] && [ -x "$OLD" ] || continue
        now="$(limited "$OLD" -S "$sock" display-message -p '#{version}')" || continue
        [ -n "$now" ] && [ "$now" != "$TMUX_VERSION" ] || continue
        name="$(limited "$OLD" -u -S "$sock" show-options -gqv @plaude_project)"
        RUNNING="$RUNNING${RUNNING:+, }${name:-${sock##*/}}"
    done
    if [ -n "$RUNNING" ]; then
        printf 'Still running under the old tmux: %s\n' "$RUNNING"
        printf 'Their sessions go on. If plaude cannot open one: PLAUDE_TMUX=%s plaude\n\n' "$OLD"
    fi
fi

# write_wrapper KIND WRAPPER PROGRAM [PREVIOUS]
write_wrapper() {
    # A script, not a symlink: Python finds a venv by the path it was started as, so a
    # link to a venv's python would run without the venv. Replaced by a rename, never
    # written through: the path may be such a link.
    quoted="$(printf '%s\n' "$3" | sed "s/'/'\\\\''/g")"
    text="#!/bin/sh
# Written by plaude's install.sh: the $1 every plaude command runs. Rerun it to change.${4:+$NL# previous: $4}
[ -x '$quoted' ] || { echo \"plaude: its $1 is gone: \"'$quoted'\". Run plaude's install.sh again.\" >&2; exit 127; }
exec '$quoted' \"\$@\""
    if [ ! -L "$2" ] && [ -x "$2" ] && [ "$(cat "$2")" = "$text" ]; then
        say "already" "$2 -> $3"
        return
    fi
    if [ -e "$2" ] && ! grep -q "^# Written by plaude's install.sh" "$2"; then
        aside "$2" || return 1
    fi
    printf '%s\n' "$text" > "$2.tmp" && chmod 755 "$2.tmp" \
        && mv -f "$2.tmp" "$2" && say "wrote" "$2 -> $3"
}

printf 'plaude -> %s\n\n' "$TOOLS"

mkdir -p "$BIN" "$CONFIG/agents" "$CONFIG/plans" "$CONFIG/workflows" || exit 1

write_wrapper Python "$FP_WRAPPER" "$PY" || exit 1
[ "$PY_CURSES" = 1 ] || say "warning" "$PY has no curses: \`plaude\` will not start"
[ "$PY_CLEAN" = 1 ] || say "warning" "$PY runs only with this shell's variables: hooks will fail"
if [ -n "$TMUX_BIN" ]; then
    write_wrapper tmux "$FP_TMUX_WRAPPER" "$TMUX_BIN" "$PREVIOUS" || exit 1
    [ "$TMUX_CLEAN" = 1 ] || say "warning" "$TMUX_BIN runs only with this shell's variables"
else
    say "warning" "no tmux found: \`plans\` works, \`plaude\` will not start"
fi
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
# role agents (implementer, verifier, auditor, and the writing roles) must exist too. Every agents/*.md.
for agent in "$TOOLS"/agents/*.md; do
    link "$agent" "$CONFIG/agents/$(basename "$agent")" || exit 1
done
# One copy of each role agent per thread (♪-implementer, ♫-implementer, ..., and the
# braille twins ⠁-implementer, ⠃-implementer, ... used while muted): Claude
# Code lists an agent under its type, and hooks/agent-named.py launches the thread's
# copy. Written, not linked (the name differs); refreshed and pruned on every install.
"$PY" "$TOOLS/hooks/threadagents.py" "$CONFIG/agents" || exit 1
# The contract `STATUS_LINE_RE` and friends parse, and the writer of the
# per-session JSON that plaude prefers over scraping a pane. The name is a common one: a
# script there that is not plaude's, or is an edited copy of it, stays, and plaude's is
# then run from the checkout.
shipped_statusline() {  # is $1 the checkout's script, or any version its git history holds?
    cmp -s "$1" "$TOOLS/statusline-command.sh" && return
    blob="$(git hash-object --no-filters "$1" 2>/dev/null)" && [ -n "$blob" ] || return 1
    [ -n "$(git -C "$TOOLS" log -1 --format=%h --find-object="$blob" -- statusline-command.sh 2>/dev/null)" ]
}
STATUSLINE_PATH="$CONFIG/statusline-command.sh"
if [ -e "$STATUSLINE_PATH" ] && ! shipped_statusline "$STATUSLINE_PATH"; then
    say "kept" "your $STATUSLINE_PATH"
    STATUSLINE_PATH="$TOOLS/statusline-command.sh"
else
    link "$TOOLS/statusline-command.sh" "$STATUSLINE_PATH" || exit 1
fi
# Claude Code finds a saved workflow by name in ~/.claude/workflows/ when the project has
# none of its own (measured); one shared script serves every project.
link "$TOOLS/workflows/plaude-step-loop.js" "$CONFIG/workflows/plaude-step-loop.js" || exit 1
link "$TOOLS/workflows/plaude-round.js"     "$CONFIG/workflows/plaude-round.js"     || exit 1
# Earlier versions shipped their own session interface in tui/. A pull removes its
# tracked files; what git ignores -- its npm install and these scripts' bytecode --
# stays behind, so it goes here. Only that: anything else found in tui/ is left and
# named. Nothing is touched while tui/ still has its package.json (it was not pulled away).
if [ ! -L "$TOOLS/tui" ] && [ ! -e "$TOOLS/tui/package.json" ]; then
    if [ -L "$TOOLS/tui/node_modules" ] || [ -d "$TOOLS/tui/node_modules" ]; then
        rm -rf "$TOOLS/tui/node_modules" && say "removed" "$TOOLS/tui/node_modules (no longer used)"
    fi
    if [ -d "$TOOLS/tui" ]; then
        rmdir "$TOOLS/tui" 2>/dev/null || say "kept" "$TOOLS/tui: it holds files plaude did not put there"
    fi
fi
for name in tuidrift hooks/tabhint; do
    [ -e "$TOOLS/$name.py" ] && continue
    rm -f "$TOOLS/$(dirname "$name")/__pycache__/$(basename "$name")".*.pyc
done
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

# These entries, each only if it is not already what it should be: `statusLine` (another tool's only on a yes);
# the planner hook on PreToolUse, PostToolUse and PostToolUseFailure -- the guard
# that keeps plan-tree edits with the planner agent and holds a locked tree open
# for its writes; a UserPromptSubmit hook that hands Claude any /kw keyword found
# in a prompt; a second PreToolUse hook that keeps file edits out of the main
# (orchestrating) session, so they go to agents; one SessionStart hook, `plans
# brief --hook`, that loads the orchestrator role and the relay into every session
# and, in a plaude project's directory, the project's orchestrator briefing;
# notify.py on UserPromptSubmit and SessionStart, which names idle threads to Claude as
# context (never a Stop block); and the
# `permissions.allow` rules `Bash(plaude-land:*)` and
# `Bash(plaude-ff:*)`, `Bash(plaude-thread:*)` (the per-turn thread declaration) (plus `Workflow(plaude-step-loop)`, the one saved workflow plaude seeds, documented at code.claude.com/docs/en/workflows.md), appended after whatever the user already allows. Everything else in this file is the user's -- model, permissions,
# autoMode, their own hooks -- and a rewrite that "helpfully" normalised any of it
# would be a bug that ate settings. Each hook is recognised by its script's name,
# so an entry the user has since edited (another interpreter, a timeout) is left
# as they wrote it rather than duplicated. One exception: plaude's earlier
# SessionStart hook (orchestrator-session-start.sh, or an inline copy that runs
# `relay.py resolve orchestrator`) is replaced by the briefing, which now does its
# job, so the role is not loaded twice. Every hook command runs the plaude-python
# wrapper and fails open: a missing script (a checkout mid-rebase, a moved checkout) or
# wrapper exits 0 with no output (python's own exit 2 would read as "block", and every
# tool call would be refused). One exception: the thread check before a launch
# (agent-named.py on PreToolUse) blocks when it cannot run. The entries plaude wrote before
# are rewritten in place to the current command and matcher (hooks/hooktable.py). statusline-command.sh runs no Python.
case "$STATUSLINE_PATH" in
    "$HOME"/*) STATUSLINE_PATH="~${STATUSLINE_PATH#$HOME}" ;;
esac
TOOLS_SHOWN="$TOOLS"
case "$TOOLS_SHOWN" in
    "$HOME"/*) TOOLS_SHOWN="~${TOOLS_SHOWN#$HOME}" ;;
esac
"$PY" - "$SETTINGS" "bash $STATUSLINE_PATH" "$BACKUP_SUFFIX" "$TOOLS_SHOWN" "$HERE/templates/settings.json" "$HERE" \
    "$CONFIG/plaude-offered.json" "$ASK" "$FLAGS" 3<&0 <<'PYEOF'
import collections
import json
import os
import shlex
import shutil
import signal
import sys

path, statusline, suffix, tools, template_path, here, offered_path, ask, flags = sys.argv[1:]
flags = flags.split()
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
hooks = settings.setdefault("hooks", collections.OrderedDict())


# plaude's hook entries come from hooks/hooktable.py, the one table autosync also gives
# its planner run.
sys.path.insert(0, os.path.join(here, "hooks"))
import hooktable  # noqa: E402


def migrate(hook):
    """Bring plaude's own entry of one row to the table's command and matcher, in place.
    Own is an entry whose command plaude wrote, now or earlier (hooktable.is_old);
    an entry the user edited (any other command) is left as written. A repeat is dropped,
    and an entry in a group with the user's hooks moves out before its matcher changes."""
    global changed
    new = hooktable.command_for(tools, hook.script, hook.args, hook.closed)
    name = "hook " + os.path.basename(hook.script) + hook.args + " on " + hook.event
    groups = hooks.get(hook.event, [])
    seen = False
    for group in list(groups):
        for entry in list(group.get("hooks", [])):
            if entry.get("command") != new and not hooktable.is_old(
                    entry.get("command"), tools, hook.script, hook.args, hook.closed):
                continue
            if seen:
                group["hooks"].remove(entry)
                say("removed", name + " (a duplicate)")
                changed = True
                if not group["hooks"]:
                    groups.remove(group)
                continue
            seen = True
            if entry["command"] != new:
                entry["command"] = new
                say("updated", name + " (command)")
                changed = True
            if (group.get("matcher") or None) == hook.matcher:
                continue
            say("updated", name + " (matcher)")
            changed = True
            mine = group
            if len(group["hooks"]) > 1:
                group["hooks"].remove(entry)
                mine = collections.OrderedDict(hooks=[entry])
                at = [item is group for item in groups].index(True)
                groups.insert(at + 1, mine)
            if hook.matcher:
                mine["matcher"] = hook.matcher
                mine.move_to_end("matcher", last=False)
            else:
                mine.pop("matcher", None)


def entries(event, needle):
    return [entry for group in hooks.get(event, []) for entry in group.get("hooks", [])
            if needle in (entry.get("command") or "")]


def drop_old_session_start():
    """plaude's earlier SessionStart hook loaded only the role; the briefing replaces it."""
    global changed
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


def drop_tabhint():
    """The hook of plaude's removed interface: its script is gone. Only the commands plaude
    itself wrote go; one the user edited is named and left."""
    global changed
    script = "hooks/tabhint.py"
    prompts = hooks.get("UserPromptSubmit", [])
    for group in list(prompts):
        found = group.get("hooks", [])
        kept = [entry for entry in found
                if not hooktable.is_old(entry.get("command"), tools, script)]
        if len(kept) != len(found):
            say("removed", "hook tabhint.py on UserPromptSubmit (no longer shipped)")
            changed = True
            if kept:
                group["hooks"] = kept
            else:
                prompts.remove(group)
    for entry in entries("UserPromptSubmit", script):
        say("kept", "your edited hook {} (its script is no longer shipped: remove it)".format(
            entry.get("command")))


drop_tabhint()
for hook in hooktable.HOOKS:
    if hook.event == "SessionStart":
        drop_old_session_start()
    migrate(hook)
    ours = entries(hook.event, hooktable.needle(hook))
    if hook.script == "hooks/planner-owns-plans.py" and any(
            entry.get("timeout") == 10 for entry in ours):
        # 10 was this script's own old default: a shared tree's pull needs longer
        for entry in ours:
            if entry.get("timeout") == 10:
                entry["timeout"] = 30
        say("raised", "the planner hook's timeout to 30s on " + hook.event)
        changed = True
    elif hooktable.entry(tools, hook)["hooks"][0]["command"] in [e["command"] for e in ours]:
        say("already", hook.label)
    elif ours:
        for entry in ours:
            say("kept", "your edited hook " + entry["command"])
    else:
        hooks.setdefault(hook.event, []).append(hooktable.entry(tools, hook))
        say("added", hook.label)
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

# What is the user's to decide, each group changed only on a yes: another tool's statusLine,
# and the denies and preferences from templates/settings.json.
# offered: the names already asked about or found present, so none is asked about twice.
try:
    with open(offered_path, encoding="utf-8") as handle:
        offered = json.load(handle)
except (OSError, ValueError):
    offered = {}
before = json.dumps(offered)
tty = os.fdopen(3, errors="replace") if ask == "1" else None


def short(names):
    """The names on a line, those under one key as `key (count)`."""
    count = collections.Counter(name.split(".")[0] for name in names)
    return ", ".join(collections.OrderedDict.fromkeys(
        name if count[name.split(".")[0]] == 1 else "{0} ({1})".format(
            name.split(".")[0], count[name.split(".")[0]]) for name in names))


def consent(kind, names, present, lead, ask, no):
    """The names to add (or replace): with the flag every missing one, else the never offered ones when
    the user says yes. Enter is a no; without an answer nothing is remembered."""
    known = offered.setdefault(kind, [])
    known += [name for name in present if name not in known]
    flag = "--with-" + kind
    missing = [name for name in names if name not in present]
    new = [name for name in missing if name not in known]
    if flag in flags:
        known += new
        return missing
    if not new:
        return []
    reply = ""
    if tty:
        signal.signal(signal.SIGINT, signal.SIG_DFL)  # Ctrl-C ends install.sh too
        print("\n{} ({}): {}".format(lead, len(new), short(new)))
        print(ask + " [y/N] ", end="", flush=True)
        reply = tty.readline()
        if reply:
            known += new
        else:
            print()
        if reply.strip().lower() in ("y", "yes"):
            return new
    if no:
        print("  {:<14} {} ({}); to add them: install.sh {}".format("not added", no, len(new), flag))
    return []


def suggest(kind, what, names, present):
    return consent(kind, names, present, "plaude suggests these " + what, "Add them?", what)


def runs_plaude(command):
    """"plain" when the command only runs plaude's status line script, by any path to it,
    "wrapped" when it does more with it, else None."""
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    script = os.path.realpath(os.path.join(here, "statusline-command.sh"))
    paths = [os.path.realpath(os.path.expanduser(os.path.expandvars(word))) for word in words]
    if script not in paths:
        return None
    shell = [os.path.basename(word) for word in words[:-1]]
    return "plain" if paths[-1] == script and shell in ([], ["bash"], ["sh"]) else "wrapped"


line = settings.get("statusLine")
command = str(line.get("command", "")) if isinstance(line, dict) else str(line or "")
owner = "plain" if not line or command == statusline else runs_plaude(command)
name = " ".join(command.split()) or json.dumps(line)
if owner == "wrapped":
    say("kept", "your edited statusLine")
elif owner or consent("statusline", [name], [], "Your statusLine is not plaude's", "Replace it?", ""):
    # plaude's own keeps what the user set beside the command, such as `padding`
    want = collections.OrderedDict(line if owner and isinstance(line, dict) else {},
                                   type="command", command=statusline)
    if line == want:
        say("already", "statusLine")
    else:
        settings["statusLine"] = want
        say("set", "statusLine")
        changed = True
else:
    print("  {:<14} {}".format("kept", "your statusLine: plaude cannot show a session's model, "
          "context left and usage limits; to replace it: install.sh --with-statusline"))


try:
    with open(template_path, encoding="utf-8") as handle:
        template = json.load(handle, object_pairs_hook=collections.OrderedDict)
except (IOError, OSError, ValueError):
    template = collections.OrderedDict()

want = template.pop("permissions", {}).get("deny", [])
have = settings["permissions"].get("deny", [])
present = [rule for rule in want if rule in have]
for rule in present:
    say("already", "deny " + rule)
for rule in suggest("denies", "denied tools", want, present):
    settings["permissions"].setdefault("deny", []).append(rule)
    say("added", "deny " + rule)
    changed = True

# A preference is a key, or one entry of a key that holds a table: name -> (key, entry).
prefs = collections.OrderedDict()
for key, value in template.items():
    for item in value if isinstance(value, dict) else [None]:
        prefs[key if item is None else key + "." + item] = (key, item)
present = [name for name, (key, item) in prefs.items() if key in settings and (
    item is None or not isinstance(settings[key], dict) or item in settings[key])]
for name in present:
    say("already", name)
for name in suggest("preferences", "preferences", list(prefs), present):
    key, item = prefs[name]
    if item is None:
        settings[key] = template[key]
    else:
        settings.setdefault(key, collections.OrderedDict())[item] = template[key][item]
    say("added", name)
    changed = True


def write(target, data):
    temp = target + ".plaude-install.tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    os.replace(temp, target)


if changed:
    if os.path.exists(path):
        copy, number = path + suffix, 1
        while os.path.lexists(copy):  # an earlier copy is never overwritten
            number += 1
            copy = "{}-{}".format(path + suffix, number)
        shutil.copy2(path, copy)
        print("  {:<14} {}".format("kept a copy", copy))
    write(path, settings)
if json.dumps(offered) != before:
    write(offered_path, offered)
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

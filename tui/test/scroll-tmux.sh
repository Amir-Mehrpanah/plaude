#!/usr/bin/env bash
# The mouse wheel in a real tmux: claude-tui on the fake API, fullscreen, no thread
# tabs. An outer tmux holds a client attached to the inner server, so a wheel report
# typed into the outer pane reaches the inner tmux as a terminal's would, and goes
# through its WheelUpPane binding (copy-mode when the program has not asked for the
# mouse). Both servers are private and killed at the end; no paid model call.
set -u
W=$(cd "$(dirname "$0")/.." && pwd)
SB=$(mktemp -d /tmp/tui-scroll-XXXX); PORT=$((9500 + RANDOM % 400)); fail=0
(source "$W/test/sandbox.sh" "$SB/fake" $PORT; exec node "$W/test/fake-anthropic.js" $PORT >/dev/null 2>&1) & FP=$!
I="tmux -L tui-scroll-in-$PORT -f /dev/null"; O="tmux -L tui-scroll-out-$PORT -f /dev/null"
trap '$O kill-server 2>/dev/null; $I kill-server 2>/dev/null; kill $FP 2>/dev/null; rm -rf "$SB"' EXIT
printf '%s\n' '{"session":"x","turns":[],"threads":{}}' > "$SB/view.json"
printf 'import sys\nsys.stdout.write(open("%s/view.json").read())\n' "$SB" > "$SB/tv.py"
$I new-session -d -s s -x 100 -y 30 "bash -c 'source $W/test/sandbox.sh $SB $PORT; export PLAUDE_THREADVIEW=$SB/tv.py; cd $SB/proj; exec node $W/bin/claude-tui.js'"
$I set -g mouse on; $I set -g status off
$O new-session -d -s o -x 100 -y 30 "env -u TMUX $I attach -t s"; $O set -g status off
sleep 5
key() { $I send-keys -t s "$@"; sleep 0.4; }
# Notches 0.1 s apart, one row each; the rest after them makes the next call a new gesture.
wheel() { for _ in $(seq "$2"); do $O send-keys -t o -l $'\e[<'"$1"';10;5M'; sleep 0.1; done; sleep 1.6; }
top() { $I capture-pane -p -t s | grep -oE 'mark-[0-9]+' | head -1 | cut -d- -f2; }
list() { $I capture-pane -p -t s | sed -E 's/[0-9]+(s|m|h|d|mo|y) ago//; s/ +/ /g'; }
mode() { $I display -p -t s '#{pane_in_mode}#{mouse_any_flag}'; }
check() { if eval "$2"; then echo "ok - $1"; else echo "not ok - $1"; fail=1; fi; }
for n in $(seq 10 40); do $I send-keys -t s -l "!echo mark-$n"; $I send-keys -t s Enter; sleep 0.15; done; sleep 1
b=$(top)
check "no tab row, mouse reporting on" "! $I capture-pane -p -t s | grep -q '0 main' && [ \"\$(mode)\" = 01 ]"
wheel 64 4; u=$(top); check "wheel up shows older lines ($b -> $u), no copy-mode" "[ $u -lt $b ] && [ \"\$(mode)\" = 01 ]"
wheel 65 10; check "wheel down returns to the bottom" "[ \"\$(top)\" = $b ]"
key PageUp; check "PageUp" "[ \"\$(top)\" -lt $b ]"; check "the way back is shown" "$I capture-pane -p -t s | grep -q 'Jump to bottom (ctrl+end) ↓'"; key PageDown; check "PageDown" "[ \"\$(top)\" = $b ]"
$I send-keys -t s -l '!sleep 4; echo late'; key Enter; wheel 64 6
before=$($I capture-pane -p -t s | head -15); sleep 3
check "output while scrolled up does not move the view" "[ \"\$before\" = \"\$($I capture-pane -p -t s | head -15)\" ]"
check "and is announced" "$I capture-pane -p -t s | grep -q '1 new message (ctrl+end) ↓'"
key C-End; check "and is there at the bottom" "$I capture-pane -p -t s | grep -q '^ .*late$'"
key C-o; t=$(top); wheel 64 4; check "wheel in the transcript" "[ \"\$(top)\" -lt $t ] && [ \"\$(mode)\" = 01 ]"; key C-o
# A redraw brings the list's ages up to date, so they (and the padding that follows
# their width) are left out; the arrow key shows the comparison still sees a move.
key C-r; r=$(list); wheel 64 2; check "ctrl+r: the wheel does nothing" "[ \"\$r\" = \"\$(list)\" ]"
key Up; check "ctrl+r: an arrow key does move it" "[ \"\$r\" != \"\$(list)\" ]"
key Escape; check "the prompt is still empty" "! $I capture-pane -p -t s | tail -6 | grep -qE '\\[<|;10;5M'"
key -l /exit; key Enter; sleep 1; check "exits" "! $I has-session -t s 2>/dev/null"
exit $fail

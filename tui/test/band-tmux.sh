#!/usr/bin/env bash
# Threads clicked on the tmux band, with everything real but the API: claude-tui on the
# fake API, plaude.tmux.conf, plaude-mute, hooks/threads.py and threadview.py. An outer
# tmux holds a client of the inner server, so a mouse report typed into the outer pane is
# a click in a terminal. Private servers and config, their socket names this run's own; no
# paid model call. They are killed at the end, on a signal, and by a watcher when this
# script itself was killed (SIGKILL).
set -u
W=$(cd "$(dirname "$0")/.." && pwd); R=$(dirname "$W"); SB=$(mktemp -d /tmp/tui-band-XXXX); PORT=$((9000 + RANDOM % 500)); fail=0
mkdir "$SB/tmux"; unset TMUX; export TMUX_TMPDIR=$SB/tmux
IN=plaude-band-${SB##*-}; I="tmux -L $IN"; O="tmux -L outer-${SB##*-}"
source "$W/test/sandbox.sh" "$SB" $PORT
for s in xclip xsel wl-copy; do printf '#!/bin/sh\ncat >/dev/null\n' > "$SB/stubs/$s"; chmod +x "$SB/stubs/$s"; done
node "$W/test/fake-anthropic.js" $PORT >/dev/null 2>&1 & FP=$!
# The tui, as its server goes, still runs `plaude-mute seen` in $SB: remove it after that.
cleanup() { $O kill-server; $I kill-server; kill $FP; sleep 1; rm -rf "$SB"; } 2>/dev/null
trap 'trap "" INT TERM HUP; cleanup' EXIT; trap 'exit 130' INT; trap 'exit 143' TERM; trap 'exit 129' HUP
export -f cleanup; O=$O I=$I FP=$FP SB=$SB setsid bash -c 'tail --pid=$1 -f /dev/null; [ ! -d "$SB" ] || cleanup' _ $$ >/dev/null 2>&1 </dev/null &
$I -f "$R/plaude.tmux.conf" new-session -d -s s -x 120 -y 30 "cd $SB/proj; exec node $W/bin/claude-tui.js" \; set -g @plaude_project demo
$O -f /dev/null new-session -d -s o -x 120 -y 30 "env -u TMUX tmux -S $SB/tmux/tmux-$(id -u)/$IN attach -t s"
until_() { local i; for i in $(seq 60); do eval "$1" && return 0; sleep 0.1; done; return 1; }
check() { if until_ "$2"; then echo "ok - $1"; else echo "not ok - $1"; fail=1; echo "  sel=$(sel) band: $(band)"; fi; }
sel() { $I display -p -t s '#{@plaude_sel}'; }
band() { $O capture-pane -p -t o | tail -1; }
blinks() { $I show -gqv @plaude_mute | grep -q '#\[blink\]'; }
on() { band | grep -q "$1"; }
screen() { $I capture-pane -p -t s; }
# click ROW-TEXT [TIMES [GAP]]: on that entry, at the place the first click hit
click() {
  local x i; x=$(band | python3 -c 'import sys; print(sys.stdin.read().index(sys.argv[1]) + 2)' "$1")
  for i in $(seq "${2:-1}"); do $O send-keys -t o -l $'\e[<0;'"$x;30M"$'\e[<0;'"$x;30m"; sleep "${3:-0}"; done
}
rest() { sleep 1.5; } # what must not change has had the time to
until_ "[ -n \"\$($I display -p -t s '#{@plaude_sel}')\" ]"; sleep 5
$I send-keys -t s hello Enter; until_ "[ -n \"\$($I display -p -t s '#{@plaude_session}')\" ]"; sleep 3
SID=$($I display -p -t s '#{@plaude_session}'); export PLAUDE_SESSION_PID=$($I display -p -t s '#{pane_pid}')
th() { python3 - "$R/hooks" "$SID" "$@" <<'P'
import sys; sys.path.insert(0, sys.argv[1]); import threads
sid, what, n = sys.argv[2], sys.argv[3], int(sys.argv[4])
if what == "open": threads.declare(sid, n, sys.argv[5])
else:
    with threads.locked(sid):
        r = threads.load(sid); threads.played(r, n); threads.save(sid, r)
P
sh "$R/bin/plaude-mute" sync; }
th open 1 alpha; th open 2 beta; th open 3 gamma; check "the band lists the threads" "on alpha && on beta && on gamma"; rest; sleep 1
check "no tab row in the chat" "! screen | grep -qE '0 main|alpha'"
click beta; check "a click opens the chat" "[ \"\$(sel)\" = 2 ] && screen | grep -q 'thread 2 · beta'"
check "no tab row in a thread chat" "! screen | grep -qE 'alpha|gamma'"
sleep 1; click gamma; check "a click on another thread switches" "[ \"\$(sel)\" = 3 ]"
sleep 1; click gamma; check "a click on the shown one goes back to main" "[ \"\$(sel)\" = 0 ]"
for gap in 0 0.1 0.2 0.35 0.45 0.5; do for t in 2 3; do
  sleep 1; click alpha $t $gap; rest; check "$t clicks ${gap}s apart open the thread" "[ \"\$(sel)\" = 1 ]"
  click alpha $t $gap; rest; check "and $t on the shown one end on main" "[ \"\$(sel)\" = 0 ]"
done; done
sleep 1; click alpha; click gamma; check "two threads clicked at once: the second" "[ \"\$(sel)\" = 3 ]"
th done 1; check "a finished thread blinks" "blinks && on alpha"
sleep 1; click alpha 2 0.1; rest; check "a double click opens it" "[ \"\$(sel)\" = 1 ]"; check "seen, it no longer blinks but stays" "! blinks && on alpha"
sleep 1; click alpha; check "clicked again: main" "[ \"\$(sel)\" = 0 ]"; check "and it left the band" "! on alpha"
$I send-keys -t s M-1; check "Alt+1 on it: back on the band while shown" "[ \"\$(sel)\" = 1 ] && on alpha"
sleep 1; click beta 2 0.15; rest; check "a double click on another one, as it leaves the band" "[ \"\$(sel)\" = 2 ] && ! on alpha"
# The band moves under the still mouse as the finished thread leaves it with its chat.
MUTED=$SB/cfg/plaude-muted
for gap in 0.1 0.35 0.45 0.5; do for t in 2 3; do
  th open 1 alpha; th done 1; sleep 1; click alpha; check "the finished thread's chat is open" "[ \"\$(sel)\" = 1 ] && on alpha"
  sleep 1; click alpha $t $gap; rest; check "$t clicks ${gap}s apart on it, leaving: main, not muted" "[ \"\$(sel)\" = 0 ] && ! on alpha && [ ! -e $MUTED ]"
  th open 4 delta; th done 4; sleep 1; click delta; check "the last one's too" "[ \"\$(sel)\" = 4 ] && on delta"
  sleep 1; click delta $t $gap; rest; check "$t clicks ${gap}s apart on it: main, not its neighbour" "[ \"\$(sel)\" = 0 ] && ! on delta && [ ! -e $MUTED ]"
  th open 4 delta; th done 4; sleep 1; click delta; check "and open again" "[ \"\$(sel)\" = 4 ] && on delta"
  sleep 1; click beta $t $gap; rest; check "$t clicks ${gap}s apart on another one: that one, not muted" "[ \"\$(sel)\" = 2 ] && ! on delta && [ ! -e $MUTED ]"
  $I send-keys -t s M-0; until_ '[ "$(sel)" = 0 ]'
done; done
$I send-keys -t s M-2; check "beta open" "[ \"\$(sel)\" = 2 ]"; rest
th done 2; check "finishing while shown: it blinks" "blinks && on beta"; rest; check "and stays" "on beta"
$I send-keys -t s M-0; check "Alt+0 leaves the chat, and it the band" "[ \"\$(sel)\" = 0 ] && ! on beta && ! blinks"
rest; check "gamma still there" "on gamma && ! on beta"
click demo; check "the project head mutes" "[ -e $SB/cfg/plaude-muted ]"; sleep 1; click demo; check "and unmutes" "[ ! -e $SB/cfg/plaude-muted ]"
check "the chat did not change" "[ \"\$(sel)\" = 0 ]"
th done 3; $I send-keys -t s M-3; check "a finished thread open" "[ \"\$(sel)\" = 3 ] && on gamma && ! blinks"
exit $fail

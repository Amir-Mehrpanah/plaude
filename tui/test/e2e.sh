#!/usr/bin/env bash
# Side-by-side end-to-end check: real Claude Code vs claude-tui, both against
# the fake API in private tmux servers. Writes captures to $OUT and asserts.
set -u
W=$(cd "$(dirname "$0")/.." && pwd); OUT=${OUT:-$W/docs/captures}; mkdir -p "$OUT"
R=$RANDOM; PORT=$((9000 + R % 500)); fail=0
SB=$(mktemp -d /tmp/tui-e2e-XXXX)
(source "$W/test/sandbox.sh" "$SB/fake" $PORT; FAKE_SLOW_MS=120000 exec node "$W/test/fake-anthropic.js" $PORT >/dev/null 2>&1) & FP=$!
run() { # name cmd
  local name=$1 cmd=$2 T="tmux -L tui-e2e-$R-$1"
  rm -rf "$SB/cfg" "$SB/proj" "$SB/hooks.log"
  $T new-session -d -s s -x 120 -y 35 "bash -c 'source $W/test/sandbox.sh $SB $PORT; cd $SB/proj; exec $cmd'"
  sleep 6; $T send-keys -t s "spawn agents now" Enter; sleep 10
  $T capture-pane -p -t s > "$OUT/$name-1-agents.txt"; sleep 2
  $T capture-pane -p -t s > "$OUT/$name-2-agents-later.txt"
  $T send-keys -t s Down; sleep .5; $T send-keys -t s Down; sleep .5
  $T capture-pane -p -t s > "$OUT/$name-3-select.txt"
  $T send-keys -t s Enter; sleep 1.5; $T capture-pane -p -t s > "$OUT/$name-4-view.txt"
  $T send-keys -t s Down; sleep .4; $T send-keys -t s Down; sleep .4; $T send-keys -t s x; sleep 2
  $T capture-pane -p -t s > "$OUT/$name-5-stop.txt"
  $T send-keys -t s Up; sleep .3; $T send-keys -t s Up; sleep .3; $T send-keys -t s Up; sleep .3; $T send-keys -t s Enter; sleep .5; $T send-keys -t s Escape; sleep .5
  $T send-keys -t s "write file please" Enter; sleep 6; $T capture-pane -p -t s > "$OUT/$name-6-permission.txt"
  $T send-keys -t s Escape; sleep 2; $T send-keys -t s "/ping" Enter; sleep 5
  $T capture-pane -p -t s > "$OUT/$name-7-slash.txt"
  cp "$SB/hooks.log" "$OUT/$name-hooks.log" 2>/dev/null
  $T kill-server
}
run real claude
run tui "node $W/bin/claude-tui.js"
kill $FP 2>/dev/null
check() { if eval "$2"; then echo "ok - $1"; else echo "not ok - $1"; fail=1; fi; }
# The tui leaves out stock's "● main" row under the mode line on purpose (2b976bf):
# its agent rows follow the mode line directly. foot() drops that row from both.
foot() { awk '/^  STATUS-LINE-OK/{f=1} f' "$1" | grep -v '^$' | grep -Ev '^  [◯●] main *$' | sed -E 's/ +[0-9]+s · ↑ [0-9.k]+ tokens/ Ns · ↑ T tokens/' | sort; }
check "real Claude Code footer has the blank row" "awk '/manual mode on/{getline; exit (\$0!=\"\")}' $OUT/real-1-agents.txt"
check "tui footer: no blank row, no main row, agents right under the mode line" "awk '/manual mode on/{getline; exit (\$0 !~ /^  [◯●] general-purpose /)}' $OUT/tui-1-agents.txt"
check "footers identical apart from the blank and main rows" "diff <(foot $OUT/real-1-agents.txt) <(foot $OUT/tui-1-agents.txt)"
check "agents listed" "grep -q 'Sleeper 1' $OUT/tui-1-agents.txt && grep -q 'Sleeper 2' $OUT/tui-1-agents.txt"
check "timers tick" "! diff -q <(grep Sleeper $OUT/tui-1-agents.txt | tail -2) <(grep Sleeper $OUT/tui-2-agents-later.txt | tail -2) >/dev/null"
check "down selects with hints" "grep -q 'enter to view · x to stop' $OUT/tui-3-select.txt"
check "enter opens transcript" "grep -q 'Message @general-purpose' $OUT/tui-4-view.txt && grep -q 'SLOW task number' $OUT/tui-4-view.txt"
check "x stops an agent" "grep -q 'stopped ·' $OUT/tui-5-stop.txt"
check "permission prompt shown" "grep -q 'Do you want to create fake-out.txt' $OUT/tui-6-permission.txt"
check "hooks fired (SessionStart, PreToolUse, Stop)" "grep -q SessionStart $OUT/tui-hooks.log && grep -q PreToolUse $OUT/tui-hooks.log && grep -q Stop $OUT/tui-hooks.log"
check "running agent rows count tokens" "[ \$(grep -cE 'Sleeper [12] .* · ↑ [1-9][0-9.k]* tokens' $OUT/tui-1-agents.txt) -eq 2 ]"
# Up×3 out of the agent list then Enter (above) must not resend the earlier prompt.
check "no second pair of Sleepers started" "[ \$(grep -c 'background agents launched' $OUT/tui-7-slash.txt) -le 1 ] && [ \$(grep -cE 'general-purpose  Sleeper [12] ' $OUT/tui-7-slash.txt) -eq 2 ]"
check "slash command ran" "grep -q '/ping' $OUT/tui-7-slash.txt && grep -q 'Hello from the fake model' $OUT/tui-7-slash.txt"
rm -rf "$SB"
exit $fail

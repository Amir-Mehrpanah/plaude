#!/usr/bin/env bash
# Thread tabs end to end: claude-tui on the fake API in a private tmux server, with
# a fixed thread model (PLAUDE_THREADVIEW). Switches by Alt+1, the band's
# @plaude_req, Alt+` and a mouse click on the tab row; checks @plaude_sel after each.
# Writes captures to $OUT (docs/captures/tabs).
set -u
W=$(cd "$(dirname "$0")/.." && pwd); OUT=${OUT:-$W/docs/captures/tabs}; mkdir -p "$OUT"
SB=$(mktemp -d /tmp/tui-tabs-XXXX); PORT=$((9000 + RANDOM % 500)); fail=0
cat > "$SB/mk.mjs" <<'EOF'
import fs from 'node:fs'; const d = process.argv[2];
const at = s => new Date(Date.now() - 600000 + s * 1000).toISOString();
const w = (f, es) => fs.writeFileSync(`${d}/${f}`, es.map(e => JSON.stringify(e)).join('\n') + '\n');
w('main.jsonl', [{ type: 'user', uuid: 'u1', timestamp: at(0), message: { content: 'look into the flaky build' } },
  { type: 'assistant', timestamp: at(1), message: { content: [{ type: 'text', text: 'Launching a scout for the build.' }] } }]);
w('agent-a1.jsonl', [{ type: 'user', timestamp: at(2), message: { content: 'find why the build flakes' } },
  { type: 'assistant', timestamp: at(5), message: { content: [{ type: 'text', text: 'The cache key misses the lockfile hash.' }] } }]);
const view = { session: 'x', transcript: `${d}/main.jsonl`, turns: [{ uuid: 'u1', at: 0, thread: 1 }], threads: {
  1: { label: 'flaky build', free: false, turns: ['u1'], agents: [{ id: 'a1', name: 'scout', role: 'implementer', running: true, transcript: `${d}/agent-a1.jsonl` }] },
  2: { label: 'docs pass', free: false, turns: [], agents: [] }, 4: { label: 'old topic', free: true, turns: [], agents: [] } } };
fs.writeFileSync(`${d}/view.json`, JSON.stringify(view));
fs.writeFileSync(`${d}/tv.py`, `import sys\nsys.stdout.write(open("${d}/view.json").read())\n`);
EOF
node "$SB/mk.mjs" "$SB"
(source "$W/test/sandbox.sh" "$SB/fake" $PORT; exec node "$W/test/fake-anthropic.js" $PORT >/dev/null 2>&1) & FP=$!
T="tmux -L tui-tabs-$PORT"
$T new-session -d -s s -x 100 -y 30 "bash -c 'source $W/test/sandbox.sh $SB $PORT; export PLAUDE_THREADVIEW=$SB/tv.py; cd $SB/proj; exec node $W/bin/claude-tui.js'"
sleep 6; $T send-keys -t s "hello" Enter; sleep 6
sel() { $T display -p -t s '#{@plaude_sel}'; }
check() { if eval "$2"; then echo "ok - $1"; else echo "not ok - $1"; fail=1; fi; }
$T capture-pane -p -t s > "$OUT/1-main.txt"; $T capture-pane -e -p -t s > "$OUT/1-main.ansi"
check "tab row above the input" "grep -A1 '  0 main   1 flaky build   2 docs pass   4 old topic' $OUT/1-main.txt | grep -q '^─'"
check "@plaude_sel 0 on main" "[ \"\$(sel)\" = 0 ]"
$T send-keys -t s M-1; sleep 1; $T capture-pane -p -t s > "$OUT/2-thread1.txt"
check "Alt+1 shows thread 1, agent labelled" "grep -q 'scout › The cache key' $OUT/2-thread1.txt && grep -q 'look into the flaky build' $OUT/2-thread1.txt && [ \"\$(sel)\" = 1 ]"
$T set -p -t s @plaude_req 2; sleep 1
check "@plaude_req 2 switches and is cleared" "[ \"\$(sel)\" = 2 ] && [ -z \"\$($T display -p -t s '#{@plaude_req}')\" ]"
$T send-keys -t s 'M-`'; sleep 1
check "Alt+\` goes back to thread 1" "[ \"\$(sel)\" = 1 ]"
Y=$(grep -n '0 main' "$OUT/1-main.txt" | cut -d: -f1)
$T send-keys -t s -l $'\e[<0;4;'"$Y"'M'; $T send-keys -t s -l $'\e[<0;4;'"$Y"'m'; sleep 1
check "click on 'main' in the tab row" "[ \"\$(sel)\" = 0 ]"
$T kill-server; kill $FP 2>/dev/null; rm -rf "$SB"
exit $fail

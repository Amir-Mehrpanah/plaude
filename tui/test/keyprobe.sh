#!/usr/bin/env bash
# Key delivery probe for Ctrl+Tab / Ctrl+digit (plan 06-ent-plaude-bandclick-keys).
# Run it by hand in a plain terminal (outside tmux). Three rounds, each waits for
# q: 1) no tmux, 2) scratch tmux with extended-keys on, 3) scratch tmux with
# extended-keys always. The scratch server has its own socket (-L keyprobe-scratch)
# and -f a temp conf, so the user's own tmux servers are not touched; it is
# killed after each round. Logs: /tmp/plaude-keyprobe-{raw,on,always}.log
set -u
here=$(cd "$(dirname "$0")" && pwd)
probe="$here/keyprobe.js"
sock=keyprobe-scratch
if [ -n "${TMUX:-}" ]; then
  echo "keyprobe: run this outside tmux (open a new plain terminal tab)" >&2; exit 2
fi
echo "== round 1/3: no tmux"
node "$probe" /tmp/plaude-keyprobe-raw.log
for mode in on always; do
  conf=$(mktemp /tmp/keyprobe-XXXX.conf)
  printf '%s\n' "set -s extended-keys $mode" "set -s terminal-features[90] '*:extkeys'" \
    'set -g status off' >"$conf"
  echo "== round: tmux extended-keys $mode"
  tmux -L "$sock" -f "$conf" new-session -s probe \
    "PLAUDE_PROBE_MODE=$mode node '$probe' /tmp/plaude-keyprobe-$mode.log"
  tmux -L "$sock" kill-server 2>/dev/null
  rm -f "$conf"
done
echo; echo "== results"; cat /tmp/plaude-keyprobe-raw.log /tmp/plaude-keyprobe-on.log /tmp/plaude-keyprobe-always.log

#!/usr/bin/env bash
# Key delivery probe for the tui tab-switch keys (plan 06-ent-plaude-bandclick-keys).
#   keyprobe.sh        outside tmux: 1) no tmux, 2) scratch tmux extended-keys on,
#                      3) scratch tmux extended-keys always
#   keyprobe.sh tmux   outside tmux: only the two scratch tmux rounds
#   keyprobe.sh        inside a tmux pane: just the probe, in this pane
# Each round waits for q. The scratch server has its own socket
# (-L keyprobe-scratch) and a temp -f conf, so the user's tmux servers are not
# touched; it runs with -vv (its logs go to /tmp/plaude-keyprobe-tmux/) so the
# keys tmux itself received are on record, and it is killed after each round.
# Probe logs: /tmp/plaude-keyprobe-{raw,on,always,pane}.log
set -u
here=$(cd "$(dirname "$0")" && pwd)
probe="$here/keyprobe.js"
sock=keyprobe-scratch
if [ -n "${TMUX:-}" ]; then
  exec node "$probe" /tmp/plaude-keyprobe-pane.log
fi
logs=(/tmp/plaude-keyprobe-on.log /tmp/plaude-keyprobe-always.log)
if [ "${1:-}" != tmux ]; then
  echo "== round: no tmux"
  node "$probe" /tmp/plaude-keyprobe-raw.log
  logs=(/tmp/plaude-keyprobe-raw.log "${logs[@]}")
fi
tlog=/tmp/plaude-keyprobe-tmux
rm -rf "$tlog"; mkdir -p "$tlog"
for mode in on always; do
  conf="$tlog/$mode.conf"
  printf '%s\n' "set -s extended-keys $mode" "set -s terminal-features[90] '*:extkeys'" \
    'set -g status off' >"$conf"
  echo "== round: tmux extended-keys $mode"
  mkdir -p "$tlog/$mode"
  (cd "$tlog/$mode" && tmux -vv -L "$sock" -f "$conf" new-session -s probe \
    "PLAUDE_PROBE_MODE=$mode node '$probe' /tmp/plaude-keyprobe-$mode.log")
  tmux -L "$sock" kill-server 2>/dev/null
done
echo; echo "== results"; cat "${logs[@]}"
for mode in on always; do
  echo "== keys tmux received ($mode)"
  grep -h 'complete key' "$tlog/$mode"/tmux-server-*.log 2>/dev/null | sed 's/^[0-9.]* //'
done

#!/usr/bin/env bash

input=$(cat)

# Claude hands this hook exact numbers -- model, context left, rate limits -- that
# are otherwise only reachable by parsing the rendered line back off a terminal.
# Keep a copy per session so plaude can read the numbers instead of the pixels;
# best effort, since a status line that fails to draw is worse than a stale file.
status_dir="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/statusline"
session_id=$(echo "$input" | jq -r '.session_id // empty')
if [ -n "$session_id" ]; then
  mkdir -p "$status_dir" 2>/dev/null &&
    printf '%s' "$input" > "$status_dir/.$session_id.tmp" 2>/dev/null &&
    mv -f "$status_dir/.$session_id.tmp" "$status_dir/$session_id.json" 2>/dev/null
fi

model=$(echo "$input" | jq -r '.model.display_name')
dir=$(echo "$input" | jq -r '.workspace.current_dir // .cwd')

# Show at most the last two path components, e.g. .../projects/nfl-xai
shorten_dir() {
  local full="${1/#$HOME/~}"
  local base="${full##*/}"
  local parent="${full%/*}"
  local grandparent="${parent%/*}"
  if [ -n "$grandparent" ] && [ "$grandparent" != "$parent" ]; then
    printf '.../%s/%s' "${parent##*/}" "$base"
  else
    printf '%s' "$full"
  fi
}
display_dir=$(shorten_dir "$dir")

branch=""
if git -C "$dir" --no-optional-locks rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  branch=$(git -C "$dir" --no-optional-locks branch --show-current 2>/dev/null)
  [ -z "$branch" ] && branch=$(git -C "$dir" --no-optional-locks rev-parse --short HEAD 2>/dev/null)
fi

remaining=$(echo "$input" | jq -r '.context_window.remaining_percentage // empty')
five=$(echo "$input" | jq -r '.rate_limits.five_hour.used_percentage // empty')
week=$(echo "$input" | jq -r '.rate_limits.seven_day.used_percentage // empty')

DIM='\033[2m'
RESET='\033[0m'

# The colours plaude draws these three figures in, so a session reads the same
# inside Claude as on plaude's tree. A copy of `CONTEXT_RAMP`, `context_level`
# and `pace_level` in plantui.py -- change one, change the other. Each is an SGR
# prefix, or DIM when there is nothing to colour by (no reset time, or one
# already past); plaude strips SGR before reading this line back off the pane.
read -r ctx_sgr five_sgr week_sgr < <(echo "$input" | jq -r '
  [33, 45, 50, 48, 46, 118, 190, 220, 208, 196, 52] as $ramp
  | def sgr: if . == null then "dim" else "\u001b[38;5;\($ramp[.])m" end;
    def pace($window):
      if (.used_percentage | type) != "number" or (.resets_at | type) != "number"
         or .resets_at <= now then null
      elif (.used_percentage | round) >= 100 then 10
      else ((now - (.resets_at - $window)) * 100 / $window
            | if . < 0 then 0 elif . > 100 then 100 else . end) as $expected
           | (4 + (((.used_percentage | round) - $expected) / 4 + 0.5 | floor))
           | if . < 0 then 0 elif . > 9 then 9 else . end
      end;
  [ (.context_window.remaining_percentage
     | if type == "number" then (if . < 0 then 0 elif . > 100 then 100 else . end
                                 | (100 - round) / 10 | floor) else null end),
    (.rate_limits.five_hour // {} | pace(5 * 3600)),
    (.rate_limits.seven_day // {} | pace(7 * 24 * 3600)) ]
  | map(sgr) | join(" ")')
[ "$ctx_sgr" = dim ] && ctx_sgr=$DIM
[ "$five_sgr" = dim ] && five_sgr=$DIM
[ "$week_sgr" = dim ] && week_sgr=$DIM

out="${DIM}${model}${RESET}"
out="${out} ${DIM}${display_dir}${RESET}"
if [ -n "$branch" ]; then
  out="${out} ${DIM}(${branch})${RESET}"
fi
if [ -n "$remaining" ]; then
  out="${out} ${DIM}|${RESET} ${ctx_sgr}Context left: $(printf '%.0f' "$remaining")%${RESET}"
fi

usage=""
[ -n "$five" ] && usage="${five_sgr}5h $(printf '%.0f' "$five")%${RESET}"
[ -n "$week" ] && usage="${usage:+$usage }${week_sgr}7d $(printf '%.0f' "$week")%${RESET}"
if [ -n "$usage" ]; then
  out="${out} ${DIM}|${RESET} ${usage}"
fi

# The thread cue: this session's live threads as a thread cue, note-glyph id plus topic, e.g.
# [♪docs, ♫cleaning-tests] ([-docs, -cleaning-tests] while muted; hooks/threads.py
# next to this script's target).
self=$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null) || self=${BASH_SOURCE[0]}
threads_py="$(dirname "$self")/hooks/threads.py"
if [ -n "$session_id" ] && [ -f "$threads_py" ]; then
  cue=$(python3 "$threads_py" cue --session "$session_id" 2>/dev/null)
  [ -n "$cue" ] && out="${out} ${DIM}|${RESET} ${cue}"
fi

printf "%b" "$out"

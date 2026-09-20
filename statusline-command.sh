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

out="${DIM}${model}${RESET}"
out="${out} ${DIM}${display_dir}${RESET}"
if [ -n "$branch" ]; then
  out="${out} ${DIM}(${branch})${RESET}"
fi
if [ -n "$remaining" ]; then
  out="${out} ${DIM}| Context left: $(printf '%.0f' "$remaining")%${RESET}"
fi

usage=""
[ -n "$five" ] && usage="5h $(printf '%.0f' "$five")%"
[ -n "$week" ] && usage="${usage:+$usage }7d $(printf '%.0f' "$week")%"
if [ -n "$usage" ]; then
  out="${out} ${DIM}| ${usage}${RESET}"
fi

printf "%b" "$out"

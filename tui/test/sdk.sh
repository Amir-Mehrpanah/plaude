#!/bin/sh
# Make the Agent SDK importable from a tui directory, without the network.
# Usage: sh sdk.sh [tui dir]   (default: the one this file is in)
# In order: what is already there; the copy install.sh put in $PLAUDE_TOOLS or
# ~/.claude/tools; `npm ci --offline`, from npm's cache, if node_modules is missing or
# empty. Only the version package-lock.json names will do. Exits 1, with the reason, if none works.
# node_modules is a real directory holding one link, @anthropic-ai (its own dependencies
# resolve beside the installed copy). Were node_modules itself the link, an `npm ci` here
# would empty the installed copy.
set -u
fail() { echo "tui: no Agent SDK: $*" >&2; exit 1; }
tui="$(cd "${1:-$(dirname "$0")/..}" && pwd)" || exit 1
nm="$tui/node_modules"
SDK=@anthropic-ai/claude-agent-sdk

command -v node >/dev/null 2>&1 || fail "no node on PATH"
field() { # <json file> <expression on j>
    node -e 'const j = JSON.parse(require("fs").readFileSync(process.argv[1], "utf8")); console.log(eval(process.argv[2]))' "$1" "$2" 2>/dev/null
}
version() { field "$1/$SDK/package.json" j.version; }
want=$(field "$tui/package-lock.json" "j.packages['node_modules/$SDK'].version") ||
    fail "$tui/package-lock.json names no version of it"

[ "$(version "$nm")" = "$want" ] && exit 0
# Links only: what they point at is never touched.
if [ -L "$nm" ]; then rm "$nm"; elif [ -L "$nm/@anthropic-ai" ]; then rm "$nm/@anthropic-ai"; fi

tried=""
for tools in "${PLAUDE_TOOLS:-}" "${HOME:-}/.claude/tools"; do
    from="$tools/tui/node_modules"
    if [ -z "$tools" ] || [ "$from" = "$nm" ]; then continue; fi
    got=$(version "$from")
    if [ "$got" = "$want" ] && [ ! -e "$nm/@anthropic-ai" ]; then
        mkdir -p "$nm" && ln -s "$from/@anthropic-ai" "$nm/@anthropic-ai"
        [ "$(version "$nm")" = "$want" ] && exit 0
        tried="$tried; linking $from failed"
    else
        tried="$tried; $from has ${got:-none}"
    fi
done

# npm ci empties node_modules before it knows whether it can fill it, so one with
# anything in it (perhaps a working SDK of another version) is left as it is.
if [ -n "$(ls -A "$nm" 2>/dev/null)" ]; then
    got=$(version "$nm")
    tried="$tried; $nm is in the way: a real directory with ${got:-no SDK}, left as it is"
elif ! command -v npm >/dev/null 2>&1; then
    tried="$tried; no npm on PATH"
elif out=$(cd "$tui" && npm ci --offline --ignore-scripts --no-audit --no-fund 2>&1) &&
     [ "$(version "$nm")" = "$want" ]; then
    exit 0
else
    tried="$tried; npm ci --offline failed: $(printf '%s\n' "$out" | grep -m1 -i error)"
fi
fail "$tui needs $want$tried. Run install.sh, or npm ci in $tui"

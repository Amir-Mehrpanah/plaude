#!/bin/sh
# The unit suite, from any cwd; exits with the suite's status.  Stdin is /dev/null so no test can block on the caller's.
# The environment the tests get is set up by tests/hermetic.py (imported by every module): temp HOME and
# CLAUDE_CONFIG_DIR, no PLANS_DIR, PLAUDE_TOOLS at this checkout, a test git identity, stub players.
# PLANS_DIR is also dropped here, before Python starts, so nothing reads the session's fence at import time.
# Then, when node is on PATH, the unit tests of the Claude Code replica in tui/. A test that imports
# src/app.js needs the Agent SDK in tui/node_modules (install.sh puts it there); without it that file is
# skipped, by name, rather than failed. Its side-by-side e2e (tui/test/e2e.sh) needs tmux and the real
# `claude` against a fake API and stays manual -- see tui/README.md.
unset PLANS_DIR
HERE="$(cd "$(dirname "$0")" && pwd)"
python3 -m unittest discover -s "$HERE" -q </dev/null
status=$?
if command -v node >/dev/null 2>&1; then
    TUI="$HERE/../tui"
    set --
    for t in "$TUI"/test/*.test.js; do
        if [ ! -d "$TUI/node_modules/@anthropic-ai/claude-agent-sdk" ] && grep -q "src/app.js" "$t"; then
            echo "tui: skipped ${t##*/} (needs tui/node_modules: run install.sh)" >&2
        else
            set -- "$@" "$t"
        fi
    done
    node --test "$@" </dev/null || status=1
else
    echo "tui unit tests skipped: no node on PATH" >&2
fi
exit $status

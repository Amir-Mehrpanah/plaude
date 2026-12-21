#!/bin/sh
# The unit suite, from any cwd; exits with the suite's status.  Stdin is /dev/null so no test can block on the caller's.
# The environment the tests get is set up by tests/hermetic.py (imported by every module): temp HOME and
# CLAUDE_CONFIG_DIR, no PLANS_DIR, PLAUDE_TOOLS at this checkout, a test git identity, stub players.
# PLANS_DIR is also dropped here, before Python starts, so nothing reads the session's fence at import time.
# Then the unit tests of the Claude Code replica in tui/. They need node and the Agent SDK, which
# tui/test/sdk.sh links from the installed copy when tui/node_modules lacks it (never from the network).
# Without them the run fails at once: plaude-land takes this status, and a skip is not a pass.
# The side-by-side checks (tui/test/e2e.sh, tui/test/parity) need tmux and the real `claude` against a
# fake API and stay manual -- see tui/README.md.
unset PLANS_DIR
HERE="$(cd "$(dirname "$0")" && pwd)"
sh "$HERE/../tui/test/sdk.sh" || { echo "tests/run.sh: nothing run, the tui tests cannot" >&2; exit 1; }
python3 -m unittest discover -s "$HERE" -q </dev/null
status=$?
node --test "$HERE"/../tui/test/*.test.js </dev/null || status=1
exit $status

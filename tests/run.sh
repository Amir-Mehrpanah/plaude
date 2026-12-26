#!/bin/sh
# The unit suite, from any cwd, its modules in parallel (tests/parallel.py); exits with the suite's status.  Stdin is /dev/null so no test can block on the caller's.
# The environment the tests get is set up by tests/hermetic.py (imported by every module): temp HOME and
# CLAUDE_CONFIG_DIR, no PLANS_DIR, PLAUDE_TOOLS at this checkout, a test git identity, stub players.
# PLANS_DIR is also dropped here, before Python starts, so nothing reads the session's fence at import time.
unset PLANS_DIR
HERE="$(cd "$(dirname "$0")" && pwd)"
exec python3 "$HERE/parallel.py" </dev/null

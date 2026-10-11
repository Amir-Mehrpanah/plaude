#!/bin/sh
# The unit suite, from any cwd; exits with the suite's status.  Stdin is /dev/null so no test can block on the caller's.
exec python3 -m unittest discover -s "$(dirname "$0")" -q </dev/null

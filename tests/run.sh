#!/bin/sh
# The unit suite, from any cwd; exits with the suite's status.
exec python3 -m unittest discover -s "$(dirname "$0")" -q

#!/bin/sh
# Serves this deck at http://localhost:8765 with caching off and opens it. Browsers remember the microphone permission
# for this address (choose "Allow on every visit"), unlike for a page opened as a file. Close this window to stop.
# Claude control: put ANTHROPIC_API_KEY=... in a .env file next to serve.py (never commit it).
cd "$(dirname "$0")" || exit 1
URL="http://localhost:8765/"
if curl -s -o /dev/null "$URL"; then open "$URL"; exit 0; fi
( sleep 1; open "$URL" ) &
exec python3 serve.py 8765 .

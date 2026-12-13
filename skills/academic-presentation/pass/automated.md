# Review pass: automated sweep

1. Serve the deck (`python3 serve.py 8765 <deck>` from the deck folder, or the launcher) and open it. A reload then always shows the latest files; after switching from another server, hard-reload once.
2. Paste `<skill-dir>/scripts/check_deck.js` into the page (browser JavaScript tool). It visits every slide and build and reports hook errors, titles that wrap, text outside the safe area (x 80–1520, bottom < 852) and slow `frame()` functions.
3. Fix, reload (`location.reload()`), run again until it reports nothing. Moving labels attached to animated points may legitimately touch the edge; check those by eye.

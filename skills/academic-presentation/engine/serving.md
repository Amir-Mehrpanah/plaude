# Engine: serving a deck

- Present from `start-deck.command` (or `python3 serve.py 8765 .`): localhost keeps the microphone permission, `Cache-Control: no-store` means a reload always shows the latest edit, and `/claude/*` relays voice requests.
- **Python's `http.server` backlog is 5**: a page's parallel requests sometimes fail and a script is silently missing (voice control then looks flaky). `serve.py` raises it to 128. Never present from a bare `python3 -m http.server`.
- **Browser caching hides edits**: the old script keeps running from cache and the change seems not to have happened. Serve with `no-store` (`serve.py`) and, after switching servers, hard-reload once (Cmd+Shift+R).
- **Deferred scripts run in order**: one stalled CDN request (KaTeX) holds the whole engine back. For a venue with bad Wi-Fi, present the bundled single file or vendor KaTeX locally.
- **file:// in an app's preview pane may render a static snapshot.** Serve the folder: `python3 -m http.server 8765 --directory <deck>`.
- Changing only the URL hash does not reload; use `location.reload()`.

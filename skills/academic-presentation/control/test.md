# Hands-free control: testing

- `python3 <skill-dir>/scripts/voice-test/make_clips.py <dir>` synthesises the cases in four accents with macOS `say`: commands alone, sentences containing a phrase, sentences with Claude-like sounds, and "Claude, …" requests.
- `node <skill-dir>/scripts/voice-test/probe.mjs <url> <accent> <dir>/` prints, per clip, both recognisers' raw output and the decision (command / Claude / nothing) without moving the deck. It is the fastest way to see why something misfires.
- End to end: serve the deck with `CLAUDE_MOCK=1 python3 serve.py 8799 <deck>`, then run `CLAUDE_TARGET="<a slide title>" node <skill-dir>/scripts/voice-test/e2e.mjs http://localhost:8799/ us <dir>/`. It plays each clip into the real page in headless Chrome and checks what the deck did.
- When the user reports that control is flaky, ask nothing: read `Deck.voice.recent` (raw results with word timings) and the panel log, reproduce with a clip, fix, re-run all accents.

# Hands-free control: adding a deck's own phrase

1. In the deck's `index.html`: `window.DECK_PHRASES = { lucky: ["i'm feeling lucky", "lucky draw"] };`
2. In the deck's script: `addEventListener('deck:lucky', () => …)`.
3. Prefer two or three distinctive words the small model knows; avoid words the presenter says in passing.
4. Add clips for it (and a sentence that contains it) to `<skill-dir>/scripts/voice-test/make_clips.py`, regenerate, run the end-to-end test (`control=test`).

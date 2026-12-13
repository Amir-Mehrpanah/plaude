# Scaffold a new deck

1. Run `python3 <skill-dir>/scripts/new_deck.py <project>/presentation --title "…"`. It copies `<skill-dir>/assets/deck-template/`.
2. Set `window.DECK_SECTIONS` in `index.html`. Labels become slide kickers; colours become the section accents.
3. Images: `python3 <skill-dir>/scripts/embed_images.py <deck>/assets/images.js name=path …` (images as data URIs). Prefer the source's own figures, and note their origin.
4. Run `git init` and commit a baseline.
5. Preview with the deck's own server: `python3 serve.py 8765 .` in the deck folder, or `start-deck.command`, or a `.claude/launch.json` entry. Caching is off there, so a reload always shows the latest files.

What the template holds (a dependency-free slide engine):
- `deck.js`: engine and helpers `U`.
- `deck.css`: theme tokens, chrome, step styles.
- `components.css`: reusable slide parts.
- `index.html`, `slides.js`: starter slides and their per-slide animations, with a pipeline, an embedding space, a live matrix, a list with a visual per item, a discussion slide and a summary.
- `assets/images.js`: images as data URIs.
- `snap.js`, `voice.js`: finger-snap and voice control.
- `serve.py`, `start-deck.command`: local server with caching off, and the Claude relay.

KaTeX and Google Fonts load from CDNs.

# The two example decks

Borrow working code from the decks this style was distilled from:
- `<skill-dir>/references/example-ssl-deck/`: a 39-slide, 30-minute talk on self-supervised learning.
- `<skill-dir>/references/example-pitch-deck/`: one slide per paper.

Each has a README that maps slide ids to what they demonstrate. Hooks are in the `.js` files, markup in `index.html`.

A name in backticks in an animation recipe (such as `simclr`) is a hook id. Search by hook id: `grep -n "Deck.register('simclr'" <skill-dir>/references/example-*/*.js`.

Starters named in a recipe (such as `arch`) are in `<skill-dir>/assets/deck-template/slides.js`.

# Animation recipe: embedding spaces

- A rounded panel with points; two views of an image = filled dot + ring of the same colour joined by a thin line (`pairEls`). Periodically re-augment (the pair jumps apart) and pull back with exponential decay.
- Collapse: tween the same points between healthy / single point / a line, and show the live 2×2 covariance and log-det next to it (`collapse`).
- Whitening: real ZCA whitening each frame (`U.whiten2`) while positives are pulled together, with an inset that shrinks without whitening to show collapse (`wmse`).
- Working versions (hook ids in the example decks): `invariance`, `collapse`, `wmse`.
- Starter: `pairs` in `<skill-dir>/assets/deck-template/slides.js`.

# Review pass: visual (every slide, last build)

Look at every slide at its last build, in light and dark. Use headless screenshots (`<skill-dir>/scripts/shot.mjs`), or inject the no-transition CSS and call `Deck.go(i, slide._steps)`.

Look for:
- overlapping labels or tiles;
- equations touching the progress bar;
- empty halves of slides;
- unbalanced line breaks (use `text-wrap: balance`);
- elements visible before their build;
- light and dark theme both readable;
- aliasing or grain in canvas/WebGL;
- letterbox bars on full-bleed slides;
- motion that seems to run backwards (wagon-wheel effect).

Colour language: every equation term and every label coloured by the same table across the deck.

Equations on their own row, next to what they describe, aligned consistently.

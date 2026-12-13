# Write and place equations

- **Equations only where they add something,** usually as the last build, after the animation has built the intuition.
- **Each equation sits in its own row, next to what it describes** (under its slider, beside its loss box). It must not touch a figure or the progress bar.
- Sweep placement across the deck once things settle.
- Colour the terms with the deck's one colour language.
- Markup: display `<div class="eq">…TeX…</div>`; inline `<span class="tex">…</span>`; in figures `U.label(..., {tex: true, display: true})`.
- Macros: `\R \E \T \Lc \dnse \scos \InfoNCE`. Add more in `MACROS` in `deck.js`.
- `.eq.left` left-aligns a display equation (the CSS also overrides KaTeX's own centring of `.katex`).
- KaTeX display equations inside labels have their margins removed (`.lbl .katex-display`), so label boxes are tight.

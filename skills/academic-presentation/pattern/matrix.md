# Animation recipe: matrices computed live

- Simulate features with an AR(1) latent (`x = ρx + √(1−ρ²)·noise`, ρ≈0.985) so values shimmer; standardise and compute the real matrix each frame.
- Tween the generating parameters per build (noise level → diagonal, mixing matrix → off-diagonals). Use `U.grid(...).set(i, j, v)`.
- Show the batch matrices feeding the result (Z⁽¹⁾, Z⁽²⁾ heat maps), outline the diagonal at the build that targets it, add meters for each loss term.
- Working versions (hook ids in the example decks): `barlow` (cross-correlation → identity), `bridge` (ZᵀZ vs ZZᵀ with sweeping row/column highlight), `simclr` (2n×2n cosine-similarity matrix from live angles).
- Starter: `matrix` in `<skill-dir>/assets/deck-template/slides.js`.

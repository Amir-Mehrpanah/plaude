# Engine: theme tokens and CSS classes

- Tokens (light + dark): `--bg --bg-2 --bg-3 --card --ink --ink-2 --ink-3 --line`.
- Semantic tokens: `--v1` (view 1/anchor, blue), `--v2` (view 2, orange), `--pos` (positive/pull, green), `--neg` (grey), `--rep` (repel/loss, rose), `--acc` (violet), `--hl` (amber); section accents `--s1…--s6`.
- Fonts: `--serif` Newsreader (headings, semibold 600), `--sans` Inter (body), `--mono` JetBrains Mono (small labels).
- SVG classes: `edge` (+ `thin dash pos rep acc v1 v2 line`), `node` (+ `v1 v2 acc pos`), `enc`, `lossbox`, `panel`, fills `f-*`, strokes `s-*`.
- Components (`components.css`): `.items/.item/.item-viz` (list with a visual per item), `.points/.pt`, `.tk` (summary), `.cardrow .card` (+ `.card-bar/.card-name/.card-anim/.card-text`), `.next-tag`, `.tag`, `.qline`.
- Built into `deck.css`:
  - title: `.title-wrap .display .lede .title-cite`;
  - dividers: `.divider .div-num .div-title .div-tag`;
  - discussion: `.discussion .q-wrap .q`;
  - outline: `.agenda .ag .ag-n .ag-t .ag-d`;
  - table: `table.cmp`;
  - `.chip`, `.card`, `.meter`, `.foot`.

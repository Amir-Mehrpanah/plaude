# Animation recipe: distributions and curves

Names in backticks such as `ratio` are hook ids of working versions in the example decks.

- Densities as filled paths, a ratio curve on top, the anchor moving slowly so everything re-shapes (`ratio`).
- Bound/ceiling bar charts that rise build by build (`ratio`, mutual-information bound).
- Training curves: animate a parameter `u` 0→1 over ~5 s, hold, ease back, repeat; derive scores, softmax and loss from `u` (`infonce`: a line-up of candidates with NCE and InfoNCE columns).
- Several curves that belong together come in at the same time; stagger only when the order means something.
- Distribution matching computed live: random 1-D projections tested against N(0,1) with a histogram per direction, points stepping down the statistic (`lejepa`).

# Animation recipe: contrastive dynamics on a circle

Names in backticks such as `temp` are hook ids of working versions in the example decks.

- Put embeddings on a unit circle (angles) and run actual gradient descent on InfoNCE (`nceGrad`, `trainer` in `slides-contrastive.js` of the SSL example deck): positives align, everything else spreads. Loop: train ~6 s, hold, scramble, repeat.
- Pull/push: anchor fixed, positive attracted, negatives repelled; occasionally kick a negative close (a hard negative) and draw arc arrows whose length shows force (`pullpush`).
- Temperature: a slider (auto-sweeping until touched) driving softmax bars and push arrows (`temp`); its equation sits under the slider, coloured like the bars.
- Live augmentations feeding the circle, with the names of the augmentations drawn (`simclr` in the pitch example deck).

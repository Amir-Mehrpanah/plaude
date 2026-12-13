# Engine: per-slide hooks

```js
Deck.register('slide-id', {
  init(slide) {},              // once (pre-run during idle time after load); build SVG/HTML here
  enter(slide, step) {},       // each time the slide becomes active; reset loops/state here
  step(slide, step, prev) {},  // after every build change; prev = -1 on enter. Set tween targets here
  frame(t, dt, slide) {},      // every animation frame while the slide is visible (and ~1s after leaving)
  leave(slide) {},
});
```
- Pattern: write state in `step()` (e.g. `A.to(step >= 2 ? 1 : 0, 2400)`), read it in `frame()`.
- Start an item's animation when it comes in: `if (step >= 2 && prev < 2) …`.
- Do not put CSS transforms on SVG elements that have a `transform` attribute: CSS wins and moves them. The engine only fades SVG builds for this reason.

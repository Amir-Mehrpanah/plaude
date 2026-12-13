# Animate a mechanism: alive, smooth, honest

- **Animate each method's mechanism** so the audience can follow it: views pulled together, matrices annealing, points spreading on a sphere, queues shifting. Every method slide should show the method's mechanism moving.
- **Alive but smooth.** Use continuous gentle motion with eased transitions: eased tweens, exponential decays, no jumps.
- **Slow enough to follow.** A cycle the audience must read takes 6–10 s.
- **Loops reset and repeat.** Run the mechanism, hold the result a moment, ease back or scramble, start again, so the slide is alive whenever the presenter looks back at it.
- **Every item that comes in brings something visual.** A list that only adds text lines is drab. Give each item a small animation (`.items .item` + `.item-viz`; recipe: `pattern=list`).
- **Prefer computing the real thing** on a toy problem (live covariance from actual points, real gradient descent on the actual loss) over hand-tweened fakes: they stay honest, they keep moving naturally, and the presenter can say "this is computed live".
- **Curves that belong together come in together.** Stagger only when the order means something.
- Watch for illusions: dots that speed up can seem to run backwards (wagon-wheel effect when speeds change). Vary spacing or speed smoothly.
- Keep each slide's `frame()` under about 1 ms: heavy math → fewer samples, precomputed tables (`U.gt()`), no DOM reads.

Recipes per kind of animation are routed by `pattern=…`.

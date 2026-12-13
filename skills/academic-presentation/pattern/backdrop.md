# Animation recipe: canvas backdrops

`canvas.field` behind title, dividers, discussion and end slides gives motion without clutter.

Markup, inside a slide: `<canvas class="field" data-mode="…" data-box="x y w h" data-seed="n"></canvas>`

Modes:
- `cluster`: points organise into clusters and back; `data-hold="1"` keeps them clustered. Use on the title.
- `whiten`: ellipse breathing between correlated and round.
- `contrast`: pairs attract, all repel.
- `drift`: slow constellation, good behind discussion questions.

On each divider, use a mode matching its section.

A title can preview the talk's structure: a Gaussian cloud sorting into one cluster per paper, coloured by family (hook `title` in the pitch example deck).

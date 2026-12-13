# Engine: helpers (`U`)

| helper | use |
|---|---|
| `U.svg(tag, attrs, parent)` / `U.html(tag, attrs, parent)` | create elements; `cls`, `text`, `html`, `style` keys |
| `U.label(fig, x, y, content, {tex, display, cls, step, until, dim, style})` | HTML label centred on (x, y) inside a `.fig`; `cls: 'l'`/`'r'` left/right anchor; `'mono'` small caps label; `'big'`/`'huge'` |
| `U.tex(el, src, display)` | render KaTeX into an element |
| `U.path(parent, d, cls, {arrow, draw})` | SVG path; `arrow: true` or a marker id (`'ah-pos'`, `'ah-rep'`, `'ah-acc'`, `'ah-v1'`, `'ah-v2'`); `draw: true` draws on |
| `U.trap(parent, cx, cy, w, h1, h2, cls)` | encoder-style trapezoid (`enc`, `enc v2`, `enc acc`) |
| `U.flow(path, {n, speed, r})` → `.tick(t)` | dots travelling along a path (call `tick` in `frame`) |
| `U.grid(parent, x, y, rows, cols, cell, gap)` → `.set(i, j, v)` | heat-map cells, `v` in [−1, 1] (diverging, theme-aware) |
| `U.thumb(fig, x, y, size, {img, square, step})` → `.view(v)` | round/square image with cross-fading augmentations |
| `U.tile(parent, item, size, {step, hue})` → `.move(x, y)`, `.view(v)`, `.ring(colour)` | image or emoji tile positioned by centre |
| `U.view(rng, strength)` | random augmentation `{transform, filter}` (crop, flip, colour, grey, blur) |
| `U.tw(v)` → `.to(target, ms)`, `.set(v)`, `.v` | eased tween |
| `U.rng(seed)`, `U.gauss(r)`, `U.gt()` | seeded RNG, Gaussian, fast Gaussian from a table |
| `U.softmax`, `U.whiten2(points)`, `U.cov2(points)` | small math used by the animation recipes |
| `U.heat(v)`, `U.mix(a, b, p)` | theme-aware colours via `color-mix()` |
| `U.ease`, `U.smooth`, `U.lerp`, `U.clamp`, `U.wrap` | easing and maths |

`.lbl` (the labels `U.label` makes) centres with the `translate` property; set `left/top`, never `transform`, to position labels.

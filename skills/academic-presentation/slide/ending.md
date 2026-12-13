# The ending slide

- A single final question page: philosophical and artistic yet informative on a second look, interactive and morphing, minimalist and without text. An art piece.
- Spend real design time on it. It assembles, turns, loops, and reacts to touch, drag and click.
- Build it full-window in WebGL (`data-bleed`). Blur and filter shadows so they are neither grainy nor aliased, and tone down streaks.
- Keep about 1 ms of CPU per frame; the GPU does the rest.
- Working example: hook `end` in `<skill-dir>/references/example-ssl-deck/` (a point cloud whose two shadows form two pictures, from shadow maps: density splats plus nearest occluder; ray-marched light shafts in haze).

# Build slides: clean, bold, readable

- Headings in a **semibold serif** (Newsreader 600), body in Inter, small labels in JetBrains Mono. No thin display serif: it is hard to read.
- **Nothing overflows.** Titles fit on one line. Text stays inside x 96–1504 and above the progress bar (bottom ≈ 850). Use `text-wrap: balance`.
- Bold serif runs wide: re-check that titles stay on one line (~40 characters at 62px) and large display titles still fit after any font change.
- Small layout details:
  - right-align secondary descriptions in two-column rows;
  - centre text when the subtitles are gone;
  - centre a high-sitting group vertically.
- **Rendering quality is part of the design.** Canvas and WebGL render at device pixel ratio. Shadows and gradients are filtered, so that nothing looks grainy, aliased or streaked. Full-window slides have no letterbox bars (`data-bleed`).
- Light and dark themes must both read well. The engine handles tokens; check your custom colours.

Before writing an animation, read its recipe (routed by `pattern=…`); the engine API is routed by `engine=…`.

# Engine: the stage

- Fixed 1600×900 stage, scaled to fit the window (letterboxed). Position everything in stage pixels.
- Slide padding: 60px top, 96px left/right. Usable content box: x 96–1504; keep text above y ≈ 850 (progress bar at y ≈ 870).
- `<div class="fig" style="left:96px;top:236px;width:1408px;height:560px"><svg viewBox="0 0 1408 560"></svg></div>` gives a 1:1 coordinate system for SVG and HTML labels inside it.

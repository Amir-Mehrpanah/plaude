# Engine: slides, sections, builds

```html
<section class="slide" id="barlow" data-sec="methods" data-title="Barlow Twins" data-steps="4">
  <h2>Barlow Twins</h2>
  <p class="sub">Zbontar et al., 2021</p>
  ...
  <aside class="notes"><p>Speaker notes (not shown on the slide).</p></aside>
</section>
```
- `id` links the slide to its hook in `slides.js`.
- `data-sec` picks a section from `window.DECK_SECTIONS` (set in `index.html`): its label becomes the small kicker above the title, its colour the accent (`--sec`), and the progress bar is segmented by section.
- `data-kicker="…"` overrides the kicker text. Class `bare` = no kicker (title, dividers, end slide).
- `data-title` is the name shown in the overview (`o`) and presenter window. Keep it equal to the visible title.
- `data-chrome="off"` hides progress bar and counter (title and end slides).
- Builds: any element with `data-step="k"` appears at click k (k=0 = visible on entry, animated in).
- `data-until="m"` hides it again after build m. `data-dim="k"` dims it from build k (`soft` class = lighter dim).
- If a hook creates `data-step` elements in JS, also set `data-steps="N"` on the section (the engine recomputes after `init`, but the attribute documents intent).
- `.stagger > *` children rise in one after another when the slide enters.
- `data-auto="d1 d2 …"` on the section: seconds to wait before each build plays by itself.
- `data-bleed` on the section lets a full-bleed canvas extend past the 16:9 stage to fill the window (no letterbox bars on 16:10 screens); size the canvas from `Deck.view` (`{s, tx, ty, vw, vh}`) in its resize handler.
- Inline `style.opacity` on an element with `data-step` overrides the build (it shows before its click). Put the step on a wrapping `<g>`/`<div>` and animate opacity on the child.

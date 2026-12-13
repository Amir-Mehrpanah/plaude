# Engine: screenshots and checks

- `node <skill-dir>/scripts/shot.mjs <url> <outdir> <i>:<step>:<ms>[:dark] …`, for example `node <skill-dir>/scripts/shot.mjs http://localhost:8765/ shots 7:2:5000 7:2:5000:dark`. It drives each slide's `frame()` in headless Chrome, so it works with any pane hidden.
- **Headless and hidden pages don't run requestAnimationFrame normally**, so plain screenshots show stalled or half-faded slides. Drive `frame()` yourself (`shot.mjs`) instead of waiting.
- **Hidden preview panes throttle animation.** Screenshots then lag one action behind and catch mid-transition states. For layout checks inject this CSS, take a tiny screenshot first, then the real one:
  `.slide,.slide *{transition:none!important;animation-duration:0s!important} .slide{filter:none!important}`
- Never `await`/`setTimeout` in test scripts; drive `frame()` manually.

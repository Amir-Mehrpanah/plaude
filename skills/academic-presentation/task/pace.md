# Pace a deck: builds that play themselves

- Put `data-auto` on every slide with builds, so the builds play themselves within the slide's budget.
- Slides that should wait for the presenter (a slider to play with, a table) have no `data-auto`.
- `data-auto="d1 d2 …"` on the slide's `<section>`: seconds to wait before each build plays by itself (one number = every build; default 4 s).
- Size the delays from the talk length and leave wiggle room: let the builds finish at roughly half to two-thirds of each slide's budget.
- When the user asks to change the waits by a percentage, scale every delay.
- A step forward restarts the clock from there; stepping back hands that slide to the presenter for the rest of the visit. The pending step dot fills while it waits. `a` toggles auto-builds.
- **Builds play themselves; slides don't.** Never auto-advance to the next slide: the presenter only moves between slides, and moving on is always the presenter's choice (key, click, snap, voice).

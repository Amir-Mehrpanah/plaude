# Animation recipe: pipelines and architectures

- Nodes (`svg circle.node`), encoders (`U.trap`), loss box (`rect.lossbox`), edges with `U.path(..., {arrow: true})` and `U.flow(path)` dots running along them.
- Reveal one stage per build (views → encoder → projector → loss → equation).
- The last build can show what happens after training: dim the training-only parts (`data-dim`) and highlight what is kept.
- Working versions (hook ids in the example decks): `anatomy` (generic twin pipeline), `moco` (student/teacher, EMA track, FIFO queue that shifts every 1.5 s), `cmc` (two view-specific encoders feeding a shared space).
- Starter: `arch` in `<skill-dir>/assets/deck-template/slides.js`.

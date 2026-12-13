---
name: academic-presentation
description: Build and revise animated HTML slide decks for academic talks (reading groups, journal clubs, paper or survey presentations, paper pitches, seminars, lectures, thesis and conference talks) in the user's established style. Intuition first, each method's mechanism animated live, plain wording, few words, one colour language for equations and figures, bold readable type, paced to the talk length, controlled hands-free by finger snaps, spoken phrases or "Claude, …" requests, checked in a browser, kept under git, and bundled into one offline file to share. Use this whenever the user asks for slides, a deck, a presentation, a talk or one-slide pitches about a paper, method, survey or research topic, or asks to change, review, pace, polish, share or present such a deck, even if they never say "HTML" or "animated".
---

# Academic presentations

Animated HTML slide decks for academic talks in the user's established style, built on the engine bundled in `assets/deck-template/`.

This file holds no rules. The skill's content is a set of small files selected through `routing.json`, so that an agent receives only the rules for its task. It is delivered with:

```
python3 ~/.claude/skills/relay/scripts/relay.py resolve academic-presentation dim=value ...
```

`python3 ~/.claude/skills/relay/scripts/relay.py describe academic-presentation` lists the dimensions and their values:

- `task`: the kind of work (plan, scaffold, build, word, equation, animate, pace, review, control, share, revise, handover).
- `unit`: the level being planned or built (deck, section, slide).
- `talk`: a talk format with its own rules (pitch, shared).
- `slide`: a slide kind with its own rules (discussion, ending, fun).
- `pattern`: one animation recipe.
- `engine`: one topic of the engine reference.
- `control`: one topic of snap and voice control.
- `pass`: one review pass.

Tools and assets, used in place by the routed files:

- `assets/deck-template/`: the engine and starter deck that `scripts/new_deck.py` copies.
- `scripts/`: `new_deck.py`, `embed_images.py`, `check_deck.js`, `shot.mjs`, `bundle.py`, `fetch_voice_model.py`, `voice-test/`.
- `references/example-ssl-deck/`, `references/example-pitch-deck/`: two working decks.

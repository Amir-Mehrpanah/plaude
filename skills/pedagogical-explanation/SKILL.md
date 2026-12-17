---
name: pedagogical-explanation
description: How to explain a concept, method, result or field that is new to its audience so that it is actually learned - slowly, with the reader's assumed background checked instead of presumed, every new term defined before use, a motivating example before the formalism, then intuition, precise statement, boundary cases and comprehension checks. Use this skill whenever the user wants to learn something unfamiliar ("explain X", "teach me X", "I'm new to X", "help me understand", "intro to X", "walk me through"), whenever the user prepares to teach or write for newcomers (tutorial, lecture notes, primer, talk), and whenever slides or any text for an audience is drafted or reviewed and may use undefined terms - run its term audit, also when another skill or agent calls it. Any topic. Pair it with academic-presentation in one relay call for decks. Do not use for factual lookups, debugging, summaries, proof checking, or research-paper prose (academic-writing governs that).
---

# Pedagogical explanation

Rules for explaining something new so that it is learned: a slow pace, a ledger of the terms the explanation
relies on, assumptions about the reader checked before they are used, and a fixed order from example to
statement to checks. This file holds no rules. They are small files selected through `routing.json` and
delivered by the relay:

```
python3 ~/.claude/skills/relay/scripts/relay.py describe pedagogical-explanation
python3 ~/.claude/skills/relay/scripts/relay.py resolve pedagogical-explanation dim=value ...
```

Dimensions:

- `task`: explain (the reader is in the conversation), write (for an audience that is absent), audit (find
  undefined terms in an existing draft; returns numbered issues, never a rewrite).
- `step`: one step of the explanation (probe, map, motivate, picture, state, apply, boundary, connect, quiz).
- `medium`: chat, document, slides.
- `topic`: math, procedure, nontechnical, spatial.
- `caller`: agent, when the work is briefed by an orchestrator or another skill and the user cannot be asked.

Examples:

- Teach the user a concept in chat: `task=explain medium=chat topic=math step=probe`.
- Audit a deck before it is shown, with the slide wording rules in the same call:
  `resolve academic-presentation pass=wording + pedagogical-explanation task=audit medium=slides caller=agent`.
- Plan a teaching talk: `resolve academic-presentation task=plan unit=deck + pedagogical-explanation task=write medium=slides`.
- A proof inside an explanation: add `+ rigorous-math task=prove output=formal`.

Read the returned files in order and follow only those. An orchestrator pastes them into the working agent's
brief; the working agent is never told to read this skill.

Layout: `core.md` (sent with every request), `shared/`, `task/`, `step/`, `medium/`, `topic/`, `caller/`
(one file per dimension value).

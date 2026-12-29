---
name: coding
description: Default rules for changing code - what goes in config files, what to log and where, when a test is added, and how large one change may be. Use whenever code is about to be written, fixed, refactored or reviewed, and whenever an agent is briefed to change code, in any language or project. A project's own instructions and the brief win where they differ.
---

# Coding

Defaults for every code change. This file holds no rules; they are selected by `routing.json` and
delivered by the relay. Get them all, before the first edit:

```
python3 ~/.claude/skills/relay/scripts/relay.py resolve coding rule=config,logging,tests,scope
```

One dimension, `rule` (config, logging, tests, scope): name fewer values only when the brief
already settles the others. An implementer agent runs the command above itself; an orchestrator
briefing any other agent that changes code puts the command, or its output, in the brief.

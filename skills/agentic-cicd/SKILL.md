---
name: agentic-cicd
description: File a bug or feature request as a GitHub issue from any chat, for the project being worked on or for a tool the user uses, and pass the user's answers on to the agent that works on it. Also set up any GitHub repository so that an issue starts a Claude agent that makes the change, tests it and offers it on a beta branch of its own, while the owner alone decides what is merged. Use when the user wants a feature requested or a bug reported on GitHub, says a tool they use has a bug or should do something new, asks what the agent said on an issue or answers it ("ok", "change this", "undo it", "merge it"), or wants issues handled by an agent, or such a setup changed, switched on or switched off. Not for a bug or feature the user wants built right here in the chat.
---

# agentic-cicd

Issues in, one tested beta branch per issue out. This file holds no procedure.
Get the content through the relay, for the task at hand:

```
python3 ~/.claude/skills/relay/scripts/relay.py describe agentic-cicd
python3 ~/.claude/skills/relay/scripts/relay.py resolve agentic-cicd task=request
python3 ~/.claude/skills/relay/scripts/relay.py resolve agentic-cicd task=answer
python3 ~/.claude/skills/relay/scripts/relay.py resolve agentic-cicd task=set-up
```

`templates/` holds the files a project gets, `scripts/fill.py` fills them with its values.
After any change: `relay.py check agentic-cicd --strict`.

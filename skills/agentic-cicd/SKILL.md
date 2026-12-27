---
name: agentic-cicd
description: Set up a GitHub repository, of any software, so that an issue starts a Claude agent that fixes the bug or builds the feature, tests it and merges it into a beta branch, while the owner alone decides what reaches the main branch. Use when the user wants issues handled by an agent on GitHub, or wants to change, switch on or switch off such a setup.
---

# agentic-cicd

Issues in, tested changes on a beta branch out. This file holds no procedure.
Get the content through the relay, for the task at hand:

```
python3 ~/.claude/skills/relay/scripts/relay.py describe agentic-cicd
python3 ~/.claude/skills/relay/scripts/relay.py resolve agentic-cicd task=set-up
```

`templates/` holds the files a project gets, `scripts/fill.py` fills them with its values.
After any change: `relay.py check agentic-cicd --strict`.

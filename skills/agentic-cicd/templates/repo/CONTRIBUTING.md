# Contributing

Open an issue: Bug or Feature. An agent (Claude, on GitHub's machines) works on it.
If your Claude has the skill `agentic-cicd`, just tell it in any chat: it writes the issue, or your answer to the
agent, and posts it after your yes.

## How it works

- The owner's issues start the agent at once. Anyone else's start it when the owner adds the label `agent`.
  After that only the owner's comments on the issue start it again.
- **Bug:** it writes a failing test, then the fix.
- **Feature:** it comments what it would build and waits for the owner's OK in a comment.
- Its change is one pull request to the beta branch, `[[BETA]]`. GitHub merges it as one commit when the
  tests pass. A change to a file with an owner in `.github/CODEOWNERS` also waits for the owner's review.
- The agent then comments how to try the beta. The owner answers on the issue: ask for a change, a rollback,
  or to take it to [[MAIN]]. For [[MAIN]] the agent only opens the pull request; the owner merges it.
- Issues run side by side. Comments on one issue are handled one after another.

Before adding the label or commenting on someone else's issue, the owner reads its source (Edit shows it):
hidden text reaches the agent too. If such an issue is edited after the owner added the label, the run stops
with an error: read it again, then remove the label and add it again.

## Setup

The skill `agentic-cicd` sets this up, changes it and switches it off. The files in `.github/` come from its
templates and the values in `.github/agentic-cicd.json`: change a value or a template and fill them again.

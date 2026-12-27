# Contributing

Open an issue: Bug or Feature. An agent (Claude, on GitHub's machines) works on it.
If your Claude has the skill `agentic-cicd`, just tell it in any chat: it writes the issue, or your answer to the
agent, and posts it after your yes.

## How it works

- The owner's issues start the agent at once. Anyone else's start it when the owner adds the label `agent`.
  After that only the owner's comments on the issue start it again.
- **Bug:** it writes a failing test, then the fix.
- **Feature:** it comments what it would build and waits for the owner's OK in a comment.
- Each issue has its own branch, `beta-<issue number>`: `agentic-cicd` plus this one change, with a pull request to
  `agentic-cicd`. When the tests pass, the agent comments how to try it.
- The owner tries it, then asks for a change on the issue, merges the pull request (squash, with the button or by
  asking Claude in a chat), or closes it to drop the change. The agent never merges.
  Only admins can merge, and GitHub calls it a bypass of the rules: look that the checks are green first.
- On the issue the owner can also ask to bring the beta up to date with `agentic-cicd`, or to undo a change that is
  merged: the agent opens a pull request for that.
- After a pull request is closed without merging, the next change starts anew from the base, unless the owner asks for
  the dropped work back.
- **A bug in a beta** goes in a comment on that beta's issue: `beta-12` belongs to issue 12.
- If two betas change the same lines, the owner decides which goes first.
- Issues run side by side. Comments on one issue are handled one after another.

Before adding the label or commenting on someone else's issue, the owner reads its source (Edit shows it):
hidden text reaches the agent too. If such an issue is edited after the owner added the label, the run stops
with an error: read it again, then remove the label and add it again.

## Setup

The skill `agentic-cicd` sets this up, changes it and switches it off. The files in `.github/` come from its
templates and the values in `.github/agentic-cicd.json`: change a value or a template and fill them again.
`BASE` there is the branch the betas start from, now `agentic-cicd`. It is normally the main branch; to move it, change that value.

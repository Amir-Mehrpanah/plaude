# Contributing

Open an issue: Bug or Feature. An agent (Claude, on GitHub's machines) works on it.
With plaude installed, just tell Claude in any chat: it writes the issue, or your answer to the agent, and posts
it after your yes (skill `plaude-issue`).

## How it works

- The owner's issues start the agent at once. Anyone else's start it when the owner adds the label `agent`.
  After that only the owner's comments on the issue start it again.
- **Bug:** it writes a failing test, then the fix.
- **Feature:** it comments what it would build and waits for the owner's OK in a comment.
- Its change is one pull request to the beta branch, `agentic-cicd`. GitHub merges it as one commit when the
  tests pass. A change to a file with an owner in `.github/CODEOWNERS` also waits for the owner's review.
- The agent then comments how to try the beta. The owner answers on the issue: ask for a change, a rollback,
  or to take it to main. For main the agent only opens the pull request; the owner merges it.
- Issues run side by side. Comments on one issue are handled one after another.

Before adding the label or commenting on someone else's issue, the owner reads its source (Edit shows it):
hidden text reaches the agent too. If such an issue is edited after the owner added the label, the run stops
with an error: read it again, then remove the label and add it again.

## Setup, once, by the owner

1. Create the branch `agentic-cicd` with these files and push it. Wait until `tests` has run there once:
   only then can its checks be chosen in step 6.
2. Install the [Claude GitHub App](https://github.com/apps/claude) on this repository only.
3. Run `claude setup-token`. Save the token under Settings > Secrets and variables > Actions as
   `CLAUDE_CODE_OAUTH_TOKEN`. It lasts a year.
4. Create the label `agent`.
5. Settings > General > Pull Requests: allow auto-merge, and squash merging with the default message
   "Pull request title and description": a rollback finds an issue's commits by it.
6. Settings > Rules > Rulesets, a branch ruleset `beta` on `agentic-cicd`, active, bypass: Repository admin.
   - Restrict deletions, block force pushes.
   - Require a pull request: 0 approvals, review from Code Owners, merge method squash only.
   - Require status checks: `tests (3.10)` and `tests (3.12)`, source GitHub Actions.
     Leave "up to date before merging" off, or pull requests made side by side get stuck.
7. A second ruleset `main` on `main`, active, bypass: Repository admin.
   - Restrict updates, restrict deletions, block force pushes. The agent then cannot change main.
8. Last, put `.github/workflows/agent.yml` and `.github/ISSUE_TEMPLATE/` on main: this switches the agent on.
   GitHub reads both only from there, so copy them again after a change. The rest, such as
   `.github/agent.md`, is read from the beta branch.

Try it with a small bug, then with an issue that changes `tests/run.sh`: that pull request must wait for you.
To switch the agent off, disable the workflow `agent` in the Actions tab.

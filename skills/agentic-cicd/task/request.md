# File a bug or a feature request as a GitHub issue

1. **Find `R`**, the repository of the project or tool. Put a form's path or a label from it into a command only
   in single quotes, and never use one that has a `'` or a line break itself.
2. **Already there?** `gh issue list -R R --state open --search '<words>'`. If so, show its link and offer to comment on
   it instead. A bug in a beta, a branch `beta-<n>`, always goes in a comment on issue `<n>`: ask which version or beta they use.
3. **Write it.** List the forms with `gh api repos/R/contents/.github/ISSUE_TEMPLATE --jq '.[].path'` and read the one that fits:
   `gh api 'repos/R/contents/<path>' -H 'Accept: application/vnd.github.raw'`. Write a short title, and as body one
   `### <label>` heading per field with its text below; a form that ends in `.md` is itself the body to fill. Without a form, say for a bug what happened, what was
   expected and the steps to see it; for a feature, what is wanted and what it would help to do. Fill it from
   the chat and ask only for what you cannot know. If a field wants a command's output, and the command only
   reads, run it and put the output in a code block.
4. **Post it**, then give the link.
5. **Say what comes next.** `gh api repos/R/actions/workflows/agent.yml --jq .state` prints `active` if an agent works on issues.
   Its owner is the `OWNER:` line of `.github/workflows/agent.yml`, read like a form. If that is the signed-in user
   (`gh api user --jq .login`), the agent starts now: it fixes a bug, and for a feature it first proposes and
   waits for an OK. Anyone else's issue waits until the owner adds the label `agent`. Never add that label
   yourself. Without such a file, say that the issue waits for the project's maintainers.

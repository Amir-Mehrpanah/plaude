# Set up the issue agent of a repository

`R` is the repository's `owner/name`; `gh` must be signed in as an admin of it. A git rule of the project wins.
A setup in place is changed the same way: new values, then steps 2 to 4 for what differs. Its values, `.github/agentic-cicd.json`,
are on its base branch, not always in the checkout. After `git fetch origin`, look on every branch:
`git for-each-ref --format='%(refname)' refs/remotes/origin | while read -r b; do git show "$b:.github/agentic-cicd.json" 2>/dev/null && echo "^ $b"; done`.
Of several, the one that the `BASE` (once `BETA`) in its own file names counts. Never put a branch name with a quote or `$` into a command; ask for another branch.
**From one shared beta (`BETA`) to a beta per issue:** first the owner merges or closes the agent's open pull requests. Rename `BETA` to `BASE`: the old branch while it holds work `MAIN` lacks, else `MAIN`. After step 4 delete this setup's old rulesets `beta` and `main`, and `gh api -X PATCH repos/R -F allow_auto_merge=false`.

1. **Values.** Read how the project is tested (its CI, scripts, docs) and propose the values, as JSON. Ask only what you cannot find.
   - `PROJECT`, `MAIN` (the stable, default branch), `BASE` (where betas start and are merged, normally `MAIN`), `OWNER`: the exact login of the one
     person the agent obeys (`gh api user --jq .login` if it is the user), who needs write access.
   - `TEST`: one plain command without quotes, commas or `&&`; if the project needs more, a script of its own.
   - `AGENT_COMMANDS`: a list of what else the agent must run to build and test, like `go build *`, `go test *` (`*`: any
     arguments), since all that is not listed is refused; `git`, `gh`, `date` and `sleep` are in. `MODEL`: `opus` or another.
   - Lists of YAML lines, `[]` if none: `AGENT_SETUP` and `TEST_SETUP`, the steps that install what the tests need;
     `TEST_MATRIX`, the job's `strategy:`. Pin each action to a full commit hash.
   - `CHECKS`: the names of the GitHub Actions checks that must pass, `tests` or, with a matrix, `tests (3.12)`.
   - `PROTECTED`: CODEOWNERS lines, with `@OWNER`, for all that decides how tests run or that a setup step runs: runner,
     config, package manifest, build file. Without them the agent could change its own judge. Test files need none.
   - `FORM_NOTE`, one line on what to leave out of an issue; `BUG_FIELDS`, more fields of the bug form, or `[]`.
2. **Show.** Run `python3 ~/.claude/skills/agentic-cicd/scripts/fill.py <values.json> <new temporary folder>`. Compare its `repo/`
   with `BASE`. Merge into files the project has, never replace them: add to CONTRIBUTING, and keep existing CODEOWNERS lines above ours, since the last match wins. If its own CI runs the tests, leave out `tests.yml`.
   Show the user the values, the files, and what step 4 changes on GitHub. Say that the ruleset lets
   whoever can write, the agent too, merge into `BASE` and `MAIN` by a pull request with passed checks, and only admins past it; the agent does so only when `OWNER` replies "ok" or "merge with `MAIN`". Wait for their yes.
3. **Base branch.** In a worktree on `BASE`, commit the files and the values as `.github/agentic-cicd.json`; push. If `BASE` is `MAIN`, a new `agent.yml` waits for step 6.
   On a refused workflow file, the user runs `gh auth refresh -s workflow`. When the tests have run, `CHECKS` must be among
   `gh api repos/R/commits/BASE/check-runs --jq '.check_runs[].name'`, and they must pass.
4. **GitHub.** List what is there first (`gh api repos/R/rulesets`): change one of the same name with `-X PUT .../rulesets/<id>`.
   - `gh label create agent -R R`; also `bug` and `enhancement` if missing.
   - `gh api -X PATCH repos/R -F allow_squash_merge=true -F allow_merge_commit=true -f squash_merge_commit_title=PR_TITLE -f squash_merge_commit_message=PR_BODY`
   - `gh api repos/R/rulesets --input <folder>/rulesets/base.json`. If GitHub refuses it (some plans lack
     rulesets for private repositories), stop: without it nothing holds the agent back.
5. **By the user.** Install https://github.com/apps/claude on this repository only. In their own terminal, never in the chat:
   `claude setup-token`, then `gh secret set CLAUDE_CODE_OAUTH_TOKEN -R R`. It lasts a year. `gh secret list -R R` shows it is there.
6. **Switch on, with a yes of its own.** Say that from now on each issue of `OWNER` starts a run on their Claude subscription.
   Then put `.github/workflows/agent.yml` and `.github/ISSUE_TEMPLATE/`, as on `BASE`, on `MAIN`, the way the project does: GitHub reads both only there. A workflow file
   on both must be the same on both, or GitHub refuses the agent's pushes: change both together, while no run is going (`gh run list -R R -w agent`). Suggest a small bug first.

**Switch off:** `gh workflow disable agent -R R`; `enable` switches it on again. To remove it, after a yes to the list: delete the two from `MAIN`, the ruleset, the secret, and each `beta-<n>` no longer wanted.

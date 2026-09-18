# plaude

A terminal UI (`plantui.py`) and CLI (`plantree.py`) for a hierarchical plan tree
kept as markdown files under `~/.claude/plans`. Stdlib-only Python (3.6 floor),
plus `tmux` for the `plan-<id>` sessions the TUI opens.

## Live paths

The installed entry points are `~/.local/bin/plaude` and `~/.local/bin/plans`,
two-line bash wrappers that `exec /usr/bin/python3` against
`~/.claude/tools/plantui.py` and `~/.claude/tools/plantree.py` respectively.
`plantui.py` inserts its own directory onto `sys.path` before importing
`plantree`, so the two `.py` files must stay co-located.

`bin/plaude` and `bin/plans` in this repo are **copies** of those live shims,
not the installed thing — diffed against `~/.local/bin/*` when committed, not
regenerated from this repo. Nothing here installs them; that's the job of the
`plaude-install` plan node (config-dir resolver, interpreter probe, `plans
doctor`, an actual installer).

## What's not here

The plan tree itself (`~/.claude/plans`), the log, fold state, and everything
else `plantui.py`/`plantree.py` read or write under `~/.claude` are the user's
working data, not source, and stay untracked. So does
`~/.claude/statusline-command.sh` — the contract `STATUS_LINE_RE` and friends
parse, which lives outside this root and is inventoried by `plaude-install`.

## The planner agent

`agents/planner.md` is tracked here and installs to `~/.claude/agents/planner.md`.
It is not optional: nine seed strings in `plantui.py` tell a session to "use the
planner agent", and with the file absent those seeds do not fail — they name an
agent that does not exist and the session quietly plans without it.

Like `bin/`, the tracked copy is a copy: the live file is the one Claude Code
reads, and the two can drift without `git status` seeing it. Diff them before
committing a change to either. `plaude-install` is what retires that, by making
the installer the only thing that writes the live path.

## Commit convention

Commits that land a fix or change described by a plan node carry a trailer:

    plan: <node-id>

so a commit can be traced back to the node explaining why the change was
made, and a node's claim can be checked against a diff. Git carries the diff
and the order things changed; the plan tree carries why and what was
rejected — neither replaces the other.

The join runs both ways: a node flipped to `status: done` names the commit that
landed it in its `note:` — the short hash beside the date, `landed 5351b4a
2026-09-18`. `agents/planner.md` is where that rule is written.

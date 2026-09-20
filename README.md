# plaude

A terminal UI (`plantui.py`) and CLI (`plantree.py`) for a hierarchical plan tree
kept as markdown files under `~/.claude/plans`. Stdlib-only Python (3.6 floor),
plus `tmux` for the `plan-<id>` sessions the TUI opens.

## Live paths

The installed entry points are `~/.local/bin/plaude` and `~/.local/bin/plans`,
both **symlinks to `bin/plaude-shim`** in this repo. That one script picks its
module from the name it was invoked under — `plaude` → `plantui.py`, `plans` →
`plantree.py` — so the two entry points cannot drift from each other, and a
third is one `case` arm and one more symlink rather than a third copy to keep in
step. It is not a package in any sense: those two names on `$PATH` are the whole
install, and they exec the `.py` files where they sit, so a `git pull` here is
already an update.

`plantui.py` inserts its own directory onto `sys.path` before importing
`plantree`, so the two `.py` files must stay co-located.

The shim resolves the interpreter **on every run**, taking the first `python3`
on `$PATH` that meets the 3.6 floor — and, for `plaude` only, can `import
curses`. Nothing is written into the shim at install time, because one machine
answers `python3` two ways: with a conda env active it is that env's
interpreter, without one it is `/usr/bin/python3`. `$PLAUDE_PYTHON` names one
explicitly; `$PLAUDE_TOOLS` points at a checkout somewhere other than
`~/.claude/tools`. When nothing qualifies, the shim says what it tried and why
each candidate was rejected rather than failing as a traceback.

## Checking an install

`plans doctor` names every external thing plaude needs with a verdict and what
it found: the interpreter the shim picked and the separate one `key_path_python`
hands the tmux bindings, `tmux` plus live probes of the four features an older
one lacks (`-L`, `#{m:}`, `=` targets, `pane-died`), `claude`/`jq`/`git`,
`$TERM`'s terminfo, the `statusLine` contract run on a synthetic payload and
matched against the regexes that parse it, `agents/planner.md`, and the plans
and state directories. Only a `FAIL` sets the exit status, so `plans doctor` is
also the yes/no a script can ask.

It lives in `plandoctor.py`, imported only when `doctor` is the command: `plans
tree` runs on every session start through the SessionStart hook and has no
reason to pay for `subprocess`.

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

The tracked copy is a copy: the live file is the one Claude Code reads, and the
two can drift without `git status` seeing it. Diff them before committing a
change to either. `plaude-install`'s installer step is what retires that, by
making the installer the only thing that writes the live path — the entry-point
shims got there first, by becoming symlinks to the tracked file.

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

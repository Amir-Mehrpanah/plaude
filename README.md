# plaude

A terminal UI (`plantui.py`) and CLI (`plantree.py`) for a hierarchical plan tree
kept as markdown files under `~/.claude/plans`. Stdlib-only Python (3.10 or newer),
plus `tmux` for the `plan-<id>` sessions the TUI opens.

## Install

    git clone git@github.com:Amir-Mehrpanah/plaude.git ~/.claude/tools
    ~/.claude/tools/install.sh

That is the whole of it, and it is not a package in any sense — no pip, no venv,
no wheel, no distro package. `install.sh` creates two names on `$PATH`, a few
files where Claude Code looks for them, and one link per skill in
`~/.claude/skills` (see [Skills](#skills)), and **every one of them is a symlink
into this checkout** (but `~/.local/bin/plaude-python` and `plaude-tmux`, which name this
machine's Python and tmux: see [Live paths](#live-paths)), so `git pull` is the update and nothing can drift from the
tracked copy. It is idempotent: run it again and it says "already" to whatever it
did last time.

The checkout has to be at `~/.claude/tools`, or `$PLAUDE_TOOLS` has to name it —
the shims resolve their modules through that path, so a checkout anywhere else
installs fine and is then not found. The installer says so and stops rather than
baking its own location into the links.

It refuses to edit your shell rc: if `~/.local/bin` is not on `$PATH` it prints
the line to add. It never touches host-local state — sessions, tmux, folds, the
log, the trash — and prints that list. It patches exactly these entries in
`~/.claude/settings.json` — `statusLine`, the planner hook
(`hooks/planner-owns-plans.py`, on PreToolUse, PostToolUse and PostToolUseFailure),
which refuses plan-tree edits from anyone but the planner agent and holds a locked
tree open for its writes, the project fence hook (`hooks/plans-fence.py`, PreToolUse
on `Read|Grep|Glob|Edit|Write|NotebookEdit|MultiEdit|Bash`; see
[The project fence](#the-project-fence)), a second `PreToolUse` hook, `hooks/orchestrator-no-edits.py`,
which refuses file edits,
file-writing Bash, `WebSearch` and `WebFetch` in the main session (a `researcher` agent searches
and reads the web): calls with `agent_id` pass, as does a
session started with `CLAUDE_ALLOW_DIRECT_EDITS=1` (and the plan autosync run's file tools
inside its own `PLANS_DIR`); Edit and Write on auto-memory and on the config dir's own
`MEMORY.md` are left to the next hook, the memory gate (`hooks/memory-gate.py`, `PreToolUse`),
which holds auto-memory (`projects/*/memory/`: `MEMORY.md` and its notes) to standard forms.
Reading never asks: Read, Grep, Glob, or a Bash command made only of `cat`, `ls`, `head`,
`tail`, `wc`, `grep`, `jq`, `diff`, `stat` and `cd`, globs allowed. Writing always asks you:
Edit or Write on a file there, or a lone `rm <full file paths>`. Only the session's own
project is written: a write or delete in another project's memory is denied, to be made in a
session of that project. Own is the project the session started in; a repo's subfolders and
worktrees count as its main checkout, whose memory they share (`hooks/memoryowner.py`). When
`PLAUDE_MEMORY_DIR` names a `projects/*/memory` folder of the config dir by its full path, only
that folder is own, wherever the session started. If it
cannot be told, you are asked. A write whose result breaks
the layout is denied with what to fix, before you are asked: a note is `<name>.md` with
frontmatter (`name:` as the file, a one-line `description:`, `type:` under `metadata:`: user,
feedback, project or reference) and a body; `MEMORY.md` holds only `- [Title](file.md) — hook`
lines, each new one for a note that exists (`hooks/memorylayout.py`).
`python3 hooks/memory-gate.py --check` lists what breaks it in every project's memory, dangling
index links and notes missing from their index; it changes nothing. Rules that hold for all your projects go to `MEMORY.md` directly in
the config dir (`~/.claude/MEMORY.md`): no frontmatter, one `- <rule>` per line, the rule itself
and no link. It is gated the same way, any project's session may ask to write it, and `--check`
covers it. Claude Code does not load it, so plaude does: `hooks/notify.py` on `SessionStart` (also
in the plan autosync run) and `hooks/memory-gate.py` on `SubagentStart` add its text, up to 4,000
characters, and say so when they cut it. Only the config dir
(`$CLAUDE_CONFIG_DIR` or `~/.claude`) is covered, not a repo's own `projects/foo/memory`. Any other command that names
or runs in the folder is denied, except a few that only mention it (read-only git,
`git commit -m`, a script fed quoted test input). The briefing states the rule to the main
session, and the same script on `SubagentStart` to every agent. It does not see a script run
by name whose own code writes there, a path that does not spell out the folder (a variable,
several `cd` steps, a link), or a command on a folder above it, a third `PreToolUse` hook,
`hooks/agent-named.py` on `Agent|Workflow|SendMessage`, which refuses an agent with a generic
name (no `subagent_type`, `general-purpose` or `claude`, or a workflow script that
sets such an `agentType`) and, in the main session, names each launch after its thread
(a workflow's agents too) and allows one agent per thread outside a Workflow, live or ended (on `PostToolUse` and `PostToolUseFailure` too: it
puts the launched agent on its thread's queue; see
[Desktop notifications](#desktop-notifications)), a `UserPromptSubmit` hook, `hooks/kwmatch.py`, which
hands Claude the meaning of any `/kw` keyword found in a prompt (see
[Keywords](#keywords-kw)), one `SessionStart` hook
(`plans brief --hook`, see [The orchestrator briefing](#the-orchestrator-briefing);
it replaces plaude's earlier role-only SessionStart entry, `orchestrator-session-start.sh`
or an inline copy running `relay.py resolve orchestrator`), `hooks/notify.py` on
`UserPromptSubmit` and `SessionStart` (it names idle threads to Claude as context; see
[Desktop notifications](#desktop-notifications)), and the `permissions.allow`
rules `Bash(plaude-land:*)`, `Bash(plaude-ff:*)`, `Workflow(plaude-step-loop)` and
`Bash(plaude-thread:*)` (the per-turn thread declaration; see [Desktop notifications](#desktop-notifications)).

Two more groups, both in `templates/settings.json`, are added only on a yes: the tools
plaude suggests to deny (`permissions.deny`), and its preferences (theme, notifications,
skills and plugins turned off, and the like). plaude works without either. `install.sh`
asks one question for each, and Enter means no. `--with-denies` and `--with-preferences`
answer yes; without a terminal and without the flag nothing is added. Entries you already
have stay. What was offered is remembered in `~/.claude/plaude-offered.json`, so an update
asks only about new entries, and one you removed comes back only with the flag.

A `statusLine` that is not plaude's is replaced only on a yes at the same kind of question,
or with `--with-statusline`. If you keep yours, plaude cannot show a session's model, context
left and usage limits. A `~/.claude/statusline-command.sh` you wrote or edited is
never replaced: plaude's is then run from the checkout.

A hook is recognised by its script name, so an entry pointing elsewhere is left
as written. It keeps a `.before-plaude-install` copy
of anything it changes or moves aside (later copies end in `-2`, `-3` and so on, and
none is overwritten), and it does not write a project's
`.claude/settings.json`, because the plan-tree SessionStart hook is per project
and lives in the project it fences. It ends by running `plans doctor`, and exits
with its status.

## Opening a project

    plaude <name>       # open a project, a directory in the plans directory
    plaude -n <name>    # start a new one
    plaude -l           # list them

`plaude` alone opens nothing: it asks for a name, lists the projects (never in a fenced
session, see [The project fence](#the-project-fence)) and exits 2. `plans tui` does the same
without `--project` or `--plans-dir`.

## Project folder, settings and memory

A project's folder is the `cwd:` of its root plan. When it is missing, plaude asks for it
once when the project opens, offering the directory it was launched from, and writes the
answer into the root plan. Without a terminal it stops and names the file to add
`cwd: <folder>` to; a folder that does not exist stops it too. A plan without its own `cwd:`
starts in its root's. A new project (`plaude -n <name>`) has no root plan yet: the session
that writes it asks for the folder, and starting a session asks if it is still missing.

| file | what belongs there |
| --- | --- |
| `~/.claude/settings.json` | plaude's own entries, and what applies to every project |
| `<project>/.claude/settings.json` | the project's, checked in |
| `<project>/.claude/settings.local.json` | the project's, on this machine only |

Claude Code reads the project files from the directory a session starts in. They are meant to
override single values of `~/.claude/settings.json`; how lists such as permission rules
combine was not tested here.

Every session of a project shares one memory folder, `<config dir>/projects/<name>/memory`,
also when it starts in a subfolder or under another plan's `cwd:`. `<name>` is the project
folder's path with every character but `a-z A-Z 0-9` as `-`. plaude passes the folder as
`autoMemoryDirectory` with `--settings`, and exports it as `PLAUDE_MEMORY_DIR`. A name over
200 characters is left to Claude Code.

## Updating

    plaude --update               # the last stable version, the one on main
    plaude --update beta          # the betas you can try, and what each does
    plaude --update beta-<number> # the beta of one feature, from its branch

`plaude --update` fetches `main` from origin in the tools checkout, switches to `main` and
fast-forwards it, then runs `install.sh`. It prints the old and the new version and the
subjects of the commits in between, or `plaude is already up to date (<commit> <date>)`, and
then runs nothing.

`plaude --update beta-<number>` fetches that branch and checks it out, detached, then runs
`install.sh` the same way; `plaude --version` names the beta while it is checked out. Run
`plaude --update` to go back to stable. `plaude --update beta` lists the `beta-*` branches on
origin, each with the subject of the first commit of its own (one that no other branch on origin
has), and changes nothing.

It refuses, in one line and with exit 1, and leaves the install as it was, when there is no
`git`, the tools folder is not its own checkout, a tracked file has local changes (it names
them, and never stashes or discards them), local `main` has commits that are not on origin, the
fetch fails (offline, or no such beta), a file of yours is in the way of the checkout, or the
name is not `beta-<number>`. When `install.sh` fails on the new version, it goes back to the
commit it started from, runs `install.sh` there again so the old install keeps working, and
says so. The shim answers `--update` before it looks for a Python, so it can mend an install
whose Python is broken. The live checkout's `post-checkout` warning is not shown for these
switches: the update says itself when you are on a beta.

## The live checkout

`~/.claude/tools` is the running install: Claude Code runs its hooks and
`plantree.py`, and `~/.claude/skills/*` link into it. So it only fast-forwards
(`git pull --ff-only`, `git merge --ff-only <branch>`); a rebase, a conflicting
merge, a checkout of another branch or a bisect happens in a worktree:

    git -C ~/.claude/tools worktree add ~/temp/plaude-rebase -b rebase-onto-origin
    cd ~/temp/plaude-rebase && git fetch && git rebase origin/main && tests/run.sh
    git -C ~/.claude/tools merge --ff-only rebase-onto-origin
    git -C ~/.claude/tools worktree remove ~/temp/plaude-rebase

When the rebase moved main's own unpushed commits, main is not an ancestor of the
branch: replace it with `git -C ~/.claude/tools reset --keep rebase-onto-origin`
(one step, no conflict stop; `--keep` refuses rather than drop uncommitted edits).

`install.sh` installs a guard into the live checkout only: a `pre-rebase` hook
that refuses (covers `git rebase` and `git pull --rebase`), `merge.ff=only` and
`pull.ff=only` for the main worktree alone, and a `post-checkout` hook that warns
when a branch checkout or `git bisect` leaves it off `main`. It cannot stop a
checkout or bisect (git has no hook before them), `--no-verify` or `--no-ff`
on the command line, or a conflicting `cherry-pick`, `revert`, `am` or
`stash pop`. Every hook command it writes into `settings.json` fails open: a
missing script file or `plaude-python` exits 0 with no output (only the `SessionStart` briefing
row then tells you that plaude's hooks are off), and `plans gate` exits 0 when it
cannot run at all, so a broken checkout never blocks tool calls. One exception: the thread
check before a launch or a SendMessage (`hooks/agent-named.py` on `PreToolUse`) blocks when it
is missing or fails, naming the cause and the fix: run `install.sh`, or remove that row to
uninstall. A rerun of `install.sh` also brings the command and matcher of plaude's own rows up
to date; a hook you wrote or whose command you edited stays as it is.

## Skills

`skills/` holds the Claude Code skills plaude's workflows and the review desk
use: academic-critique, academic-presentation, academic-writing,
agentic-cicd (files a bug or feature request on GitHub from any chat, for your project or
a tool you use, plaude included; also sets up any repository so that an issue starts an agent
that makes the change on a beta branch of its own, see `CONTRIBUTING.md`), citation-grounding, coding (default rules for code changes, which the
implementer agent fetches before it edits), orchestrator, pedagogical-explanation, relay and
rigorous-math, each with its
micro-skill files, `routing.json`, scripts and tests, plus the small `kw`
skill below. `install.sh` links each one
as `~/.claude/skills/<name>` -> `skills/<name>`, so an edit through the familiar
`~/.claude/skills/...` path is an edit to this checkout, and `git pull` updates
them. A link, not a copy, for two reasons: a copy would take every agent's
edit out of git, and Claude Code's claude.ai sync writes only into
`~/.claude/skills/synced/` (plus its `.trash/` and `.staging/`), never a
top-level name, so the links and the sync cannot overwrite each other. Skills
synced from claude.ai answer as `anthropic-skills:<name>` and are not plaude's.

A skill of yours that plaude does not ship is never touched. A real directory
with a shipped name is replaced by the link only when its content equals the
checkout's (it is moved to `~/.claude/skills.before-plaude-install/`); one that
differs, or a link pointing elsewhere, is left and reported. Routed skill files
stay at 40 lines or fewer; check them with

    python3 ~/.claude/skills/relay/scripts/relay.py check --strict

### Keywords (`/kw`)

`skills/kw` is a small plain skill (no `routing.json`) for the shortcut words
you define in chat ("when I say *backup run*, do ..."). Keywords belong to
a plaude project: `/kw` lists the current project's keywords plus the global
ones, sorted, each as a labelled block:

    backup run
      meaning  Snapshot the database, then copy it off-site: ...
      ref      backup.md

    release check
      aliases  ship gate
      meaning  Run the tests, bump the version, tag: ...
      ref      release.md

The current project is found the way the SessionStart briefing finds it (the
session's `PLANS_DIR` fence, else the plan tree whose root `cwd:` holds the
working directory); `--project <name>` picks another, and `--all` lists every
project under a header line (also the fallback, said in one line, when no
project is detected). `/kw <word>` shows one in full (with the file its `ref`
points to), `/kw add <word> --meaning ... [--alias ...] [--global] [--ref
<file>]` adds to the current project (on an existing keyword only the given
fields change; `--no-alias`/`--no-ref` clear), `/kw remove <word>` removes, and
Claude records a new keyword by itself when you define one. The list is yours,
not the repo's: it lives in `~/.claude/keywords.md` (or `$PLAUDE_KEYWORDS`),
plain markdown with one `## <keyword>` section each, written atomically by
`skills/kw/scripts/kw.py`. The skill's `allowed-tools` lets it run that script
without a new permission rule.

You never have to say "this is a keyword": `hooks/kwmatch.py`, which `install.sh`
registers on `UserPromptSubmit`, looks for every keyword and alias visible in the
current project (its own plus the global ones) in each prompt you send -- verbatim,
case-insensitive, whole words, any whitespace between words, so *backup run* matches
"Backup  run" but not "backup runner" -- and adds one line per match to Claude's
context: `Keyword match (from /kw): "<keyword>": <meaning>. Full procedure: <ref>.
Follow it.` A `/kw` command itself is not matched; no match adds nothing; a missing or
unreadable keyword file adds nothing (the hook fails open).

## Key bindings

plaude runs its sessions on tmux servers of its own (`tmux -L plaude`, and
`tmux -L plaude-<tree>` per tree), never on tmux's default server, so a plain
`tmux` in another terminal sees none of its bindings. Those servers read
`~/.tmux-plaude.conf`. That file is a short stub: `install.sh` writes a
`source-file -q` line pointing at the checkout's `plaude.tmux.conf`, so a
`git pull` brings new defaults (`<Left>`, `<Esc>`, `<prefix> d`, `<prefix> x`,
`escape-time`). Your own overrides go after that line, and later lines win; the
next `plaude` start re-reads it. It sources `~/.tmux.conf` first, since `-f`
replaces it. An old full copy is migrated: a timestamped backup is kept and only
your own lines stay. Re-running install changes nothing.
The bindings call back through `#{@plaude_run}`, which plaude sets on each
server as it starts.

## Desktop notifications

`hooks/notify.py`, registered by `install.sh` on `Stop`, `SubagentStop` and `Notification`,
pops a desktop notification (`notify-send`, else `osascript` on macOS, else nothing):
"<project> · thread N done" when the orchestrator marks a thread's work complete, and a
critical "<project> · needs you" with Claude's message when it wants a decision (or
"<project> · thread N needs you" with the reason given to `plaude-thread N --wait`). A `Stop` after a turn shorter
than 20 s is skipped (the time since the last user prompt in the transcript);
set `PLAUDE_NOTIFY_MIN_SECONDS` in the environment to change it, 0 for every reply.

Sound: one sound for everything, `complete.oga` played by file path from
`/usr/share/sounds/freedesktop/stereo` (`PLAUDE_THREAD_SOUND_FILE` if set; Glass on macOS);
done plays it N times for thread N, needs-you once, and the pop-up text tells them apart.
It is played via `canberra-gtk-play -f`, else `pw-play`, `paplay`, or `afplay` on macOS. The plain
sound (thread 1) and the thread patterns come from the same file, never from a desktop theme
sound id, so thread 1 is the same bell the patterns repeat. plaude's player is the only sound
source: the pop-up carries no `sound-name` hint, since GNOME Shell plays that hint from the
desktop sound theme and would ring a second sound. Set `PLAUDE_NOTIFY_SOUND=0`
for pop-ups only; mute silences both. Sounds go through one queue (`hooks/threadsound.py`),
so two at once play one after the other.

Sandboxes stay silent: a process whose `$HOME` is not the account's home (the password
database's), whose `CLAUDE_CONFIG_DIR` is not a `~/.claude*` (or `~/.config/claude*`)
directory of the real home, or whose config dir or `$XDG_STATE_HOME` lies under a temp
dir (a test, or an agent trying the hooks out) never runs `notify-send`, `osascript` or a
sound player: the call is logged with reason `sandbox` and nothing is sent
(`threadsound.desktop_ok()`, checked by the pop-up, the player choice and the play queue).
`PLAUDE_NOTIFY_SANDBOX_OK=1` (set by `tests/notifyguard.py`) lets a sandbox reach a stub
on `PATH`, and only a stub: a program under `/usr`, `/bin`, `/snap`, `/opt` and the like
(symlinks resolved) is still never run, so no sandbox can reach the real desktop.

Event log: each `Stop`, `SubagentStop` and `Notification` call (and each prompt or session
start that names idle threads) appends one JSON line to
`<config dir>/plaude-logs/notify.jsonl` (`$CLAUDE_CONFIG_DIR`, default `~/.claude`): `time`,
`event`, `session`, `muted`, `threads` (the thread numbers it rang), and `sounds`, the files
queued, or `"silent"` with a `reason` (muted, sound off, no player, short turn, wait,
blocked, no thread declared, no thread done, no thread complete, subagent, untracked agent, quiet notification type, ...). Past 1 MB
it moves to `notify.jsonl.1` (one old file kept), so it stays bounded.

Plan autosync (`hooks/autosync.py`): background work that finishes also wakes the planner,
which records it in the session's plan tree, so the plan needs no manual sync. The trigger
is the notify hook's decision that work finished, muted or not (mute silences only the
sound), numbered or not: a thread's done ring (`ring()`, when N's queue went empty: at the
`SubagentStop` of the agent whose end emptied it, else at the turn's `Stop`), a tracked background
agent launched under no thread when it ends, and a `Stop` that would give the plain
turn-end notice (a session that never declared a thread). Each carries its own report,
capped at 6000 characters. A thread's report comes from its own record, whichever hook
rings it: the report of every task attributed to it since it opened (a background agent's
`SubagentHandback` message read from its transcript, else its last message; agents that
ended at an earlier hook included), then the orchestrator's last message of the turn that
closed its last own task. An undeclared turn's report is its last message; an unthreaded agent's is
its own. A shell has no report; work without a report starts no planner run. `--wait`,
an agent or shell ending (other than an unthreaded agent's), blocks, short turns and
reports that already rang sync nothing. The hook queues them under
`<config dir>/plaude-autosync/<tree>/` and starts a detached runner that holds the tree's
lock, merges what is queued and runs `claude -p --agent planner --agents <planner.md as
JSON> --no-session-persistence --restricted --setting-sources "" --strict-mcp-config
--settings <JSON> --mcp-config <handler> --permission-mode manual --permission-prompts host
--permission-prompt-tool mcp__plaude_autosync__approve --tools Read,Edit,Write,Bash
--add-dir <tree>` in the tree, with `PLANS_DIR` set to it and the
prompt on stdin.

What confines the planner to that tree is the command line, not the prompt. The run reads
no user, project or local settings file (`--restricted` and the empty `--setting-sources`),
so no allow rule, hook, plugin, agent or MCP server from your settings or a project's
reaches it, whatever they hold: an allow rule such as `Bash(plaude-land:*)` or a broad
`Read` rule in `~/.claude/settings.json` does not apply to it. Its whole settings are the
`--settings` JSON: plaude's own hook entries, generated from this checkout's hook table
(`hooks/hooktable.py`, the same table `install.sh` writes into `settings.json`; nothing is
copied from any settings file, so none of your hooks, which could approve a call, reaches
it), and the allow rules `Read` and `Edit` on `//<tree>/**` (a leading `//` is an absolute
path in a permission rule; an `Edit` rule covers `Write` too) and the
`plans` words `plans`, `plans --live`, `plans path *`, `plans check`, `plans status *`,
`plans rollup` and `plans rollup --dry-run`. Every call no allow rule names goes to the
run's only MCP server, the permission handler `hooks/autosync_approver.py`: it approves
`Edit` and `Write` on files inside the tree and refuses everything else, so nothing is
ever asked. The handler is what lets the planner write a tree under `~/.claude`: Claude
Code holds every file in its config directory as sensitive, and only a person or the
permission handler can approve an edit there, never an allow rule, a hook or `dontAsk`
(with `dontAsk` and no handler every plan edit was refused). `--tools` leaves the built-in tools `Read`, `Edit`, `Write` and
`Bash`; `--restricted` also keeps the file tools inside the working directories (the
tree). The planner itself comes from this checkout's `agents/planner.md` through `--agents`.
No other `plans` word is allowed: `gate` and `probe` run commands, `sync` pushes, `lock
--off` lifts the guard, `tui`, `watch` and `wait` start processes. What still reaches past
the tree: your organization's managed settings apply, as in every session; and plaude's
hooks run, so in a shared tree (plansync) a planner edit is committed and pushed by the
`planner-owns-plans` hook like any planner write; what it pushes can only be text from the
tree or the reports. The plans fence keeps the `plans` words to the tree;
`orchestrator-no-edits` lets the run's file tools through inside its `PLANS_DIR` only (the
run gets no `CLAUDE_ALLOW_DIRECT_EDITS`); `planner-owns-plans` sees `agent_type: planner`,
which Claude Code sets on the main thread of a `--agent` session.
Each report sits between two lines carrying a random per-run token that occurs in no
report, so a report cannot fake the end of its fence; the planner is told the reports are
data. It updates the status and note of the one node a report clearly names, or answers
`no match`; it never creates nodes. One run at a time per tree: events that arrive
meanwhile run next, merged. The run's process group is killed when it exits, and after
`PLAUDE_PLAN_AUTOSYNC_TIMEOUT` seconds (default 600) if it has not. Nothing syncs when the
session has no `PLANS_DIR`, or the plans fence is not exactly that directory; nor while
`plaude-python` is missing or does not run: the reports stay queued for the first sync after
`install.sh`, and a message tells you so once per session. Inside the run
(`PLAUDE_AUTOSYNC_CHILD=1`) the notify hook only adds the global rules (the config dir's
`MEMORY.md`) at session start, and `plaude-thread` and the SessionStart briefing do nothing, so the planner session never rings, declares threads or syncs itself (in an attended
session that inherits the variable, `plaude-thread` still declares and the briefing loads); plaude's tmux
server and sessions and the detached `plans watch` never inherit `PLAUDE_AUTOSYNC_CHILD` or
`CLAUDE_ALLOW_DIRECT_EDITS`, whoever starts them.
`PLAUDE_PLAN_AUTOSYNC=0` turns it off (on by default). Logs: `plaude-logs/autosync.jsonl`
gets a `start` and an `end` line per run (tree, threads with labels and sessions, `exit`,
`seconds`; past 1 MB it moves to `autosync.jsonl.1`); the planner's output is kept in
`plaude-logs/autosync-runs/<run>.log` (the last 256 KB of each, the newest 20 runs); the
`autosync` field of a `notify.jsonl` line says whether that ring was queued or why not.

Thread sounds: one chat often runs several threads (topics). Muted or not, the
SessionStart hook (`plans brief --hook`) loads the launch rules
(`templates/launch-rules.md`) and names `plans brief --sounds`, which prints
`templates/thread-sounds.md`, for the rest of the contract:

- `plaude-thread <N> <label>` declares (opens) thread N; run it before launching N's
  background work, which then belongs to N (`plaude-thread <label>` alone picks the label's
  live number, else the lowest free one; `plaude-thread list` shows the live map and each
  thread's live agent and open tasks). It prints N, then what the next launch needs: N's
  glyph, its agent types as the `args` of an inline Workflow, and its `plaude-thread workflow`
  command. An `Agent` or `Workflow` launch with no declaration
  since your last message is refused. A turn Claude Code opened itself (a task's notice, an
  agent's hand-back, a `/loop` fire) needs no new one: a launch there belongs to the thread
  of the task the notice names, else to the latest declaration since your last message. It is
  refused when neither is known, when notices of several threads came in, when you typed
  something during the turn, or when that thread is done or waiting.
- Each thread keeps a queue: its running agents, workflows and shells, and the
  orchestrator's own open tasks (closed by `--close "<text>"`; `--done` closes them all, the
  declaration counting as one). A task is queued only when it waits for something:
  `plaude-thread <N> --task "<text>" --after <M | plan-id>` for the output of thread M (N
  itself: of what runs there now) or of a plan node, `--hold "<why>"` for anything else, such
  as you. `--task` with neither is refused: that task starts now, on its own thread if it is
  independent. `list` shows what each task waits for, and a prompt
  or session start names each task that is ready or held (again after 30 minutes); the
  `Stop` sends a turn that leaves one ready back, once per task. When the queue goes
  from non-empty to empty, N's done sound plays once, N times in the order of its glyph,
  pairs first and the single copy last (3 = 2+1 ♫♪, 5 = 2+2+1 ♫♫♪, 7 = 2+2+2+1 ♫♫♫♪, an
  even N all pairs): at the `SubagentStop` of the agent whose end emptied it, or at the
  turn's `Stop` when `--close`/`--done` did; then the number is free. An own task holds the thread open between its agents.
- Agent names (`hooks/agent-named.py`, the one place that decides them): in the main
  session each launch is named `<glyph>-<name>`: any name from the task that the call's
  `description` is led by (`♫♫-short-refusals: <task>`), else `subagent_type` (`workflow`
  for a Workflow), e.g. `♫♫-implementer`. Claude Code's list shows a workflow by its script's
  `meta.name`, so the hook refuses one not named `♫♫-<name>` (a saved workflow's own name
  is no task name), and a resume that passes no script:
  `plaude-thread workflow <N> <saved name | path | run id> <task-name>` writes a
  copy so named and prints the `scriptPath` and `args` to launch it with. When the name is the role and the thread's own agent type exists (below),
  the agent list's first column shows the name, so the Agent call's `description` is the
  task only (a leading name the caller typed is removed); otherwise the hook leads
  `description` with the name (`♫♫-implementer: <task>`; one already led by it is kept).
  It does this through `updatedInput`, leaving the permission flow alone; a call that is
  already right passes unchanged, as auto mode gives no verdict on one a hook rewrote. It adds
  no other key, since the Agent tool's schema refuses unknown ones; `PLAUDE_AGENT_SET_NAME=1` also sets `name`, for a
  Claude Code whose Agent schema has it. Outside a Workflow a thread has one agent for its
  current piece of work: once one has run there, live or ended, launching another is refused,
  and the work (implement, verify, fix, land) runs as one Workflow, which is one task on the
  queue until its last agent ends. The same agent goes on by `SendMessage`. A Workflow is
  refused only while something is live on the thread; after one ran, further work there is a
  Workflow again or its resume. A thread that rang, or whose number goes to another label,
  starts clean; a launch refused, or failed before an agent started, does not count. A
  successful `TaskStop` releases the stopped task from its thread and the band at once.
  Stopping an agent or a Workflow is not finishing: a thread already called done is open
  again and does not ring until it is called done anew. Stopping a leftover shell leaves
  the thread's `--done` standing. The same work under a reworded label is still the same
  piece of work: do not relabel a thread to launch another agent. The hook's PostToolUse puts
  the launched agent on the queue; a refused or failed launch's reservation lapses, as
  does a foreground call's that has ended. A reply naming no task id the hook can read
  keeps the launch on its thread, shown on the band, until the turn's `Stop` gives it the
  running ids still untracked. The hook waits at most 3 s for the thread record's lock
  (its timeout is 10 s): a lock held longer refuses the launch, so none runs unrecorded.
- Thread agent types: `install.sh` writes one copy of each role agent (the code roles
  implementer, verifier, auditor, planner, the web's researcher, and the writing workflows' outliner, writer,
  critic, reader, runner) per thread 1..9 into the agents directory
  (`hooks/threadagents.py`): `♪-implementer.md`, `♫-implementer.md`, ... with `name:` set
  to that and the body unchanged, marked as plaude's, refreshed and pruned on every
  install (a file of the same name without the mark is left alone). The naming hook
  rewrites a launch's `subagent_type` to its thread's copy, so the agent list's first
  column, which shows the type, reads `♫♫-implementer`. Claude Code accepts these names
  (measured: a session given `♪-implementer.md` lists it among its agent types). The
  planner hook treats `♪-planner` as the planner, and `plans probe scope` reads a
  thread's copy as the type it copies.
- A thread's Workflow runs its agents as the thread's own types too, so every agent in it
  shows as `♫♫-<role>` (several of one role are fine). The naming hook reads the script
  (inline `script`, `scriptPath`, or a saved workflow by `name` from
  `<cwd>/.claude/workflows/` then `~/.claude/workflows/`) and every `agent()` call must
  pass an `agentType` that is either a literal plaude role (`'implementer'`, or another
  thread's `'♪-implementer'`), which it rewrites to the thread's own type in an inline
  script (a saved workflow or a `scriptPath` script with literal types is refused: a
  rewrite would drop its name, and swapping `scriptPath` for `script` is not measured), or
  `plaudeType(<role>)`, with the script carrying the exact helper line
  `workflows/plaude-step-loop.js`, `plaude-round.js` and the writing workflows carry (an inline
  script that calls `plaudeType` without defining it gets the line added after its `meta`
  block, or, where that is not safe, is refused, naming the file whose helper line to copy). The
  helper maps the role from `args.plaudeTypes`, the thread's types, which the hook adds where
  missing or wrong (to an inline script only when it calls `plaudeType`);
  any other type throws at the spawn. A thread whose types are not installed takes no Workflow
  (run `install.sh`). A call without `agentType`, with a role plaude does
  not know (one of the ten above), or with a type it cannot resolve is refused with the
  call's line, as is a script it cannot find, and every Workflow when the check itself
  cannot run (it fails closed). `plaude-thread workflow` writes a copy that passes: the
  thread's types in place of literal roles, and the helper where the script needs it. Copies
  are in `<cwd>/.claude/plaude-workflows/` (git-ignored, deleted after 7 days). A
  `Workflow(<name>)` permission rule, allow or deny, does not cover a copy, so outside auto
  mode its launch may ask; the command refuses a workflow such a deny rule names. `plaude-round`'s
  `args.stages.*.agentType` must be plaude roles too. Unattended sessions
  (autosync included) are the one exemption: there `plaudeType` returns its argument. An agent
  launches nothing, and a payload the hook cannot read, or its own error, refuses the call.
- The model is a deliberate pick: a main-session `Agent` call without `model` is refused
  (fable for writing, haiku or sonnet for simple tasks, opus for complex work). The model
  of an agent a Workflow script starts is not checked.
- A `SendMessage` that resumes an ended agent (`resumedAgentId`) puts it back on the
  thread it first ran for (else the turn's declaration) until its `SubagentStop`, under
  its `<glyph>-<name>` name, so it holds the thread like a launch. A resume onto a thread
  where another agent is live or launching, or another agent or a workflow has run for the
  current piece of work, is refused (one agent per thread; more is a Workflow); a resume that passes reserves the thread until its call
  returns, so a launch or another resume in the same message is refused too.
- A tool banned in one project only is a `check:` on that project's plan, routed by
  `plans route`: e.g. `PreToolUse:mcp__claude-in-chrome__computer echo 'Use
  javascript_tool, get_page_text or navigate instead'; exit 1`.
- A subagent ends within 10 minutes of its first tool
  call (`hooks/agent-time-limit.py`; no setting changes it). A Bash call that would reach past the limit has its
  timeout cut to the time left (`updatedInput`; no permission decision, so what would be
  asked about still is). From the limit on only `StructuredOutput` and `SubagentHandback`
  pass, plus `git add/commit/status/diff` for one more minute.
  Not enforced: a hook runs only at a tool call, so an agent that makes none (long thinking
  or a long reply) is not ended; a non-Bash call already running (an MCP tool) is not cut;
  Claude Code may move a timed-out command to the background, where its process goes on
  (`CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` turns that off, for the main session too); and
  if another PreToolUse hook also rewrites a Bash call's input, only one rewrite applies.
- A subagent never starts a background shell (`hooks/agent-time-limit.py` refuses its
  `run_in_background` Bash): such a shell outlived the agent, kept it listed ("waiting on 1
  shell") long after its reply and kept its thread's queue open.
- `plaude-thread <N> --wait "<what you need>"`: N waits on the user (an approval, a
  download or permission only they can grant outside the terminal, a question). The sound
  and a critical pop-up "<project> · thread N needs you" carrying the text play at once;
  the same text again does not ring again. N stays on the band, marked ` ? `, not blinking.

Three modules: `hooks/threads.py` keeps the thread state (the record
`~/.claude/plaude-threads/<session id>.json`, keyed by `$CLAUDE_CODE_SESSION_ID`, the
declarations and each thread's state, id assignment, which background task belongs to which
thread, its queue, and the one decision of when a thread is finished, `threads.drain()`:
its queue just went empty; `threads.completed()` lists those not yet rung); `hooks/threadsound.py` is audio only (render, mix,
play queue); `hooks/notify.py` reads the hook payloads and joins the two (`ring()` is the
one place a done sound is queued).

Each main-session `Stop` records the turn's background launches (an async Agent's `agentId`,
a background shell's `backgroundTaskId`, the ids the payload's `background_tasks` carry)
under the `plaude-thread` declaration made before each launch, else the turn's final one. A
background agent's end fires `SubagentStop`, whose `agent_id` is that id; a shell's end fires
no hook, and the next hook whose `background_tasks` no longer lists it sees it. A task's end
rings its thread when it leaves the queue empty, once.

Report or new topic: the turn that reports a finished thread declares it again. A declaration
of a number that rang since the user's last prompt, with nothing running for it, is a report:
the number stays free (out of the cue), keeps its label, and the `Stop` stays silent, whatever
label was given. A new topic on that number is a declaration in a later user turn (the ring
predates the prompt), a label-only `plaude-thread <other label>` in the same turn, or a launch
attributed to it: the number is live again and its own done sound plays. `plaude-thread` reads
the prompt time from the session transcript (`~/.claude/projects/*/<session id>.jsonl`);
without it any recorded ring counts, and the `Stop` (which reads the transcript it is given)
still rings a real reuse. A thread opened and finished at the `Stop` of a turn shorter than
`PLAUDE_NOTIFY_MIN_SECONDS` is freed silently (you watched it); one opened earlier rings
whatever the turn's length. A session that never declared a thread gets the plain sound at
the end of a long turn, as before threads.

The contract: a turn that worked on a thread ends it with `--done` or `--wait` when nothing
of it runs; a turn that only replies or sends a message needs no declaration. It is enforced
for the threads the turn worked on only: a main-session `Stop` answers
`{"decision": "block"}` once, in under 400 characters (those threads, the commands that end
them, a pointer to the rule), when a thread
declared since the turn's last user prompt, or one whose task ended during the turn, is idle
(its queue empty, neither `--done` nor `--wait`: it would stall silently). A blocked `Stop`
rings nothing; the `Stop` that follows (`stop_hook_active`) never blocks and rings only
threads whose queue went empty. Claude Code shows every `Stop` block as "Stop hook reported
a problem", so nothing else blocks: a turn with no declaration is only logged ("no thread
declared"), and an idle thread left from an earlier turn is logged (the event log's `idle`),
never rung (a thread rings only when it is done or waits on the user), and is
named, with `plaude-thread <N> --done` / `--wait "<what>"`, in context Claude gets at the next
prompt and session start (`notify.py` on `UserPromptSubmit` and `SessionStart`,
`additionalContext`), except a thread the still-running turn works on, when you type during
a turn. Subagents,
`PLAUDE_NOTIFY_SOUND=0` and unattended sessions (headless `claude -p` / SDK:
`CLAUDE_CODE_SESSION_ATTENDED=0` or `CLAUDE_CODE_ENTRYPOINT` `sdk-*`) are never blocked. Task
notifications, system reminders and command output do not count as user prompts. A malformed
record reads as no declaration and still notifies. Within a group each copy starts
`PLAUDE_THREAD_STEP_MS` (default 130) after the previous one; the next group starts
`PLAUDE_THREAD_GAP_MS` (default 450) after the last copy before. Each pattern is mixed into
one WAV (stdlib mixing, peak-limited to the source's peak), cached in
`~/.cache/plaude/thread-sounds/`. The source `complete.oga` is decoded with `ffmpeg`, else
`gst-launch-1.0` (`afconvert` on macOS); without one, every thread plays the plain sound.
`PLAUDE_THREAD_SOUND_FILE` picks another source. To listen: `python3 hooks/threadsound.py
render /tmp/plaude-thread-sounds`. Muted, `plaude-thread` still declares, silently (no
needs-you pop-up or sound), so the band and agent names keep their threads, drawn in braille.
Mute changes only the glyphs and the sounds and pop-ups: declarations, refusals (a launch
with no declaration, or one the hook fails on, is refused, so every running agent or workflow
is recorded on its thread), the Stop hook's send-back and the band's contents are the same.
The band lists an entry whenever a task runs: a thread with a running task shows even when
freed, one without a label shows `…` (`[♪…]`), and a task with no thread shows `?`. The hooks end tasks and free finished threads, silently,
so nothing rings late after unmuting.

The cue: the threads being worked on (note-glyph id plus topic): from a thread's
declaration until its done sound, including the gaps between its agents, and any thread
whose background work still runs; a waiting thread (`--wait`) carries ` ? ` after its id
(`[♫ ? beta]`) and never blinks. On the tmux band that `?` is yellow, or dark red where yellow
would not show: a yellow band, and the selected thread on a yellow, green or cyan one.
Numbering is separate: `plaude-thread list` still shows every live number,
each with its glyph (`3  ♫♪ gamma`; `3  ⠇ gamma` muted) and its queue.
A thread that rang (only an emptied queue rings) stays on the tmux band until your next
message in that session, blinking (`@plaude_linger_style`, `blink`; set `reverse` in a terminal
that does not blink; VS Code's terminal blinks only with `"terminal.integrated.textBlinking": true`, off by default). Each id is drawn as notes joined to its topic: as many
`♫` (2 each) as fit, plus a `♪` for an odd id (`♪` 1, `♫` 2, `♫♪` 3, `♫♫` 4, `♫♫♪` 5), e.g.
`[♪alpha, ♫beta, ♫♪gamma]`; `[♪]` with no active thread. On the band topics are slugged and
cut to `@plaude_label_width` characters (16 in `plaude.tmux.conf`; the code keeps no width
of its own). The band never runs past its room and is never cut: `plaude-mute sync` gives
each tmux server's band its `status-right-length` (less the trailing space; 1000 in
`plaude.tmux.conf`, so it never caps a real terminal), no more than
its narrowest client's width less the cells `status-left` and the window list actually
render (tmux expands and measures them; both empty in `plaude.tmux.conf`) and one trailing cell
(`@plaude_band_width`, a number, caps it lower; 0 in `plaude.tmux.conf`, no cap); a longer band marches, one cell left per second, round and
round, its styles intact; one that fits stays put. The plaude project (the tree's
directory name, `plaude` for the default tree; the server option `@plaude_project`) leads
the band: `[demo: ♪alpha, ♫beta]`, `[demo: ⠁alpha]` muted, and `[demo]` with no active
thread, muted or not (mute swaps the glyphs only, and an idle band draws none). The band shows nothing else: `plaude.tmux.conf` empties `status-left`
and the window-status formats, whose tmux defaults showed the internal session id and the
window's command (`[plan-00-e0` `0:claude*`). Muted, the notes would promise a sound that
never plays, so every id is drawn as braille dots instead, as many dots as its number:

| Thread | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|---|
| Sound on | ♪ | ♫ | ♫♪ | ♫♫ | ♫♫♪ | ♫♫♫ | ♫♫♫♪ | ♫♫♫♫ | ♫♫♫♫♪ |
| Muted | ⠁ | ⠃ | ⠇ | ⡇ | ⣇ | ⣧ | ⣷ | ⣿ | ⣿⠁ |

e.g. `[⠁alpha, ⠃beta]`, `[⠁]`; unmuting brings the notes back at the toggle's sync. One
table draws both (`hooks/threadsound.py` `glyph()`), and the agent names plaude shows: an
agent launched while muted is `⡇-implementer` there and keeps that name. Its type, which
Claude's agent list shows, is `♫♫-implementer`, muted or not. Either form addresses it
(SendMessage). Ids stay numbers
everywhere else (`plaude-thread N`, the record). The cue is shown
only on the plaude tmux band, never in Claude's own status line (`statusline-command.sh`):
each server's band shows the threads of the most recently active session on that server, so with
two projects open each shows, and a click on it acts on, only its own. A session counts while it
still runs (its Claude Code
process is alive; records older than 12 hours are ignored), so with no session running
there it is just `[demo]`, alone at its right: the working directory is not repeated there, since Claude's
status line shows it. `plaude-thread cue` and `plaude-mute --icon` print it as plain text.

How the band moves without an event: events (a ring, a declaration, a toggle) set the band
at once through `plaude-mute sync`. While the band marches, sync also sets the
server option `@plaude_tick`, and only then does `status-right` run `#(plaude-mute tick
#{socket_path})`, once per `status-interval` (1 second in `plaude.tmux.conf`): each tick
redraws the band (the march's next step) and unsets `@plaude_tick` once the
band is still, which stops the ticks. Tick jobs are tmux's own short-lived jobs: no
background process, nothing runs while the band is still.

Mute: press `u` in the plaude TUI (its bottom line shows `? for help` at the left and the 5h/7d
quota figures at the right), click the project name at the head of the cue at the right of the
tmux status bar (tmux 3.2+), or
run `plaude-mute` (also `plaude-mute status`). Muted means the file `~/.claude/plaude-muted`
exists (under `$CLAUDE_CONFIG_DIR` if set). The tmux cue is the option `@plaude_mute`: plaude
sets it as it starts, and every toggle (all three go through `plaude-mute`), declaration and
thread change sets it on each plaude tmux server (`plaude-mute sync`), so the status bar changes
at once. Nothing else is shown on a toggle. Sync reaches only the servers of its own install:
plaude marks a server as it creates it, with `@plaude_config_dir` and `@plaude_tools_dir`, and
the first marks stay. A run under another `CLAUDE_CONFIG_DIR` or from another checkout (a test, a
sandbox) leaves that server alone, and a start there is refused. A server missing a mark (an older
plaude's, or one started by hand) is this install's only when it was started with the same config
dir and `@plaude_run`, if set, names this checkout. A start then marks it; `plaude-mute` never
marks. After moving a checkout, a symlink at its old path makes the marks match again.

Thread chats: click a thread on the band and the running claude shows that thread's chat; click
it again for the main chat. It is Claude Code's own view (`mods/thread-chat`) with the rows of
other threads left out and the messages of the thread's agents put in, so the prompt box and a
half-typed draft stay, also while claude is busy. While a thread waits on you (`--wait`), its
chat ends with the question, "Waiting for you: ...". In a chat with no rows yet it stands
above the prompt, where a short terminal cuts it (the wheel scrolls it). A message sent there stays in that chat, even
when Claude sorts it to another thread (it is then in both). The thread shown is drawn in the
bright shade of the band's colour. A click sends claude no key, so it cannot answer a dialog or
type into the draft; while a single agent's own transcript is open it changes nothing. A double
click counts once. Rows that belong to several threads at once may show in each of them, and a
reply being streamed may stay on screen until its block ends.
This needs tmux's mouse, which `plaude.tmux.conf` turns on: claude and the tree still get every
click, drag and wheel; in a shell pane a drag selects in tmux copy-mode and letting go copies,
also to the system clipboard where the terminal accepts OSC 52; Shift+drag (Option+drag on
macOS) keeps the terminal's own selection. `set -g mouse off` in `~/.tmux-plaude.conf` turns it
off, and the band's clicks with it. `python3 tests/live/threadchat.py` tests all this in the
installed claude, with a fake API and a throwaway home.

## Processes agents leave running

`hooks/strays.py` stops what an agent's Bash calls leave behind: when the agent ends, and
at 10 minutes of age even while it runs (TERM, then KILL; Linux, inside claude's own tmux
pane scope). Proof of ownership: each Bash call's shell files its process session id and
command (a line added to `CLAUDE_ENV_FILE` at session start), and it must match an agent's
call that returned, with no other owner's call of the same command open or recent and no
more shells of that command than such calls. A user's `!` command looks exactly like an
agent's call (same argv and environment), so only that count tells the two apart: it rests on
the agent's shell having filed itself. Anything else is left; old orphans are named to the
main session, not stopped. So a command the main session or a `!` also runs at that time, or
a call that never returned, is not covered. What was stopped is
logged in `<config dir>/plaude-logs/strays.jsonl`.

## Live paths

The installed entry points are `~/.local/bin/plaude` and `~/.local/bin/plans`,
both **symlinks to `bin/plaude-shim`** in this repo. That one script picks its
module from the name it was invoked under — `plaude` → `plantui.py`, `plans` →
`plantree.py` — so the two entry points cannot drift from each other, and a
third is one `case` arm and one more symlink rather than a third copy to keep in
step. It is not a package in any sense: those two names on `$PATH` are the whole
install, and they exec the `.py` files where they sit, so a `git pull` here is
already an update.

`plaude --version` (or `-V`, or `plans --version`) prints one line,
`plaude <short commit> <commit date>`, such as `plaude 3badced 2026-12-27`, from the tools
checkout, since that is what a `git pull` updates. While a beta installed by `plaude --update
beta-<number>` is checked out, its name follows, as in `plaude 3badced 2026-12-27 beta-3` (see
[Updating](#updating)). ` +dirty` follows when a tracked file has
uncommitted changes; untracked files do not count. The shim answers it before it looks for a
Python, so it never starts the TUI and needs neither Python nor curses. When the tools directory
is not its own git checkout (a folder inside another repository counts as not one) or there is
no `git`, it prints `plaude unknown`. It always exits 0.

`plantui.py` inserts its own directory onto `sys.path` before importing
`plantree`, so the two `.py` files must stay co-located.

plaude needs Python 3.10 or newer, and every command (`plaude`, `plans`,
`plaude-thread`, `plaude-mute`, the hooks and the tmux keys) runs the same one.
`install.sh` asks which and writes `~/.local/bin/plaude-python`, a small `sh` script
that execs it by absolute path. It is not a symlink, which would lose a venv.

The menu lists every `python3` and `python3.<digits>` on `$PATH`, then in `/usr/bin`,
`/usr/local/bin`, `~/.local/bin`, `/opt/*/bin`, `$HOMEBREW_PREFIX`, the conda
environments and pyenv's versions, with its version, its start time (every key press
starts it) and whether it lacks `curses` (`plaude` needs it, `plans` does not). Enter
takes the default: the saved choice, else the first one with `curses`. A number or a
typed path picks another. One that runs only with your shell's variables, as from an
environment module, is marked and is never the default: hooks run without them. Nothing
is written before you answer.

Without a terminal nothing is asked: the default is taken and printed.
`PLAUDE_PYTHON=<path> install.sh` skips the question too; an unusable value exits 2. To
change the Python, rerun `install.sh`.

The hook commands in `settings.json` run the wrapper and nothing else, so changing the
Python edits no settings. Rerunning `install.sh` rewrites the `python3` commands an
earlier version wrote and leaves your own hooks, and any you edited, as they are.

A command takes `$PLAUDE_PYTHON` when it works, else the wrapper. When the chosen Python
is gone, it names it, says to run `install.sh` again and exits 127; it never picks
another (`plans gate` still exits 0). It searches only when there is no wrapper.
The search is in `bin/plaude-findpython`. `$PLAUDE_TOOLS` points at a checkout
somewhere other than `~/.claude/tools`.

The tmux is chosen the same way: a second menu, `$PLAUDE_TMUX`, and the wrapper
`~/.local/bin/plaude-tmux`, which every tmux call goes by. The plain `tmux` on `$PATH` is
used only when there is no wrapper. With no tmux at all the installer warns and goes on:
`plans` works without one. When the chosen tmux is gone, `plaude` names it and stops; the
hooks and `plaude-mute` skip their tmux work.

A server that is running keeps its tmux until it exits, and plaude never ends one. When the
choice changes, `install.sh` names the projects still running under the old tmux. If the new
one cannot talk to such a server, `plaude` stops and says how to go on: open it with
`PLAUDE_TMUX=<old path> plaude <name>`, or end it and start again. `plans doctor` lists the servers
whose version differs. No minimum tmux version is known; 2.7 runs plaude.

## Mods

`mods/` holds the Claude Code mods plaude ships, one plugin folder each, and
every claude plaude starts (`claude_base` in `plantui.py`, which every plan,
record and new-plan session goes through) gets `--plugin-dir <tools>/mods/<name>`
for each one listed in `MODS`. A mod missing from the checkout is left out, not
fatal. Nothing is registered in `~/.claude`: no marketplace, no `enabledPlugins`
entry, no `CLAUDE_CODE_PLUGIN_DIRS`. The folder loads from this checkout, so a
`git pull` updates it, and an interactive session watches it and reloads on a
save. A claude you start yourself, outside plaude, does not load them; for that,
pass the same `--plugin-dir` by hand.

A mod written in a session sits in `~/.claude/dev-mods/<session id>/` and loads
in that session alone. A new session has a new id, so it never sees that folder,
and a restart loses the mod. To keep one, copy it here under `mods/<name>/` and
add it to `MODS`.
`.claude-plugin/types/` is left out: the engine writes it beside the mod at each
load, along with a `.gitignore` that ignores it.

- `footer-gap`: in a fullscreen terminal, it draws the background-agent list under the
  hint line without the blank row the engine puts above it, and drops the blank
  row an empty status line keeps. Check it with `claude plugin validate
  mods/footer-gap` and `claude plugin test mods/footer-gap` (its tests are in
  `mods/footer-gap/tests/`).
- `thread-chat`: shows the chat of the thread clicked on the tmux band (Thread chats, above).
  If it fails to load, claude runs as usual and a click on a thread shows nothing.

## Checking an install

`plans doctor` names every external thing plaude needs with a verdict and what
it found: the interpreter the shim picked, the Python behind the wrapper the tmux
bindings and hooks run (each hook module is imported with it), plaude's screen opened on a
private tmux server, `tmux` plus live probes of the four features an older
one lacks (`-L`, `#{m:}`, `=` targets, `pane-died`), `claude`/`jq`/`git`,
`$TERM`'s terminfo, the `statusLine` contract run on a synthetic payload and
matched against the regexes that parse it, `agents/planner.md`, the web hook with its
`agents/researcher.md`, and the plans
and state directories (no project yet is fine: the line says how to start one).
Only a `FAIL` sets the exit status, so `plans doctor` is also the yes/no a script
can ask.

It lives in `plandoctor.py`, imported only when `doctor` is the command: `plans
tree` runs on every session start through the SessionStart hook and has no
reason to pay for `subprocess`.

## When plaude fails

`plaude --log` prints the versions in use and the last 5 errors, to paste in a report.
Its first line is the commit of plaude, and the beta's name while one is checked out, as `plaude --version` gives it:
`plaude: 3badced1a2b4 beta-3`.
It shows paths as `<path>` and the names of the user, projects and plans as `<name>`; the logs keep them.
A name that is an ordinary word of its messages, such as `server`, can stay.
It reads `<tree>/.plaude/plaude.log` and `<config dir>/plaude-logs/plaude.log`.
Report it as an issue; `CONTRIBUTING.md` says what happens then.

## Tests

Run `tests/run.sh` from any cwd; it runs the unit suite with stdin from `/dev/null` and exits with the suite's status. `tests/parallel.py` gives each module its own process, several at once: `ALONE` there lists the modules that must run by themselves, `SPLIT` the slow ones dealt out over several processes. A failure, an import error or a module that ends without a result fails the suite and is named at the end. One module alone runs from `tests/`: `cd tests && python3 -m unittest test_threads` (the path form from the root, `python3 -m unittest tests/test_threads.py`, fails: the modules import their helpers, such as `notifyguard`, from `tests/`). The pre-push gate runs the same suite. The round's behavioural tests need a JS engine (`PLAUDE_NODE`, or `node` on `PATH`); without one they are skipped and the skip prints its reason. Tests work under `tempfile.mkdtemp()` and never touch the real tree.

## What's not here

The plan tree itself (`~/.claude/plans`), the log, fold state, and everything
else `plantui.py`/`plantree.py` read or write under `~/.claude` are the user's
working data, not source, and stay untracked. Nor is any of it portable: a
session record is keyed by a PID, a fold set by plan ids belonging to one tree,
a step-out marker by a tty. The installer names them and leaves them alone.

`statusline-command.sh` **is** tracked here, and installs to
`~/.claude/statusline-command.sh`. It is the contract `STATUS_LINE_RE` and
friends parse, and the writer of the per-session JSON plaude prefers over
scraping a pane, so it is as much a part of the tool as the `.py` files. It
reads `${CLAUDE_CONFIG_DIR:-$HOME/.claude}` rather than `$HOME/.claude`: with
the config directory moved, the old literal wrote its JSON where plaude was not
reading, and every session's model, context and quota silently fell back to the
pane. `plans doctor` is what found that, and reports it if it ever returns.

## Rules as checks

A plan states its rules in two frontmatter block lists, and nothing reads plan
prose for rules:

    cwd: ~/proj
    check:
      - PreToolUse:Bash scripts/no_track.sh
    prose_only:
      - 'needs a human eye -- the plot reads as intended'

A `check:` item is `<event> <command>`; the events are `PreToolUse:<Tool>`,
`PostToolUse:<Tool>`, `Stop`, `SubagentStop`, `git:pre-push` and `manual`. A
`prose_only:` item is `<why it cannot be coded> -- <the rule>`. `plans gate
<event>` runs the matching checks of every `live`, `trial` or `redo` plan in its
`cwd:`, prints `GO`/`NO-GO`, and exits 2 on any NO-GO -- the code that blocks a
Claude Code hook and aborts a push. A check that is missing, fails or times out
(`--timeout`, default 20 s, or 300 s for `git:*` events, whose hooks have no outer limit) is NO-GO. `plans route` wires each declared event
into `<cwd>/.claude/settings.json` or the repo's `pre-push` hook, touching only
its own entries; `plans check` reports malformed rules and active checks that
are not routed yet. The planner declares rules this way and leaves the check
scripts to an implementer (`agents/planner.md`).

## Project event watch

A project can have one long-lived watch that records what changes and wakes an
orchestrator only for what matters. Events are lines `<UTC time> KIND detail` in
`<plans>/<project>/.plaude/events`, append-only, so a line number is an address.
Declare kinds, and the gates to sample, in a `watch:` block list on any node:

    watch:
      - wake LANDED
      - quiet HOT
      - gate PreToolUse:Agent

`wake` kinds end a `plans wait`; `quiet` kinds are only recorded. `GATE_CHANGE`
and `MAIN_MOVED` wake by default, `WATCH_START` and `WATCH_STOP` do not. The
watch samples every 15 s: `MAIN_MOVED` when a checked-out HEAD in an active
plan's `cwd:` moves, and, for each `gate <event>` item, `GATE_CHANGE <event>
GO|NO-GO <reasons>` when `plans gate <event>` (run with empty stdin, so a probe
sees an ordinary spawn, not an exempt one) changes its verdict. A watch's first
sample emits, so a waiter learns the current state. A first-ever watch takes its
`MAIN_MOVED` baseline before it writes `WATCH_START`, so any commit after that
line is reported; a restart keeps the stored baseline. It stops an hour after the
last `--ensure` or `wait`.

The orchestrator loop:

    plans watch --ensure          # prints: watch <pid> <events path> line <n>
    plans wait --after <n>        # run_in_background; exit 0 prints "<line> <event>"

Re-arm with the line number it printed: `plans wait --after <that line>`. Exit 1
prints `TIMEOUT <line>` after 540 s; re-arm from that line too. A stale or foreign
`--after` past the end of the file is refused (exit 2). `plans wait` starts the
watch itself, so `--ensure` is only needed for the status line.

A project script reports its own events with

    plans event LANDED <id> <sha>

(`--plans-dir <tree> --project <name>` outside a session, where `PLANS_DIR` is not
set). The kind must be declared by `wake` or `quiet` and is not a built-in; the
line number is printed.

Gate sampling only sees what a hook can gate. A workflow's own `agent()` spawns fire
no `PreToolUse:Agent`, and `SubagentStart` cannot block, so hooked gates cover
session `Agent` calls and `Workflow` starts only.

## Roles

A project's kinds of agent are one block list, `roles:`, on any of its plans (it
counts at every status). Each item is a role name, `[a-z][a-z0-9-]*`, then
`key=value` words from `model effort agent edit gate prompt`, each at most once and
all optional:

    roles:
      - 'implementer model=sonnet effort=medium agent=implementer edit=cwd,plans gate=yes prompt=docs/implementer.md'

`model` and `effort` are syntax-checked only, not looked up. `agent` must be a
built-in (`Explore`, `Plan`) or name
`<config dir>/agents/<n>.md` or `<cwd>/.claude/agents/<n>.md`. `gate` is `yes`
(default) or `no`. `prompt` is a path, relative to the plan's `cwd:`, that must
exist. `edit` is a comma list of `none` (alone), `plans` (the project's plan directory), `cwd` (the calling agent's own working
directory, which is its worktree), or globs (relative to the plan's `cwd:`); it
covers the file tools only, not Bash. `worktree` is not a token (a workflow agent's
worktree name cannot be derived), `cwd` covers it.
A role named twice in one project is drift, and `plans check` reports the rest.

`plans roles [--json] [--project P]` prints the resolved map, one line per role
with an `enforced:` word (`yes`, `union with <roles>` for roles sharing an agent
type, `no (no agent type)`, `no (no edit scope)`); `--json` prints
`{"project": ..., "roles": {...}}` for a Workflow's `args`. It exits 2 when no
single project can be chosen. Nothing ships a default map.

`plans roles --round <id> [--json]` prints one round's agents and tokens per role,
without choosing a project: it finds the round's workflow runs among every session's
journals. Each figure names its source. Agent counts come from the journal and from
the run file's `result.agentsByRole`; tokens come from the transcripts (the last
turn's usage) and, separately, from the run file's per-agent `tokens`, which can be
missing for some agents (`2 of 3 agents`). Disagreeing figures are both printed and
never reconciled. It exits 1 when no run carries the id.

## Rounds

A round schedules many nodes at once. What it needs from the tree is one block list,
`round:`, validated by `plans check`. Each item is a verb and an argument:

| item | on | meaning |
| --- | --- | --- |
| `after <id>` | a task node | start after `<id>`'s outcome is recorded, whatever it was |
| `landed <id>` | a task node | start only if `<id>` landed |
| `lock <name>` | a task node | named mutex, `[a-z][a-z0-9-]*` |
| `stage <stage> <role>` | any node of the project, any status | binds `implement` or `verify` to a role from `roles:` (`open`, `record` and `wait` are gone: no agent does those) |
| `land <command>` | same | the landing command; default `plaude-land` |
| `after_land <command>` | same | run after a `LANDED`; default `plaude-ff` |

`plans check` reports an unknown verb, an item without argument, a dependency on an
unknown plan or on itself, a dependency cycle (`a -> b -> a`), a bad lock name, an
unknown stage, a stage on a role the project's `roles:` does not declare, a stage or
a `land` / `after_land` declared on two nodes of one project, and a `land` /
`after_land` command whose first word does not resolve in the declaring plan's `cwd:`
or on `PATH`. The defaults are not written anywhere in the tree.

`workflows/plaude-round.js` runs a round: args are `plans round table <parent>...
--json` plus `maxAgents`, `gate`, `answers` and, for a tree other than the session's
own, `plansDir` (the absolute path; every `plans` command in every brief then names it).
The table's `events` lists the kinds the tree declares in `watch:` (`plans event`
refuses any other kind, deliberately); a brief runs `plans event LANDED` /
`plans event LAND_FAIL` only when the kind is listed, so a tree with no `watch:`
declarations lands and reports the same, just without those watcher events. It spawns only `implement` (every task)
and `verify` (tasks with tests); labels are `<roundId> <stage> <task>`. Everything else
is the orchestrator's shell: `plans round table`, `plans status live <ids>`, `plans gate
PreToolUse:Agent </dev/null`, then start the workflow with that reading as `gate`. On
return, record every `toRecord` entry (`plans record [--done|--trial|--live] --note ...`; an
untested task has no verdict and is noted unverified; one whose `land.result` is `UNCOMMITTED`
waits in `land.worktree` and is `--trial` or `--live`, never `--done`; see `plaude.land.mode`). A `pause` (`gate`: NO-GO with a
start pending; `record`: a pending task waits on a finished, unrecorded one) is answered
by appending `answers[pause.n] = {gate: <fresh reading>, records: {<plan>: {recorded,
onFail}}}` and resuming with `resumeFromRunId`; on NO-GO wait in shell with `plans wait
--after <n>`, re-armed until `plans gate` reads GO. After the final return,
`plans status backlog <unstarted>`.

## Gate probes

`plans gate` exports `PLANS_DIR=<the tree it read>` into every check's environment,
so a probe reads the tree without a `--plans-dir`.

`plans probe <name> [args]` runs a probe, meant as the command of a `check:`.
Output contract: line 1 on stdout is a reason that reads on its own
(`7d quota 62% (need <=80)`), printed on GO too; exit 0 is GO, any other code
is NO-GO. `plans probe quota --max PCT [--max-age SECS] [--if-unknown go|no-go]`
reads `rate_limits.seven_day.used_percentage` from the hook's own session file
in `<claude dir>/statusline/`, else the freshest file, else the cache
`<claude dir>/gates/quota-refresh.json`, each only if younger than `--max-age`
(default 3600). Otherwise it refreshes: one trimmed `claude -p` call (haiku, no
tools, no settings, run from a temp dir, killed after 10 s) whose
`rate_limit_event` carries the 7d utilization, which is cached and shown as
`7d quota 63% (need <=80, refreshed)` (`cache` when read back). A failed
refresh (timeout, nonzero exit, logged out, no reading) prints `7d quota
unknown (<why>)` and answers as `--if-unknown` says, default `no-go`. `--max`
is required; plaude picks no default threshold.

`plans probe hold --for SECS [--no-go-after SECS] -- <command...>` runs the
command (via `/bin/sh`, stdin passed through) and holds its verdict steady.
State is `<claude dir>/gates/<sha1 of realpath(cwd) + command>.json`. The first
reading takes effect at once; an opposite reading flips the held verdict only
once the unbroken opposite run is a window old (`--for` for NO-GO -> GO,
`--no-go-after` for GO -> NO-GO, default the same, `0` flips at once). It exits
with the held verdict and prints the command's line 1, suffixed `(held GO,
NO-GO for 40s of 600s)` when the held verdict differs from the reading.
`PLANS_PROBE_NOW` (epoch seconds) overrides the clock, for tests.

`plans probe scope` (no arguments; hook JSON on stdin, tree from `PLANS_DIR`) tests
the realpath of an Edit, Write, MultiEdit or NotebookEdit path against the
union of the edit scopes of the roles whose `agent=` is the call's `agent_type`.
Declare one line per tool: `- PreToolUse:Edit plans probe scope`, and the same for
`Write`, `MultiEdit`, `NotebookEdit`. Outside is NO-GO (`role <roles> may not edit
<path> (edit=...)`); the main session (no `agent_type`), other tools, a type no
role names, and a role without `edit=` are GO. It reaches Agent-tool subagents and
workflow agents spawned with `agentType`; a workflow agent spawned without one
reports `workflow-subagent`, is GO ("role not identifiable"), and its scope stays a
prompt instruction. A missing `PLANS_DIR` or an unresolved project is NO-GO. The
project is the tree's only one, else the one whose plans have the check's own
`cwd:`. With `--strict` (the default template's lines use it), a file-tool call
by a `workflow-subagent` or by a type no role names is NO-GO instead of GO, so a
round that forgets `agentType` fails at its first edit; the main session, other
tools and a missing path stay GO.

`plans probe exempt [--agent-type NAME ...] [--resume] -- <command...>` reads
the hook JSON on stdin and prints `exempt: <why>` and exits 0 when the spawned
agent's type (`tool_input.subagent_type` on `PreToolUse:Agent`, never the
top-level `agent_type`, which names the caller) is one named, or, with
`--resume`, a Workflow start carries a non-empty `tool_input.resumeFromRunId`.
Otherwise it runs the command (via `/bin/sh`, stdin passed through) and takes
its verdict and line 1. Empty or non-JSON stdin is never exempt, so
`plans gate` sampled with no stdin answers as for an ordinary spawn. A
Workflow start has no type field, so `--agent-type` never exempts one. It
composes outermost (`plans probe exempt ... -- plans probe hold ...`) so
exempt calls feed no hold window. These gates cover session Agent calls and
Workflow starts only; a workflow's own `agent()` spawns fire no
`PreToolUse:Agent`.

`plans probe exempt --roles` (tree from `PLANS_DIR`) adds to the `--agent-type`
list every agent type for which every role naming it says `gate=no`; a type shared
with a gated role stays gated, and an unreadable tree adds nothing.

`plans probe spawn` (a `PreToolUse:Agent` check; hook JSON on stdin, tree from
`PLANS_DIR`) maps `tool_input.subagent_type` to its roles. A spawn that names no
model (`tool_input.model` absent: it inherits the session's) is GO, as is one naming
the role's model; one naming another model is NO-GO (`role <role> runs on <model>,
spawn asks <asked>`). A type no role names, roles naming no model or disagreeing on
one are GO. The agent file's own `model:` is not consulted. A missing `PLANS_DIR` or
an unresolved project is NO-GO. Neither reaches a workflow's `agent()`, which fires no
`PreToolUse:Agent`; model choice inside a round is the round's job, from
`plans roles --json`.

`plans probe ignored PATH...` (reads no stdin; runs in the check's cwd) is GO when
every PATH is git-ignored, by `git check-ignore -q` with `GIT_*` stripped from the
environment, a relative PATH taken from the repository toplevel. Outside a git repo
it is GO (`ignored: not a git repo`). A path that does not exist yet is also tried
as a directory (`PATH/x`), so `.claude/`, `.claude/worktrees/` and
`/.claude/worktrees` all answer. For the first PATH not ignored it is NO-GO and the
reason names the line to add, e.g. `.claude/worktrees is not git-ignored in <top> --
add it to .gitignore (heuristic: covers git and tools that read .gitignore)`; a git
failure other than "not ignored" is NO-GO and names it. It is a heuristic and
covers only git (`git add -A`, status) and tools that honour `.gitignore`: a
walker that ignores `.gitignore` is not detected. On `PreToolUse:Agent` or
`PreToolUse:Workflow` with `.claude/worktrees`, spawns are NO-GO until the
project's `.gitignore` carries `.claude/worktrees/`; plaude never writes that line.

## Default orchestration rules

`templates/orchestrate-rules.md` is a plan file holding the default rules for an
orchestrated project, as ordinary `check:`, `watch:` and `prose_only:` lines with
`{quota_max}` and `{hold_secs}` left for init to fill. It is not a live plan and
adds no mechanism: init copies its lines into the project's tree and invents none
of its own. It gates `Agent` and `Workflow` spawns on quota, hold and exempt
(resumes and ungated roles pass), checks a spawn's model against its role, requires
`.claude/worktrees` to be git-ignored on a spawn, applies `plans probe scope
--strict` to the file tools, and samples both spawn gates in `watch:`. The
`prose_only` lines say why the rest (round-internal spawns, urgency, build walkers,
loop bounds, agents that only run a shell command, delegation) cannot be coded. These hold by
construction and have no line: a single watch (the `watch.lock` flock), gating
starts only (checks hang on spawn events), and plan files only through the planner
(`hooks/planner-owns-plans.py`).

## Setting up an orchestrated project

`plans init [--project NAME] [--cwd DIR] [--root ID] [--answer KEY=VALUE ...] [--print |
--write] [--yes]` sets a project up once instead of by hand. It asks the questions in
`templates/orchestrate-init.json` (quota threshold, hold seconds, the implementer and
verifier models, the test command, whether to add a `git:pre-push` check, extra gate
commands and event kinds), each with its suggestion as the default, and also the
`plaude.land.*` config keys. It adds the rendered lines of `templates/orchestrate-rules.md`
to the project's root, the one whose `cwd:` is `--cwd` (asked, or `--root`, when several
match), and nothing else in the tree: it creates no node and writes no status. It then
offers the `.claude/worktrees/` line for the project's `.gitignore`, sets
`plaude.land.*` in the repo, runs `plans route` and `plans check`, and shows what
`plans gate PreToolUse:Agent` says now. It writes no permission rule and no project
fence; it prints the allow rules a round needs and says when `env.PLANS_DIR` is missing.

Without a terminal on stdin the default is `--print`: nothing is written, and the output
(the diff against the root and the side effects) is what an agent hands to the planner.
`--write` needs a terminal, shows the same and asks before each write (`--yes` answers
them all, and still needs one). `--answer` skips a question; a list question repeats its
key, and `--answer gate=` is the empty list. `prepush` and the test command have no
suggestion and must be answered.

Init only adds. Run it again and every line already there is skipped. A line that would
change one the root has (another threshold, a role redeclared, a second `git:pre-push`
with another command) is a conflict: every conflict is listed and nothing at all is
written, so the existing line is changed through the planner first.

## Round task table

`plans round table <parent>... [--json] [--round-id ID] [--plans-dir DIR]` computes what a
round starts from. Tasks are the runnable direct children of each parent: status
`backlog`, `live` or `redo`, `live` first, then `order:`. A child with
`last_attempt: fail` is listed under `held`, a `draft` under `drafts`; neither is a
task. Per task: `{id, cwd, after, landed, locks, tests}`, where `tests` is true when an
active plan with the same `cwd:` declares a `git:pre-push` check (`plans gate`'s own
selection), and `worktree`, only when the task's last Outcome is `UNCOMMITTED` and that
directory exists. JSON (sorted keys): `{project, parents, tasks, held, drafts, stages: {stage:
{role, agentType, model, effort}}, land, afterLand, roundId, baseAgents}`, plus
`waiting: [{id, on, worktree}]` when a child needs `on` landed first, whose work is
uncommitted in `worktree` (see `plaude.land.mode`); with
`baseAgents = N + T` (T = tasks with `tests`; a judged retry costs 1 + its tests); the
text form states that count in its header. The stages are `implement` and `verify`
(`verify` is required only when a task has tests; a `stage open|record|wait` item is
reported as an unknown round stage). `roundId` is `<project>-<UTC time>`, or the
`--round-id` word. `--batch` is gone and refused. Exit 2, one
line each, for: a parent unknown or in another project; a stage unbound, bound to an
unknown role, or to a role with no `agent=`; an `after` / `landed` target neither in the
table nor `done` (nor `trial` with uncommitted work, see `waiting`); a dependency cycle
within the table. A task with no `tests` is not
refused: it is implement-only (`tests: false`, counted once in `baseAgents`) and lands
unverified; `plaude-land` itself refuses at land time without `plaude.land.test`.

## Round shell commands

`plans status <status> <id>...` sets each node's `status:` through the tree's own
writer, so the root-status invariant and the status roll-up apply; every id is
checked before any is written, and a refusal is exit 2. `plans record --note <text>` also sets `note:` in
the same write as status and Outcome. The round workflow spawns only implementer and
verifier agents: the orchestrator runs the gate, waits (`plans wait`), records and sets
statuses in shell.

## Status roll-up

An inner node's status follows its children (nodes whose `parent:` is it; progress
records are not children), bottom-up so a deep change reaches every ancestor, in
this order: any child `live` makes it `live`; else any child `trial` makes it
`trial`; else all children `done` make it `done`, all `stale` make it `stale`, all
`backlog` make it `backlog`; otherwise (mixed done and stale included) it keeps its
written status. Roots -- no `parent:`, or a missing parent -- are never rolled up:
they keep their written status, and the root-status invariant is unchanged. A roll-up
cannot add a breach of it: an inner node turns `live`, `trial` or `backlog` only
above a descendant with that status, which already counts as unfinished work under
that root; and the refusal check of every writer judges the tree after the roll-up.
A conflict is drift, as before.

Every status writer (`plans status`, `plans record`, the `f` key) writes the roll-up
of the written node's ancestors in the same call, through `set_field`, so only
`status:` lines change. `plans rollup [--dry-run]` applies it to the whole tree and
prints `id: old -> new` per change (nothing when none); it is idempotent. `plans
check` reports `rollup: <file> is <s>, children say <t>` for an inner node a hand
edit left out of step.

## Workflow scripts

`workflows/` holds two Claude Code workflow scripts. `install.sh` links each into
`~/.claude/workflows/`, where Claude Code finds a saved workflow by name when the
project has none of its own.

- `plaude-step-loop.js` runs the runnable children of a plan one at a time: plan,
  implement in a worktree, verify, then a planner judge pass and a cheap shell pass that
  runs `plans record`, the status flip, the gate (read from `plans gate`'s last line,
  `GATES GO` or `GATES NO-GO: ...`, and its exit code) and `plans round table <parent> --json`
  for remaining, held, tests, worktree and waiting. `plans check` reports a `workflow:` node with no runnable
  child, but not one whose children are all done (a finished loop); no children, or a
  held remainder, is still reported. Its args are `parent` (required),
  `maxAgents` (default 6; base `4N + 2`), `plansDir` (the absolute path of the plans tree
  holding `parent`; every `plans` command in every brief gets `--plans-dir <plansDir>`, and the
  opening pass stops with an error if `parent` does not resolve there; pass it whenever the
  launching session's own `PLANS_DIR` is another tree), `implementModel` (default `sonnet`),
  `verifyModel` (default `haiku`) and `shellModel` (default `haiku`).
- `plaude-round.js` runs a round of nodes at once, with dependencies, locks and a
  gate. Its args are the JSON of `plans round table <parent>... --json` plus
  `maxAgents` (and the orchestrator's `gate`, `answers` and `plansDir`, with the same meaning as
  the step loop's: a task that does not resolve there stops the round with `unresolved`). It
  spawns only implement and verify agents; see Rounds.

Every agent has 10 minutes. An implementer that cannot finish commits what works, lands nothing
and returns `left`; a fresh implementer continues on the same worktree and branch, at most 4 times
per attempt, before verification. Continuations are their own allowance: they show in `agents` and
`continuations` in the result but do not use up `maxAgents`, so a run can spawn more than `maxAgents`.
A step still unfinished then is not verified, landed or recorded: the step loop stops with
`finished-false` and `node`, `left` and `worktree`; the round puts `error: not finished`, `left` and
`worktree` on the task's row and ends with `error`.

Neither script uses `isolation: 'worktree'`, which makes the worktree in the launching
session's repo. Each implementer makes its own worktree in the node's `cwd:` repo, at
`<toplevel>/.claude/worktrees/plaude-<id>-<short>` on branch `plaude/<id>-<short>`, lands from it
and removes it after a landing; on failure it stays and its path is returned for the verifier.
Every brief begins with one constant preamble telling the agent that the launching session's
latest user message, which workflow subagents are relayed, is not addressed to it.
Both take every spawn's type through `plaudeType(...)` (one exact helper line), which maps a
role to the launching thread's own type from `args.plaudeTypes`, filled by the naming hook
(see Desktop notifications, thread agent types); without it the type passes unchanged.
A session cannot launch either script directly (the hook refuses it): launch what
`plaude-thread workflow <N> plaude-round <task-name>` prints, with your own args added. To
resume, pass the run id in place of the name and launch with `resumeFromRunId`.

## Round script lint

`plans round lint <js>` checks a Workflow round script for six known mistakes and
prints `heuristic <name>: <file>:<line> <why>` per finding (exit 0 clean, 1 findings,
2 unreadable). Every finding is a heuristic over a light lexical pass, never proof:
`bash-c-single-quote`, `nondeterminism`, `meta-not-literal`, `literal-model`,
`agent-without-type`, `gate-agent`. `plans round lint --hook` is the
`PreToolUse:Workflow` form: it lints `<cwd>/.claude/workflows/<name>.js`, then
`~/.claude/workflows/<name>.js`, exits 2 on findings, and is GO with a stated reason for
a resume or a name it cannot resolve. The default rules template runs it.

## Landing

Worktree agents are sandboxed out of the shared checkout, so they cannot
fast-forward it themselves. `install.sh` links two plain-sh scripts into
`~/.local/bin` for this (they need `flock`):

- `plaude-land`, run inside a worktree: takes an exclusive lock (a file in the
  repo's git common dir, shared by every worktree, wait bounded by
  `$PLAUDE_LAND_LOCK_WAIT`, default 600 s), refuses tracked uncommitted changes,
  fetches and rebases on `<remote>/<target>`, runs the test command from the
  worktree top, then `git push <remote> HEAD:<target>` if green. Red tests, a
  rebase conflict (aborted) or a refused push instead push
  `HEAD:refs/heads/backup/<branch>` and exit non-zero. Last line:
  `LANDED <sha> -> <remote>/<target>` or `LAND-FAIL <why>; backup at backup/<branch>`,
  or `UNCOMMITTED <worktree path>` with `plaude.land.mode none` (below).
  Refusals before anything is tested (unset test command, dirty tree, detached
  HEAD, lock timeout) say `no backup pushed`.
- `plaude-ff`, run from any worktree or the main checkout: under the same lock,
  `git fetch` then `git merge --ff-only <remote>/<target>` in the main checkout
  (the first entry of `git worktree list`), only if it is on `<target>` with no
  tracked changes. Prints `FF <old>..<new>`, or `FF-SKIP <why>` and exits non-zero.

Both are per-repo through git config, so a project that lands on `dev` says so:

    git config plaude.land.test tests/run.sh   # required; unset is refused
    git config plaude.land.target dev          # default: main
    git config plaude.land.remote origin       # default: origin
    git config plaude.land.mode none           # default: unset, which lands

With `plaude.land.mode none` agents leave git to you: `plaude-land` commits, tests and
pushes nothing, ends with `UNCOMMITTED <worktree path>` and exits 0. The briefing tells
the session so, and that a git rule in the project's CLAUDE.md wins. Any other value is
refused.

A retry or a later step on a node continues in the worktree with its uncommitted work.
A child that needs such a `trial` node `landed` is not a task but in `waiting` of `plans round
table`. When only those are left, both workflows end with `uncommitted`, and `commitFirst`
lists each plan and worktree. Commit and land them, run `plans status done <plan>`, and
start the workflow again.

To let a sandboxed agent run these and nothing else of git in the main checkout,
add to `permissions.allow` in `~/.claude/settings.json`:

    "Bash(plaude-land:*)",
    "Bash(plaude-ff:*)"

Uncertainty: `Bash(cmd:*)` is the prefix-match form Claude Code's permission rules
use (the same shape as the `autoMode` entries in the user's settings), but no
permission-rule documentation was available locally to confirm it, and the
sandbox's own filesystem allowance for the main checkout is a separate setting
that was not checked. Verify with `/permissions`.

## The orchestrator briefing

`install.sh` adds a SessionStart hook (`plans brief --hook`) to the user settings,
the one SessionStart mechanism plaude has. Every session gets, first, the launch rules
(`templates/launch-rules.md`: every rule a plaude hook refuses on, so no agent has to find one
by trial; in a session fenced by `PLANS_DIR` one more line states the fence, and a fence that
does not resolve costs only the project's part, with the error reported), then the orchestrator role: the relay's `orchestrator
agents=subagents` rules (rule 6: when to ask the user; the main session orchestrates
everywhere: `orchestrator-no-edits.py` leaves edits and web use to agents), and a list of
reference files -- the `orchestrator` and `relay` skills, the `step=fix` rules, the
thread-sound details, the workflow scripts -- each with when to read it. Claude Code
inlines hook context only up to 10,000 characters (past it the model sees a 2 KB preview
and a file path), so the briefing is held to 9,000 (`planbrief.BUDGET`): the live tree
takes only the room left (so the text never names plaude's own checkout path), and an
assembly still over budget starts with a warning line naming the saved full text
(`<config dir>/plaude-briefing/last-briefing.md`). A session that starts in a plaude
project's directory -- the one its `PLANS_DIR` fence names, or the one a root's `cwd:` contains -- is told it is that project's
orchestrator and how plaude works there: the planner owns the tree, code changes
happen in a worktree per agent in the node's repo and land through `plaude-land`,
independent nodes get own threads, dependent ones `plaude-step-loop` / `plaude-round`,
and waits and records are shell. The text is `templates/orchestrator-brief.md`,
filled with the project's roles, landing config, lock and sharing, then the live tree
(unless the project's own SessionStart hook prints it), after the launch rules and
before the role. Anywhere
else it prints only the role. `s` on a root starts a session seeded as the orchestrator.

## The project fence

A session whose environment sets `PLANS_DIR` (a project's `.claude/settings.json`
sets it; plaude exports it into every session it launches) is fenced to that tree,
and so is every subagent it spawns. The fence is enforced in code, not by
instruction:

- Every entry point resolves its plans directory through one function,
  `plantree.resolve_plans_dir`: `plans` (each word, including `brief`, `repo`,
  `probe`, `round`, `init` before they are dispatched), `plaude`, and the modules
  run directly. With the fence set, a `--plans-dir` that resolves (symlinks and
  `..` followed) outside it, or a `--project` other than the fenced project, is
  refused with exit 2. `plaude -l`, `-n`, `-d`, `--allow` and `--disallow` are
  refused in a fenced session.
- A child cannot lift the fence by emptying its own `PLANS_DIR` (`env -u`, `unset`,
  `env -S`, `read`, ...): on Linux `plantree` also reads the `PLANS_DIR` that each
  ancestor process up to the outermost `claude` was started with
  (`/proc/<pid>/environ`, which a child cannot change). Every such fence binds and
  the narrowest wins; a local `PLANS_DIR` may narrow it, never widen it. It binds
  paths inside its own plans root only, so a tree under another `HOME` (the test
  suite's) is usable, with links from it into a fenced-off project skipped.
  Without `/proc` (macOS) the local `PLANS_DIR` alone fences, as before.
- `--project <name>` limits what is read, in any session: the tree, `path` and
  `check` load only that project's directory and report only its nodes, so
  `plans --project demo check` never reports another project's drift.
- `hooks/plans-fence.py` denies file-tool and Bash calls that reach a path inside
  the plans root but outside the fence (the plans root itself included, so
  `grep -r` over every project is refused). Plan mode's scratch files at the top of
  the plans root stay readable. Everything else passes, and an unfenced session is
  unchanged. Bash is judged on its path-like words (comments, `$'...'`, braces,
  globs and extglobs understood, values attached to options such as `-o../x`, and
  relative words from every directory a `cd`, `pushd` or `env -C` on the line may
  leave it in, and `python -c`-like code that joins home with quoted parts),
  so `cat`, `grep` and `plans --plans-dir` alike
  are covered; so is a recursive reader with no path run in `~/.claude`
  (`grep -r x`, `rg x`, `ls -R`), and Grep rooted at `~` or above, since Claude
  Code's Grep runs ripgrep with `--hidden` (the binary's own string table carries
  `--hidden` beside the VCS directories it excludes) unless its `glob` matches no
  file of another project. A call too large to check in 3 s is denied, asking
  for a smaller command. A symlink inside the fence that leads
  out of it makes recursive reads of the fence (and Grep) refused, naming the
  link to remove.
- In a fenced session a plan whose parent is not in the fence is listed as
  "parent outside this project", a note rather than drift: telling a parent in
  another project from a missing one would mean reading the other projects. An
  unfenced `plans check` still reports a truly missing parent.

### Allowing a path

When a project cannot work without something in another project's plans, you can
let its sessions read it. Run this in a normal (unfenced) terminal:

```sh
plaude --allow PATH PROJECT      # PATH: a file or folder inside the plans directory
plaude --allow PROJECT           # what PROJECT may read; `plaude -l` shows it too
plaude --disallow PATH PROJECT   # take it back

# let the sessions of `webshop` read the API notes of `backend`
plaude --allow ~/.claude/plans/backend/api-notes.md webshop
```

- Sessions fenced to PROJECT, and their subagents, read PATH with Read, Grep, Glob
  and plain Bash reads. It takes effect at the next call, without a restart.
- It is read-only. Edit, Write, MultiEdit and NotebookEdit stay denied, and a Bash
  line reaches PATH only when it is made of `cat`, `head`, `tail`, `wc`, `ls`, `grep`,
  `egrep`, `fgrep`, `stat`, `diff`, `cmp`, `nl`, `cut`, `echo`, `pwd`, `true` and a
  leading `cd ... &&` with no `;` or `||` after it (or a `cd` alone), without substitutions, parentheses, heredocs,
  variables other than `$HOME`, `$PLANS_DIR` and `$CLAUDE_CONFIG_DIR`, or redirection
  to a file (`/dev/null` and `2>&1` are fine). A shell left inside PATH, or inside the
  list's folder, runs only such lines. `rg`, `find`, `sed`, `sort` and `plans` are
  not on the list.
- Nothing else opens: not the folder around PATH, not a sibling, not the plans
  directory's listing, not what a symlink inside PATH points at. If PATH is later
  replaced by a symlink it opens nothing.
- The plans root, anything above it, a missing path and an unknown project are
  rejected.
- Only you can grant. The list is `plaude-fence/allow.json` in the configuration
  directory (`~/.claude`); a fenced session cannot run `--allow` or `--disallow`, and
  the hook refuses it any write tool or non-read command on that directory, and
  any non-read command that so much as names `plaude-fence`. A
  missing, unreadable or malformed list allows nothing.
- When the hook refuses another project's path, the message names the `--allow`
  command for you to run.

The hook is a wall against reaching another project by accident or by a plain
command, not a sandbox. Accepted gaps:

- paths computed at run time (`$(...)` output, a `$VAR` set earlier in the same
  command, decoding, `sh script.sh`). In `python -c`-like code only home joined
  with quoted parts side by side is seen, not a path built in steps;
- another command's own directory option (`tar -C ~`, `sudo -D ~`);
- a process outside the session's process tree (`sudo`, `ssh localhost`,
  `tmux new-window`, `systemd-run`, cron, `at`) has no ancestor fence, and
  without `/proc` nothing stops `env -u PLANS_DIR plans` but the hook's text check;
- Bash recursive searches rooted at `$HOME` or above (`grep -r x ~`, `find /`),
  unless the fence holds an outward symlink; one rooted at `~/.claude` is denied;
- a symlink outside the fence pointing into another project, followed by a
  recursive search of the directory holding it (`grep -R x ~/notes` with
  `~/notes/l -> ~/.claude/plans/beta`), or created and followed in one command;
- a many-level glob outside the plans root that passes through a symlink into it;
- Grep's `type` filter is not mapped to file names, so Grep at `~` with a `type`
  alone is denied, and `!(...)` extglobs are matched as `*` (more denials, not fewer).

To look at another project, start a session in that project (or an unfenced one).

## A tree shared by a team

`plans lock` makes a tree read-only on disk except to the planner and plans' own
typed writers (planlock.py). `plans init --tree-repo <empty repo>` shares a tree
through git; a teammate runs `plans init --join <repo> --project <name>`. Every write
is committed and pushed in the background, the planner's calls pull first, the TUI
pulls every two minutes, and a conflicting rebase is kept and reported by `plans
check` (plansync.py). `claim:` names who is working on a node and warns a second
starter. In a shared tree `cwd:` names a repo from a root's `repos:` (`name url`) and
each person maps it to their checkout in `.plaude/repos.json` -- `plans repo` lists
and maps, init converts paths when it shares and asks for checkouts when one joins
(planrepos.py).

## The planner agent

`agents/planner.md` is tracked here and installs to `~/.claude/agents/planner.md`;
install.sh links every `agents/*.md` the same way, so the named role agents
`implementer`, `verifier`, `auditor` and `researcher` (web search and fetch) install beside it.
It is not optional: nine seed strings in `plantui.py` tell a session to "use the
planner agent", and with the file absent those seeds do not fail — they name an
agent that does not exist and the session quietly plans without it.

The live path is a symlink to the tracked file, so there is one file and
editing either edits both. It used to be a copy that drifted without `git
status` seeing it; nothing has to be diffed before committing any more.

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

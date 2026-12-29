#!/usr/bin/env python3
"""Interactive TUI over the plan tree that `plans` renders.

The tree, its statuses and its progress markers all come from `plantree` -- this
module adds navigation and per-plan Claude sessions on top, and stores nothing of
its own: a plan's session lives in tmux under `plan-<id>`, so it survives both
this TUI and the SSH connection.

Press `?` for the keys. The arrows move; every action answers to its bare letter
and to the Ctrl pair it was first spelled with.

A session's model, context left and account quota are not tracked here -- they
come from the numbers Claude hands its own status-line hook, which
`~/.claude/statusline-command.sh` keeps per session under `~/.claude/statusline/`
for `statusline_facts` to read. So this shows exactly what the session shows,
without the rendered line being the contract. What a session is *doing* comes
from its own record in `~/.claude/sessions/<pid>.json` -- `status`, and the
`tmux` session it names itself -- including whether it is waiting on you, which
is never read off the screen. The pane is still read for the one thing neither
file carries: the background shells it left running. `STATUS_LINE_RE` and
friends below stay as the fallback for a session whose hook has not written a
file yet.

Optional frontmatter key, read via `plantree.KEYS`:

    cwd:  directory a session for this plan starts in (default: the TUI's own)
"""

import argparse
import atexit
import base64
import curses
import datetime
import errno
import functools
import hashlib
import json
import math
import os
import platform
import pwd
import re
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
import traceback
import unicodedata
import uuid

# ncurses otherwise waits a full second on a bare Escape before reporting it.
os.environ.setdefault("ESCDELAY", "25")
# The tmux configuration plaude's servers start with and re-read on every plaude
# start: the key bindings and tmux's own `escape-time`. install.sh copies the repo's
# template here once and it is the user's from then on; the template stands in
# for it where it has not been installed.
TMUX_CONF = os.path.expanduser("~/.tmux-plaude.conf")
TMUX_CONF_TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "plaude.tmux.conf")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import planlock
import plansync
import plantree
import planpane
import planwatch

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "hooks"))
import tmuxpath

SESSION_PREFIX = "plan-"
# A plan-writing session is named for where the plan will go, not for a plan id.
DRAFT_PREFIX = SESSION_PREFIX + "new-"
# The tree browser's own home, not a `plan-*` name: it carries no plan id, and a
# bare name keeps it out of every `plan-*` scan the rest of this file does (session
# polling, key bindings, hand-offs). Persistent so a prompt can be queued into it
# later without anything having to start it first -- see `hand_off_to_plaude_session`.
PLAUDE_SESSION = "plaude"
WRITING_MARK = "\u270e"
# The mark says a session is *writing* a plan rather than carrying one out. A
# `plan-new-*` session says which it is by its name; a `plan-<id>` session cannot,
# since one name holds both kinds -- so the session <CR> seeds to edit the plan
# says it with this tmux option instead. tmux is the right shelf for it: it already
# holds the session, so the flag lives exactly as long as the session does, is
# there again after this TUI restarts, and nothing here has to store it.
WRITING_OPTION = "@plaude-writing"
# Owner keys for the two drafts that belong to a project rather than to a plan;
# `:` cannot occur in a plan id the way `session_name` sanitizes it, so neither collides.
PROJECT_OWNER = "project:"
NEW_PROJECT_OWNER = "new:project"
# Prefix for a tmux *session* target: `plan-x` otherwise matches `plan-x-y`.
EXACT = "="
TRASH_DIR = ".trash"
POLL_SECONDS = 2.0
CAPTURE_LINES = 40

BUSY_MARKERS = ("esc to interrupt",)
# Current builds drop that hint and leave only `<Verb>… (<elapsed> · …)`.
BUSY_RE = re.compile(r"…\s*\(\s*\d")
# The spinner lives in the fixed bottom UI; higher up is scrollback.
BUSY_TAIL_LINES = 15
# A screen that names its own key claims it outright: `esc to interrupt` above is
# one instance already; a usage-limit wait's own `esc to cancel` is another, and it
# is not `busy` in the sense that word means elsewhere here -- see `session_state`.
# Not a bare `esc to \w+`: Claude Code also prints that exact shape as a standing
# hint -- `esc to clear` on a filter line, among others -- and a phrase test that
# matches a hint parked in the prompt box permanently would turn the step-out off
# for good, which a wrong reading of `<Esc>`'s binding must
# never do. So the verb is named rather than wildcarded.
ESC_CLAIM_RE = re.compile(r"\besc(?:ape)? to (?:cancel|interrupt)\b")

# The other wording of a hit limit names no key at all, so ESC_CLAIM_RE above
# never sees it: "You've hit your session limit -- resets <time>" stops rather
# than auto-resuming. A class test, not that sentence -- a qualified limit
# token plus a "resets" naming an actual clock, on the same tail line, so a
# third wording of either half still reads as this state rather than falling
# through to `idle`. The clock requirement is deliberate: this very plan's
# planning file quotes the wording with a literal "<time>" placeholder, and a
# session that merely has that file open in scrollback must not be read as
# hitting a limit -- a real banner never emits the word "resets" without a
# real time after it.
LIMIT_TOKEN_RE = re.compile(r"\b(?:usage|session) limit\b", re.IGNORECASE)
LIMIT_RESETS_RE = re.compile(r"\bresets\b.*\d")

# A session can leave background shells running past the end of its turn, so `idle`
# on its own is a lie -- the count is read off the screen and said beside the state.
# The mode line is the source: it is part of the fixed bottom UI and stays put, while
# `N shells still running` belongs to a turn's last line and scrolls away. Reading the
# whole pane instead would count `Ran 2 shell commands` in the transcript above.
# Other kinds of background work share the shell's item, comma-separated:
# `· 1 shell, 2 monitors ·` (seen 2026-09-30), so a comma bounds it as `·` does,
# and each kind is read by name. The kinds are the ones seen; another would read
# as none until it is added here.
MODE_LINE_MARK = "\u23f5\u23f5"
BACKGROUND_KINDS = ("shell", "monitor")
BACKGROUND_RE = re.compile(r"(?:^|[\u00b7,])\s*(\d+)\s+(" + "|".join(BACKGROUND_KINDS)
                           + r")s?\s*(?=[\u00b7,]|$)")
# The fallback, for the modes whose bottom line carries no `MODE_LINE_MARK`.
SHELL_RUNNING_RE = re.compile(r"\b(\d+)\s+shells?\s+still running\b")

# The status line reads `<model> <dir> (<branch>) | Context left: N% | 5h N% 7d N%`,
# and only the model and the shortened dir are always present. These are the
# fallback path now -- `statusline_facts` reads the same numbers from a file -- and
# they are why it is a fallback: a pane truncates the line at its own width, and a
# session's own banner can look enough like a model name to be read as one.
STATUS_LINE_RE = re.compile(r"^\s{0,4}(?P<model>[^|/~]{1,32}?)\s+(?:\.\.\.|~|/)\S*")
CONTEXT_RE = re.compile(r"Context left:\s*(\d+)%")
FIVE_HOUR_RE = re.compile(r"\b5h\s*(\d+)%")
SEVEN_DAY_RE = re.compile(r"\b7d\s*(\d+)%")

MODEL_CHOICES = (None, "opus", "sonnet", "haiku", "fable")

# `permissions.defaultMode` in settings.json is this user's own starting mode and
# is `plan`, under which a session cannot run a shell -- a plan session executes,
# so it says which mode it wants rather than inheriting that one. `auto` takes at
# startup on v2.1.273, and the "Teach auto mode about your environment?" question it
# used to open on is asked once per machine -- the answer lives in settings.json
# under `autoMode`, so a session started here opens on its plan.
PERMISSION_MODE = "auto"

# `n` hands the real terminal to an editor, so it has to be the editor this
# machine's owner actually uses -- `$VISUAL` before `$EDITOR` because that is
# exactly the distinction the two variables have always drawn, and `run_detached`
# gives a child the full screen, which is what `$VISUAL` promises. `nano` stays as
# the floor rather than failing, since an unset `$EDITOR` is the common case on a
# fresh machine and it is what this opened for its first year.
#
# Split into an argv rather than taken whole, because both variables are routinely
# set with flags -- `code -w`, `emacsclient -t`, `vim -p` -- and `run_detached`
# execs a list, not a shell string: unsplit, the flags would be read as part of
# the program's name and every `n` would fail with ENOENT.
EDITOR_FALLBACK = "nano"


def editor_argv():
    """The editor `n` opens, as an argv. Unparseable (an unbalanced quote) falls
    back rather than raising: `n` is one key on a tree of plans, and a typo in an
    exported variable should cost the editor of choice, not the keypress."""
    named = os.environ.get("VISUAL") or os.environ.get("EDITOR") or EDITOR_FALLBACK
    try:
        argv = shlex.split(named)
    except ValueError:
        argv = []
    return argv or [EDITOR_FALLBACK]


EDITOR = editor_argv()

# Claude Code has no "leave this session" action, and tmux cannot see whether the
# prompt box is empty -- so these keys run `--key` below, which reads the pane and
# either steps back out to the tree or passes the key on through.
DETACH_KEYS = ("Escape", "Left")
PROMPT_MARK = "❯"
# The input box's top edge, and how far above the cursor `text_left_of_cursor`
# looks for the `❯ ` row that opens a multi-line prompt.
BOX_RULE = "───"
PROMPT_ROWS_UP = 200
SGR_RE = re.compile(r"\x1b\[[0-9;]*m")
# Claude Code offers a suggested prompt inside the empty box, dim. As text it is
# what someone typed, so the styled capture is the only thing that tells them apart.
GHOST_RE = re.compile(r"\x1b\[2m.*?(?:\x1b\[(?:0|22)m|$)")

# The planner's rule is to stop at 30% of the context used, so a session with less
# than this much left is already past the bar and wants handing off.
HANDOFF_CONTEXT_LEFT = 70

SEED_SESSION = (
    "Read {path} -- that plan is this session's context. Report where it stands "
    "and what comes next, then wait for my instruction."
)
# A root's session is the project's orchestrator: the plaude briefing the
# SessionStart hook gives every session says how it delegates; this says it is the one.
SEED_ORCHESTRATOR = (
    "You are this project's orchestrator -- the plaude briefing above says how the "
    "tree, the planner, worktrees, landing and workflows work here. Read {path}, then "
    "report where the project stands and which nodes are runnable next, and wait for "
    "my instruction."
)
# A node with `workflow:` asks for that saved workflow instead of waiting. The agent
# count is stated up front -- R-a's base of 4N + 2 for N runnable children -- and the
# same number goes to the script as `maxAgents`, which enforces it.
SEED_SESSION_WORKFLOW = (
    "Read {path} -- that plan is this session's context. Report where it stands, "
    "then declare a thread (`plaude-thread N \"<label>\"`), run `plaude-thread "
    "workflow N {workflow} <task-name>`, and launch the `scriptPath` it prints with "
    "the Workflow tool, merging its `args` into {args}, changing none of those. "
    "It has {steps} runnable steps: {max_agents} agents base (4N + 2, N = {steps}); "
    "the script caps itself at maxAgents. plansDir is the plans tree that holds the "
    "plan."
)
SEED_MODIFY ="Use the planner agent to update the plan at {path}."
# A draft is a stub whose scope its parent already fixed, so writing it out is a
# different instruction from editing a plan that already says something.
SEED_WRITE = (
    "Read {path} -- a draft stub, and whatever its parent says its scope is. Use "
    "the planner agent to write the plan out, then to clear its `note:` and set "
    "its status to `backlog` -- written and ready, but no session has started on "
    "it yet."
)
# Nothing to read: the planner agent has to be told what the plan is for first.
SEED_NEW_ROOT = (
    "Write a new root plan in {dir} for project `{project}`. Ask me what it is for, "
    "then use the planner agent to write it -- a root declares `plan:` and "
    "`project:`, no `parent:`, and `cwd:` with the project's folder; ask me for "
    "that folder unless another root of the project names it."
)
SEED_NEW_CHILD = (
    "Write a new plan in {dir} as a child of `{parent}` -- read {path} first, so "
    "the child decomposes a step that plan actually has. Ask me what the child is "
    "for, then use the planner agent to write it; it declares `parent: {parent}` "
    "and the same `project:`. If what I describe carries that plan on rather than "
    "decomposing it, say so -- that is a continuation sibling, not a child."
)
# `+ new project` survives only in the tree that holds every project, where what
# it writes lands one level down and is therefore on screen. It does not make an
# instance behind your back: a project's directory *is* how a tree is addressed,
# so the project it creates is reachable as `plaude <name>` the moment it has a
# plan in it -- never the empty tree the rule in the plan guards against, because
# the directory and its first root are written together. From inside an instance
# that same row wrote into the plans directory, a sibling of the tree showing the
# row, so the project never appeared where it was asked for; `plaude -n <name>`
# is that gesture, with refusals this row had no way to make.
SEED_NEW_PROJECT = (
    "Write a new root plan in a new directory {dir}/<project>/ named for the "
    "project, which has none yet. Ask me which project it starts and what it is "
    "for, then use the planner agent to write it -- a root declares `plan:` and "
    "`project:`, no `parent:`, and `cwd:` with the project's folder; ask me for "
    "that folder unless another root of the project names it."
)
# `c` drives both halves: the running session writes the record, then a fresh one
# picks that record up. Single-line on purpose -- it is typed into the input box.
SEED_RECORD = (
    "You are being handed off. Write your record yourself -- you hold this "
    "session's context and nothing else does: what {path} turned out to be, what "
    "is done, what is in flight, what comes next, and anything a fresh session "
    "could not reconstruct from the repo. Write it so a session reading only that "
    "file needs to ask nothing. Then use the planner agent to place it in {dir} "
    "with `progress_for: {plan}` and `project: {project}`, and to set the plan's "
    "own `note:` to what is left. The plan itself stays `live` -- handing off is "
    "not finishing it, so mark it `done` only if its goal is actually met. "
    "Then stop; start no new work."
)
SEED_CARRY_ON = (
    "Read {path} -- the plan the planner agent placed when the previous session "
    "handed off. It opens with where this starts. Execute from there."
)
SEED_FROM_PROGRESS = (
    "Read {progress} -- the record the previous session wrote as it handed off -- and "
    "then {path}, the plan itself. Use the planner agent to place what remains, then "
    "execute from there."
)
# The seeds whose session is there to write the plan, not to execute it -- the two
# <CR> starts. `WRITING_OPTION` is set for these and for no others; the rest place
# or read a plan on their way to doing the work it describes, which is not the same.
WRITING_SEEDS = (SEED_MODIFY, SEED_WRITE)

# Pair number, and whether it needs bold. On an 8-colour TERM -- `screen` is one --
# green, red, yellow and cyan are spoken for by the time `redo` asks for a colour, so
# it takes blue and earns its legibility from bold rather than a bright pair that is
# not there to ask for. `trial` starts on that same trick, `draft`'s own pair with
# bold standing in for the orange an 8-colour terminal does not have -- and `loop`
# upgrades it to pair 9, real 256-colour orange, once `TERM_256_SIBLING` (or the
# pane's own TERM) has actually made one available. A status missing here is a real
# unknown and shows as magenta.
STATUS_COLORS = {"live": (1, False), "done": (2, False), "stale": (3, False),
                 "draft": (4, False), "backlog": (5, False), "redo": (8, True),
                 "trial": (4, True)}
UNKNOWN_COLOR = (7, False)
# What `f` offers, in the order a plan tends to travel: written but not started,
# working, then not after all, then the three ways of being closed. `trial` sits
# just before `done` -- the agent's own belief that it is finished, not yet a
# person's.
STATUS_ORDER = ("backlog", "live", "redo", "trial", "done", "stale", "draft")
# `live`/`done` sits before it and stays put; only what follows it crawls.
STATUS_SEPARATOR = " · "
# How long a hand-off's `restart` step waits for something to land before it
# gives up -- `restart_step` puts it on the step as its `expires`.
HANDOFF_TIMEOUT = 900.0
# `send_prompt` returning true is not the turn starting, and a poll can land in
# the gap between them.
QUEUE_DELIVER_GRACE = 20.0
# How long a trigger gets to come true before its job gives up and says so,
# rather than sitting silently forever. An `at <time>` job counts from its own
# `when`, not from when it was queued -- one written today for next week is not
# a day from expiring the moment it is saved.
QUEUE_EXPIRY = 24 * 3600.0

HELP = """plans tui -- keys

  Move
  <Up> <Down>        move
  <Left> <Right>     fold, unfold, attach
  <M-Up> <M-Down>    reorder plan
  click, wheel       select, scroll
  w                  watch events

  Sessions
  <CR>               open plan with Claude
  s                  start or attach
  t                  attach only
  c                  hand off to fresh session
  q                  queue a prompt
  x                  kill session, then delete
  W                  set start directory

  Plans
  a                  new child plan
  n                  edit file
  f                  set status
  z                  undo delete
  b                  next project band colour

  Other
  u                  mute notifications
  r                  reload
  ?                  this list

In a session: <Left> on an empty prompt returns here.
Tmux prefix then d returns; prefix then x kills plaude."""


# Claude's own records, not plaude's, so these stay shared across every tree --
# they are keyed by session id and pid, which mean the same thing whichever tree
# is on screen. They follow `claude_dir()` because they are Claude's files, and
# `CLAUDE_CONFIG_DIR` is what moves them.
SESSIONS_DIR = os.path.join(plantree.claude_dir(), "sessions")
# Where the status-line hook leaves the numbers it was handed, one file per session
# id -- see `statusline_facts`.
STATUSLINE_DIR = os.path.join(plantree.claude_dir(), "statusline")
# Claude Code's own vocabulary, from ~/.claude/sessions/<pid>.json. `waiting` is the
# one a permission prompt reports, observed 2026-09-17: a session that has stopped
# to ask for approval sits at `waiting` until it is answered. It was missing here,
# and an unmapped status reads as "Claude has not said", which sent exactly the row
# that needs you to the screen-reading fallback instead. The three below it are kept
# as Claude Code's documented names for the same condition. `shell` is the same gap
# again, observed 2026-09-29 on 2.1.278: a turn that ended with a background shell
# still running used to report `busy` and now reports `shell`. It maps to what it
# used to say, so `+ ❮1❯` shows again.
CLAUDE_STATUS = {"busy": "busy", "idle": "idle", "waiting": "needs",
                 "needs_input": "needs", "needs_approval": "needs",
                 "blocked": "needs", "shell": "busy"}


def live_pane_ids():
    """Every pane id this server currently holds -- `{"%1", "%12", ...}`.

    Asked for only when two records disagree about who owns a session, which is
    rare enough that the call is not worth making on every poll."""
    return set(tmux("list-panes", "-a", "-F", "#{pane_id}")[1].split())


def session_records():
    """Claude's own session files, for processes that are still alive.

    Keyed two ways, both from the record itself: by the background job a
    parked session handed its work to, and by tmux session name -- a record
    spells its own `"tmux": "plan-<id>:@12.%12"`, so the session a row owns is
    a dict lookup rather than a `list-panes` call and a pid match.

    **Two live records can claim one session**, and being alive is not enough to
    settle it: a claude started in a pane that has since been replaced keeps
    running -- its own pane gone, its record still naming the session by name --
    while a fresh claude takes the same session over. Measured here with two
    processes a day apart both spelling `plan-plaude-per-project-instances`.
    Whichever `os.listdir` happened to yield last used to win, so a row's status
    was a coin flip between the session you are watching and one that stopped
    reporting hours ago -- and since `session_state` consults the screen only
    when the record says nothing at all, a stale `idle` silenced the pane's own
    spinner and the row read idle, in dim grey, while claude was plainly busy.

    So the pane adjudicates, the same remedy the statusline twin got: a record
    naming a pane this server still holds beats one that does not, and freshest
    mtime breaks what is left. That leaves the answer right even when every
    claimant's pane is gone, which is when there is no pane to ask."""
    by_job, claims = {}, {}
    try:
        names = os.listdir(SESSIONS_DIR)
    except OSError:
        return by_job, {}
    for name in names:
        if not name.endswith(".json"):
            continue
        path = os.path.join(SESSIONS_DIR, name)
        try:
            with open(path, encoding="utf-8") as handle:
                record = json.load(handle)
            pid = int(record["pid"])
            stamp = os.path.getmtime(path)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not os.path.isdir("/proc/{}".format(pid)):
            continue
        if record.get("jobId"):
            by_job[record["jobId"]] = record
        # tmux forbids `:` and `.` in a session name, so the head is unambiguous;
        # the tail is `@<window>.%<pane>`, and the pane is what is checked below.
        where = record.get("tmux")
        if where:
            session, _, pane = where.partition(":")
            claims.setdefault(session, []).append(
                (stamp, pane.rsplit(".", 1)[-1], record))
    by_tmux, panes = {}, None
    for session, claimants in claims.items():
        if len(claimants) > 1:
            if panes is None:
                panes = live_pane_ids()
            on_a_pane = [c for c in claimants if c[1] in panes]
            claimants = on_a_pane or claimants
        by_tmux[session] = max(claimants, key=lambda c: c[0])[2]
    return by_job, by_tmux


def statusline_facts(record):
    """Model, context left and account quota -- the numbers Claude hands its
    status-line hook, not the line the hook drew.

    These used to be regex-read back off `capture-pane`, which made the rendered
    text the contract: the hook emits one fixed-length string, a pane truncates it
    at its own width, and a detached pane is 80 columns -- so a long cwd or branch
    name pushed `Context left:` off the right edge and the column simply went blank
    until someone attached. The hook is handed `context_window.remaining_percentage`
    as a number; `~/.claude/statusline-command.sh` now keeps each render under
    `STATUSLINE_DIR/<session id>.json`, and this reads that.

    Empty when there is no file yet -- a session started before this existed, or one
    whose first status line has not drawn -- and the caller falls back to the pane.

    Tags a quota reading with `_quota_mtime`, the file's own mtime: sessions poll
    at different times and their files go stale between turns, so `poll_sessions`
    needs each reading's age to fold the freshest one rather than whichever node
    it happens to visit last. Popped back off before an `info` dict is stored or
    displayed."""
    session_id = (record or {}).get("sessionId")
    if not session_id:
        return {}
    try:
        with open(os.path.join(STATUSLINE_DIR, session_id + ".json"),
                  encoding="utf-8") as handle:
            mtime = os.fstat(handle.fileno()).st_mtime
            blob = json.load(handle)
    except (OSError, ValueError):
        return {}
    facts = {}
    model = (blob.get("model") or {}).get("display_name")
    if model:
        facts["model"] = short_model(model)
    left = (blob.get("context_window") or {}).get("remaining_percentage")
    if isinstance(left, (int, float)):
        facts["context"] = int(round(left))
    limits = blob.get("rate_limits") or {}
    have_quota = False
    for key in ("five_hour", "seven_day"):
        window = limits.get(key) or {}
        used = window.get("used_percentage")
        if isinstance(used, (int, float)):
            facts[key] = int(round(used))
            have_quota = True
            # The account-wide twin of `resets_at` below, kept only beside a
            # used % read from this same file: `poll_sessions` folds it with
            # that used % and never on its own, so a pace (see `pace_level`) is
            # never worked from one source's used % and another's window.
            window_end = window.get("resets_at")
            if isinstance(window_end, (int, float)):
                facts[key + "_resets_at"] = window_end
    if have_quota:
        facts["_quota_mtime"] = mtime
    # Per-session, for the limit clock -- a reset time shown as a clock only
    # means anything beside the session that is actually waiting on it. The
    # `<key>_resets_at` copies above are a second, account-wide reading, folded
    # into `quota` for the footer's pace colour; this one stays put.
    resets_at = (limits.get("five_hour") or {}).get("resets_at")
    if isinstance(resets_at, (int, float)):
        facts["resets_at"] = resets_at
    return facts


def claude_status(name, by_tmux, by_job):
    """What Claude says it is doing, or None if it has not said."""
    record = by_tmux.get(name)
    if record is None:
        return None
    # A parked interactive session hands its work to a background job, and that
    # job is the one whose status keeps moving.
    if record.get("parkedJobId"):
        record = by_job.get(record["parkedJobId"], record)
    return CLAUDE_STATUS.get(record.get("status"))


def kill_claude(name):
    """tmux takes the pane's process; a parked background job is a separate one
    and outlives the pane unless it is killed too."""
    by_job, by_tmux = session_records()
    record = by_tmux.get(name)
    parked = record.get("parkedJobId") if record else None
    worker = by_job.get(parked) if parked else None
    tmux("kill-session", "-t", EXACT + name)
    if worker:
        try:
            os.kill(int(worker["pid"]), signal.SIGTERM)
        except (OSError, ValueError):
            pass
    return worker


def session_name(plan_id):
    return SESSION_PREFIX + re.sub(r"[^A-Za-z0-9_-]", "-", plan_id)


def new_plan_session_name(project, parent):
    """A plan being written has no id yet, so its session is named for where the
    plan will go. That is enough to be idempotent the way every other session is:
    a second press under the same parent attaches to the one already writing it."""
    if parent:
        return session_name("new-under-" + parent["plan"])
    if project:
        return session_name("new-in-" + project)
    return session_name("new-project")


def drafting_owners(alive, by_tmux, by_job):
    """The plan-writing sessions, keyed by the row that `a` would attach through.

    `create_plan` names a session for where the plan will go, because the plan it
    is writing has no id yet -- so `poll_sessions`, which only asks about ids that
    are in the tree, cannot see it and `states` has no cell to put it in, and
    `create_plan`'s return message is cleared on the next keystroke.

    Keyed by owner rather than listed, because a cue in the chrome stays put while
    the cursor moves on: two of them read as one run-together message, and neither
    says which row takes you back. `new_plan_session_name` is the inverse of this.

    The value carries model/context/state the same way `poll_sessions` reads a
    node's, plus `name` (the tmux session to attach `t` or `x` to) and `kind`
    (always `"child-creation"`, for the icon `session_cells` draws)."""
    owners = {}
    for name in sorted(alive):
        if not name.startswith(DRAFT_PREFIX):
            continue
        where = name[len(DRAFT_PREFIX):]
        if where.startswith("under-"):
            owner, label = where[len("under-"):], "a child"
        elif where.startswith("in-"):
            owner = PROJECT_OWNER + where[len("in-"):]
            label = "a root in " + where[len("in-"):]
        elif where == "project":
            owner, label = NEW_PROJECT_OWNER, "a new project"
        else:
            continue
        pane = plain(capture_pane(window_target(name)))
        info, _ = reconcile_facts(statusline_facts(by_tmux.get(name)),
                                  read_status_line(pane), time.time())
        info["name"] = name
        info["label"] = label
        info["kind"] = "child-creation"
        info["state"] = session_state(pane, claude_status(name, by_tmux, by_job))
        owners[owner] = info
    return owners


def owning_plan(plans, plan, report=None):
    """The plan a `·` progress report stands in for: `plan` itself if there is
    one, else whatever `report`'s (or a bare node's, passed as `report`)
    `progress_for:` points at, or `None` once that plan is gone. The one rule
    behind `draft_owner`'s report branch, `node_cwd`, and the `a`/`s`/`c` key
    handlers below -- each used to re-derive it by hand."""
    if plan is not None:
        return plan
    return plans.get(report.get("progress_for")) if report else None


def draft_owner(row, plans):
    """Which key in `drafting_owners` this row owns, mirroring what `a` does here.

    A report row stands in for the plan it reports on, exactly as the `a` handler
    does, so the cue appears on both rows a hand-off leaves pointing at one plan."""
    if row["kind"] == "plan":
        return row["key"]
    if row["kind"] == "report":
        under = owning_plan(plans, None, row["report"])
        return under["plan"] if under else None
    if row["kind"] in ("header", "new"):
        return (PROJECT_OWNER + row["project"] if row.get("project")
                else NEW_PROJECT_OWNER)
    return None


def session_exists(name):
    """tmux asked directly -- `states` is a poll old and only holds plans in the tree.

    `=` is what makes the match exact: without it a target matches by prefix, and
    `plan-plaude` would answer for `plan-plaude-orphan-worker`. A bare `EXACT + name`
    is right here because `has-session` takes a *session* target; everything that
    takes a window or a pane goes through `window_target`."""
    return tmux("has-session", "-t", EXACT + name)[0] == 0


def window_target(name):
    """A plan session's window, which is `=name:` and never a bare `=name`.

    The trailing colon is not punctuation. `set-option`, `set-hook` and
    `capture-pane` take a window or pane target rather than a session one, and a
    bare `=name` satisfies that only on tmux 2.x. Measured on 3.4, the same string
    answers `no such window` to `set-hook` and `no such session` to `set-option`,
    and since none of these calls check their exit status the effect is a silent
    no-op: the writing mark never gets set, the end-of-session hook never gets
    armed. `=name:` names the session's current window and is accepted by 2.7 and
    3.4 alike -- and on both it leaves `set-option` at *session* scope, so
    `@plaude-writing` still reads back off `#{session_name}` rather than moving to
    the window where nothing looks for it.

    `has-session`, `kill-session`, `switch-client`, `attach-session` and
    `list-clients` keep the bare form: their `-t` is a session target on every
    version.
    """
    return EXACT + name + ":"


# Seat tiers billed like this default a bare `claude` (no --model, no settings
# override) to Opus; every other tier -- Pro, Team Standard, and anything this
# list does not recognise -- defaults to Sonnet. Source: Claude Code's own
# model-config docs, which tie the unconfigured default to plan/seat tier
# rather than to a single fixed model name.
OPUS_DEFAULT_SEAT_HINTS = ("max", "premium", "enterprise")


def account_seat_tier():
    try:
        with open(os.path.expanduser("~/.claude.json"), encoding="utf-8") as handle:
            return json.load(handle).get("oauthAccount", {}).get("seatTier") or ""
    except (OSError, ValueError):
        return ""


def default_model():
    """What `default` means in the picker -- the same setting a bare `claude` reads,
    resolved for the mode plaude actually starts sessions in.

    `opusplan` only picks Opus inside interactive plan mode; every session plaude
    starts runs `--permission-mode {}`, never `plan`, so under that fixed mode it
    always resolves to its Sonnet side. Reporting the raw `opusplan` setting here
    would promise an Opus session that plaude can never actually start.

    With no explicit `model` setting either, a bare `claude` still does not fall
    back to one fixed model -- it depends on the account's seat tier -- so this
    reads that tier rather than leaving the picker's parenthetical blank.""".format(
        PERMISSION_MODE)
    try:
        with open(os.path.join(plantree.claude_dir(), "settings.json"),
                  encoding="utf-8") as handle:
            model = json.load(handle).get("model")
    except (OSError, ValueError):
        model = None
    if model == "opusplan" and PERMISSION_MODE != "plan":
        return "sonnet"
    if model:
        return model
    tier = account_seat_tier().lower()
    return "opus" if any(hint in tier for hint in OPUS_DEFAULT_SEAT_HINTS) else "sonnet"


def tmux_argv(*args):
    """`tmux` plus this tree's socket, for the two callers that need the argv
    rather than the call -- both replace or detach this process, so neither can
    go through `tmux()`."""
    return ([tmuxpath.binary()] + (["-L", _SOCKET] if _SOCKET else [])
            + ["-f", tmux_conf()] + list(args))


def tmux_conf():
    """The installed configuration, or the repo's template where there is none.
    Passed as `-f` on every call: tmux reads it only when that call is the one
    that starts the server, so a plaude server never loads `~/.tmux.conf` behind
    the file's back -- the file sources that itself."""
    return TMUX_CONF if os.path.exists(TMUX_CONF) else TMUX_CONF_TEMPLATE


def tmux(*args, ambient=False, must=None):
    """`ambient` asks the server this terminal is *on* rather than the one this
    tree's sessions live on -- the two differ whenever a `plaude` pointed at one
    tree is run from inside another's session, and only questions about the
    terminal itself want the ambient one. `must` names the subcommand of a call whose
    failure is worth an ERROR record: many others fail as an answer."""
    global _TMUX_SAID
    try:
        # Any call may be the one that starts the server, whose environment every
        # later session inherits: never a session-only variable (SESSION_ONLY_ENV).
        done = subprocess.run(
            ([tmuxpath.binary()] + list(args)) if ambient else tmux_argv(*args),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if must else subprocess.DEVNULL,
            universal_newlines=True,
            errors="replace" if must else None,
            env=plantree.detached_env(),
        )
    except OSError as problem:
        if must:
            _TMUX_SAID = "tmux cannot run ({})".format(problem.strerror)
            log_error("tmux {} failed: {}".format(must, _TMUX_SAID))
        return 1, ""
    if must and done.returncode != 0:
        _TMUX_SAID = (done.stderr or "").strip() or "status {}".format(done.returncode)
        log_error("tmux {} failed: {}".format(must, _TMUX_SAID))
    return done.returncode, done.stdout or ""


def short_model(name):
    return re.sub(r"\s*\((\d+M)[^)]*\)", r" \1", name).strip()


def read_status_line(pane):
    """Model / context / quota, as the session's own status line reports them.

    The status line itself is authoritative and ends the walk: the hook writes all
    four numbers onto that one line, so when it is on screen nothing else gets a
    say. Every other line is a guess, and among guesses the bottom-most -- the
    most recently drawn -- wins, which is why a value already found is not
    overwritten on the way up.

    Both halves of that rule answer a real way this goes wrong. Taking the last
    assignment walked the pane's scrollback and returned the *oldest* reading
    whenever the status line failed `STATUS_LINE_RE` and never stopped the loop.
    Taking the first reads too eagerly in the other direction: the mode line, the
    agent list and whatever the session happens to be displaying all sit below
    the status line and are walked first, so a session with this plan file open
    would answer with a number quoted in prose. The status line overriding both
    is what keeps either from mattering while it is visible."""
    found = {}

    def take(key, match, override):
        if match and (override or key not in found):
            found[key] = int(match.group(1))

    for line in reversed(pane.splitlines()):
        if not line.strip():
            continue
        match = STATUS_LINE_RE.match(line)
        is_status = bool(match) and "❯" not in line and "$" not in line
        take("context", CONTEXT_RE.search(line), is_status)
        take("five_hour", FIVE_HOUR_RE.search(line), is_status)
        take("seven_day", SEVEN_DAY_RE.search(line), is_status)
        if is_status:
            found["model"] = short_model(match.group("model"))
            return found
    return found


def reconcile_facts(filed, seen, now):
    """One session's facts from its two sources, the pane adjudicating.

    `filed` is the reading of `~/.claude/statusline/<session id>.json`, `seen` the
    reading of the pane. `statusline-command.sh` writes the file and prints the
    status line from one payload in one invocation, so the two cannot honestly
    disagree -- and when they do, the file is not this session's.

    A session id that changes under a live pane (a resume, a fork) leaves the old
    id's file on disk: complete, parseable, carrying quota, and never written
    again. Nothing inside it says so, so every guard here used to pass it
    through -- it was read as `ctx 38%` for eighteen minutes while the pane it
    belonged to said 28%. A contradicted file is therefore dropped **whole**
    rather than per-field, because a file belonging to another session id is
    wrong about its model and its quota too.

    Silence is not contradiction. A detached pane is 80 columns and truncates
    `Context left:` off the right edge, so `seen` carries no `context` and the
    file stands unchallenged -- which is the case the file was introduced for.
    Otherwise the file wins the fields it has (it is the unrounded, untruncated
    one) and the pane fills what it lacks, which is how a file with `model` and
    `context` but no `rate_limits` still gets a quota.

    The two reads are microseconds apart, so the hook can fire between them and
    leave the file one render newer. Preferring the pane then shows a number at
    most one render old -- what is on the user's screen either way.

    Returns `(facts, quota_mtime)`: the file's own mtime where the quota came
    from the file, `now` where it came from the pane. Pure, so the rule is
    checkable without a curses screen or a tmux server."""
    contradicted = ("context" in filed and "context" in seen
                    and filed["context"] != seen["context"])
    facts = dict(seen) if contradicted else {**seen, **filed}
    mtime = facts.pop("_quota_mtime", None)
    return facts, (now if mtime is None else mtime)


def background_counts(pane):
    """What this session still has running in the background, by kind --
    `{"shell": 1, "monitor": 2}`, every kind in BACKGROUND_KINDS present, 0 if
    it says none.

    The mode line answers first because it is always the last word; only when the
    session is in a mode that prints no mode line does the turn summary above it
    get a hearing, and that one only ever names shells."""
    counts = dict.fromkeys(BACKGROUND_KINDS, 0)
    lines = pane.splitlines()[-BUSY_TAIL_LINES:]
    for line in reversed(lines):
        if MODE_LINE_MARK in line:
            for number, kind in BACKGROUND_RE.findall(line):
                counts[kind] = int(number)
            return counts
    for line in reversed(lines):
        match = SHELL_RUNNING_RE.search(line)
        if match:
            counts["shell"] = int(match.group(1))
            break
    return counts


def capture_pane(target):
    """Styled: only `prompt_is_empty` needs the dim runs, everything else strips them.

    The caller spells the target: a pane id from the key bindings is already exact,
    a session name must arrive as `=name:` or it matches by prefix."""
    _, text = tmux("capture-pane", "-p", "-e", "-t", target,
                   "-S", "-{}".format(CAPTURE_LINES))
    return text


def text_left_of_cursor(pane):
    """Whether the box holds anything before the cursor -- a tmux reading of the
    cursor and of the rows up to it, not a verdict on what the session is doing.
    Measured 2026-09-23 on 2.1.280: idle or busy, an empty prompt's cursor sits
    on the `❯ ` row at column 2. A continuation row of a multi-line prompt has no
    mark of its own, so a cursor at its start has the lines above it to the left,
    even when its own row is blank: that is what finding the `❯ ` row above it,
    before the box's top rule, says. A row that could not be read counts as
    empty, so a failure steps out rather than sending."""
    _, where = tmux("display-message", "-p", "-t", pane, "#{cursor_x} #{cursor_y}")
    try:
        x, y = (int(part) for part in where.split())
    except ValueError:
        return False
    _, rows = tmux("capture-pane", "-p", "-t", pane,
                   "-S", str(y - PROMPT_ROWS_UP), "-E", str(y))
    # One newline ends the capture; an empty cursor row is the one before it.
    rows = (rows[:-1] if rows.endswith("\n") else rows).split("\n")
    if bool(rows[-1][:x].replace(PROMPT_MARK, "").strip()):
        return True
    if rows[-1].lstrip().startswith(PROMPT_MARK):
        return False
    for row in reversed(rows[:-1]):
        if row.lstrip().startswith(PROMPT_MARK):
            return True
        if row.strip().startswith(BOX_RULE):
            return False
    return False


def plain(text):
    return SGR_RE.sub("", text)


def session_state(pane, status=None):
    """Claude's own status where it has one; its screen only where it has not.

    `needs` comes from the record alone -- `waiting` for a permission prompt
    (measured 2026-09-17) and for an AskUserQuestion dialog (2026-09-29). It was
    also read off the pane, from phrases (`Do you want`, `(y/n)`), a numbered
    chooser, and a last line ending in `?`; any reply quoting another program's
    prompt painted an idle session yellow, so no text on screen can make one."""
    if status == "busy" or status == "needs":
        return status
    tail = "\n".join(pane.splitlines()[-BUSY_TAIL_LINES:])
    if status is None:
        if BUSY_RE.search(tail) or any(marker in tail for marker in BUSY_MARKERS):
            return "busy"
    # This one runs even when Claude has already said `idle`: a usage-limit wait
    # reports `idle`, or nothing at all, while the screen still names `<Esc>` as
    # its own.
    if ESC_CLAIM_RE.search(tail):
        return "limited"
    # Same reasoning, for the wording that stops rather than auto-resuming --
    # see LIMIT_TOKEN_RE/LIMIT_RESETS_RE above for why the clock is required.
    if any(LIMIT_TOKEN_RE.search(line) and LIMIT_RESETS_RE.search(line)
           for line in tail.splitlines()):
        return "session_limit"
    return "idle"


def prompt_is_empty(pane):
    """Nothing typed in the box -- the pane's last `❯` line, its suggestion aside."""
    for line in reversed(pane.splitlines()):
        if PROMPT_MARK in line:
            body = plain(GHOST_RE.sub("", line))
            return PROMPT_MARK not in body or not body.split(PROMPT_MARK, 1)[1].strip()
    return False


def poll_sessions(plans, progress):
    """Per-node session facts, the freshest account quota across sessions, and
    the plan-writing sessions that belong to no node, keyed by owning row.

    A record hosts a session of its own once a hand-off has landed on it, so the
    ids polled are the plans' and their records' -- which are exactly the row
    keys `flatten` emits."""
    close_dead_panes()
    # The flag comes back in the listing that was already being asked for, so a
    # session's kind costs no extra tmux call. An unset option formats as empty.
    _, listing = tmux("list-sessions", "-F",
                      "#{session_name} #{" + WRITING_OPTION + "}")
    alive = {}
    for line in listing.splitlines():
        parts = line.split()
        if parts:
            alive[parts[0]] = parts[1:] == ["1"]
    by_job, by_tmux = session_records()
    states, quota, quota_mtime = {}, {}, {}
    node_ids = list(plans) + [report["plan"] for plan_id in plans
                              for report in progress.get(plan_id, [])]
    # A plan id is free to start with `new-`, and then its session is that node's
    # and already has a row; only what no node claims can be a plan being written.
    unclaimed = set(alive) - {session_name(node_id) for node_id in node_ids}
    for node_id in node_ids:
        name = session_name(node_id)
        if name not in alive:
            continue
        # `plan-x` is a strict prefix of `plan-x-progress` now that both exist, and
        # a pane target matches by prefix unless it is spelled `=name:`.
        # The pane is still read for the one thing no file carries: the
        # background shells the session left running.
        pane = plain(capture_pane(window_target(name)))
        record = by_tmux.get(name)
        # The pane is read every poll rather than only as a fallback: it costs no
        # tmux call (`pane` is already in hand) and it is the only thing that can
        # catch a statusline file that belongs to a session id this pane no
        # longer uses. `reconcile_facts` holds the rule.
        info, mtime = reconcile_facts(statusline_facts(record),
                                      read_status_line(pane), time.time())
        info["state"] = session_state(pane, claude_status(name, by_tmux, by_job))
        info["background"] = background_counts(pane)
        info["shells"] = info["background"]["shell"]
        info["writing"] = alive[name]
        info["kind"] = "edit" if info["writing"] else "execution"
        states[node_id] = info
        # The quota is the account's, not the session's: any session that has
        # it will do -- but only the freshest reading per key survives the
        # fold now, by the source's own timestamp (file mtime, or "now" for a
        # pane scrape). It used to be plain last-write-wins, keyed off
        # `node_ids`'s order, which is alphabetical by plan filename and has
        # no relationship to which session's number is current.
        # A window's reset time travels with the used % it was read beside:
        # the winning source's, or none at all (a pane scrape has none), never
        # an older file's paired with a fresher number.
        for key in ("five_hour", "seven_day"):
            if key in info and (key not in quota or mtime > quota_mtime.get(key, -1)):
                quota[key] = info[key]
                quota_mtime[key] = mtime
                if key + "_resets_at" in info:
                    quota[key + "_resets_at"] = info[key + "_resets_at"]
                else:
                    quota.pop(key + "_resets_at", None)
    return states, quota, drafting_owners(unclaimed, by_tmux, by_job)


def send_prompt(name, text):
    """Type a prompt into the session's own input box and submit it.

    `=name:` is the exact form of a pane target: without it `plan-x` would type
    into `plan-x-progress`."""
    pane = window_target(name)
    if tmux("send-keys", "-t", pane, "-l", text)[0] != 0:
        return False
    return tmux("send-keys", "-t", pane, "Enter")[0] == 0


def report_files(progress, plan_id):
    return {report["file"] for report in progress.get(plan_id, [])}


def reports_of(progress, plan_id):
    """A plan's records in the order the tree lists them.

    `flatten` and `handoff_target` both read it, so "the last `·` row under the
    plan" and "the record the hand-off restarted on" are the same file by
    construction rather than by ids and filenames happening to sort alike."""
    return sorted(progress.get(plan_id, []),
                  key=lambda report: (int(report.get("order") or 0), report["plan"]))


def node_by_id(node_id, plans, progress):
    """The node an id names -- a plan, or one of the `·` records under one.

    Everything that holds an id rather than a row needs this: a queued job
    carries `node`, and the tree it refers to is re-read every poll, so the
    dict it named last poll is not the dict it names now."""
    if node_id in plans:
        return plans[node_id]
    for reports in progress.values():
        for report in reports:
            if report["plan"] == node_id:
                return report
    return None


def owner_of_id(node_id, plans, progress):
    """The plan whose work an id is doing -- itself, or what its record reports
    on. `owning_plan` says the rule; this reaches it from an id alone."""
    node = node_by_id(node_id, plans, progress)
    if node is None:
        return None
    return owning_plan(plans, plans.get(node_id), node)


def plan_cwd(plan, default):
    return plantree.plan_cwd(plan, default) or os.path.expanduser(default)


def top_root(plans, plan):
    top, seen = plan, set()
    while top.get("parent") in plans and top["plan"] not in seen:
        seen.add(top["plan"])
        top = plans[top["parent"]]
    return top


def project_root(plans, plan):
    """The root plan whose `cwd:` is the project folder: the first root of the plan's
    project that has one, else the first root. None when the project has no root."""
    project = plan.get("project")
    roots = [root for root in plantree.roots_of(plans)
             if project and root.get("project") == project]
    return next((root for root in roots if root.get("cwd")), roots[0] if roots else top_root(plans, plan))


def project_folder(plans, plan):
    """The project folder a plan's sessions share, or "" when no root names a usable one."""
    root = project_root(plans, plan) if plan else None
    return plantree.plan_cwd(root) if root else ""


def shared_cwd(plans, plan):
    """Where a plan without `cwd:` starts: its own root's `cwd:`, else the project folder."""
    return (plantree.plan_cwd(top_root(plans, plan)) if plan else "") or project_folder(plans, plan)


def folder_problem(plans, plan):
    """One line saying why a session on `plan` has no directory to start in, or None."""
    root = project_root(plans, plan)
    if not root.get("cwd"):
        return "{} has no project folder -- add `cwd: <folder>` to {}".format(
            root.get("project") or root["plan"], root["path"])
    for owner in (root, top_root(plans, plan), plan):
        if owner.get("cwd") and not os.path.isdir(plantree.plan_cwd(owner)):
            return "cwd: {} of {} is not an existing directory -- correct it in {}".format(
                owner["cwd"], owner["plan"], owner["path"])
    return None


def memory_dir(folder):
    """The memory folder Claude Code itself gives a session started in `folder`:
    `<config dir>/projects/<path, each character but a-z A-Z 0-9 as ->/memory`. None
    without a folder, and for a name over 200 characters, which it shortens its own way."""
    name = re.sub(r"[^a-zA-Z0-9]", "-", os.path.realpath(folder)) if folder else ""
    if not name or len(name) > 200:
        return None
    return os.path.join(os.path.abspath(plantree.claude_dir()), "projects", name, "memory")


def node_cwd(node, plans, default):
    """cwd follows the plan, never the host: a record carries no `cwd:` of its own,
    and a session hosted on one is still doing the plan's work. A plan without one
    uses `shared_cwd`; `default` is only for a tree that names none."""
    owner = owning_plan(plans, None, node) or node
    return plan_cwd(owner, shared_cwd(plans, owner) or default)


def short_path(path):
    """A path cut to fit a bottom row: home as `~`, and at most its last two
    components, as `.../X/Y`, once anything comes before them -- so `/usr/bin`,
    `~/x` and `/` stay whole, and `~/a/b/c` reads `.../b/c`. The same rule as
    `statusline-command.sh`'s `shorten_dir`, so the two rows never disagree on how a
    path reads."""
    if not path:
        return path or ""
    home = os.path.expanduser("~").rstrip("/")
    if home and (path == home or path.startswith(home + "/")):
        path = "~" + path[len(home):]
    head, _sep, base = path.rstrip("/").rpartition("/") if path != "/" else ("", "", "/")
    grand, _sep, parent = head.rpartition("/")
    if grand and base and parent:
        return ".../{}/{}".format(parent, base)
    return path


def cwd_parts(owner, default):
    """`(path, suffix)` of where a session on this plan starts: the plan's own
    `cwd:` as written, or the project folder `default` (suffix
    ` (root's cwd)`) -- either one through `short_path`, since it shares the
    bottom row."""
    raw = (owner or {}).get("cwd")
    if raw:
        return short_path(raw), ""
    return (short_path(default), " (root's cwd)") if default else ("no project folder", "")


def apply_session_cwd(owner, text):
    """Saves what the user typed for `W` as the plan's `cwd:`; returns the message.
    A path (`~` expanded) must be an existing directory, a repo name must resolve to
    one; anything else writes nothing. Empty clears the field."""
    import planrepos
    text = (text or "").strip()
    try:
        if not text:
            plantree.clear_field(owner["path"], "cwd")
            owner.pop("cwd", None)
            return "{}: cwd cleared -- its session starts in the project folder".format(
                owner["plan"])
        tree = os.path.dirname(owner["path"])
        resolved = planrepos.resolve(text, tree)
        if not resolved or not os.path.isdir(resolved):
            return "cwd not set -- {} is not an existing directory".format(text)
        plantree.set_field(owner["path"], "cwd", text)
        owner["cwd"] = text
    except (ValueError, EnvironmentError) as problem:
        return "could not set cwd -- {}".format(problem)
    return "{}: cwd is now {}".format(owner["plan"], text)


def starts_in(owner, default):
    """`starts in: <dir> (cwd: | project folder)` -- the directory `start_session` will
    use for this plan (`node_cwd`'s own resolution), and which rule picked it."""
    declared = plantree.plan_cwd(owner or {}, "")
    if not declared and not default:
        return "starts in: no project folder yet"
    where = "cwd:" if declared else "project folder"
    return "starts in: {} ({})".format(plan_cwd(owner or {}, default), where)


def session_dir_chooser(stdscr, owner, default, redraw=None):
    """`(label, edit)` for `choose_launch`: `label()` is the line it shows and
    `edit()` the `W` prompt, returning the message to show under the chooser."""
    def label():
        return starts_in(owner, default)

    def edit():
        text, confirmed = text_box(
            stdscr, "session directory (empty: the project folder)",
            multiline=False, initial=owner.get("cwd") or "", redraw=redraw)
        return apply_session_cwd(owner, text) if confirmed else ""
    return label, edit


CTRL_UP, CTRL_DOWN = "ctrl-up", "ctrl-down"
# TERM=screen, tmux's default, has no kUP5/kDN5, so ncurses cannot fold these into
# one key and they arrive raw behind an <Esc> -- which used to quit.
ESCAPE_SEQUENCES = {
    "[1;5A": CTRL_UP, "[1;5B": CTRL_DOWN,    # xterm, tmux, kitty
    "[5A": CTRL_UP, "[5B": CTRL_DOWN,        # older xterm
    "O5A": CTRL_UP, "O5B": CTRL_DOWN,        # application cursor mode
    "Oa": CTRL_UP, "Ob": CTRL_DOWN,          # rxvt
    "[1;3A": CTRL_UP, "[1;3B": CTRL_DOWN,    # alt, what the footer names
    "[1;2A": CTRL_UP, "[1;2B": CTRL_DOWN,    # shift, an alias where ctrl is taken
    "[a": CTRL_UP, "[b": CTRL_DOWN,          # rxvt shift
}


# Any-event tracking plus SGR encoding: the modes the claude sessions beside this
# tree hold continuously -- `#{mouse_all_flag}` 1 on their panes.
#
# Holding the mouse at all means the terminal's own click-drag selection never
# happens: every drag is a stream of reports to this process, under 1000 and 1003
# alike, which is why neither mode nor leaving the press alone ever brought it
# back. The claude sessions select anyway because they do the selecting
# themselves -- they draw the dragged cells reversed and copy them out with OSC 52
# (its `setClipboard` in the 2.1.280 binary, wrapped in tmux's passthrough DCS).
# So does this: button-1 motion is the drag, `drag_spans` draws it, and the
# release hands the text to `copy_to_clipboard`.
#
# Asked for by writing the escapes rather than through `curses.mousemask`, and
# decoded by `parse_mouse` rather than by `getmouse`, because ncurses here is mouse
# version 1 and measurably cannot do the job: two presses 120ms apart -- which is
# what a double-click *is* -- arrive as one `KEY_MOUSE`, and buttons 4 and 5 have
# no constant to be reported through, so a wheel cannot arrive at all.
#
# SGR also lifts the 223-column ceiling of the `\E[M` encoding, and ends every
# report with `M` or `m`, which is exactly the alphabetic terminator `read_escape`
# already stops on.
MOUSE_ON = "\033[?1003h\033[?1006h"
MOUSE_OFF = "\033[?1006l\033[?1003l"
# `[<button;col;rowM` for a press, lowercase `m` for a release. Bit 5 of the
# button marks motion, bit 6 marks the wheel; the low two bits are which button.
SGR_MOUSE = re.compile(r"^\[<(\d+);(\d+);(\d+)([Mm])$")


def set_mouse(on):
    """Ask the terminal for mouse reports, or stop asking.

    Turned off again whenever the terminal is handed to a child and when plaude
    exits: a terminal left in this mode sends the escapes to whatever has it next,
    and a shell that gets them prints them as rubbish on every click."""
    try:
        sys.stdout.write(MOUSE_ON if on else MOUSE_OFF)
        sys.stdout.flush()
    except (IOError, ValueError):
        # A closed or unwritable stdout is not a reason to lose the tree; the
        # terminal simply never starts reporting.
        pass


def parse_mouse(sequence):
    """An SGR mouse report as `(kind, code, x, y)` in 0-based cells, or None.

    `code` is the raw button number, so the wheel keeps its 64/65 rather than
    being folded into the low bits it shares with buttons 1 and 2."""
    found = SGR_MOUSE.match(sequence)
    if not found:
        return None
    code, x, y, final = (int(found.group(1)), int(found.group(2)),
                         int(found.group(3)), found.group(4))
    kind = ("wheel" if code & 64 else
            "motion" if code & 32 else
            "release" if final == "m" else "press")
    return kind, code, x - 1, y - 1


def read_escape(stdscr):
    """What followed an <Esc>, or "" if nothing did -- a bare <Esc> is the caller's
    to handle (it used to quit; see `loop`)."""
    stdscr.timeout(30)
    body = ""
    # 12 was enough for the arrow sequences this was written for; an SGR mouse
    # report is `[<64;200;100M` at full width, which is 13.
    while len(body) < 32:
        key = stdscr.getch()
        if key == -1:
            break
        body += chr(key)
        if body[-1].isalpha() and len(body) > 1:
            break
    stdscr.timeout(300)
    return body



def popup_key(stdscr, clicks=False):
    """`getch` for a box drawn over the tree, which blocks until a key: a mouse
    report is handled here rather than read as the `<Esc>` it begins with. The
    tree holds any-event tracking, so every cell the pointer crosses is a report,
    and each one used to cancel the box it arrived in.

    A drag selects and copies here the way it does on the tree, over whatever the
    box has drawn: the screen is kept as it was before the drag and put back
    under each new extent, so no box has to know how to repaint for it. Any other
    sequence behind an `<Esc>` is skipped -- only a bare `<Esc>` is one.

    With `clicks`, a press let go on the cell it began is returned as that cell,
    an `(x, y)` tuple, for a box whose rows can be clicked; without it a click is
    nothing, so a box that compares keys never mistakes one for an answer."""
    anchor, saved = None, None
    while True:
        key = stdscr.getch()
        if key != 27:
            break
        sequence = read_escape(stdscr)
        stdscr.timeout(-1)
        if not sequence:
            break
        mouse = parse_mouse(sequence)
        if not mouse or mouse[0] == "wheel" or mouse[1] & 3:
            continue
        kind, _code, x, y = mouse
        if kind == "press":
            anchor = (x, y)
            if saved is not None:
                saved.overwrite(stdscr)
                stdscr.refresh()
            continue
        if anchor is None or (kind == "release" and anchor == (x, y)):
            clicked, anchor = anchor, None
            if clicks and clicked is not None:
                key = clicked
                break
            continue
        height, width = stdscr.getmaxyx()
        if saved is None:
            saved = curses.newwin(height, width, 0, 0)
            stdscr.overwrite(saved)
        saved.overwrite(stdscr)
        spans = drag_spans(anchor, (x, y), height, width)
        for line, start, end in spans:
            try:
                stdscr.chgat(line, start, end - start, curses.A_REVERSE)
            except curses.error:
                pass
        stdscr.refresh()
        if kind == "release":
            text = drag_text(spans)
            if text:
                copy_to_clipboard(text)
            log("popup drag {} -> {} copied {!r}".format(anchor, (x, y), text))
            anchor = None
    if saved is not None:
        saved.overwrite(stdscr)
    return key


def inside_box(cell, top, n_rows, width):
    """Whether a click at `cell` landed on the box `draw_popup_frame` drew for
    `top` and `n_rows` -- its rules and bars included, its footer hint not,
    since that sits on the terminal's own last row outside the frame."""
    x, y = cell
    return top - 1 <= y <= top + n_rows and x <= width - 2


def list_click(cell, top, count, width, last_click):
    """What a click on a list box means, and the click to remember: `(index,
    None)` for one on a row, `(index, "double")` for the second on the same
    row within `DOUBLE_CLICK_SECONDS` -- the tree's own window -- `(None,
    "outside")` for one off the box, which every box reads as `<Esc>`, and
    `(None, None)` for its title or frame. The boxes draw their title on `top`
    and row `i` on `top + 1 + i`, so the click's `y` is the whole of the
    arithmetic, as `mouse_row` is on the tree."""
    if not inside_box(cell, top, count + 1, width):
        return None, "outside", (None, 0.0)
    index = cell[1] - top - 1
    if not 0 <= index < count:
        return None, None, (None, 0.0)
    now = time.time()
    was, when = last_click
    if was == index and now - when <= DOUBLE_CLICK_SECONDS:
        return index, "double", (None, 0.0)
    return index, None, (index, now)

# Everything plaude keeps for itself lives beside the tree it describes, in this
# directory, rather than flat in `~/.claude` beside Claude's own files. The fold
# set and the prompt queue are dictionaries keyed by plan id, and a plan id is
# unique only *within* a tree -- so a second tree reading the first's state would
# find its own ids' meanings already spoken for. Hanging them off `--plans-dir`
# makes state follow the tree by construction, the way `.trash` already does, and
# means no code has to know a tree's name to find the right file. `plantree.load`
# lists one level and takes only `*.md`, so this directory is invisible to it for
# the same reason `.trash` is.
STATE_DIR = ".plaude"
_STATE_DIR = os.path.join(plantree.PLANS_DIR, STATE_DIR)
# The tree itself, kept beside the state directory for the same reason: the tmux
# bindings and hooks this file installs have to name their tree back on the
# command line, and the two callers that install one from deep inside a session
# start -- `new_session`'s end-of-session hook -- have no tree threaded to them.
_PLANS_DIR = plantree.PLANS_DIR

# What each of these was called back when they sat flat in `~/.claude`. Only the
# default tree inherits them -- see `adopt_legacy_state`. The log is not here: a
# log is worth nothing once it is behind you, and the queue scratch directory is
# not either, holding only the script a composer had open.
LEGACY_STATE = {
    "collapsed.json": "plaude-collapsed.json",
    "queue.json": "plaude-queue.json",
}


# The tmux server this tree's sessions live on -- `None` only until `use_plans_dir`
# runs. See `instance_socket` for why a server rather than a naming scheme.
_SOCKET = None


def instance_socket(plans_dir):
    """The tmux socket this tree's sessions live on.

    A server per tree rather than tree-qualified session names, because a tmux
    key table is server-wide: `bind-key -n Left` is one binding for the whole
    server, so two trees sharing a server means the last one to start owns the
    key. Since the bindings began carrying a `--plans-dir`, that is no longer
    merely redundant -- the press would be *dispatched against the wrong tree's
    state*. Separate servers make it unrepresentable, and they settle session
    names and step-out targets in the same move: `plan-01-setup` in two trees is
    two sessions on two servers, not the collision `start_session` would refuse.

    Measured on tmux 2.7 here, and the reason nothing else has to be told which
    server it is on: a `run-shell` or `if-shell` child inherits `$TMUX` pointing
    at its own server's socket, so every callback this file installs -- and the
    pure-tmux `tmux has-session` inside `<prefix> d`'s binding -- reaches the
    right server unaided.

    The default tree is on a server of its own too, `plaude`, and never on tmux's
    default one: that is the server a plain `tmux` in any terminal lands on, and
    plaude's bindings and sessions have no business there."""
    if os.path.abspath(plans_dir) == os.path.abspath(plantree.PLANS_DIR):
        return PLAUDE_SESSION + config_suffix()
    path = os.path.abspath(plans_dir)
    socket = "plaude-" + re.sub(r"[^A-Za-z0-9_-]", "-", os.path.basename(path))
    if os.path.dirname(path) != os.path.abspath(plantree.PLANS_DIR):
        # A tree reached by `--plans-dir` from somewhere else can share a basename
        # with a real instance, and two trees on one socket is the silent
        # wrong-tree attach this whole step exists to stop. Instances proper are
        # siblings under one directory, so their names cannot collide and they
        # keep the readable socket.
        socket += "-" + hashlib.sha1(path.encode("utf-8")).hexdigest()[:8]
    return socket + config_suffix()


def config_suffix():
    """"" for the user's own config dir (the `.claude` of the passwd home, which a
    temp HOME cannot fake); "-c<hash>" for any other, so a run under a throwaway
    CLAUDE_CONFIG_DIR or HOME (a test, a sandbox) gets servers of its own instead of
    attaching to the user's `plaude-<tree>`."""
    mine = os.path.realpath(plantree.claude_dir())
    try:
        home = pwd.getpwuid(os.getuid()).pw_dir
    except (KeyError, OSError):
        home = None
    if home and mine == os.path.realpath(os.path.join(home, ".claude")):
        return ""
    return "-c" + hashlib.sha1(mine.encode("utf-8")).hexdigest()[:8]


# Seconds one question to this tree's server may take, see `_server_ask`.
SERVER_TIMEOUT = 5


def _ask_tmux(binary, *args, server=None):
    """`BINARY -L SERVER ARGS` (default this tree's socket), run to its end. `-u` because tmux otherwise
    prints a non-ASCII path as underscores under LANG=C."""
    return subprocess.run([binary, "-u", "-L", server or _SOCKET] + list(args),
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, encoding="utf-8",
                          errors="surrogateescape", timeout=SERVER_TIMEOUT)


# A question every tmux answers with some text, whatever the server's state.
SERVER_PROBE = ("show-options", "-gv", "base-index")
# What a client says of a server whose version it cannot talk to.
OTHER_TMUX = ("protocol version mismatch", "server version is too old")


def no_server(said):
    """Whether tmux's error text SAID means that no server is up."""
    return "no server running" in said or (
        "error connecting" in said and ("No such file" in said or "refused" in said))


def _server_ask(*args):
    """stdout of `tmux -L <this tree's socket> ARGS` without its newline: "" for an
    option or variable that is not set, None when no server is up. Never starts one.

    Anything else -- a timeout, a tmux that cannot run, an error it does not know --
    ends the start: a server that could not be asked is not an unmarked one. Nor is
    one whose words are lost: a client that cannot read an older server's text prints
    none of it and may still exit 0, so an empty answer counts only once the probe has
    come back with text."""
    heard = True
    try:
        done = _ask_tmux(tmuxpath.binary(), *args)
        if not done.stdout.strip() and (done.returncode == 0 or not done.stderr.strip()):
            probe = _ask_tmux(tmuxpath.binary(), *SERVER_PROBE)
            if not probe.stdout.strip():
                done, heard = probe, False
    except subprocess.TimeoutExpired:
        no_answer_in_time()
    except OSError as problem:
        if tmuxpath.gone():
            sys.exit(tmuxpath.gone())
        no_answer("tmux cannot run ({})".format(problem.strerror or problem),
                  "next: check the tmux on your PATH: tmux -V")
    if done.returncode == 0 and heard:
        return done.stdout.rstrip("\n")
    said = done.stderr.strip()
    if no_server(said):
        return None
    if "unknown variable" in said:
        return ""
    if not said and not heard or any(text in said for text in OTHER_TMUX):
        no_answer_other_tmux()
    if "Permission denied" in said:
        no_answer("no permission to use its socket",
                  "next: see who owns it: ls -ld " + shlex.quote(server_socket_path()))
    no_answer("tmux said: " + said.splitlines()[0] if said
              else "tmux failed with status {}".format(done.returncode),
              "next: try it by hand: tmux -L {} list-sessions".format(shlex.quote(_SOCKET)))


def no_answer(cause, *steps):
    """End the start: why the server could not be asked, then what to do about it."""
    sys.exit("\n".join(("tmux server {} did not answer: {}".format(_SOCKET, cause),) + steps))


def no_answer_in_time():
    """No reply in time. Some pairs of versions hang rather than lose the text, so the
    server is asked once more with its own binary, when that is not the one on PATH."""
    binary = server_binary(server_pid())
    if binary and not same_file(binary, tmuxpath.found()):
        try:
            answered = _ask_tmux(binary, *SERVER_PROBE).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            answered = ""
        if answered:
            no_answer_other_tmux()
    no_answer("no reply in {} s".format(SERVER_TIMEOUT),
              "next: run plaude again; if it repeats, the server is stuck or the machine "
              "overloaded")


def no_answer_other_tmux():
    """The server runs under a tmux that the chosen one cannot talk to. Only its own
    binary can still attach to it; ending it is the user's choice, never plaude's."""
    pid = server_pid()
    binary = server_binary(pid) or previous_that_answers()
    if not binary:
        no_answer("it runs under another tmux version, whose binary could not be found",
                  "next: run plaude with the tmux that started it first on your PATH"
                  + (" (server process {})".format(pid) if pid else ""))
    call = "{} -L {} ".format(shlex.quote(binary), shlex.quote(_SOCKET))
    no_answer("it runs under another tmux version, {} -- to open it: PLAUDE_TMUX={} {}".format(
        binary, shlex.quote(binary), plaude_command()),
              "next: finish its sessions: {}attach".format(call),
              "then end the server, which ends all its sessions: {}kill-server".format(call))


def previous_that_answers():
    """The tmux chosen before this one, when it can talk to this tree's server; or None."""
    binary = tmuxpath.previous()
    try:
        return binary if binary and _ask_tmux(binary, *SERVER_PROBE).stdout.strip() else None
    except (OSError, subprocess.SubprocessError):
        return None


def plaude_command():
    """The command that opens this tree, always named: a bare `plaude` opens nothing."""
    return "plaude --plans-dir " + shlex.quote(os.path.abspath(_PLANS_DIR))


def server_socket_path():
    """Where tmux keeps this tree's socket."""
    return os.path.join(os.environ.get("TMUX_TMPDIR") or "/tmp",
                        "tmux-{}".format(os.getuid()), _SOCKET)


def server_pid():
    """The process listening on this tree's socket, as the kernel names it; None when
    it cannot be told (no server, or a system without SO_PEERCRED)."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as link:
            link.settimeout(1)
            link.connect(server_socket_path())
            found = link.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                    struct.calcsize("3i"))
    except (OSError, AttributeError):
        return None
    return struct.unpack("3i", found)[0] or None


def server_binary(pid):
    """A path that runs the binary of process PID, or None. One deleted or replaced
    since still runs through its `/proc` link for as long as the process lives."""
    link = "/proc/{}/exe".format(pid)
    try:
        path = os.readlink(link)
    except OSError:
        return None
    for path in (path, link):
        if same_file(path, link) and os.access(path, os.X_OK):
            return path
    return None


def same_file(one, other):
    try:
        return os.path.samefile(one, other)
    except (OSError, TypeError):
        return False


def server_marks():
    """This tree's server's (@plaude_config_dir, @plaude_tools_dir): "" for one that
    is not set, None for both when no server is up. Asked without starting one."""
    return (_server_ask("show-options", "-gqv", "@plaude_config_dir"),
            _server_ask("show-options", "-gqv", "@plaude_tools_dir"))


def server_env(name):
    """NAME in this tree's server's global environment (the one it was started
    with); "" when unset, removed or no server is up."""
    line = _server_ask("show-environment", "-g", name) or ""
    prefix = name + "="
    return line[len(prefix):] if line.startswith(prefix) else ""


def server_config_dir():
    """The config dir the server's own environment names: CLAUDE_CONFIG_DIR, else
    HOME/.claude -- as `plaude-mute`'s `belongs` reads it. "" when neither is set."""
    config = server_env("CLAUDE_CONFIG_DIR")
    if config:
        if config == "~" or config.startswith("~/"):
            home = server_env("HOME")
            if not home:
                return ""
            config = home + config[1:]
        return config
    home = server_env("HOME")
    return os.path.join(home, ".claude") if home else ""


def own_marks():
    """The marks this run puts on its server: whose config dir, which checkout."""
    return (os.path.realpath(plantree.claude_dir()),
            os.path.dirname(os.path.realpath(os.path.abspath(__file__))))


def mark_commands():
    """The tmux commands that mark a server as this run's, each ended by a `;` so the
    caller's own command follows in the same call. `-o` keeps marks already there:
    the first to mark a server owns it."""
    config, tools = own_marks()
    return ["set-option", "-goq", "@plaude_config_dir", config, ";",
            "set-option", "-goq", "@plaude_tools_dir", tools, ";"]


def run_paths(run):
    """The readings of `@plaude_run` that could be its plantui.py, longest first. It is
    an unquoted command line whose paths may hold spaces, so it is not split into words."""
    command = run.split(" --plans-dir ")[0]
    return [command[at.start() + 1:] for at in re.finditer(" (?=/)", command)]


def refuse_foreign_server():
    """Exit, before attaching or marking anything, when this tree's socket is another
    install's server (another config dir or checkout). No server up is no refusal.

    Every mark that is set must be this run's. With one missing (an older plaude, one
    stopped half-way, a server started by hand) the config dir in the server's own
    environment must be this run's too, and `@plaude_run`, when set, must name this
    file. `belongs` in bin/plaude-mute applies the same rule."""
    config, tools = server_marks()
    if config is None or tools is None:
        return
    want_config, want_tools = own_marks()
    if config and os.path.realpath(config) != want_config:
        refuse_config(config, want_config)
    if tools and os.path.realpath(tools) != want_tools:
        refuse_checkout(tools, want_tools)
    if config and tools:
        return
    theirs = server_config_dir()
    if not theirs or os.path.realpath(theirs) != want_config:
        refuse_config(theirs or "unknown", want_config)
    run = _server_ask("show-options", "-gqv", "@plaude_run")
    if run:
        paths = run_paths(run)
        if os.path.realpath(os.path.abspath(__file__)) not in map(os.path.realpath, paths):
            refuse_checkout(os.path.dirname(paths[-1]) if paths else run, want_tools)


def refuse_config(theirs, mine):
    sys.exit("tmux server {} belongs to another plaude install\n"
             "its config dir: {}\nthis one's: {}".format(_SOCKET, theirs, mine))


def refuse_checkout(theirs, mine):
    """A moved checkout looks like another one; a symlink at its old path makes the
    marks match again and ends no session."""
    sys.exit("tmux server {} belongs to another plaude install\n"
             "its checkout: {}\nthis one's: {}\n"
             "If you moved it: ln -s {} {}".format(
                 _SOCKET, theirs, mine, shlex.quote(mine), shlex.quote(theirs)))


def claim_server():
    """Make this tree's running server this run's, or exit: the rule, the marks, then
    both read back, since another install may have marked it in between."""
    refuse_foreign_server()
    _server_ask(*mark_commands()[:-1])
    config, tools = server_marks()
    if not config or not tools:
        no_answer("it did not keep plaude's marks",
                  "next: see its options: tmux -L {} show-options -g".format(
                      shlex.quote(_SOCKET)))
    refuse_foreign_server()


def instance_dirs():
    """The named trees that exist: the plans directory's own subdirectories.

    Dot-directories are skipped because `.trash` and `.plaude` are a tree's own
    furniture, not trees standing beside it -- the same reason `plantree.load`
    cannot see them."""
    found = {}
    try:
        names = os.listdir(plantree.PLANS_DIR)
    except OSError:
        return found
    for name in sorted(names):
        path = os.path.join(plantree.PLANS_DIR, name)
        if not name.startswith(".") and os.path.isdir(path):
            found[name] = path
    return found


def resolve_instance(name):
    """`plaude <name>` -> the tree it names, or a refusal.

    Resolves an *instance*, never a project. The two ways of getting it wrong end
    the same way on purpose: a name that groups roots *inside* a tree is not a
    tree of its own, and a name that matches nothing is not one either. Neither
    may open an empty tree and neither may create one -- do that and `+ new
    project`, `foo`, `plaude foo` quietly becomes a directory nobody meant to
    make, which then starts collecting files.

    So this says what the name is not, how to list the trees that do exist -- and,
    because refusing to open a name is otherwise indistinguishable from refusing
    to *start* one, where starting one lives. A project's name gets a different
    extra line, because wanting one project's roots is a reasonable thing to have
    wanted and `--project` is how you ask for it."""
    dirs = instance_dirs()
    if name in dirs:
        return dirs[name]
    if name in tree_projects(plantree.PLANS_DIR):
        raise Refused("{0} is a project, not an instance -- it groups roots inside a "
                      "tree rather than being one.\n"
                      "for just that project's roots: plaude --project {0}"
                      .format(name),
                      "the name to open is a project, not an instance")
    raise Refused("no such instance: {0} (plaude --list shows them)\n"
                  "to start one: plaude -n {0} -- plaude opens trees, it does not "
                  "create them".format(name), "no such instance")


def require_name(*named):
    """Exit 2 when an opening names no project: none of NAMED (a name, a `--project`,
    an explicit `--plans-dir`) is given. Asked before `use_plans_dir`, so nothing is
    made. A fenced session is told no other project's name."""
    if any(named):
        return
    lines = ["plaude needs a project name: plaude <name>"]
    if plantree.fence() is None:
        names = instance_dirs()
        lines += ["projects: " + ", ".join(names) if names else "no projects yet",
                  "to start one: plaude -n <name>"]
    plantree.refuse("\n".join(lines))


def create_instance(name):
    """`plaude -n <name>` -- make a tree, so starting a project does not mean
    opening an unrelated one first.

    Creation gets its own flag rather than being what a name that resolves to
    nothing falls back to. That is the whole point of the split: `plaude <name>`
    is the open gesture and must keep refusing a typo, while `-n` is the create
    gesture and says so out loud. The rule this appears to break -- neither may
    open an empty tree nor create one -- is about a name meant to *open*
    something; an explicit `-n` is not a typo, and the tree it opens is empty for
    exactly as long as it takes to write the first root into it.

    The name becomes a directory name, so it has to be usable as one, and it must
    not already name a tree: quietly turning `-n` into an open is how you end up
    with two projects sharing one directory."""
    if not name or name != os.path.basename(name) or name.startswith("."):
        raise Refused("not a usable project name: {!r}".format(name),
                      "plaude -n: not a usable project name")
    if name in instance_dirs():
        raise Refused("{0} already exists -- open it with: plaude {0}".format(name),
                      "plaude -n: the tree already exists")
    if name in tree_projects(plantree.PLANS_DIR):
        raise Refused("{0} is already a project, with its plans somewhere other than a "
                      "directory of its own -- move them into {1} rather than starting "
                      "a second {0}".format(name, os.path.join(plantree.PLANS_DIR, name)),
                      "plaude -n: the name is already a project")
    path = os.path.join(plantree.PLANS_DIR, name)
    try:
        os.makedirs(path)
    except OSError as problem:
        raise Refused("could not create {}: {}".format(path, problem),
                      "plaude -n: could not create the tree: {}".format(problem.strerror))
    return path


def instance_sessions(path):
    """The tmux sessions up on a tree's own server -- asked of that server
    directly rather than through `tmux()`, which answers for the tree this
    process serves. None when a server is up but could not be asked, which is not
    "no sessions": see `_server_ask`."""
    server = instance_socket(path)
    try:
        listed = _ask_tmux(tmuxpath.binary(), "list-sessions", "-F", "#{session_name}", server=server)
        if listed.returncode == 0 and listed.stdout.strip():
            return listed.stdout.split()
        if no_server(listed.stderr):
            return []
        probe = _ask_tmux(tmuxpath.binary(), *SERVER_PROBE, server=server)
    except subprocess.TimeoutExpired:
        return None
    except OSError:
        return None if tmuxpath.gone() else []
    return [] if listed.returncode == 0 and probe.stdout.strip() else None


def list_instances():
    """`plaude -l` -- one line per tree: its name, how many plans it holds, and
    which sessions are up on it, so `plaude <name>` and `-d <name>` have a
    name to take without opening anything."""
    dirs = instance_dirs()
    if not dirs:
        print("no projects yet -- start one with: plaude -n <name>")
        return
    width = max(len(name) for name in dirs)
    allowed = plantree.read_allowed()
    if allowed is None:
        print("unreadable or malformed, so nothing extra is allowed: {}"
              .format(plantree.allow_file()))
    for name, path in dirs.items():
        try:
            plans, _progress, _unmarked = plantree.load(path)
        except OSError:
            plans = {}
        sessions = instance_sessions(path)
        live = ("  live: " + ", ".join(sessions)) if sessions else ""
        if sessions is None:
            live = "  sessions unknown: its tmux server did not answer"
        print("{}  {:>3} plan(s){}".format(name.ljust(width), len(plans), live))
        for entry in (allowed or {}).get(name, []):
            print("    {}".format(describe_allowed(entry)))


def describe_allowed(entry):
    """One allow-list entry as a line, saying so when it no longer opens anything."""
    if plantree.opens(entry, os.path.realpath(plantree.PLANS_DIR)):
        return "may read: " + entry
    return "listed but gone or moved, not readable: " + entry


def editable_allowed():
    data = plantree.read_allowed()
    if data is None:
        sys.exit("cannot read the allow list, fix or remove it first: {}"
                 .format(plantree.allow_file()))
    return data


def known_project(name, also=()):
    dirs = instance_dirs()
    if name not in dirs and name not in also:
        raise Refused("no such project: {} (plaude --list shows them)".format(name),
                      "no such project")


def show_allowed(project):
    """`plaude --allow PROJECT`."""
    data = editable_allowed()
    known_project(project, data)
    if not data.get(project):
        print("{}: nothing extra allowed".format(project))
    for entry in data.get(project, []):
        print(describe_allowed(entry))


def allow_path(path, project):
    """`plaude --allow PATH PROJECT`: let PROJECT's fenced sessions read PATH."""
    data = editable_allowed()
    known_project(project)
    root = os.path.realpath(plantree.PLANS_DIR)
    real = os.path.realpath(os.path.expanduser(path))
    if not os.path.exists(real):
        raise Refused("no such path: {}".format(path), "plaude --allow: no such path")
    if real == root or root.startswith(real.rstrip(os.sep) + os.sep):
        sys.exit("{} holds every project's plans: allow one project's tree, or a file "
                 "or folder in it".format(real))
    if not real.startswith(root + os.sep):
        sys.exit("{} is not inside the plans root {}: only paths there are fenced"
                 .format(real, root))
    if real not in data.get(project, []):
        data[project] = data.get(project, []) + [real]
        plantree.write_allowed(data)
    print("fenced sessions of {} may now read (not write): {}".format(project, real))


def disallow_path(path, project):
    """`plaude --disallow PATH PROJECT`. PATH need not exist any more."""
    data = editable_allowed()
    known_project(project, data)
    path = os.path.expanduser(path)
    names = {os.path.abspath(path), os.path.realpath(path)}
    kept = [entry for entry in data.get(project, []) if entry not in names]
    if len(kept) == len(data.get(project, [])):
        raise Refused("not allowed for {}: {}\nsee: plaude --allow {}".format(
            project, path, project), "plaude --disallow: the path was not allowed")
    if kept:
        data[project] = kept
    else:
        del data[project]
    plantree.write_allowed(data)
    print("fenced sessions of {} may no longer read: {}".format(project, path))


def delete_instance(name):
    """`plaude -d <name>` -- the inverse of `-n`: move a tree to the plans
    directory's own `.trash` after a y/N on the terminal.

    A move, not an `rm -r`, for the reason `x` moves a plan rather than
    unlinking it -- except there is no `z` outside the TUI, so the message says
    where it went and putting it back is a `mv`. The tree's `.plaude` state (its
    queue, its folds) goes with it, since it means nothing without the ids it
    names. Refused while anything is up on the tree's tmux server: a live
    claude read its plan when it started and would go on writing into a tree
    that is no longer there, and the `plaude` session itself would redraw one."""
    dirs = instance_dirs()
    if name not in dirs:
        raise Refused("no such instance: {} (plaude --list shows them)".format(name),
                      "plaude -d: no such instance")
    path = dirs[name]
    socket = instance_socket(path)
    sessions = instance_sessions(path)
    if sessions is None:
        raise Refused("kept {0}: its tmux server {1} did not answer, so it may have live "
                      "sessions -- plaude {0} says why".format(name, socket),
                      "plaude -d: the tree's tmux server did not answer")
    if sessions:
        raise Refused("{} has live sessions: {} -- quit them first (x in plaude {}, "
                      "or: tmux -L {} kill-server)".format(
                          name, ", ".join(sessions), name, socket),
                      "plaude -d: the tree has live sessions")
    try:
        plans, progress, _unmarked = plantree.load(path)
    except OSError:
        plans, progress = {}, {}
    reports = sum(len(found) for found in progress.values())
    question = "delete project {} ({} plan(s), {} progress report(s), {})? [y/N] ".format(
        name, len(plans), reports, path)
    try:
        answer = input(question)
    except EOFError:
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        raise Refused("kept " + name, None)
    trash_dir = os.path.join(plantree.PLANS_DIR, TRASH_DIR)
    target = os.path.join(trash_dir, "{}-{}".format(int(time.time()), name))
    try:
        os.makedirs(trash_dir, exist_ok=True)
        # a guarded tree's directory has no write bit, and moving a directory
        # rewrites its `..`; the guard means nothing once the tree is in the trash
        planlock.unguard(path)
        os.rename(path, target)
    except OSError as problem:
        raise Refused("could not move {}: {}".format(path, problem),
                      "plaude -d: could not move the tree: {}".format(problem.strerror))
    print("moved {} to {} -- mv it back to restore".format(path, target))


def tree_projects(plans_dir):
    """Every `project:` named in a tree -- what `resolve_instance` checks a
    rejected name against before it says the name means nothing at all."""
    try:
        plans, _progress, _unmarked = plantree.load(plans_dir)
    except OSError:
        return set()
    return {plan.get("project") for plan in plans.values() if plan.get("project")}


def on_instance_server():
    """Whether this terminal's tmux server is the one this tree's sessions live on.

    `$TMUX`'s first field is the socket path, and its basename is the name `-L`
    takes -- `default` when none was given. Asked because `current_tmux_session`
    answering `plaude` is no longer enough on its own: every tree has a session
    by that name, so the name alone cannot say whose tree this terminal is on."""
    where = os.environ.get("TMUX")
    if not where:
        return False
    socket = os.path.basename(where.split(",")[0])
    return socket == (_SOCKET or "default")


def state_path(name):
    """A file of plaude's own state, under whichever tree this process is serving."""
    return os.path.join(_STATE_DIR, name)


def use_plans_dir(plans_dir):
    """Point this process's state at `plans_dir`'s own, once, at startup.

    A module-level target rather than an argument threaded through every caller,
    because `load_queue`, `open_log` and `stepping_out_again` are reached from
    three separate process entry points -- the TUI itself, a `--key` press, and
    `--kill-plaude-queue-check` -- and none of the latter two is on a path that
    carries the tree with it. Every entry point calls this instead."""
    global _SOCKET, _STATE_DIR, _PLANS_DIR, _TREE_KNOWN
    _TREE_KNOWN = True
    _PLANS_DIR = plans_dir
    _STATE_DIR = os.path.join(plans_dir, STATE_DIR)
    _SOCKET = instance_socket(plans_dir)
    fresh = not os.path.isdir(_STATE_DIR)
    try:
        os.makedirs(_STATE_DIR)
    except OSError:
        if fresh:
            return
    if fresh and os.path.abspath(plans_dir) == os.path.abspath(plantree.PLANS_DIR):
        adopt_legacy_state()


def adopt_legacy_state():
    """Move the flat `~/.claude/plaude-*.json` files into the default tree's state
    directory, so the first run after they moved opens on the folds it was left
    with rather than on a fully expanded tree.

    Only the default tree adopts them, and only when it has no state of its own
    yet: these files name plan ids, and a named tree's ids are its own, so handing
    it another tree's folds would be exactly the collision this directory exists
    to prevent. A move rather than a copy, so the question is asked once."""
    for name, legacy in LEGACY_STATE.items():
        target = state_path(name)
        source = os.path.join(plantree.claude_dir(), legacy)
        if os.path.exists(target) or not os.path.exists(source):
            continue
        try:
            os.replace(source, target)
        except OSError:
            pass


# The composer's scratch files -- never the plans directory itself, which
# `plans check` would read every frontmatter-less file in as drift.
QUEUE_SCRATCH = "queue"


def load_collapsed():
    """Folds outlive the run, so reopening plaude shows the tree you left."""
    try:
        with open(state_path("collapsed.json"), encoding="utf-8") as handle:
            return set(json.load(handle))
    except (OSError, ValueError, TypeError):
        return set()


def save_collapsed(collapsed):
    try:
        with open(state_path("collapsed.json"), "w", encoding="utf-8") as handle:
            json.dump(sorted(collapsed), handle)
    except OSError:
        pass


# The colours a project's tmux status band steps through on `b`, each with the fg
# that reads on it. Named colours only, so the guard `CONTEXT_RAMP` needs is not
# needed here: they are the eight every terminal has, less black and white, which
# a band would vanish into. tmux's own green is first, so a lone project keeps
# the band every plaude wore before.
BAND_COLOURS = (("green", "black"), ("blue", "white"), ("magenta", "white"),
                ("cyan", "black"), ("yellow", "black"), ("red", "white"))
BAND_FILE = "band.json"


def band_root():
    """The tree whose projects share one palette: the plans directory holding
    every project, even when this process serves only one of them. The base
    tree and a project's own instance then read and write the same file, and
    pick defaults out of the same set of names."""
    return (os.path.dirname(os.path.abspath(_PLANS_DIR)) if is_instance_tree(_PLANS_DIR)
            else _PLANS_DIR)


def band_path(project):
    """`<plans>/<project>/.plaude/band.json` -- which is the instance's own
    `state_path`, and reachable by path from the base tree. A project with no
    directory of its own falls back to the tree's `.plaude`, which is why the
    file is keyed by project rather than holding one bare colour."""
    return os.path.join(plantree.project_dir(band_root(), project), STATE_DIR, BAND_FILE)


def load_band_file(path):
    try:
        with open(path, encoding="utf-8") as handle:
            stored = json.load(handle)
    except (OSError, ValueError):
        return {}
    return stored if isinstance(stored, dict) else {}


def save_band(project, colour):
    path = band_path(project)
    stored = load_band_file(path)
    stored[project] = colour
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(stored, handle, sort_keys=True)
    except OSError:
        pass


def project_bands(projects):
    """Every project's band colour: the stored one, else the palette entry at the
    project's place in sorted-name order -- so two trees asking about the same
    names agree without talking -- or, if another project already wears that,
    the first one nobody does.

    By place rather than first-free-in-turn so that `b` moving one project off
    its colour does not hand that colour to the next project along, shifting
    every default sorted after it: `next_band` skips worn colours, so a stored
    choice never lands on a default's place. A new project can still move the
    defaults sorted after it. Past six projects the palette repeats."""
    names = sorted(project for project in projects if project)
    order = [colour for colour, _fg in BAND_COLOURS]
    bands = {}
    for project in names:
        colour = load_band_file(band_path(project)).get(project)
        if colour in order:
            bands[project] = colour
    for place, project in enumerate(names):
        if project in bands:
            continue
        held = set(bands.values())
        own = order[place % len(order)]
        bands[project] = own if own not in held else next(
            (colour for colour in order if colour not in held), own)
    return bands


def next_band(colour, held=()):
    """The palette entry after `colour`, passing over those another project wears
    -- distinct bands are the point -- unless every one is worn already."""
    order = [name for name, _fg in BAND_COLOURS]
    start = order.index(colour) + 1 if colour in order else 0
    ahead = [order[(start + step) % len(order)] for step in range(len(order))]
    return next((name for name in ahead if name not in held), ahead[0])


def band_style(colour):
    """Both halves, always: measured on tmux 2.7, a `status-style` of a bare
    `bg=` resets fg to the default rather than keeping the one beside it."""
    return "fg={},bg={}".format(dict(BAND_COLOURS)[colour], colour)


def row_project(row, plans):
    """The project the cursor is in -- what the tree session's band follows."""
    if row is None:
        return None
    if row["kind"] == "plan":
        return row["plan"].get("project")
    if row["kind"] == "report":
        under = owning_plan(plans, None, row["report"])
        return under.get("project") if under else None
    return row.get("project")


def paint_bands(bands, plans, progress):
    """Set each `plan-*` session's band to its project's colour, where it is not
    already -- read back off the listing, so a session restarted under an old
    name is repainted rather than remembered as done. The tree's own session is
    left to `paint_tree_band`, since its colour follows the cursor.

    A session's project comes from the node it is named for, or for one writing
    a plan, from where that plan will go. Anything else on the server -- a
    session no node names, `new-project` -- keeps whatever it has."""
    owners = {}
    for plan_id, plan in plans.items():
        owners[session_name(plan_id)] = plan.get("project")
        owners[session_name("new-under-" + plan_id)] = plan.get("project")
        for report in progress.get(plan_id, []):
            owners[session_name(report["plan"])] = plan.get("project")
    for project in bands:
        owners[session_name("new-in-" + project)] = project
    _, listing = tmux("list-sessions", "-F", "#{session_name} #{status-style}")
    for line in listing.splitlines():
        parts = line.split()
        if not parts or parts[0] == PLAUDE_SESSION:
            continue
        colour = bands.get(owners.get(parts[0]))
        if colour and parts[1:] != [band_style(colour)]:
            tmux("set-option", "-t", window_target(parts[0]), "status-style",
                 band_style(colour))


def paint_tree_band(colour, painted):
    """The tree session's band, set only when it changes -- this runs on every
    pass of the loop, and the tree session is this process's own, so what it
    was last set to is known without asking tmux."""
    if colour and colour != painted:
        tmux("set-option", "-t", window_target(PLAUDE_SESSION), "status-style",
             band_style(colour))
        return colour
    return painted


def load_queue():
    """Queued prompts outlive the run -- a job may wait hours on a quota reset,
    or be a hand-off waiting for a record, so it has to survive a plaude
    restart. A list, not a dict keyed by node: two jobs on the same
    node are delivered one at a time, in the order they were composed, and a
    list is that order for free.

    Each job: `node` (the target plan/record id), `steps` and `step` (which
    of them is current -- see `current_step`), `state` ("queued" /
    "sending" / "delivered" / "stranded" / "expired" / "failed"), and
    `since` (epoch seconds of the last state change, which for a job past
    its first step is when that step became current).

    Each step: `conditions` (a list of 1-3
    `{"type": "time" | "status" | "bash" | "quota", "detail": <value or
    None>}` -- at most one of each type; `"time"`'s `detail` is epoch
    seconds, `"bash"`'s is the script text `run_bash_condition` runs each
    poll, `"status"`/`"quota"` carry `None`), `match` (`"all"` or `"any"`,
    how the list combines -- always present, even for one condition), and
    `do`, the action to take once they are all true -- `{"type": "send",
    "text": ...}`, the text flattened to one line (see `send_prompt`).

    Two more fields ride along once
    `advance_queue` starts working a job, both absent until then and
    harmless to lose across a restart: `idle_since`, the `"status"`
    condition's debounce (`queue_ready`) -- losing it only costs a few
    polls' wait to rebuild -- and `bash_ready`, the last poll's verdict from
    a `"bash"` condition's script (recomputed every poll regardless, so
    losing it costs nothing). Both still hang off the job rather than the
    step, which is indistinguishable while every job has exactly one step;
    whatever adds a second one has to move them. `retried` rides along once a job reaches
    `"sending"`: whether the one extra `send_prompt` past
    `QUEUE_DELIVER_GRACE` has already been spent. `forced`, set by `e` in
    the queue list and cleared if the job is later revised, makes
    `queue_ready` skip straight past the current step's conditions -- `send
    it now` -- without touching `can_deliver`'s own gate."""
    try:
        with open(state_path("queue.json"), encoding="utf-8") as handle:
            queue = json.load(handle)
        return [migrate_job(job) for job in queue] if isinstance(queue, list) else []
    except (OSError, ValueError, TypeError):
        return []


def one_step(conditions, match, text):
    """The step every job had before jobs had steps: wait, then send text."""
    return {"conditions": conditions, "match": match,
            "do": {"type": "send", "text": text}}


def migrate_job(job):
    """A job written before steps existed is a job with one `send` step.

    Migration happens on load rather than by rewriting `queue.json` in place,
    so a queue file left behind by an older plaude still loads, delivers and
    expires exactly as it did; `save_queue` writes the new shape the next
    time anything touches the queue."""
    if "steps" in job:
        return job
    job["steps"] = [one_step(job.pop("conditions", []),
                             job.pop("match", "all"), job.pop("text", ""))]
    job["step"] = 0
    return job


def current_step(job):
    """The one step a job is working right now.

    A job is an ordered list of steps and each step is (conditions, action):
    wait for these to come true, then do that. A plain queued prompt is one
    step, a hand-off is two, and the difference is the length of a list --
    data, not a code path. Everything that used to read `job["conditions"]`,
    `job["match"]` or `job["text"]` reads them off this instead, so nothing
    has to ask what kind of job it is holding."""
    return job["steps"][job["step"]]


def save_queue(queue):
    try:
        with open(state_path("queue.json"), "w", encoding="utf-8") as handle:
            json.dump(queue, handle)
    except OSError:
        pass


# Consecutive polls of `idle` before the `idle` trigger fires. A turn can pass
# through `idle` for a single tick on its way to `needs` or back to `busy` --
# firing on that tick would type into a box that is about to fill on its own.
QUEUE_SETTLE = 3


def condition_ready(cond, job, info, quota, now):
    """Has this one condition come true? `queue_ready` is this, folded over
    the current step's whole `conditions` list by `all()` or `any()` per its
    own `match`.

    `job["idle_since"]` and `job["armed"]` are bookkeeping the caller
    (`advance_queue`) maintains every poll before this is called -- a job
    that has not yet seen either condition simply has neither key set."""
    kind = cond["type"]
    if kind == "status":
        idle_since = job.get("idle_since")
        return (info is not None and info["state"] == "idle"
                and idle_since is not None
                and now - idle_since >= QUEUE_SETTLE * POLL_SECONDS)
    if kind == "placed":
        # Same split as `"bash"` below: `track_conditions` does the looking,
        # this stays a lookup so the judgement is pure. Ambiguity -- several
        # candidates and none carrying `continues:` -- is simply not satisfied,
        # which is what `handoff_target` returning no host already means.
        return job.get("placed_ready", False)
    if kind == "bash":
        # The verdict itself is computed in `advance_queue` (already impure --
        # it already shells out for `capture_pane`/`send_prompt`) by actually
        # running the job's script every poll and reading its exit code; this
        # stays a lookup so the trigger judgement here stays pure and testable
        # by hand. See `run_bash_condition`.
        return job.get("bash_ready", False)
    if kind == "time":
        detail = cond.get("detail")
        return detail is not None and now >= detail
    if kind == "quota":
        # plaude-escape-claimed (trial) owns "recognise a usage-limit wait" and
        # has not been confirmed done -- there is nothing honest to test here
        # yet. Swap this arm for the real reading once that plan lands; see
        # plaude-queued-prompt's "Decided" section for why this plan takes no
        # reading of its own.
        return False
    return False


def queue_ready(job, info, quota, now):
    """Has the current step's conditions come true, combined the way its
    `match` says? Pure and tmux-free on purpose -- the whole judgement is testable
    by constructing `job`/`info` by hand.

    This is the conditions alone; whether the text can actually be typed in
    right now is `can_deliver`'s question, not this one -- a `"bash"` or
    `"time"` condition can both come true while the session is still
    mid-turn.

    `info` is `None` when the node has no live session this poll (the session
    died, or the poll landed before one started). That is fatal to a step that
    still has to *type* something, and `can_deliver` refuses it there -- but it
    is not fatal to a step that is only watching the tree, because whether a
    node was placed is a fact about the tree and the tree outlives the session.
    So no session is not judged here.

    `job["forced"]` (`e` in the queue list: send it now, skip the conditions)
    overrides every condition below it: a forced job is trivially ready, still
    subject to `can_deliver`'s own gate exactly like any other, so it will not
    land mid-turn or over a chooser just because it skipped its own trigger."""
    if job.get("forced"):
        return True
    step = current_step(job)
    combine = all if step.get("match", "all") == "all" else any
    return combine(condition_ready(cond, job, info, quota, now)
                   for cond in step["conditions"])


# A hard ceiling on how long a bash-condition script gets, run every poll --
# without one, one stuck script would freeze `advance_queue`, and through it
# the whole poll, since nothing here runs concurrently.
BASH_CONDITION_TIMEOUT = 5.0


def run_bash_condition(script, info, quota, job, now):
    """Actually runs a queued job's bash-condition script and reports
    whether it exited `0` -- the composer's own template
    (`BASH_CONDITION_TEMPLATE`) documents this exact contract to whoever
    writes the script. Unlike everything around it in this file, this one
    is not pure: it spawns a real process, on purpose, every poll a job
    with a `"bash"` condition is still `queued` -- `advance_queue` is
    already the impure half of this machinery (it already shells out for
    `capture_pane`/`send_prompt`), so this belongs there, not in
    `condition_ready`. `info`/`quota`/`now` are handed to the script as
    environment variables the template names for the user; anything short
    of a clean exit -- a missing `bash`, a script that errors, one that
    outlives `BASH_CONDITION_TIMEOUT` -- reads as "not ready yet", never a
    crash."""
    env = dict(os.environ)
    env.update({
        "PLAUDE_STATE": info["state"] if info else "",
        "PLAUDE_SHELLS": str(info["shells"]) if info else "",
        "PLAUDE_FIVE_HOUR": str(quota.get("five_hour", "")),
        "PLAUDE_SEVEN_DAY": str(quota.get("seven_day", "")),
        "PLAUDE_NOW": str(int(now)),
        "PLAUDE_SINCE": str(int(job["since"])),
    })
    try:
        result = subprocess.run(["bash", "-c", script], env=env,
                                 timeout=BASH_CONDITION_TIMEOUT,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return result.returncode == 0
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False


def handing_off(queue):
    """Every node with a hand-off in flight, and the moment it gives up.

    A hand-off is not a kind of job -- it is any job whose current step is a
    `restart`, which is to say one that has already asked for a record and is
    now waiting on it. Read straight off the job table so the row, the footer
    and the thing that actually gives up cannot disagree: they are the same
    `since` and the same `expires`."""
    waiting = {}
    for job in queue:
        if job["state"] in QUEUE_TERMINAL:
            continue
        step = current_step(job)
        if step["do"]["type"] == "restart":
            waiting[job["node"]] = job["since"] + step.get("expires", QUEUE_EXPIRY)
    return waiting


def can_deliver(job, info, pane, queue):
    """The delivery gate, separate from the trigger on purpose: `idle` is both
    a trigger and the one precondition every trigger shares, because typing
    into a session that is busy lands mid-turn and typing into one asking a
    question answers its menu instead of starting a new one.

    `pane` is the styled capture -- `capture_pane`'s `-e` output, unstripped --
    because `prompt_is_empty` needs the dim runs to tell Claude's own ghost
    suggestion from text a human actually typed.

    The last clause used to read a second table, `pending`: nothing may be typed
    into a session that is mid-hand-off, because it is about to be killed and
    the prompt would die with it. Now that a hand-off is a job like any other,
    that question is asked of the job table -- of *other* jobs, since the
    hand-off's own steps are exactly the ones that must still run."""
    if info is None or info["state"] != "idle":
        return False
    if not prompt_is_empty(pane):
        return False
    if job["node"] in handing_off([other for other in queue if other is not job]):
        return False
    return True


def queue_expired(job, now):
    """Whether a still-`queued` job's conditions have had long enough and
    never come true. A job with a `"time"` condition counts from that
    condition's own deadline, not from when it was queued -- see
    `QUEUE_EXPIRY`."""
    step = current_step(job)
    # A step may name how long its own conditions get; `QUEUE_EXPIRY` is what a
    # step that does not care gets. `job["since"]` is when *this* step became
    # current (`finish_step` resets it), so a later step's clock never starts
    # counting from when the job was composed.
    limit = step.get("expires", QUEUE_EXPIRY)
    time_cond = next((c for c in step["conditions"] if c["type"] == "time"), None)
    deadline = (time_cond["detail"] + limit
                if time_cond is not None and time_cond.get("detail") is not None
                else job["since"] + limit)
    return now >= deadline


# Conditions read in this order wherever more than one needs naming, so the
# same job always reads the same way regardless of the order they were
# checked in -- insertion order would otherwise depend on which checkbox row
# happened to be ticked first.
CONDITION_ORDER = ("time", "status", "bash", "quota", "placed")


def describe_conditions(job):
    """A short phrase for the current step's whole condition list + match -- `"status"`
    for one, `"status + bash (all)"` / `"status or bash"` for two or more.
    Pure, so `queue_footer` and the queue list (a later child) can share the
    exact same wording without either one re-deriving it."""
    step = current_step(job)
    rank = {kind: i for i, kind in enumerate(CONDITION_ORDER)}
    kinds = sorted((cond["type"] for cond in step["conditions"]),
                   key=lambda kind: rank.get(kind, len(CONDITION_ORDER)))
    if len(kinds) == 1:
        return kinds[0]
    if step.get("match", "all") == "any":
        return " or ".join(kinds)
    return " + ".join(kinds) + " (all)"


def describe_action(do):
    """A short phrase for what a step will do, for whatever has to name it.

    Dispatched on the action type like everything else about a step, so a new
    action gets a reading here rather than a caller learning to special-case
    it. The old wording for a `send` -- the quoted head of the prompt -- is
    what this returns for one, unchanged."""
    if do["type"] == "send":
        text = do.get("text", "")
        return '"{}"'.format(text if len(text) <= 40 else text[:37] + "...")
    if do["type"] == "restart":
        return "restart on what it placed"
    return do["type"]


# What to call a job in a sentence, by what its current step does. A hand-off
# that gives up should not report itself as a queued prompt that did.
ACTION_NOUNS = {"send": "queued prompt", "restart": "hand-off"}


def action_noun(job):
    return ACTION_NOUNS.get(current_step(job)["do"]["type"], "job")


def strand_queue(queue, node_ids, keep=None):
    """Marks every not-yet-delivered job on any of `node_ids` as `stranded` --
    the session that could read it is gone, and typing into whatever starts
    next on that node would land somewhere the prompt was never written for.
    Never removes a job; `q` is what re-targets or drops it. Returns the notes
    worth putting on the message line.

    `keep` is the one job this does not apply to. A hand-off's own `restart`
    kills the session it is standing on, and it is the reason the next one
    exists -- stranding itself there was previously avoided only by the order
    of two statements, and is now said outright."""
    notes = []
    for job in queue:
        if job is keep:
            continue
        if job["node"] in node_ids and job["state"] in ("queued", "sending"):
            job["state"] = "stranded"
            notes.append("{}'s {} is stranded -- its session is gone".format(
                job["node"], action_noun(job)))
    return notes


WHEN_DURATION_RE = re.compile(r"^(?:(?P<hours>\d+)h)?(?:(?P<minutes>\d+)m)?$")
WHEN_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d")


def parse_when(text, now):
    """What a `when:` line means, in epoch seconds -- a duration from `now`
    ("2h", "90m", "1h30m") or an absolute "YYYY-MM-DD HH:MM". `None` if it is
    neither; the caller decides what to do with that, not this function."""
    if not text:
        return None
    compact = text.replace(" ", "")
    match = WHEN_DURATION_RE.match(compact)
    if match and (match.group("hours") or match.group("minutes")):
        seconds = (int(match.group("hours") or 0) * 3600
                   + int(match.group("minutes") or 0) * 60)
        return now + seconds
    for fmt in WHEN_FORMATS:
        try:
            return time.mktime(time.strptime(text, fmt))
        except ValueError:
            continue
    return None


# The bash-condition composer's file, read by a human writing a script, not
# by a curses widget, so it names
# every environment variable `run_bash_condition` actually sets and the
# exit-code contract it reads back, rather than one `when:` line.
BASH_CONDITION_TEMPLATE = """\
# Bash condition for {node} -- write the script below these lines, save,
# and quit. Leaving nothing below them cancels this condition -- and the
# whole prompt, the same rule an empty prompt box already follows.
#
# Runs every ~2s while this job is still queued, via `bash -c`, with these
# set in its environment from plaude's own poll:
#   PLAUDE_STATE       "busy" / "idle" / "needs" (empty if no live session)
#   PLAUDE_SHELLS      background shell count, as a string
#   PLAUDE_FIVE_HOUR   account quota used, 0-100 (empty if not known yet)
#   PLAUDE_SEVEN_DAY   account quota used, 0-100 (empty if not known yet)
#   PLAUDE_NOW         now, epoch seconds
#   PLAUDE_SINCE       when this job was queued, epoch seconds
#
# Exit 0 once the condition is met, non-zero otherwise -- the same
# convention `test`/`[ ]` already use. Nothing on stdout/stderr is read. A
# script that errors or runs past a few seconds just reads as "not ready
# yet", never a crash.
"""


def strip_comment_lines(text):
    """A script's file, reduced to what `run_bash_condition` runs: `#`
    comment lines and blank lines dropped, everything else kept with its
    own line breaks -- unlike a prompt's text, a script's newlines are not
    cosmetic, so this never flattens them the way a prompt gets flattened
    to one line before delivery."""
    return "\n".join(line for line in text.splitlines()
                      if line.strip() and not line.strip().startswith("#"))


def draw_popup_frame(stdscr, top, n_rows, width):
    """A light box frame around a bottom-anchored popup -- top rule, side
    bars for its `n_rows` content rows, bottom rule -- so it reads as its
    own window rather than blending into the tree still drawn above it.
    The footer hint stays outside, on the terminal's own last row, the way
    a dialog's help text usually sits below the box rather than inside it.

    Draws only the frame -- it is the caller's job to have repainted
    whatever the frame sits on top of first (see `redraw` on the widgets
    that call this: `choose_from_list`, `choose_conditions`, `text_box`)."""
    if top > 0:
        try:
            stdscr.addnstr(top - 1, 0, "┌" + "─" * max(width - 3, 0) + "┐", width - 1)
        except curses.error:
            pass
    for y in range(top, top + n_rows):
        try:
            stdscr.addch(y, 0, "│")
            stdscr.addch(y, width - 2, "│")
        except curses.error:
            pass
    try:
        stdscr.addnstr(top + n_rows, 0, "└" + "─" * max(width - 3, 0) + "┘", width - 1)
    except curses.error:
        pass
    return 1, max(width - 3, 0)


def choose_from_list(stdscr, title, labels, footer, initial=0, cancel_keys=(),
                     redraw=None, on_key=None):
    """The shape behind `choose_match`/`choose_model`/`choose_status`: a bold
    title, an arrow-picked `❯`-marked list anchored to the bottom of the
    screen inside `draw_popup_frame`'s box, a dimmed footer hint below it,
    and Up/Down/Enter/Escape -- plus whichever extra keys a caller also
    wants to cancel on (`choose_model`'s `q`). Returns the picked index and
    `True`, or `None` and `False` on Escape or a cancel key; the caller maps
    the index back to its own value.

    `redraw`, if given, is called with no arguments at the top of every
    frame, before this box is drawn -- see the note on it in `text_box`,
    which explains why (this is the widget that most needed it, but the
    fix belongs at this level, shared by everything `draw_popup_frame`
    draws on top of).

    `on_key`, if given, is offered every other key: it returns the new
    `(title, footer)` when the key is one it owns, or `None` when it is not --
    and then the footer says `unhandled key`, the same answer the tree gives,
    until the next key."""
    picked, last_click = initial, (None, 0.0)
    shown = footer
    stdscr.timeout(-1)
    try:
        while True:
            if redraw:
                redraw()
            height, width = stdscr.getmaxyx()
            top = max(height - len(labels) - 3, 0)
            col, room = draw_popup_frame(stdscr, top, len(labels) + 1, width)
            stdscr.addnstr(top, col, title.ljust(room), room, curses.A_BOLD)
            for i, label in enumerate(labels):
                mark = "❯ " if i == picked else "  "
                attr = curses.A_REVERSE if i == picked else 0
                stdscr.addnstr(top + 1 + i, col, (mark + label).ljust(room),
                               room, attr)
            stdscr.addnstr(height - 1, 0, shown.ljust(width - 1),
                           width - 1, curses.A_DIM)
            stdscr.refresh()
            key = popup_key(stdscr, clicks=True)
            shown = footer
            if isinstance(key, tuple):
                # A click picks its row; a double-click is <CR> on it; a click off the box is <Esc>.
                index, gesture, last_click = list_click(key, top, len(labels),
                                                        width, last_click)
                if gesture == "outside":
                    return None, False
                if index is not None:
                    picked = index
                    if gesture == "double":
                        return picked, True
            elif key == curses.KEY_DOWN:
                picked = (picked + 1) % len(labels)
            elif key == curses.KEY_UP:
                picked = (picked - 1) % len(labels)
            elif key in (10, 13, curses.KEY_ENTER):
                return picked, True
            elif key == 27 or key in cancel_keys:
                return None, False
            elif on_key is not None:
                answer = on_key(key)
                if answer is None:
                    shown = "unhandled key {} ({})".format(
                        key, key_name(key).decode("ascii", "replace")
                        if isinstance(key, int) else key)
                else:
                    title, footer = answer
                    shown = footer
    finally:
        stdscr.timeout(300)
        # No stdscr.clear() here on purpose. `clear()` doesn't blank the
        # terminal itself -- it sets `clearok`, forcing a full physical
        # clear on whichever refresh() happens next, from *anywhere*. The
        # next full draw() call already erases before it repaints, so a
        # standalone caller loses nothing; a caller chaining straight into
        # another widget (the checkbox composer's own sequence) would
        # otherwise have had the tree wiped the instant the next widget's
        # first refresh() ran, blank behind a box that was never asked to
        # blank anything.


# The two escape sequences this terminal (tmux 2.7, TERM=screen) sends for
# Ctrl+Right/Ctrl+Left -- confirmed by a raw byte capture, `ESC [ 1 ; 5 C`/
# `... D`. Its terminfo has no key name for either, so ncurses hands them back
# one raw byte at a time rather than folding them into a single getch() the
# way a plain arrow key already does.
CTRL_RIGHT_SEQ = tuple(ord(c) for c in "[1;5C")
CTRL_LEFT_SEQ = tuple(ord(c) for c in "[1;5D")


def word_boundary(text, cursor, forward):
    """One word left or right of `cursor` -- skip the run of whitespace
    `cursor` is sitting in (if any), then the run of non-whitespace beyond
    it. `\\n` counts as whitespace, so this can cross a line break, same as
    Left/Right already do on the flat string."""
    n = len(text)
    i = cursor
    if forward:
        while i < n and text[i].isspace():
            i += 1
        while i < n and not text[i].isspace():
            i += 1
    else:
        while i > 0 and text[i - 1].isspace():
            i -= 1
        while i > 0 and not text[i - 1].isspace():
            i -= 1
    return i


def wrap_for_display(text, width):
    """`(start, row_text)` per screen row `text_box` actually draws -- a
    hard break on every `\\n`, and a soft break every `width` columns within
    a line too long to fit, so a long single-line prompt stays fully
    visible (and reachable by the cursor) instead of running off the edge
    of the screen. `start` is that row's own offset back into `text`, which
    is what lets the cursor be placed correctly without a second notion of
    position -- `cursor` stays the one flat index it always was."""
    width = max(width, 1)
    rows = []
    start = 0
    for line in text.split("\n"):
        if not line:
            rows.append((start, ""))
        else:
            for offset in range(0, len(line), width):
                rows.append((start + offset, line[offset:offset + width]))
        start += len(line) + 1
    return rows


def text_box(stdscr, title, multiline=False, initial="", redraw=None):
    """The one text-entry primitive in this file -- everything else that takes
    free text (a queued prompt's body, an `at` trigger's time value) is this
    function with `multiline` set or not; a single-line box is a degenerate
    multi-line one, not a separate widget.

    Content is one Python string plus an integer cursor index, newlines
    included as literal `\\n` characters -- rendering splits on them, editing
    stays flat. `Enter` always submits the whole buffer as typed, newlines
    included; flattening a multi-line prompt onto one line for delivery is the
    caller's job, not this one's.

    `Shift+Enter` is `Esc` immediately followed by `CR`/`LF` on this terminal
    (confirmed against a real byte capture: bare `Enter` is `b'\\r'`, `Shift+
    Enter` is `b'\\x1b\\r'`) -- so a bare `27` is peeked with a short
    `stdscr.timeout` for a trailing `10`/`13`. Found: multiline inserts a
    newline and keeps editing; single-line has nowhere to put one, so it is a
    no-op. Not found, or the peek times out: it was a bare `Esc`, and that
    cancels here exactly like every other chooser in this file.

    Returns `(text, confirmed)`, the same contract `choose_from_list` already
    returns to its own callers.

    `redraw`, if given, is called with no arguments at the top of every
    frame, before this box is drawn. Why this exists at all: this box used
    to `stdscr.erase()` every frame, which is what first hid the tree
    behind it entirely; dropping that (so a standalone box doesn't blank
    the tree on its own) just moved the bug rather than fixing it, because
    the checkbox composer chains several of these boxes back-to-back
    before ever returning to the main loop -- with nothing erasing or
    repainting between them, a later, differently-sized box left fragments
    of an earlier one sitting around it, since curses has no compositing
    model and there is nothing to composite *onto* otherwise. Chasing that
    with a hand-tracked "how tall was the last box" reclaim helper fixed
    the checkbox->box chain and then broke again the moment `show_queue_
    list`'s own box (a third shape, elsewhere) returned from one -- it was
    a patch, not a fix, and it was always going to need another patch next
    time the shapes lined up differently. The actual fix is this: redraw
    the real tree, the same call the main loop already makes on every
    keypress, at the top of every frame everywhere a box like this one can
    appear -- then it is simply never stale, for any box size, in any
    order, because nothing is ever preserved across frames to go stale.
    `compose_conditions_and_text`'s callers build the one closure this
    needs and thread it through every step, including `show_queue_list`'s
    own drawing."""
    text = initial
    cursor = len(text)
    footer = ("⏎ submit   ⇧⏎ newline   esc cancel" if multiline
              else "⏎ submit   esc cancel")
    # Fixed for the whole call, never recomputed from the current content --
    # a single-line box only ever needs one row, and a multiline one reserves
    # the same handful of rows whether it holds one line or ten. This has
    # nothing to do with `redraw` above (that is about the *background*
    # behind this box); it just keeps this box's own `top` from moving as
    # text is typed, which would look like the box growing and shrinking
    # under the cursor on every keystroke.
    max_rows = 8 if multiline else 1
    box = (0, 0, 0)

    def handle_key(key):
        """One key against the current `text`/`cursor` (closed over,
        mutated via `nonlocal`) -- `(text, confirmed)` to end the widget,
        `None` to keep editing. Recomputes the logical `lines`/`row`/`col`
        split itself rather than trusting a value from the render step,
        because the loop below can call this several times between two
        renders (see the note there) -- a held arrow key repeating faster
        than a redraw needs each call to see the *previous* call's cursor
        move, not the position from before the whole burst started."""
        nonlocal text, cursor
        lines = text.split("\n")
        row, col = len(lines) - 1, cursor
        for i, line in enumerate(lines):
            if col <= len(line):
                row = i
                break
            col -= len(line) + 1
        if key in (10, 13, curses.KEY_ENTER):
            return text, True
        elif key == 27:
            stdscr.timeout(30)
            peek = stdscr.getch()
            if peek == -1:
                stdscr.timeout(-1)
                return None, False
            if peek in (10, 13):
                stdscr.timeout(-1)
                if multiline:
                    text = text[:cursor] + "\n" + text[cursor:]
                    cursor += 1
                return None
            # Some other escape sequence this terminal's terminfo doesn't
            # name a KEY_* constant for (a plain arrow/Home/End/Delete
            # already arrives pre-decoded as one such constant and never
            # reaches this branch at all). Drain the rest of it -- more
            # bytes keep arriving within the same short window a bare Esc
            # would already have timed out in.
            seq = [peek]
            nxt = stdscr.getch()
            while nxt != -1:
                seq.append(nxt)
                nxt = stdscr.getch()
            stdscr.timeout(-1)
            seq = tuple(seq)
            if seq == CTRL_RIGHT_SEQ:
                cursor = word_boundary(text, cursor, forward=True)
            elif seq == CTRL_LEFT_SEQ:
                cursor = word_boundary(text, cursor, forward=False)
            else:
                # A click off the box is <Esc>, as on every other box. The
                # drain can hold several reports at once -- a press and its
                # release arrive together -- so each is read on its own.
                for found in re.finditer(r"\[<\d+;\d+;\d+[Mm]",
                                         "".join(chr(c) for c in seq)):
                    mouse = parse_mouse(found.group(0))
                    if (mouse and mouse[0] == "release" and not mouse[1] & 3
                            and not inside_box(mouse[2:], *box)):
                        return None, False
            # Anything else unrecognized: ignored rather than misread as
            # a bare Esc, which would otherwise cancel on the first byte.
            return None
        elif key == 8:
            # Ctrl+Backspace, delete the word behind the cursor -- the
            # counterpart to Ctrl+Left's word-jump, sharing its
            # `word_boundary`. This used to sit in the plain-backspace
            # bucket below, which is why it only ever ate one character:
            # a bare Backspace arrives as DEL (127), and a terminal that
            # distinguishes Ctrl+Backspace at all sends BS (8) for it.
            start = word_boundary(text, cursor, forward=False)
            text = text[:start] + text[cursor:]
            cursor = start
        elif key in (curses.KEY_BACKSPACE, 127):
            if cursor > 0:
                text = text[:cursor - 1] + text[cursor:]
                cursor -= 1
        elif key == curses.KEY_DC:
            text = text[:cursor] + text[cursor + 1:]
        elif key == curses.KEY_LEFT:
            cursor = max(0, cursor - 1)
        elif key == curses.KEY_RIGHT:
            cursor = min(len(text), cursor + 1)
        elif key == curses.KEY_UP and multiline and row > 0:
            target = lines[row - 1]
            cursor = sum(len(l) + 1 for l in lines[:row - 1]) + min(col, len(target))
        elif key == curses.KEY_DOWN and multiline and row < len(lines) - 1:
            target = lines[row + 1]
            cursor = sum(len(l) + 1 for l in lines[:row + 1]) + min(col, len(target))
        elif key == curses.KEY_HOME:
            cursor -= col
        elif key == curses.KEY_END:
            cursor += len(lines[row]) - col
        elif 32 <= key < 127:
            text = text[:cursor] + chr(key) + text[cursor:]
            cursor += 1
        return None

    stdscr.timeout(-1)
    curses.curs_set(1)
    try:
        while True:
            if redraw:
                redraw()
            height, width = stdscr.getmaxyx()
            visible = max(min(max_rows, height - 4), 1)
            top = max(height - visible - 3, 0)
            box_col, room = draw_popup_frame(stdscr, top, visible + 1, width)
            box = (top, visible + 1, width)
            display_rows = wrap_for_display(text, room)
            vis_row, vis_col = len(display_rows) - 1, cursor - display_rows[-1][0]
            for i, (rstart, rtext) in enumerate(display_rows):
                if cursor - rstart <= len(rtext):
                    vis_row, vis_col = i, cursor - rstart
                    break
            scroll = max(0, min(vis_row - visible + 1,
                                 max(len(display_rows) - visible, 0)))
            shown = display_rows[scroll:scroll + visible]
            stdscr.addnstr(top, box_col, title.ljust(room), room, curses.A_BOLD)
            for i in range(visible):
                rtext = shown[i][1] if i < len(shown) else ""
                stdscr.addnstr(top + 1 + i, box_col, rtext.ljust(room), room)
            stdscr.addnstr(height - 1, 0, footer.ljust(width - 1), width - 1, curses.A_DIM)
            try:
                stdscr.move(top + 1 + (vis_row - scroll),
                            box_col + min(vis_col, max(room - 1, 0)))
            except curses.error:
                pass
            stdscr.refresh()
            key = stdscr.getch()
            # A paste lands as a burst of individual getch()es, not one
            # event, and each `redraw()` above re-erases and repaints the
            # whole tree -- doing that once per pasted character is what
            # showed up live as on-screen flicker during a fast paste.
            # Drain whatever is already buffered through `handle_key`
            # before paying for another redraw; `timeout(0)` only peeks
            # what already arrived, so this never waits past what was
            # actually typed.
            while True:
                result = handle_key(key)
                if result is not None:
                    return result
                stdscr.timeout(0)
                key = stdscr.getch()
                stdscr.timeout(-1)
                if key == -1:
                    break
    finally:
        stdscr.timeout(300)
        curses.curs_set(0)
        # No stdscr.clear() -- see the note on `choose_from_list`'s own
        # finally. This is the widget that actually surfaced the bug:
        # composing a queued prompt chains checkbox -> maybe match -> a
        # detail box -> this one, and a `clear()` anywhere upstream in that
        # chain was blanking the tree the instant this box's first
        # refresh() ran, leaving it looking like its own separate blank
        # screen rather than a box inside plaude.


def edit_bash_script(stdscr, node_id, now, seed_script=""):
    """Template, editor, read-back, cleanup for a bash condition's script --
    the same file-handling shape composing a prompt used to share before
    the checkbox composer replaced it entirely (`plaude-queued-prompt-list-
    and-cleanup`); this is the one piece of that shape still in use, because
    a script's syntax genuinely benefits from a real editor the way a
    sentence or two of prompt text never needed to. Returns the script text
    alone (`""` if nothing survived stripping) -- there is nothing else in
    this file for a bash condition to carry.

    `n`'s refusal to open a file a running session holds (`held_by_session`)
    does not apply -- this file is plaude's own scratch file, never the plan
    the session took as its context."""
    scratch = state_path(QUEUE_SCRATCH)
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, "{}-bash-{}.sh".format(
        session_label(session_name(node_id)), int(now * 1000)))
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(BASH_CONDITION_TEMPLATE.format(node=node_id) + seed_script)
    run_detached(stdscr, EDITOR + [path])
    try:
        with open(path, encoding="utf-8") as handle:
            written = handle.read()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return strip_comment_lines(written)


# The checkbox step's three rows, in the order they're drawn -- the same
# order `CONDITION_ORDER` names them in, so a job's own wording (via
# `describe_conditions`) never disagrees with the order they were offered in.
# `quota` is not offered: it is still the always-false stub `condition_ready`
# gives it, pending `plaude-escape-claimed`.
CONDITION_ROWS = (
    ("time", "time -- once the when: time passes"),
    ("status", "status -- once the session goes idle"),
    ("bash", "bash -- once a script you write exits 0"),
)


def choose_conditions(stdscr, checked=(), redraw=None):
    """The checkbox step: `Space` toggles the row the arrows are on, `Enter`
    confirms once at least one row is checked (zero checked is a no-op, not a
    cancel), bare `Esc` cancels. Modelled on `choose_from_list`'s bottom-
    anchored loop, but a `picked` index alone is not enough here -- a second,
    independent set tracks which rows are checked. `redraw`, if given, is
    called at the top of every frame before this box is drawn -- see the
    note on it in `text_box`."""
    checked = set(checked)
    picked, last_click = 0, (None, 0.0)
    stdscr.timeout(-1)
    try:
        while True:
            if redraw:
                redraw()
            height, width = stdscr.getmaxyx()
            top = max(height - len(CONDITION_ROWS) - 3, 0)
            col, room = draw_popup_frame(stdscr, top, len(CONDITION_ROWS) + 1, width)
            stdscr.addnstr(top, col, "conditions".ljust(room), room,
                           curses.A_BOLD)
            for i, (kind, label) in enumerate(CONDITION_ROWS):
                box = "[x]" if kind in checked else "[ ]"
                mark = "❯ " if i == picked else "  "
                attr = curses.A_REVERSE if i == picked else 0
                stdscr.addnstr(top + 1 + i, col, (mark + box + " " + label).ljust(room),
                               room, attr)
            stdscr.addnstr(
                height - 1, 0,
                "↑↓ pick   space toggle   ⏎ confirm   esc cancel".ljust(width - 1),
                width - 1, curses.A_DIM)
            stdscr.refresh()
            key = popup_key(stdscr, clicks=True)
            if isinstance(key, tuple):
                # A click picks its row; a double-click is <Space> on it; a click off the box is <Esc>.
                index, gesture, last_click = list_click(key, top, len(CONDITION_ROWS),
                                                        width, last_click)
                if gesture == "outside":
                    return None, False
                if index is not None:
                    picked = index
                    if gesture == "double":
                        checked.symmetric_difference_update({CONDITION_ROWS[picked][0]})
            elif key == curses.KEY_DOWN:
                picked = (picked + 1) % len(CONDITION_ROWS)
            elif key == curses.KEY_UP:
                picked = (picked - 1) % len(CONDITION_ROWS)
            elif key == ord(" "):
                checked.symmetric_difference_update({CONDITION_ROWS[picked][0]})
            elif key in (10, 13, curses.KEY_ENTER):
                if checked:
                    return checked, True
            elif key == 27:
                return None, False
    finally:
        stdscr.timeout(300)
        # No stdscr.clear() -- see the note on `choose_from_list`'s own
        # finally. This is the first widget in the checkbox composer's own
        # chain, so it matters here most of all.


def choose_match(stdscr, initial=0, redraw=None):
    """The all/any follow-up, only shown when more than one row was checked --
    same arrow-list shape as `choose_status`/`choose_model`. `redraw` is
    forwarded to `choose_from_list` unchanged."""
    labels = ["all -- needs ALL of these true at once",
              "any -- fires on the FIRST one true"]
    picked, confirmed = choose_from_list(stdscr, "match", labels,
                                        "↑↓ pick   ⏎ set   esc cancel",
                                        initial=initial, redraw=redraw)
    return (("all", "any")[picked], True) if confirmed else (None, False)


def compose_conditions_and_text(stdscr, node_id, seed=None, redraw=None):
    """The checkbox -> maybe all/any -> detail boxes -> prompt-text sequence,
    shared between composing a brand new job (`compose_queued_prompt`) and
    revising an existing one (a sibling child's rewrite of
    `revise_queued_job`). `seed`, if given, is anything with
    `conditions`/`match`/`text` keys -- `revise_queued_job` builds one from
    the step it is revising, a step keeping its text inside `do` -- and
    pre-fills every box from it; omitted, every step starts blank.

    Returns `(conditions, match, text, confirmed)`. `confirmed` is `False`
    the moment any step is cancelled -- a bare `Esc` at any of them, or (the
    one case with no retry) a `time` box whose text `parse_when` cannot
    read, cancelling the whole thing rather than looping on it, the same
    rule the old file-based flow used for an unparseable `when:` line. It is
    `True` once every step up to and including the final prompt box was
    completed with `Enter` -- even if that box was left empty; the caller
    decides what an empty prompt means, the same split `compose_queued_prompt`
    already had between "cancelled" and "empty prompt -- nothing queued".

    `redraw`, if given, is called at the top of every frame across every
    step of this sequence, before that step's own box is drawn -- see the
    note on it in `text_box`. `show_queue_list` passes its own (so its list
    and this sequence's steps repaint the same way, on the way in and back
    out); the standalone call (`q` on an empty queue) leaves it out, and
    every step just draws its box with nothing repainted first -- there is
    no tree drawn independently of this file's own main loop to redraw in
    a throwaway harness, which is how every by-hand check in this redo's
    verification ran before this existed."""
    seed = seed or {}
    seed_by_type = {cond["type"]: cond for cond in (seed.get("conditions") or ())}
    checked, confirmed = choose_conditions(stdscr, checked=seed_by_type.keys(),
                                           redraw=redraw)
    if not confirmed:
        return None, None, None, False
    if len(checked) > 1:
        initial = 1 if seed.get("match") == "any" else 0
        match, confirmed = choose_match(stdscr, initial=initial, redraw=redraw)
        if not confirmed:
            return None, None, None, False
    else:
        match = "all"
    conditions = []
    for kind in CONDITION_ORDER:
        if kind not in checked:
            continue
        if kind == "time":
            existing = seed_by_type.get("time")
            when_seed = (time.strftime("%Y-%m-%d %H:%M", time.localtime(existing["detail"]))
                         if existing and existing.get("detail") is not None else "")
            when_text, confirmed = text_box(
                stdscr, "when: (e.g. 2026-01-01 09:00, or a duration -- 30m, "
                        "2h, or 2h30m -- 'm'/'h' only, not min/hr/minutes)",
                multiline=False, initial=when_seed, redraw=redraw)
            if not confirmed:
                return None, None, None, False
            when = parse_when(when_text, time.time()) if when_text else None
            if when is None:
                return None, None, None, False
            conditions.append({"type": "time", "detail": when})
        elif kind == "bash":
            existing = seed_by_type.get("bash")
            script_seed = ((existing.get("detail") or "") + "\n") if existing else ""
            script = edit_bash_script(stdscr, node_id, time.time(),
                                       seed_script=script_seed)
            if not script:
                return None, None, None, False
            conditions.append({"type": "bash", "detail": script})
        else:
            conditions.append({"type": kind, "detail": None})
    text, confirmed = text_box(stdscr, "prompt", multiline=True,
                               initial=seed.get("text", ""), redraw=redraw)
    if not confirmed:
        return None, None, None, False
    return conditions, match, text, True


def compose_queued_prompt(stdscr, host, queue, now, redraw=None):
    """`q`'s whole flow on a node with no queue yet: checkbox conditions,
    maybe all/any, detail boxes, then the prompt-text box -- `Enter` there
    queues directly, no separate `ask` confirm. Mutates and persists `queue`
    on success; returns the message to show either way. `redraw` forwards
    to `compose_conditions_and_text` unchanged -- see the note on it in
    `text_box`."""
    node_id = host["plan"]
    conditions, match, text, confirmed = compose_conditions_and_text(
        stdscr, node_id, redraw=redraw)
    if not confirmed:
        return "cancelled"
    if not text:
        return "empty prompt -- nothing queued"
    queue.append({"node": node_id, "step": 0,
                  "steps": [one_step(conditions, match, text)],
                  "state": "queued", "since": now})
    save_queue(queue)
    return "queued on " + node_id


def revise_queued_job(stdscr, job, queue, now, redraw=None):
    """`⏎` in the queue list: the same checkbox/match/detail/text sequence
    the composer uses for a brand-new job, seeded from this one and
    overwriting it in place rather than appending a new one. No `ask` --
    the list itself, with `x` right beside this key, is already the confirm
    for a job that already exists. `redraw` forwards to
    `compose_conditions_and_text` unchanged."""
    step = current_step(job)
    seed = {"conditions": step["conditions"], "match": step.get("match", "all"),
            "text": step["do"].get("text", "")}
    conditions, match, text, confirmed = compose_conditions_and_text(
        stdscr, job["node"], seed=seed, redraw=redraw)
    if not confirmed:
        return "unchanged"
    if not text:
        return "empty prompt -- job unchanged"
    job["steps"][job["step"]] = one_step(conditions, match, text)
    job.update(state="queued", since=now)
    for stale in ("idle_since", "bash_ready", "retried", "forced"):
        job.pop(stale, None)
    save_queue(queue)
    return "updated"


def show_queue_list(stdscr, host, queue, now, redraw=None):
    """`q` on a node that already has a queue: the list instead of the
    composer. `⏎` re-opens a job in the composer, `x` cancels it after
    asking, `a` composes another, `e` (after asking) marks a still-`queued`
    job `forced` -- `queue_ready` then treats it as trivially true next
    poll, skipping its own conditions but not `can_deliver`'s gate, so it
    still waits out a busy turn or a half-typed box rather than typing over
    either. `redraw`, if given, repaints the tree at the top of every frame
    here too, not just inside `⏎`/`a`'s own composer sequence -- see the
    note on it in `text_box`; this list's own box needs it exactly as much
    as those do, on the way in and on the way back out of either key."""
    node_id = host["plan"]
    picked, last_click = 0, (None, 0.0)
    stdscr.timeout(-1)
    try:
        while True:
            jobs = [job for job in queue if job["node"] == node_id]
            if not jobs:
                return "queue is empty"
            picked = min(picked, len(jobs) - 1)
            if redraw:
                redraw()
            height, width = stdscr.getmaxyx()
            top = max(height - len(jobs) - 3, 0)
            col, room = draw_popup_frame(stdscr, top, len(jobs) + 1, width)
            stdscr.addnstr(top, col, ("queue for " + node_id).ljust(room),
                           room, curses.A_BOLD)
            for i, job in enumerate(jobs):
                mark = "❯ " if i == picked else "  "
                attr = curses.A_REVERSE if i == picked else 0
                text, _cue = queue_footer(job)
                stdscr.addnstr(top + 1 + i, col, (mark + text).ljust(room),
                               room, attr)
            stdscr.addnstr(
                height - 1, 0,
                "↑↓ pick   ⏎ edit   x cancel   a add   e send now   esc done"
                .ljust(width - 1), width - 1, curses.A_DIM)
            stdscr.refresh()
            key = popup_key(stdscr, clicks=True)
            if isinstance(key, tuple):
                # A click picks its row; a double-click is <CR> on it; a click off the box is <Esc>.
                index, gesture, last_click = list_click(key, top, len(jobs),
                                                        width, last_click)
                if gesture == "outside":
                    return ""
                if index is not None:
                    picked = index
                if gesture == "double":
                    revise_queued_job(stdscr, jobs[picked], queue, time.time(),
                                      redraw=redraw)
                    stdscr.timeout(-1)
            elif key == curses.KEY_DOWN:
                picked = (picked + 1) % len(jobs)
            elif key == curses.KEY_UP:
                picked = (picked - 1) % len(jobs)
            elif key in (10, 13, curses.KEY_ENTER):
                revise_queued_job(stdscr, jobs[picked], queue, time.time(),
                                  redraw=redraw)
                stdscr.timeout(-1)
            elif key == ord("x"):
                if ask(stdscr, "cancel the queued prompt on {}?".format(node_id)):
                    queue.remove(jobs[picked])
                    save_queue(queue)
                stdscr.timeout(-1)
            elif key == ord("a"):
                compose_queued_prompt(stdscr, host, queue, time.time(),
                                      redraw=redraw)
                stdscr.timeout(-1)
            elif key == ord("e") and jobs[picked]["state"] == "queued":
                if ask(stdscr, "send this prompt now?"):
                    jobs[picked]["forced"] = True
                    save_queue(queue)
                stdscr.timeout(-1)
            elif key == 27:
                return ""
    finally:
        stdscr.timeout(300)
        # No stdscr.clear() -- see the note on `choose_from_list`'s own
        # finally. `⏎`/`a` both chain into the checkbox composer and back
        # out to this same loop, so this list has to stay redrawable
        # without the tree behind it vanishing mid-visit too.


LOG_NAME = "plaude.log"
LOG_MAX_BYTES = 1 << 20
LOG_STAMP = "%Y-%m-%d %H:%M:%S %z"
# Only `log_error` writes ERROR in this place; every other line has `debug` there.
ERROR_RE = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4}) ERROR ")
# Of a record in `plaude --log`. Cut only there, after the names are hidden: half a name
# is not known as one.
ERROR_CHARS = 300
ERRORS_SHOWN = 5
_LOG = None
# Whether `use_plans_dir` has run: before it the tree's own log is not known.
_TREE_KNOWN = False
# The id the outer process gave the session it started (`--start-id`), on its records.
_START_ID = None
# The session option that holds that id once the tree has been drawn.
READY_OPTION = "@plaude-ready"
START_SECONDS = 5.0
# What tmux said of the last failed `tmux(must=...)`.
_TMUX_SAID = ""


class Reported(SystemExit):
    """An exit whose cause already has its ERROR record."""


class Refused(SystemExit):
    """An exit whose message names another tree, which the fallback log must not: every
    fenced session reads it. `record` is what is logged instead, None for nothing."""

    def __init__(self, message, record):
        super().__init__(message)
        self.record = record


def fallback_log():
    """Where an ERROR record goes when the tree is not known or not writable. Every
    project's fenced session may read it, so only `log_error` writes to it."""
    return os.path.join(plantree.claude_dir(), "plaude-logs", LOG_NAME)


def error_paths():
    return ([state_path(LOG_NAME)] if _TREE_KNOWN else []) + [fallback_log()]


def open_append(path):
    """PATH open for appending, rotated first when it is full. Unbuffered, so that a
    full disk fails the write at hand and nothing later."""
    try:
        if os.path.getsize(path) > LOG_MAX_BYTES:
            os.replace(path, path + ".1")
    except OSError:
        pass
    if path == fallback_log():
        os.makedirs(os.path.dirname(path), exist_ok=True)
    return open(path, "ab", buffering=0)


def log_line(kind, text):
    text = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", text.replace("\n", " | "))
    return "{} {} {}\n".format(time.strftime(LOG_STAMP), kind, text).encode(
        "utf-8", "backslashreplace")


def open_log():
    """One handle for the run -- opening the file per keystroke is felt as lag. Debug
    lines hold keys and copied text: they go to the tree's own log or nowhere."""
    global _LOG
    if _LOG is not None:
        _LOG.close()
    _LOG = None
    if not _TREE_KNOWN:
        return
    try:
        _LOG = open_append(state_path(LOG_NAME))
    except OSError:
        pass


def log(text):
    if _LOG is None:
        return
    try:
        if os.fstat(_LOG.fileno()).st_size > LOG_MAX_BYTES:
            open_log()
        if _LOG is not None:
            _LOG.write(log_line("debug", text))
    except (OSError, ValueError):
        pass


def log_error(text):
    """One ERROR record, in the first log that takes it. Never raises."""
    line = log_line("ERROR", "pid={}{} {}".format(
        os.getpid(), " start=" + _START_ID if _START_ID else "",
        tilde(text.strip())))
    for path in error_paths():
        try:
            with open_append(path) as handle:
                handle.write(line)
            return
        except OSError:
            pass


def tilde(text):
    """TEXT with the home directory as `~`."""
    home = os.path.expanduser("~")
    for path in {home, os.path.realpath(home)}:
        if path.startswith("/") and path != "/":
            text = re.sub(re.escape(path) + r"(?![\w.-])", "~", text)
    return text


def exit_text(message):
    """A `sys.exit` message without its lists of the other trees: a fenced session
    reads the fallback log too."""
    return "\n".join(line for line in message.splitlines()
                     if not line.startswith(("instances:", "projects:")))


def exception_text(problem):
    """The type and where it was raised. The message only of kinds that cannot quote a
    plan, a prompt or a command line."""
    what = type(problem).__name__
    if isinstance(problem, OSError):
        what += ": " + ": ".join(str(part) for part in (problem.strerror, problem.filename)
                                 if part)
    elif isinstance(problem, (curses.error, ImportError)):
        what += ": " + str(problem)
    frames = traceback.extract_tb(problem.__traceback__)[-4:]
    return what + " at " + " < ".join("{}:{} {}".format(
        os.path.basename(at.filename), at.lineno, at.name) for at in reversed(frames))


def logged(call, *args):
    """CALL(*ARGS), with an ERROR record when it fails; the failure goes on unchanged.
    A numeric exit is an answer or a usage error, not a failure."""
    try:
        return call(*args)
    except Reported:
        raise
    except Refused as leaving:
        if leaving.record:
            log_error(leaving.record)
        raise
    except SystemExit as leaving:
        if isinstance(leaving.code, str):
            log_error(exit_text(leaving.code))
        raise
    except Exception as problem:
        log_error(exception_text(problem))
        raise


def error_records(paths):
    """The ERROR records of the logs at PATHS and of their rotated halves, oldest first."""
    found = []
    for path in paths:
        for name in (path + ".1", path):
            try:
                with open(name, encoding="utf-8", errors="replace") as handle:
                    for line in handle:
                        at = ERROR_RE.match(line)
                        if at:
                            found.append((time_of(at.group(1)), line.rstrip("\n")))
            except OSError:
                pass
    return [line for _, line in sorted(found, key=lambda record: record[0])]


def time_of(stamp):
    try:
        return datetime.datetime.strptime(stamp, LOG_STAMP).timestamp()
    except (ValueError, OverflowError):
        return 0.0


def log_command():
    """The command that shows this tree's errors; `--log` finds only the usual trees
    by itself."""
    usual = os.path.abspath(plantree.PLANS_DIR)
    here = os.path.abspath(_PLANS_DIR)
    if usual in (here, os.path.dirname(here)):
        return "plaude --log"
    return "plaude --log --plans-dir " + shlex.quote(here)


def said_by(argv):
    """The first line ARGV prints, or "" when it cannot run or fails."""
    try:
        done = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, encoding="utf-8",
                              errors="replace", timeout=SERVER_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return ""
    return (done.stdout.strip().splitlines() or [""])[0] if done.returncode == 0 else ""


# A path in a record. A directory name may hold spaces, quotes and brackets, so it ends
# only where plaude's own text surely goes on: the next line, the trace, or tmux's reason.
# What the system installs says nothing of the user.
PATH_RE = re.compile(
    r"(?<![\w<>.~/])(?!/(?:usr|bin|dev|opt/homebrew)/)(?:~|\.\.?)?/"
    r".*?(?= \| | at [^/\s]+:\d+ [^/]*$| \((?:{})\)(?: \||$)|$)".format("|".join(
        re.escape(os.strerror(code))
        for code in (errno.ENOENT, errno.ECONNREFUSED, errno.EACCES))))
# Words of plaude's own records. As a name they are hidden only in that of a socket or
# session, or the record could not be read.
PLAIN_WORDS = frozenset("""a already an and another answer at attach belongs binary by cannot
    checkout client config connecting could create denied did directory end error exists
    failed file found in install instance is it its logged move name next no not of on open
    option or path permission plan plans plaude process project reason reply run running
    said server session sessions set socket start status stopped such switch terminal the
    this tmux to tree under usable version window with""".split())


def private_names(trees):
    """What a report must not show: the user, the projects and the plans of TREES."""
    names = {os.path.basename(os.path.expanduser("~"))}
    for tree in trees:
        names.add(os.path.basename(os.path.abspath(tree)))
        try:
            plans = plantree.load(tree)[0]
        except (OSError, ValueError):
            continue
        for plan in plans.values():
            names.update((plan["plan"], plan.get("project") or ""))
    # As sockets and sessions spell them too.
    names |= {re.sub(r"[^A-Za-z0-9_-]", "-", name) for name in names}
    return names - {""}


def neutral(text, names):
    """TEXT for a public report: each path as `<path>`, each of NAMES as `<name>`."""
    def hide(found):
        plain = found.group().lower() in PLAIN_WORDS
        named = found.string.endswith(("plaude-", "plan-"), 0, found.start())
        return found.group() if plain and not named else "<name>"

    text = PATH_RE.sub("<path>", text)
    if names:
        text = re.sub(r"(?<![A-Za-z0-9<])(?:{})(?![A-Za-z0-9>])".format("|".join(
            re.escape(name) for name in sorted(names, key=len, reverse=True))), hide, text,
            flags=re.IGNORECASE)
    return text


def beta_name(tools):
    """The beta TOOLS is on, as `plaude --version` reads it: the name `plaude --update
    beta-<n>` recorded, as long as HEAD is still detached. "" on a branch, or unknown."""
    try:
        head = subprocess.run(["git", "-C", tools, "symbolic-ref", "-q", "HEAD"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=SERVER_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return ""
    # 1 is a detached HEAD; 0 is a branch, anything else no checkout.
    if head.returncode != 1:
        return ""
    return said_by(["git", "-C", tools, "config", "--get", "plaude.beta"])


def show_log(trees):
    """`plaude --log`: what to paste when plaude fails. Reports are public, so it names
    no path, user, project or plan; the logs themselves keep them."""
    tools = os.path.dirname(os.path.realpath(os.path.abspath(__file__)))
    commit = said_by(["git", "-C", tools, "rev-parse", "--short=12", "HEAD"])
    beta = beta_name(tools) if commit else ""
    lines = ["plaude: " + (" ".join(filter(None, (commit, beta))) or "commit unknown"),
             "python: {} {}".format(neutral(sys.executable, ()), platform.python_version()),
             "tmux: " + (" ".join((neutral(tmuxpath.found(), ()), said_by([tmuxpath.found(), "-V"])))
                        if tmuxpath.found() else "not found: " + neutral(tmuxpath.binary(), ())),
             "os: " + platform.platform(),
             "TERM: " + os.environ.get("TERM", "not set"),
             "trees: {}".format(len(trees))]
    errors = error_records([os.path.join(tree, STATE_DIR, LOG_NAME) for tree in trees]
                           + [fallback_log()])[-ERRORS_SHOWN:]
    names = private_names(trees) if errors else ()
    # The stamp and the word ERROR are plaude's own.
    errors = [line[:at] + neutral(line[at:], names)[:ERROR_CHARS]
              for line in errors for at in (ERROR_RE.match(line).end(),)]
    lines += ["last errors:"] + errors if errors else ["no errors logged"]
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    for line in lines:
        print(line)


def key_name(key):
    try:
        return curses.keyname(key)
    except ValueError:
        return b""


def project_blocks(roots):
    """Roots grouped by project, in the order they are rendered."""
    blocks = []
    for root in roots:
        project = root.get("project") or ""
        if blocks and blocks[-1][0] == project:
            blocks[-1][1].append(root)
        else:
            blocks.append((project, [root]))
    return blocks


def renumber(ordered):
    """Writes sequential `order:` over a rendered sequence, touching only what moved."""
    written = 0
    for i, plan in enumerate(ordered):
        if int(plan.get("order") or 0) != i:
            plantree.set_field(plan["path"], "order", i)
            written += 1
    return written


def swap_neighbor(sequence, here, step):
    """Swaps `sequence[here]` with its `step`-neighbour in place, returning the
    neighbour's index -- or `None` if there is no such neighbour (already first
    or last), leaving the boundary message's exact wording to the caller, since
    `move_project`/`move_root`/`move_sibling` each phrase it differently."""
    there = here + step
    if not 0 <= there < len(sequence):
        return None
    sequence[here], sequence[there] = sequence[there], sequence[here]
    return there


def move_project(plans, project, step):
    """The whole block, roots and all, changes places with a neighbouring project."""
    blocks = project_blocks(plantree.roots_of(plans))
    names = [name for name, _ in blocks]
    here = names.index(project or "")
    if swap_neighbor(blocks, here, step) is None:
        return "{} is already {}".format(names[here], "first" if step < 0 else "last")
    ordered = [root for _, group in blocks for root in group]
    return "moved {} -- rewrote {} order fields".format(names[here], renumber(ordered))


def move_root(plans, plan, step):
    """A root changes places with the root beside it in its own project, and the
    project block stays put: `renumber` rewrites the whole root sequence, and a
    block's position is the lowest `order:` in it, which a swap inside the block
    leaves alone.

    `<C-Up>` on a root used to move the whole project, so a project's second root
    could never be lifted past its first -- the answer was `plaude is already
    first`, which named the project when the selected row was a root. A project
    moves from the row that names it, which is selectable for exactly that."""
    blocks = project_blocks(plantree.roots_of(plans))
    project = plan.get("project") or ""
    group = [roots for name, roots in blocks if name == project][0]
    here = [p["plan"] for p in group].index(plan["plan"])
    if swap_neighbor(group, here, step) is None:
        if len(group) == 1:
            return "{} is the only root in {} -- move the project from its own row".format(
                plan["plan"], project or "(no project)")
        return "{} is already the {} root in {}".format(
            plan["plan"], "first" if step < 0 else "last", project or "(no project)")
    ordered = [root for _, roots in blocks for root in roots]
    return "moved {} -- rewrote {} order fields".format(plan["plan"], renumber(ordered))


def move_sibling(plans, plan, step):
    siblings = list(plantree.children_of(plans).get(plan.get("parent"), []))
    here = [p["plan"] for p in siblings].index(plan["plan"])
    if swap_neighbor(siblings, here, step) is None:
        return "{} is already {} its siblings".format(
            plan["plan"], "first among" if step < 0 else "last among")
    return "moved {} -- rewrote {} order fields".format(plan["plan"], renumber(siblings))


def project_header_row(project):
    """The blue row naming a project -- the one row a whole project block moves
    from (`move_root` swaps roots *within* a project, so `alt` arrows on a root
    cannot do it). It writes nothing: the `+` slot below it does that."""
    return {
        "kind": "header",
        "key": "header:" + (project or ""),
        "plan": None,
        "report": None,
        "project": project,
        "text": project or "(no project)",
        "status": "",
        "has_kids": False,
    }


def is_instance_tree(plans_dir):
    """True when this tree *is* one project's directory, rather than the plans
    directory that holds every project -- `seed_dir`'s test, named and shared.

    Two rows read off it: which tree may offer `+ new project` (only the one that
    can show what it creates), and what an empty tree is called."""
    here = os.path.abspath(plans_dir)
    return os.path.dirname(here) == os.path.abspath(plantree.PLANS_DIR)


def tree_project(plans_dir, project):
    """The project an empty tree belongs to, for the rows it has no files to build.

    `--project` says it outright, and `-n` sets that flag for exactly this. With
    neither, a tree that *is* one project's directory is named by that directory.
    The plans directory itself is no project at all, so a genuinely empty one
    keeps its landing page rather than inventing a project called `plans`."""
    if project:
        return project
    return os.path.basename(os.path.abspath(plans_dir)) if is_instance_tree(plans_dir) else None


def new_root_row(project):
    """A slot where a root would go -- selectable, so `a`'s target is on screen."""
    return {
        "kind": "new",
        "key": "+new:" + (project or ""),
        "plan": None,
        "report": None,
        "project": project,
        "text": "+ new root in {}".format(project) if project else "+ new project",
        "status": "",
        "has_kids": False,
    }


# Which state wins the status-column word when a node's jobs are not all
# plainly `queued` -- the one most worth noticing first.
QUEUE_URGENCY = ("failed", "stranded", "expired", "sending")

# Prefixed onto the session block's own model cell (`draw_session_columns`),
# right before the model name, when the row's node holds a queued job --
# "look here" is the literal reading of the character. Placed there rather
# than in the tree cell beside the row's name: a queued job is about a
# *session*, so it reads next to the session's own facts (model, context),
# not the plan's title.
QUEUE_MARK = "目 "


def queue_summary(jobs):
    """The clause `flatten` appends after `+N progress`, the same way that one
    is: one integer and a noun. A node rarely holds more than one queued job,
    but nothing stops it, so this picks the single most urgent state present
    rather than trying to say all of them at once."""
    if not jobs:
        return ""
    total = len(jobs)
    base = "{} queued".format(total)
    for state in QUEUE_URGENCY:
        count = sum(1 for job in jobs if job["state"] == state)
        if not count:
            continue
        if state == "sending":
            return base + STATUS_SEPARATOR + "sending"
        if count == total:
            return "{} {}".format(count, state)
        return base + STATUS_SEPARATOR + "{} {}".format(count, state)
    return base


def flatten(plans, progress, collapsed, queue, project=None, new_project=True):
    """Renders the same shape `plantree.render` prints, as selectable rows.

    `project` is the tree's own -- what an empty one is *for*, which its files
    cannot say when there are none. See the empty branch below.

    `new_project` is false in a tree that cannot show what that row would make:
    `+ new project` writes to the plans directory, which is a *sibling* of an
    instance and the parent of its rows, so pressed from inside one it started a
    tree that never appeared here. `plaude -n <name>` is that gesture from the
    command line, and it refuses the names this row could only fail on."""
    children = plantree.children_of(plans)
    by_node = {}
    for job in queue:
        by_node.setdefault(job["node"], []).append(job)
    rows = []

    def walk(plan, prefix, is_last, depth):
        glyph = plantree.STATUS_STYLE.get(plan.get("status", ""), plantree.UNKNOWN_STYLE)[0]
        kids = children.get(plan["plan"], [])
        reports = reports_of(progress, plan["plan"])
        hidden = len(kids) + len(reports)
        folded = plan["plan"] in collapsed and hidden
        status = plan.get("status", "?")
        if plan.get("note"):
            status += STATUS_SEPARATOR + plan["note"]
        if reports:
            status += STATUS_SEPARATOR + "+{} progress".format(len(reports))
        summary = queue_summary(by_node.get(plan["plan"], []))
        if summary:
            status += STATUS_SEPARATOR + summary
        rows.append({
            "kind": "plan",
            "key": plan["plan"],
            "plan": plan,
            "report": None,
            "text": "{}{}{} {}{}".format(
                prefix, plantree.connector(is_last, depth), glyph,
                plan.get("title") or plan["plan"],
                "  (+{})".format(hidden) if folded else "",
            ),
            "status": status,
            "has_kids": bool(hidden),
        })
        if folded:
            return
        kid_prefix = plantree.child_prefix(prefix, is_last, depth)
        for report in reports:
            report_status = "progress"
            summary = queue_summary(by_node.get(report["plan"], []))
            if summary:
                report_status += STATUS_SEPARATOR + summary
            rows.append({
                "kind": "report",
                "key": report["plan"],
                "plan": None,
                "report": report,
                "text": "{}· {}".format(
                    kid_prefix, report.get("title") or report["plan"]),
                "status": report_status,
                "has_kids": False,
            })
        for i, kid in enumerate(kids):
            walk(kid, kid_prefix, i == len(kids) - 1, depth + 1)

    roots = plantree.roots_of(plans)
    # An empty tree is what `plaude -n blah` opens, and it still has one gesture:
    # write the first root. So it gets the rows that gesture lives on rather than
    # a landing page with nothing to press -- the header naming the project, and
    # the slot that fills it. The name has to be handed in: with no plan files
    # there is no `project:` field anywhere to read it off.
    if not roots:
        if project:
            rows.append(project_header_row(project))
            rows.append(new_root_row(project))
            if new_project:
                rows.append(new_root_row(None))
        return rows
    project = None
    for root in roots:
        if root.get("project") != project:
            if project is not None:
                rows.append(new_root_row(project))
            project = root.get("project")
            rows.append(project_header_row(project))
        walk(root, "", True, 0)
    rows.append(new_root_row(project))
    if new_project:
        rows.append(new_root_row(None))
    return rows


def run_detached(stdscr, argv, cwd=None):
    """Hands the real terminal to a child, then takes it back."""
    set_mouse(False)
    curses.def_prog_mode()
    curses.endwin()
    try:
        subprocess.call(argv, cwd=cwd, env=plantree.detached_env())  # may be tmux
    except OSError:
        pass
    curses.reset_prog_mode()
    curses.raw()
    set_mouse(True)
    stdscr.clear()
    stdscr.refresh()


def take_over_session(name):
    """Detach every *other* client holding `name`, so this terminal's size wins.

    tmux sizes a session's windows to the **smallest** client attached to it, and a
    connection that drops does not close its socket: the server keeps that client,
    at that size, until a write to it fails -- which on a half-open link may be
    never. Reattaching from a bigger screen therefore lands in a window still cut to
    the terminal that is gone, padded out to the edges. Measured on tmux 2.7 with two
    real pty clients: an 80x24 client alone gives an 80x23 window, a 186x48 client
    attaching beside it leaves it 80x23, and taking the small one away lifts it to
    186x47 -- by attaching and by switching alike.

    tmux 2.9 answers this properly with `window-size latest`, which follows the most
    recent client and detaches nobody. 2.7 does not have the option at all -- it
    answers `unknown option: window-size` -- so the portable answer is the one tmux
    itself documents for attaching, `attach-session -d`. This is its `switch-client`
    equivalent, since that flag has none, and it runs *before* the switch: after it,
    this client is on the session too and would detach itself.

    Named client by client rather than `detach-client -s`, which is the same thing in
    one call but cannot spare us: a plaude run from a split inside the very session
    it is about to switch to would take its own terminal out.

    The cost is that attaching is a take-over -- two terminals can no longer
    deliberately share one session. That is the trade `-d` makes everywhere it is
    used, and it is the one asked for: a session should come up at the size of the
    screen looking at it, whatever that is."""
    _, listing = tmux("list-clients", "-t", EXACT + name, "-F", "#{client_tty}")
    _, mine = tmux("display-message", "-p", "#{client_tty}", ambient=True)
    for tty in listing.split():
        if tty != mine.strip():
            tmux("detach-client", "-t", tty)


def attach_session(stdscr, name):
    """Puts the terminal on this session; True if the tree has to be redrawn after."""
    if os.environ.get("TMUX"):
        # Inside tmux already: tmux refuses to nest, so move this client instead.
        take_over_session(name)
        tmux("switch-client", "-t", EXACT + name)
        return False
    run_detached(stdscr, tmux_argv("attach-session", "-d", "-t", EXACT + name))
    return True


def current_tmux_session():
    """The name of the session this process's own controlling terminal is
    attached to, or None outside tmux -- `$TMUX` alone says only that a server is
    reachable, not which session this terminal is actually on."""
    if not os.environ.get("TMUX"):
        return None
    code, name = tmux("display-message", "-p", "#{session_name}", ambient=True)
    return name.strip() if code == 0 else None


def tmux_prefix_label():
    """tmux's own prefix key, in the `ctrl+b x` shape the kill-plaude hint reads
    in -- read rather than assumed, since a prefix key is one of the first things
    a tmux config rebinds. Falls back to the factory default if it cannot be read
    at all (no server, no config either) rather than showing nothing."""
    code, out = tmux("show-options", "-g", "prefix")
    parts = out.split()
    prefix = parts[1] if code == 0 and len(parts) > 1 else "C-b"
    return prefix.replace("C-", "ctrl+").replace("M-", "alt+").lower()


# A detached session gets tmux's default 80x24, and the status line every column
# here is read from is one fixed-length string that the pane truncates: `Opus 5
# .../projects/nfl-xai (spatial-spectral-sensitivity) | Context left: 87% | 5h 62%`
# is 89 columns, so at 80 the quota is cut off and `Context left:` sits right at
# the edge -- one more character of path or branch and `ctx` never appears until
# you attach and the pane widens. Started wide enough that the line always fits;
# tmux resizes it down to whatever client attaches later anyway.
DETACHED_SIZE = ("200", "50")


def fenced(argv, fence, memory=None):
    """`argv` run under `PLANS_DIR=fence`, so a bare `plans` in that session reads
    one project rather than every project in the tree. `env` rather than tmux's
    `-e`, which needs tmux 3.2 and this runs on 2.7; no shell, so argv stays
    unjoined. No fence -- a session tied to no project -- leaves argv alone.
    `memory` is exported the same way, as `PLAUDE_MEMORY_DIR`."""
    exports = (["PLANS_DIR=" + os.path.abspath(fence)] if fence else []) + (
        ["PLAUDE_MEMORY_DIR=" + memory] if memory else [])
    return (["env"] + exports if exports else []) + list(argv)


def plan_fence(plan):
    """The project directory a session on `plan` is fenced to: where the plan's own
    file is, in whichever tree it was read from. None for a plan with no project."""
    return os.path.dirname(plan["path"]) if plan and plan.get("project") and plan.get("path") else None


def new_session(name, cwd, argv, writing=False, fence=None, memory=None):
    """Every claude plaude starts comes through here -- detached, under a reserved
    `plan-*` name so the key bindings reach it, argv unjoined so tmux puts no shell
    between claude and its seed. A name already taken is refused, not raced.
    `abspath` because tmux resolves `-c` against its server, not against plaude.
    `fence` is the project directory exported as `PLANS_DIR` to the session (see
    `fenced`); None leaves it unfenced. `memory` is the project's memory folder
    (`memory_dir`), given to claude as a setting and to its hooks as a variable; no
    other `--settings` is ever in `argv`.
    The one place a session is made on a plaude server. The call may start the server,
    so it marks it first: no pane ever runs on a server that names no owner.
    Returns whether it started, and what to say if not."""
    if session_exists(name):
        return False, name + " is already running -- <CR> attaches to it"
    if memory:
        argv = [argv[0], "--settings", json.dumps({"autoMemoryDirectory": memory})] + argv[1:]
    code, _ = tmux(*(["start-server", ";"] + mark_commands()
                     + ["new-session", "-d", "-s", name, "-c", os.path.abspath(cwd),
                        "-x", DETACHED_SIZE[0], "-y", DETACHED_SIZE[1]]
                     + fenced(argv, fence, memory)), must="new-session")
    if code == 0 and writing:
        # A second call because the option is a session's and the session has to
        # exist to carry it; `new-session` has no flag that would set one.
        tmux("set-option", "-t", window_target(name), WRITING_OPTION, "1")
    if code == 0 and name.startswith(SESSION_PREFIX):
        install_session_end_hook(name)
    return code == 0, None if code == 0 else "could not start " + name


def install_session_end_hook(name):
    """Claude leaving a plan session must not take the terminal out of tmux with it.

    Claude is the session's only pane, so when it exits -- `ctrl+D` twice, `/exit`,
    a crash -- tmux destroys the session around it, and `detach-on-destroy`, on by
    default, detaches every client that was watching: the terminal falls out of
    tmux altogether rather than back to the tree it came from. `remain-on-exit`
    keeps the dead pane just long enough for `pane-died` to fire, and the hook
    sends those clients home before letting the session go.

    The hook forks this file rather than switching in pure tmux, which the
    `<prefix> d` binding can afford to do. A hook has no client of its own:
    `switch-client` inside one moves whichever client tmux considers current, and
    measured on tmux 2.7 that is *not* the client losing its session -- a client
    sitting on an unrelated plan was the one moved to the tree, while the one
    whose session had just died was detached anyway. Only naming each client of
    the dead session by its tty gets this right, and that needs a list.

    `remain-on-exit` is the window's option, not the session's, hence
    `set-window-option`; a plan session has the one window to set it on.
    `session_name` leaves nothing in `name` that a shell word would reinterpret, but
    the runner may hold quotes of its own, so the command is quoted as a whole: tmux
    reads shlex.quote's form as sh does. `run-shell` expands formats, hence `##`."""
    command = "{} --session-ended --session {}".format(key_runner(), name)
    tmux("set-window-option", "-t", window_target(name), "remain-on-exit", "on",
         must="set-window-option")
    tmux("set-hook", "-t", window_target(name), "pane-died",
         "run-shell " + shlex.quote(command.replace("#", "##")),
         must="set-hook")


def install_session_end_hooks():
    """The same hook over the plan sessions that are already up, at every start.

    A session outlives the tree process that started it -- plaude is killed and
    run again while its claudes keep going -- so without this sweep the sessions
    of a previous run would keep tmux's own destroy behaviour for the rest of
    their lives, which is exactly the terminal-falls-out-of-tmux this prevents.
    Setting a hook that is already set is a no-op, so the cost is one tmux call
    per running plan session, once."""
    _, listing = tmux("list-sessions", "-F", "#{session_name}")
    for name in listing.split():
        if name.startswith(SESSION_PREFIX):
            install_session_end_hook(name)


def session_ended(name):
    """`pane-died` in a plan session: put its clients back on the tree, then let
    the dead session go.

    Killing it is what keeps the tree honest -- `session_exists` is how a row
    reads "running", and a session held open by `remain-on-exit` around a dead
    pane would read as running for good and refuse to start again under its own
    name. The pane's exit status is logged rather than shown: by the time this
    runs the client is on the tree, with nowhere to put it.

    A client is only ever moved to a tree that is actually there; detaching it is
    what tmux would have done unasked, and is right when there is nothing to step
    back into.

    A pane dying is not the session ending. `remain-on-exit` and the hook are both
    the *window's*, so they answer for every pane in it, not only claude's -- and
    the moment anyone splits the window (`prefix %`) an ordinary `ctrl+D` in the
    new pane fired this and took claude down with it. So the rule is the one tmux
    keeps itself when `remain-on-exit` is off: a session ends when its *last* pane
    dies. While any pane is still live the dead ones are simply reaped, which is
    also what closes a split that `remain-on-exit` would otherwise leave on screen
    reading "Pane is dead"."""
    _, panes = tmux("list-panes", "-s", "-t", EXACT + name,
                    "-F", "#{pane_id} #{pane_dead}")
    live, dead = [], []
    for line in panes.splitlines():
        parts = line.split()
        if len(parts) == 2:
            (dead if parts[1] == "1" else live).append(parts[0])
    if live:
        for pane in dead:
            tmux("kill-pane", "-t", pane)
        log("reaped {} in {} -- {} pane(s) still live".format(
            ",".join(dead) or "nothing", name, len(live)))
        return
    _, listing = tmux("list-clients", "-t", EXACT + name, "-F", "#{client_tty}")
    _, status = tmux("display-message", "-p", "-t", name, "#{pane_dead_status}")
    clients = listing.split()
    for client in clients:
        if not (session_exists(PLAUDE_SESSION)
                and tmux("switch-client", "-c", client,
                         "-t", EXACT + PLAUDE_SESSION)[0] == 0):
            tmux("detach-client", "-t", client)
    tmux("kill-session", "-t", EXACT + name)
    log("ended {} clients {} status {}".format(
        name, ",".join(clients) or "none", status.strip() or "?"))


def close_dead_panes():
    """What the hook does, for a dead pane whose `pane-died` never ran; every poll.

    tmux 3.4 sometimes misses the SIGCHLD of a pane's process: the pane is listed as
    dead, the process stays a zombie, and the hook waits until some other child of the
    server exits. If the hook runs too, the second `session_ended` finds nothing."""
    _, listing = tmux("list-panes", "-a", "-F", "#{pane_dead} #{session_name}")
    names = {name for dead, _, name in (line.partition(" ") for line in listing.splitlines())
             if dead == "1" and name.startswith(SESSION_PREFIX)}
    for name in sorted(names):
        session_ended(name)


def read_folder(name, default):
    """The project folder typed at the terminal; Enter takes `default`."""
    while True:
        try:
            text = input("folder of project {} [{}]: ".format(name, default)).strip() or default
        except (EOFError, KeyboardInterrupt):
            raise Refused("no project folder given", "no project folder given")
        folder = os.path.abspath(os.path.expanduser(text))
        if os.path.isdir(folder):
            return folder
        print("not an existing directory: " + folder)


def require_folder(plans_dir, project=None):
    """Before a project opens: ask once for a missing project folder and record it as
    its root plan's `cwd:`; without a terminal, or when the folder is gone, refuse in
    one line. A tree without a plan yet, or with several projects, opens: the start of
    a session asks there."""
    plans = plantree.load(plans_dir)[0]
    roots = [root for root in plantree.roots_of(plans)
             if not project or root.get("project") == project]
    if not roots or len({root.get("project") for root in roots}) > 1:
        return
    root = project_root(plans, roots[0])
    if not root.get("cwd") and sys.stdin.isatty() and sys.stdout.isatty():
        folder = read_folder(root.get("project") or root["plan"], os.getcwd())
        plantree.set_field(root["path"], "cwd", folder)
        return
    problem = folder_problem(plans, root)
    if problem:
        raise Refused(problem, "the project has no usable folder")


def ask_folder(stdscr, plans, plan, default, redraw=None):
    """`require_folder` inside the tree, for a project whose root was written since:
    "" once the project has a folder, else what to say instead of starting."""
    root = project_root(plans, plan)
    if root.get("cwd"):
        return folder_problem(plans, plan) or ""
    text, confirmed = text_box(stdscr, "project folder of " + (root.get("project") or root["plan"]),
                               multiline=False, initial=default, redraw=redraw)
    if not confirmed or not text.strip():
        return folder_problem(plans, plan)
    said = apply_session_cwd(root, text.strip())
    return "" if root.get("cwd") else said


def hand_off_to_plaude_session(plans_dir, project):
    """`run`'s entry point when this process is not already the `PLAUDE_SESSION`
    itself: ensures that session exists, running this same TUI, then puts the
    terminal on it instead of running a second tree locally. Reused as-is if one
    is already there -- the same rule `new_session` keeps for every `plan-*`
    session, so a prompt queued into the pane later finds the one durable session
    rather than whichever of several happened to start first.

    The server is claimed before the terminal goes onto it, whoever made the session,
    so a refusal shows here and not in a pane that closes with it."""
    if not session_exists(PLAUDE_SESSION):
        start_id = uuid.uuid4().hex[:12]
        argv = [key_path_python(), os.path.abspath(__file__), "--plans-dir", plans_dir,
                "--start-id", start_id]
        if project:
            argv += ["--project", project]
        started, problem = new_session(PLAUDE_SESSION, os.getcwd(), argv)
        # Another start may have made it since: then that one is used.
        if started:
            wait_for_start(start_id)
        elif not session_exists(PLAUDE_SESSION):
            raise Reported("{}: {}\nerror log: {}".format(problem, _TMUX_SAID, log_command()))
    claim_server()
    if os.environ.get("TMUX") and on_instance_server():
        # Inside tmux already: tmux refuses to nest, so move this client instead.
        take_over_session(PLAUDE_SESSION)
        tmux("switch-client", "-t", EXACT + PLAUDE_SESSION, must="switch-client")
    else:
        # Replaces this process outright -- there is no local tree loop to return
        # to once the user detaches, so there is nothing `run_detached` would buy.
        #
        # `$TMUX` is dropped because this branch now also covers *another* tree's
        # session: `switch-client` cannot move a client between servers, so
        # crossing to this tree means attaching, and tmux refuses to attach while
        # `$TMUX` is set no matter which server the variable names.
        env = plantree.detached_env()
        env.pop("TMUX", None)
        problem = terminal_problem()
        if problem:
            log_error("tmux attach-session will fail: " + problem)
        os.execvpe(tmuxpath.binary(),
                   tmux_argv("attach-session", "-d", "-t", EXACT + PLAUDE_SESSION),
                   env)


def terminal_problem():
    """Why tmux will not open this terminal, or "". Asked before the attach because
    nothing of plaude is left to log its failure. Not a child process instead: tmux's
    own suspend and `detach-client -P` act on the process the shell started."""
    if not os.isatty(0):
        return "not a terminal"
    term = os.environ.get("TERM", "")
    try:
        curses.setupterm(term, 0)
        missing = [name for name in ("clear", "cup") if not curses.tigetstr(name)]
    except curses.error as problem:
        return "TERM={}: {}".format(term, problem)
    return "TERM={} does not support {}".format(term, missing[0]) if missing else ""


def wait_for_start(start_id):
    """Until the session just made has drawn its tree, or START_SECONDS are over. One
    that is gone before that ends this start too, with the reason it logged."""
    deadline = time.monotonic() + START_SECONDS
    while time.monotonic() < deadline:
        code, ready = tmux("show-options", "-qv", "-t", window_target(PLAUDE_SESSION),
                           READY_OPTION)
        if code == 0 and ready.strip() == start_id:
            return
        if not session_exists(PLAUDE_SESSION):
            break
        time.sleep(0.05)
    else:
        return
    mark = " start={} ".format(start_id)
    reasons = [line.split(mark, 1)[1] for line in error_records(error_paths()) if mark in line]
    if reasons:
        said = "plaude stopped at start: " + reasons[-1].replace(" | ", "\n")
    else:
        said = "plaude stopped at start and logged no reason"
        log_error(said)
    raise Reported("{}\nerror log: {}".format(said, log_command()))


def start_session(under, seed, model, default_cwd, plans, flags=(), **fields):
    """A session on a node of the tree, always under that node's reserved name.

    One session per node is the point: a second start finds the first rather than
    opening a rival beside it. `under` is the host -- a plan, or one of its `·`
    records -- and what the seed tells it to read can differ, via `fields`.

    The seed is also what says whether this one is writing the plan, so no caller
    has to remember to mark it: the two are the same fact said once."""
    owner = owning_plan(plans, None, under) or under
    problem = folder_problem(plans, owner)
    if problem:
        return False, problem
    started = new_session(session_name(under["plan"]),
                          node_cwd(under, plans, default_cwd),
                          claude_argv(under, seed, model, flags, **fields),
                          writing=seed in WRITING_SEEDS,
                          fence=plan_fence(owner), memory=memory_dir(project_folder(plans, owner)))
    if started[0]:
        try:
            plantree.take_claim(under)
        except (OSError, ValueError):
            pass
    return started


STEPOUT_NAME = "stepout"
# Long enough to cover the gap between two queued dispatches of one hold (~70 ms),
# short enough that two deliberate presses are two presses.
STEPOUT_HOLD = 0.4


def client_still_here(pane, client):
    """Whether the client is still viewing the session the captured pane lives in."""
    _, pane_session = tmux("display-message", "-p", "-t", pane, "#{session_name}")
    _, client_session = tmux("display-message", "-p", "-c", client, "#{session_name}")
    return pane_session.strip() == client_session.strip() != ""


def stepping_out_again(client):
    """One hold steps out once.

    The presses behind the first are already queued when it switches the client, and
    tmux expands `#{pane_id}` as each queued command runs -- so they arrive naming the
    pane the client has just landed on, indistinguishable from a press made there.
    Measured: a held `<Left>` on an empty prompt walks the client from session to
    session, one hop per queued press. A window renewed by every suppressed decision
    ends the walk when the finger ends it."""
    path = state_path("{}-{}".format(STEPOUT_NAME, re.sub(r"\W", "_", client or "")))
    try:
        held = time.time() - os.path.getmtime(path) < STEPOUT_HOLD
    except OSError:
        held = False
    try:
        open(path, "a").close()
        os.utime(path, None)
    except OSError:
        return False
    return held


def claims_key(state, key):
    """Whether the state a pane is in owns `key` rather than handing it back to
    the tree -- a dialog owns the keyboard outright, and `<Esc>` is the interrupt
    while a turn runs or the cancel while a usage limit is waited out. Lifted out
    of `dispatch_key` so a test can call the exact expression the binding runs;
    `dispatch_key` itself forks tmux twice and cannot be called under test."""
    return state == "needs" or (state in ("busy", "limited") and key == "Escape")


def pane_status(pane):
    """What Claude's own record says the session in `pane` is doing, or None."""
    _, name = tmux("display-message", "-p", "-t", pane, "#{session_name}")
    by_job, by_tmux = session_records()
    return claude_status(name.strip(), by_tmux, by_job)


def dispatch_key(key, pane, client):
    """One of DETACH_KEYS, pressed in a plan session: step out, or pass it on."""
    started = time.time()
    if key == "Left":
        # `<Left>` asks tmux one question and never reads what Claude has said:
        # its whole state classification is a guess from pane text, and "Do you
        # want" in a reply of Claude's own read as a dialog, claimed the key and
        # handed it to Claude -- whose empty-prompt `<Left>` is the agents view,
        # hardcoded, with no keybinding to unset. Text before the cursor is the
        # one case Claude's `<Left>` is a cursor move, so that is the one case
        # it is sent; anything else steps out, the only thing a wrong answer
        # here costs being a trip to the tree with the session left as it was.
        # The other case is a dialog, where `<Left>` walks back to the previous
        # question -- and that one is Claude's record saying `waiting`, not text.
        if pane_status(pane) == "needs":
            state = "needs"
        else:
            state = "text" if text_left_of_cursor(pane) else "home"
        claimed = state in ("needs", "text")
    else:
        text = capture_pane(pane)
        state = session_state(plain(text), pane_status(pane))
        claimed = claims_key(state, key) or not prompt_is_empty(text)
    if claimed:
        tmux("send-keys", "-t", pane, key)
        decision = "send"
    elif not client_still_here(pane, client):
        # A late decision must not move a client that has left the pane it read.
        decision = "stale"
    elif stepping_out_again(client):
        decision = "held"
    elif tmux("switch-client", "-c", client,
              "-t", EXACT + PLAUDE_SESSION)[0] == 0:
        # The tree by name, not tmux's `-l`. `-l` is the client's *last* session,
        # which is only plaude when nothing has moved this client since: after a
        # plan-to-plan hop -- `<CR>` on another row, a hand-off's restart, `s` on
        # a second node -- the last session is that other plan's claude, and the
        # step-out landed on its start page instead of the tree. Stepping out is
        # about where you are going, not where you were.
        decision = "step-out"
    elif tmux("switch-client", "-c", client, "-l")[0] != 0:
        # No plaude session to go back to, and no last one either: attached from
        # outside tmux, so there is nothing to step into.
        tmux("detach-client", "-t", client)
        decision = "detach"
    else:
        # plaude is gone but some other session is not -- better than stranding
        # the client, and the log says which of the two happened.
        decision = "step-out-last"
    # Stamped to the millisecond: `log`'s own second cannot see a 600 ms fork, and a
    # held key is only readable from when each dispatch of the queue arrived.
    log("key {} {} {} {} at {}.{:03d} {:.0f}ms".format(
        key, pane, state, decision,
        time.strftime("%H:%M:%S", time.localtime(started)),
        int(started * 1000) % 1000, (time.time() - started) * 1000))


@functools.lru_cache()
def key_path_python():
    """The interpreter the tmux bindings (every key press) and `hand_off_to_plaude_session`
    start this file with: the wrapper install.sh wrote, so the Python chosen there is used
    here too. Without a wrapper (a checkout never installed) it is the one running this."""
    wrapper = os.path.expanduser("~/.local/bin/plaude-python")
    return wrapper if os.path.exists(wrapper) else sys.executable


def key_runner(plans_dir=None):
    """How the tmux bindings and hooks call back into this file.

    The tree is named only when it is not the default one, so the binding the
    default tree installs is character-for-character the one it installed before there
    were trees to tell apart -- and a press dispatched by it reaches the same
    state, because an absent `--plans-dir` resolves to the same default.

    Omitting the tree asks for the one this process serves: `install_session_end_hook`
    runs under a session start, which carries a node and a cwd but no tree."""
    plans_dir = plans_dir or _PLANS_DIR
    runner = "{} {}".format(key_path_python(), os.path.abspath(__file__))
    # The keys of a server run the tmux it was opened with, whatever is chosen later.
    if tmuxpath.found():
        runner = "env PLAUDE_TMUX={} {}".format(shlex.quote(tmuxpath.found()), runner)
    if os.path.abspath(plans_dir) != os.path.abspath(plantree.PLANS_DIR):
        runner += " --plans-dir " + plans_dir
    return runner


def install_tmux_conf(plans_dir):
    """Point this server's bindings at this tree and (re)read the configuration.

    The bindings live in `TMUX_CONF`, not here, so they can be changed without
    touching this file; what they cannot know is which interpreter, which file
    and which tree to call back into, so that one fact is a server option they
    expand at press time. Re-read on every start because the server may predate
    the last edit -- `-f` only reaches a server as it starts.

    Claimed first: nothing is written to a server that is another install's."""
    claim_server()
    tmux("set-option", "-g", "@plaude_run", key_runner(plans_dir),
         must="set-option")
    # What the configuration's own nested call runs.
    tmux("set-option", "-g", "@plaude_tmux", shlex.quote(tmuxpath.found() or "tmux"),
         must="set-option")
    # The status bar's label, led by the project; `plaude-mute` keeps it current.
    tmux("set-option", "-g", "@plaude_project", project_name(plans_dir),
         must="set-option")
    tmux("source-file", tmux_conf(), must="source-file")
    # The plaude-mute the status bar calls back: this checkout's, not one on PATH. After
    # the source: the user's conf may source an older checkout's, which sets it too.
    tmux("set-option", "-g", "@plaude_mute_bin", MUTE_SCRIPT,
         must="set-option")
    # After the source, whose options it reads: the band, its threads clickable.
    subprocess.run(["sh", MUTE_SCRIPT, "sync"], stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# What `ask` puts after the question -- `kill_question` measures against it to know
# whether its long form would be cut off the right edge.
ASK_SUFFIX = " [y/N] "
# The widths curses gives a glyph. `W`/`F` take two columns; everything else here,
# `A` (ambiguous) included, takes one in the terminals this runs in -- `●`, `·` and
# the arrows in the hint line are all `A` and have always drawn narrow.
WIDE_EAW = ("W", "F")


def text_width(text):
    """Terminal columns `text` takes, which is not `len` once an icon is in it:
    `⚡` is one character and two columns, and a line measured with `len` writes
    past the right edge by one column for every such glyph it holds."""
    return sum(2 if unicodedata.east_asian_width(ch) in WIDE_EAW else 1
               for ch in text)


def fit_width(text, columns):
    """`text` cut to whole glyphs fitting `columns` terminal columns, and the
    columns that took -- a wide glyph is dropped rather than half-drawn."""
    kept, used = [], 0
    for ch in text:
        step = 2 if unicodedata.east_asian_width(ch) in WIDE_EAW else 1
        if used + step > columns:
            break
        kept.append(ch)
        used += step
    return "".join(kept), used


def ask(stdscr, question):
    # Measured in columns, not characters: `ljust(width - 1)` on a question holding
    # a wide icon asked curses for one column more than the line has, and writing
    # past the last cell of the last line is the one case addnstr calls an error.
    height, width = stdscr.getmaxyx()
    room = max(width - 1, 0)
    text, used = fit_width(question + ASK_SUFFIX, room)
    text += " " * (room - used)
    stdscr.addnstr(height - 1, 0, text, len(text), curses.color_pair(4))
    stdscr.refresh()
    stdscr.timeout(-1)
    key = popup_key(stdscr)
    stdscr.timeout(300)
    return key in (ord("y"), ord("Y"))


# Chrome, by its usual Linux, macOS and Windows names. Read once per chooser:
# installing it mid-run is rare, and a stale "no" costs only a restart.
CHROME_NAMES = ("google-chrome", "google-chrome-stable", "chromium",
                "chromium-browser", "chrome", "microsoft-edge")
CHROME_PATHS = ("/Applications/Google Chrome.app",
                r"C:\Program Files\Google\Chrome\Application\chrome.exe")


def chrome_installed():
    return (any(shutil.which(name) for name in CHROME_NAMES)
            or any(os.path.exists(path) for path in CHROME_PATHS))


# The second key of an `s` chord: inside the model chooser `s` opens, each of
# these toggles one more claude flag for the session it starts. A row whose
# `ready` says no is not offered, and its key is `unhandled key` there, exactly
# as an unbound key is in the tree. One more chord is one more row.
LAUNCH_OPTIONS = (
    # key, name shown,  claude flags,  available on this machine
    ("c", "chrome", ("--chrome",), chrome_installed),
)


def choose_launch(stdscr, fallback, node=None, options=LAUNCH_OPTIONS, where=None):
    """Enter twice takes the default; the arrows pick another model first, and
    each option key toggles that option's flags on or off. A node someone else
    has claimed says so in the dialog's hint: a warning, never a stop. Returns
    `(model, flags, confirmed)`. `where`, if given, is `(label, edit)`: `label()`
    is a line saying where the session starts, shown in the title, and `edit`, when
    not None, is what `w` runs -- then the line is redrawn, the pick and chords kept."""
    labels = ["default" + (" ({})".format(fallback) if fallback else "")]
    labels += [choice for choice in MODEL_CHOICES[1:]]
    warning = plantree.claim_warning(node) if node else None
    offered = [option for option in options if option[3]()]
    chosen = []

    def frame(note=""):
        title = "model" + "".join("  + " + o[1] for o in offered if o in chosen)
        if where:
            title += "   " + where[0]()
        keys = "".join("   {} {}".format(o[0], o[1]) for o in offered)
        if where and where[1]:
            keys += "   w directory"
        hint = ("! {}   ⏎ start anyway{}   esc cancel".format(warning, keys) if warning
                else "↑↓ pick   ⏎ start{}   esc cancel".format(keys))
        return title, (note + "   " if note else "") + hint

    def on_key(key):
        if where and where[1] and key == ord("w"):
            return frame(where[1]())
        for option in offered:
            if key == ord(option[0]):
                if option in chosen:
                    chosen.remove(option)
                else:
                    chosen.append(option)
                return frame()
        return None

    title, hint = frame()
    picked, confirmed = choose_from_list(stdscr, title, labels, hint,
                                        cancel_keys=(ord("q"),), on_key=on_key)
    if not confirmed:
        return None, (), False
    flags = tuple(flag for option in offered if option in chosen for flag in option[2])
    return MODEL_CHOICES[picked], flags, True


def choose_model(stdscr, fallback, node=None, where=None):
    """`choose_launch` with no chords, for the starts that are not `s`."""
    model, _, confirmed = choose_launch(stdscr, fallback, node, options=(), where=where)
    return model, confirmed


def choose_status(stdscr, current):
    """The one key that edits a plan file without opening it.

    It opens on the status the node already has, so <CR> straight through is a
    no-op rather than whatever happens to sit first in the list."""
    labels = ["{}  {}".format(plantree.STATUS_STYLE[name][0], name)
              for name in STATUS_ORDER]
    initial = STATUS_ORDER.index(current) if current in STATUS_ORDER else 0
    picked, confirmed = choose_from_list(stdscr, "status", labels,
                                        "↑↓ pick   ⏎ set   esc cancel", initial=initial)
    return (STATUS_ORDER[picked], True) if confirmed else (None, False)


def mute_flag():
    """The file whose presence means muted -- the one `bin/plaude-mute` flips."""
    return os.path.join(plantree.claude_dir(), "plaude-muted")


def mute_label(project=None, label_width=None):
    """The tmux status cue: the active threads (note-glyph id plus topic) of the most
    recently active session on this tree's tmux server, ids as notes, e.g. `[♪docs, ♫cleaning-tests]`, braille dots
    (one per thread number: `[⠁docs, ⠃cleaning-tests]`) while muted; led by `project` when given, `[demo: ♪docs]`, `[demo]` with none
    muted or not (hooks/threads.py cue, the same text `plaude-mute --icon` prints). When
    the cue cannot be read it is `[?]` / `[demo: ?]`: unknown, never empty."""
    muted = os.path.exists(mute_flag())
    try:
        hooks = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hooks")
        if hooks not in sys.path:
            sys.path.insert(0, hooks)
        import threads
        server = server_socket_path() if _SOCKET else None
        return threads.cue(threads.latest_record(server=server), muted, project=project,
                           label_width=label_width)
    except Exception:
        # The cue could not be read: what runs is unknown, so never draw an empty band
        # (an empty one means nothing runs): `?`, as for a task with no thread.
        return "[{}: ?]".format(project) if project else "[?]"


def project_name(plans_dir):
    """The plaude project a server belongs to, as the tmux band names it: the tree's
    directory name (`plaude` for the default tree)."""
    if os.path.abspath(plans_dir) == os.path.abspath(plantree.PLANS_DIR):
        return PLAUDE_SESSION
    return os.path.basename(os.path.abspath(plans_dir).rstrip(os.sep)) or PLAUDE_SESSION


MUTE_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin", "plaude-mute")


def toggle_mute():
    """Flip the flag through `bin/plaude-mute` -- the one toggle the status-bar
    click and the CLI use too -- so the tmux label (@plaude_mute on every plaude
    server) is updated with it. Returns the new label. Only if the script cannot
    run is the flag flipped here, without the tmux update."""
    try:
        done = subprocess.run(["sh", MUTE_SCRIPT], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if done.returncode == 0:
            return mute_label()
    except OSError:
        pass
    flag = mute_flag()
    try:
        if os.path.exists(flag):
            os.remove(flag)
        else:
            os.makedirs(os.path.dirname(flag), exist_ok=True)
            open(flag, "w").close()
    except OSError:
        pass
    return mute_label()


def show_help(stdscr):
    """The key list, scrolled.

    It used to put every line on its own row and trust the window to be tall
    enough. At a dozen keys that held; the list is over a hundred lines now, and
    drawing past the last row is an error, so `?` crashed plaude on any terminal
    shorter than its own help -- which is all of them. Each line is also fitted
    in columns rather than characters, since one of them carries `⚡` and a
    wide glyph costs two."""
    lines = HELP.splitlines()
    stdscr.timeout(-1)
    top = 0
    try:
        while True:
            height, width = stdscr.getmaxyx()
            page = max(height - 1, 1)
            room = max(width - 2, 1)
            top = max(0, min(top, len(lines) - page))
            stdscr.erase()
            for i, line in enumerate(lines[top:top + page]):
                attr = curses.A_BOLD if top + i == 0 else 0
                stdscr.addnstr(i, 1, fit_width(line, room)[0], room, attr)
            foot = "↑↓ scroll  any other key returns"
            if len(lines) > page:
                foot += "  {}-{} of {}".format(
                    top + 1, min(top + page, len(lines)), len(lines))
            stdscr.addnstr(height - 1, 1, fit_width(foot, room)[0], room, curses.A_DIM)
            stdscr.refresh()
            key = popup_key(stdscr)
            if key in (curses.KEY_DOWN, ord("j")):
                top += 1
            elif key in (curses.KEY_UP, ord("k")):
                top -= 1
            elif key in (curses.KEY_NPAGE, ord(" ")):
                top += page
            elif key == curses.KEY_PPAGE:
                top -= page
            elif key == curses.KEY_HOME:
                top = 0
            elif key == curses.KEY_END:
                top = len(lines)
            else:
                return
    finally:
        stdscr.timeout(300)
        stdscr.clear()


# The states the count is said beside. `needs you` and `handing off` are already
# telling you to do something, and a shell running under them changes neither -- it
# is `busy` and `idle` that the count re-reads: idle means the turn ended, not that
# nothing is happening, and this says which. `limited` is left out too, and for
# the same reason as `needs`/`handoff`: the session cannot act on a shell finishing
# until the usage limit lifts, so a count would say nothing it could change.
SHELL_STATES = ("busy", "idle")


def shell_suffix(state, shells):
    """` + ❮2❯` where the session left some running, else nothing -- `shells`
    being every kind of background work together, monitors as well.

    The count used to spell the word (`+ 2xshells`), five columns more than the
    brackets for something read at a glance. The brackets say `this many` on
    their own beside a session icon, and the word said nothing the column's
    position did not."""
    if not shells or state not in SHELL_STATES:
        return ""
    return " + ❮{}❯".format(shells)


def handoff_left(deadline):
    """`3:30` -- time to a hand-off's deadline, `+0:12` once it is past.

    Counting up behind a `+` rather than freezing at `0:00`, which is a
    narrower case than it was: `queue_expired` now judges the `restart` step at
    the top of every poll, so an overdue hand-off expires on the next one and
    the `+` is only ever seen in the gap between the deadline and that poll.
    Kept because a stopped clock in that gap would still read as plaude having
    died rather than as plaude about to give up -- and because nothing here
    should assume how promptly the runner gets to it."""
    now = time.time()
    left = int(abs(deadline - now))
    return "{}{}:{:02d}".format("" if deadline > now else "+", left // 60, left % 60)


def handoff_suffix(deadline):
    """The countdown as the model cell's suffix -- `⇥ 3:30`.

    Relative where `reset_clock` is absolute, because the two are read
    differently: a limit resets at a time you might plan the rest of the hour
    around, while this is only ever "how much longer". Fits the same seven
    columns `shell_suffix` reserves at its widest -- `⇥ 15:00` is the longest
    `HANDOFF_TIMEOUT` can make it."""
    return "⇥" if deadline is None else "⇥ " + handoff_left(deadline)


# Icon per session kind -- drawn in the leading column instead of a state word;
# `execution`/`edit` share the `plan-<id>` name and tell apart by `info["writing"]`,
# `child-creation` is a `plan-new-*` session with no id yet. `WRITING_MARK` is the
# same glyph the old beside-name mark used for an edit session, kept for continuity.
KIND_ICONS = {"execution": "⚡", "edit": WRITING_MARK, "child-creation": "+"}

# A session's own facts do not arrive with the session. `model` and `context` come
# from the status-line file the hook writes on its first render, or off the pane
# before that -- a second or two either way -- while the kind icon is known the
# moment the session is listed. Left blank for those seconds the row reads as a
# bug: an icon is up, so something is running, but the columns beside it say
# nothing. A spinner says the row is still resolving them. It turns on the clock
# rather than on a tick count, so every row turns in step whatever made the screen
# redraw, and the frame is a fifth of the loop's own 300 ms poll so no redraw finds
# it where it left it.
SPINNER_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
SPINNER_PERIOD = 0.3


def spinner():
    return SPINNER_FRAMES[int(time.time() / SPINNER_PERIOD) % len(SPINNER_FRAMES)]


def reset_clock(resets_at, now=None):
    """`resets_at` (epoch seconds, from `statusline_facts`) as `3:30pm`, or
    `None` when it is already past or more than twelve hours out -- a 12-hour
    clock with no date is ambiguous past that horizon, and the cell falls
    back to `waiting`. Pure, so it is testable without a live limit."""
    if not isinstance(resets_at, (int, float)):
        return None
    delta = resets_at - (time.time() if now is None else now)
    if delta <= 0 or delta > 12 * 3600:
        return None
    return time.strftime("%-I:%M%p", time.localtime(resets_at)).lower()


# `ctx` runs blue at full down to red at empty -- the full heat-map path,
# blue -> cyan -> green -> yellow -> orange -> red, an evenly-spaced walk
# around the xterm-256 cube's rainbow edge (each step one cube unit apart
# in cube-edge distance). This was the "long way round", rejected in the
# original design for walking through cyan/green/yellow, hues this file
# already spends on `busy`/`handoff`, `live`, `needs you`. Landed anyway,
# live, after the short way round (blue -> magenta -> red) kept reading as
# purple by eye at every step that had any red in it at all -- the user's
# own call once shown both paths side by side. The collision this gives up
# guarding against is a different cell (`ctx`, never the icon/model that
# carry state colour), so a busy session's cyan icon and a nearly-full ctx
# number sharing a hue is two true facts on one row, not one confused one.
# The head is `33` (`#0087ff`), one step further round than the path's own
# `21` (`#0000ff`) -- pure additive blue with no green at all read as
# purple, which is why every everyday "blue" (sky, azure, dodger) carries
# some green; `39` (`#00afff`), the previous head, was dropped in turn once
# the run shifted forward and made it redundant with the new step 1.
# The last bin breaks the walk on purpose: `context == 0` is a single point
# (see `context_level`), not a band, and gets its own darker red (`52`,
# `#5f0000`) instead of repeating step 9's already-bright `196` -- two
# reds, the brighter one for "past the bar and falling" and the darker one
# for "gone", rather than one red doing both jobs.
CONTEXT_RAMP = (33, 45, 50, 48, 46, 118, 190, 220, 208, 196, 52)
CONTEXT_PAIR_BASE = 10          # 1-9 are spoken for; 10-20 are these, see `loop`
# Eleven slots on every terminal, so `context_level` means the same thing
# everywhere -- the 8-colour fallback buckets along the same path in the
# terminal's own eight hues: blue, cyan, green, yellow, red. `loop`
# overwrites this with eleven real pairs once the terminal proves it has
# them.
CONTEXT_PAIRS = [8, 8, 6, 6, 1, 1, 1, 4, 4, 3, 3]


def context_level(context):
    """0 (blue, full) to 10 (red, empty) -- ten points per step, floored.
    `(105 - context) // 10` split the 101 values 0-100 with the leftover
    point shoved onto *both* ends -- blue got a 5-wide band (96-100) while
    every other step got 10, so by eye the top of the ramp read as almost
    all violet (level 1) rather than almost all blue. `(100 - context) //
    10` gives level 0 the full 10-wide band everything else has (91-100);
    the leftover point lands on level 10 alone (context 0 only), which
    reads as red either way next to level 9's near-red. `context` is
    clamped to 0-100 first, so an out-of-range value lands at an end of the
    ramp instead of raising."""
    context = max(0, min(100, context))
    return min(10, max(0, (100 - context) // 10))


QUOTA_WINDOWS = (("5h", "five_hour", 5 * 3600), ("7d", "seven_day", 7 * 24 * 3600))
PACE_STEP = 4                   # percentage points of deviation per ramp level


def pace_level(used, resets_at, window, now):
    """Where a quota window's used % sits against a linear pace, as a
    `context_level`-style index into `CONTEXT_PAIRS`, or `None` when there is
    no pace to measure against.

    The window is taken to run `window` seconds up to `resets_at`, spent
    evenly: `expected` is the share of it already elapsed, and the deviation
    `used - expected` is in percentage points, not a ratio -- "how far above
    or below". On pace is level 4, the ramp's green; each `PACE_STEP` points
    under steps one level toward blue (0), each over one toward red (9).
    Level 10, ctx's "gone", is kept for `used >= 100` -- the window is spent,
    whatever the pace -- rather than meaning "very far over".

    `None` for a missing `resets_at` (a pane-scraped used % has none) and for
    one already past: the window rolled over and the used % belongs to a dead
    one. Pure, so it is checkable without curses."""
    if not isinstance(used, (int, float)) or not isinstance(resets_at, (int, float)):
        return None
    if resets_at <= now:
        return None
    if used >= 100:
        return 10
    elapsed = now - (resets_at - window)
    expected = max(0.0, min(100.0, elapsed * 100.0 / window))
    # Half-up rather than `round`'s half-to-even, so every level is one even
    # `PACE_STEP`-wide band instead of alternating wider and narrower ones.
    return max(0, min(9, 4 + int(math.floor((used - expected) / PACE_STEP + 0.5))))


def session_cells(info):
    """A session's facts as three fixed columns: its kind icon, the model (plus
    a running shell count, or the wait itself under a usage limit), and context
    left. Colour says the state once, across the icon and the model -- the
    convention `WRITING_COLORS` already used for the old beside-name mark,
    extended to every session, not just a writing one. `ctx` answers to its own
    number instead, in a blue-to-red gradient (see `context_level`), bold once
    the session is past the hand-off bar -- hue says how much is left, bold says
    you are past the bar, and the two never share a channel. A fact that has
    not arrived yet spins rather than sitting blank -- see `spinner`."""
    if not info:
        return ("", "", "", 0, 0)
    context = info.get("context")
    past_bar = context is not None and context < HANDOFF_CONTEXT_LEFT
    state = info["state"]
    pair, extra = WRITING_COLORS.get(state, WRITING_COLORS["needs"])
    state_attr = curses.color_pair(pair) | extra
    model = info.get("model") or spinner()
    if state in ("limited", "session_limit"):
        # `⚠` replaces the kind icon rather than sitting beside it: while a
        # session cannot run, the limit outranks what the row is normally for.
        # No shell count either wait: a wait that cannot be acted on has
        # nothing a shell count would tell you. The clock, when known, moves
        # into the model cell's suffix slot, which `SHELL_STATES` excluding
        # every limit state leaves free. Shown for both members of the class:
        # `resets_at` is the same five-hour-window fact whether the session
        # auto-resumes there or has to be come back to, so `limited` gets the
        # time it resumes exactly the way `session_limit` gets the time it
        # unblocks -- only the colour and the footer still say which is which.
        clock = reset_clock(info.get("resets_at"))
        icon = "⚠"
        model = model + (" " + clock if clock else "")
    elif state == "handoff":
        # The suffix slot the limit states spell their clock in, free here for
        # the same reason it is free there: `SHELL_STATES` excludes `handoff`,
        # so no shell count competes for it. The kind icon stays rather than
        # being replaced the way `⚠` replaces it under a limit -- the session is
        # still executing, and what is different is that plaude is now waiting
        # on its record.
        icon = KIND_ICONS.get(info.get("kind"), "")
        model = model + " " + handoff_suffix(info.get("handoff_deadline"))
    else:
        icon = KIND_ICONS.get(info.get("kind"), "")
        model = model + shell_suffix(state, sum((info.get("background") or {}).values()))
    if context is None:
        context_attr = state_attr
    else:
        context_attr = curses.color_pair(CONTEXT_PAIRS[context_level(context)])
        if past_bar:
            context_attr |= curses.A_BOLD
    return (icon,
            model,
            "ctx {}%".format(context) if context is not None else spinner(),
            state_attr,
            context_attr)


# The session block is reserved whether or not anything is running, so the widths
# are what each column holds at its widest: the kind glyph alone -- `⚡` is 2
# columns, `✎`/`+`/`⚠` are 1 -- the model plus its shell count (` + ❮99❯`, the
# longest `shell_suffix` can make), and `ctx 100%`.
SESSION_WIDTHS = (2, 19, 8)
# A lead belongs to the column that follows it, not the one before, so dropping
# a column still leaves the survivors correctly spaced. The icon glues to the
# model with no gap; only `ctx` opens one, against the model's own reserve.
SESSION_LEADS = (0, 0, 2)
# The block's own right margin, so it ends short of the screen edge as it
# always has.
SESSION_MARGIN = 2
# The block may not eat more than this share of the terminal; past that, columns are
# dropped -- on width alone, never on what happens to be running. Two fifths keeps all
# three from 83 columns up, which is where a tree of this depth is readable anyway --
# a gain over the old 90, since the icon no longer reserves room for a shell count it
# does not hold any more.
SESSION_BLOCK_SHARE = 0.4
# The icon is `rjust` in its own two columns and the model is `ljust` with no
# lead, which glues them -- `⚡Sonnet 5`, ` ✎Sonnet 5` for a one-column glyph,
# the pad falling on the outside where nothing reads it. `ctx` is `rjust`
# against the block's right edge, as it always has been.
SESSION_ALIGN = (str.rjust, str.ljust, str.rjust)
# Columns drop model first, then ctx, the icon last -- the ranking
# `plaude-session-columns` set when the icon was rightmost and dropping
# left-to-right spelled the same thing as keeping it. Now that the icon leads,
# the ranking has to be named directly instead of falling out of column order.
SESSION_DROP_ORDER = (1, 2, 0)
# What is left after the session block is split between the tree and the status
# column. The tree holds names that nest, so it grows with depth while a status is
# `done · <note>` at any depth -- and an over-long note crawls when the cursor
# rests on it, which an over-long name cannot do.
TREE_SHARE = 0.7


def session_block(widths):
    if not any(widths):
        return 0
    return sum(width + lead for width, lead in zip(widths, SESSION_LEADS)
               if width) + SESSION_MARGIN


def session_layout(width):
    """Fixed column widths, so the tree does not reflow when a session comes or goes.

    This used to measure the rows on screen. That made the block as wide as whatever
    was running, so starting the first session pushed the whole tree left and killing
    the last one pulled it back -- and `ctx 100%` falling to `ctx 9%` moved it again.
    The columns are reserved from `SESSION_WIDTHS` instead, empty when nothing is up.

    A narrow terminal still has to give the space back, so columns drop in
    `SESSION_DROP_ORDER` -- the model first, the kind icon last, because that is
    the one worth keeping. The test is against the terminal width only: the
    layout answers to the size of the window and to nothing else."""
    widths = list(SESSION_WIDTHS)
    for slot in SESSION_DROP_ORDER:
        if session_block(widths) <= int(width * SESSION_BLOCK_SHARE):
            break
        widths[slot] = 0
    return widths, session_block(widths)


# A long note crawls only on the row the cursor is on: ticks to wait first, then
# characters per tick, at the loop's own 300 ms poll.
# Seconds, not draws. This used to count `draw` calls -- one character per call,
# after four calls of stillness -- which made the crawl's speed a function of how
# often the screen happened to be painted: twice as fast on a row carrying
# sessions, because both marquees advanced the one shared counter, and away with
# itself entirely the moment anything redrew in a hurry. A pointer moving over the
# tree under mode 1003 was what made that visible. The numbers are the old ones
# priced at the loop's 300ms idle timeout, so a resting marquee reads as it did.
MARQUEE_HOLD_SECONDS, MARQUEE_STEP_SECONDS = 1.2, 0.3
MARQUEE_GAP = "   --   "


def marquee(text, width, state, key):
    """A status too long for its column, crawling once the cursor rests on it."""
    now = time.time()
    if state.get("key") != key:
        state.clear()
        state.update(key=key, since=now)
    if width <= 0 or len(text) <= width:
        return text[:max(width, 0)]
    waited = now - state["since"] - MARQUEE_HOLD_SECONDS
    step = int(waited / MARQUEE_STEP_SECONDS) if waited > 0 else 0
    run = text + MARQUEE_GAP
    start = step % len(run)
    return (run + run)[start:start + width]


def own_writing(row, states):
    """This row's own session, if it is one that was started to write the plan."""
    info = states.get(row["key"]) if row["kind"] in ("plan", "report") else None
    return info if info and info.get("writing") else None


def row_sessions(row, states, drafting, plans):
    """This row's live sessions, `(name, info)`, own first then child-creation --
    the priority order the marquee, `t` and `x` all follow when a row has both.

    The own session is `states[row["key"]]` for a plan or a `·` record, named
    `plan-<that node's id>`. The child-creation one is whatever `draft_owner`
    says this row owns in `drafting`, which also works for a header or `+` row
    that can own one and nothing else."""
    sessions = []
    if row["kind"] in ("plan", "report"):
        own = states.get(row["key"])
        if own:
            sessions.append((session_name(row["key"]), own))
    owner = draft_owner(row, plans)
    writing = drafting.get(owner) if owner else None
    if writing:
        sessions.append((writing["name"], writing))
    return sessions


def attach_row(stdscr, row, states, drafting, plans):
    """Put the terminal on this row's session -- `t`'s whole body, shared with
    `<Right>` so the two cannot drift apart. `(redraw, message)`; the message is
    what to say when the row has no session to attach to, which is the only part
    that depends on what kind of row it is."""
    sessions = row_sessions(row, states, drafting, plans)
    if sessions:
        return attach_session(stdscr, sessions[0][0]), ""
    if row.get("report"):
        return False, "no session on this record -- s starts it"
    if row.get("plan"):
        return False, "no session for this plan -- <CR> opens one, s starts it detached"
    return False, "no session here"


def carried_sessions(row, states, drafting, plans):
    """`row_sessions` minus the draft a row only *reaches*, which is what the
    columns draw.

    A project header reaches the root-draft under it -- `<CR>`, `t` and `x` all
    work there, and the help line and footer say so -- but it does not carry it.
    The `+ new root in <project>` slot carries it, and that slot sits at the end
    of the same block, on screen whenever its header is. So columns drawn off
    what a row *reaches* put one session's icon, model and context on two rows at
    once, which reads as two sessions rather than one reachable from two places.
    Reach is a property of the keys; carrying is what a row can show. Only the
    drawing asks this -- every key keeps asking `row_sessions`."""
    if row["kind"] == "header":
        return []
    return row_sessions(row, states, drafting, plans)


def live_sessions(doomed_rows, states, drafting, plans):
    """Every session `x` would otherwise orphan by deleting these rows' files --
    each row's own session and any child-creation session it owns, own-first.

    `(name, info)` pairs, not bare names: the confirmation has to say what kind
    of session each one is, not only what tmux calls it.

    Deduplicated by name, because the rows overlap on purpose: `draft_owner`
    maps a `·` record back to the plan it reports on, so that the draft cue
    shows on both rows a hand-off leaves pointing at one plan -- and several
    records of one plan would otherwise name its single child-creation session
    once each, count them all, and kill the same session that many times."""
    sessions, seen = [], set()
    for row in doomed_rows:
        for name, info in row_sessions(row, states, drafting, plans):
            if name not in seen:
                seen.add(name)
                sessions.append((name, info))
    return sessions


def kill_question(live, width=None):
    """The `x` confirmation, naming the kind of every session it would kill.

    It used to read `kill plan-04-logsnr-axis?`, which is ambiguous in the one
    way that matters on a key that also deletes plans: a bare `plan-<id>` reads
    as the plan, so the question looked like it was about the file. The word
    `session` says what is being killed and the kind icon says which of them,
    the same glyph the row's own column is showing while the question is up.

    `ask` draws on one line and cuts what does not fit, so every form has a
    shorter one to fall back to: a confirmation you cannot read to the end is
    worse than one that names less, and the icons alone still say how many of
    what while the rows themselves carry the names."""
    icons = [KIND_ICONS.get(info.get("kind")) for _name, info in live]
    if len(live) == 1:
        icon = (icons[0] + " ") if icons[0] else ""
        question = "kill the {}session {}?".format(icon, live[0][0])
        short = "kill the {}session on this row?".format(icon)
    else:
        question = "kill {} sessions -- {}?".format(len(live), ", ".join(
            " ".join(part for part in (icon, name) if part)
            for (name, _info), icon in zip(live, icons)))
        short = "kill {} sessions here ({})?".format(
            len(live), " ".join(icon or "?" for icon in icons))
    if width and text_width(question + ASK_SUFFIX) > width - 1:
        return short
    return question


def report_stub_rows(reports):
    """A plan's progress reports, wrapped as the row-shaped dicts
    `row_sessions`/`live_sessions` expect -- built independently at two call
    sites (`hint_line`, and the `x` key's plan branch below) for the same
    purpose, so pulled out to the one place instead."""
    return [{"kind": "report", "key": r["plan"], "report": r} for r in reports]


def kill_live_sessions(stdscr, live, queue, group_ids):
    """The `x` key's kill half, shared by a report row and a plan row: ask
    once naming every live session in the group, kill each, strand any queue
    entries pointing at one of `group_ids`. Returns the message to show, or
    `None` if the confirmation was declined -- the caller's own delete branch
    is not reached either way, since a live session always outranks it."""
    names = [name for name, _info in live]
    if not ask(stdscr, kill_question(live, stdscr.getmaxyx()[1])):
        return None
    workers = [kill_claude(name) for name in names]
    strand_queue(queue, group_ids)
    save_queue(queue)
    return "killed " + ", ".join(names) + (
        " and background job(s)" if any(workers) else "")


def hint_line():
    """The bottom row's own text: only the pointer to `HELP`. The keys
    themselves live there and the mute label in the tmux status bar. It shares
    its row with the selected plan's path, the cwd item and the quota figures --
    see `bottom_row`."""
    return "? for help"


CWD_MIN = 4   # fewest path columns worth showing once a path is cut


def fit_items(items, left):
    """Labels for `items` (`(prefix, path, suffix)`) when they fit in `left`
    columns, each costing two columns of gap before it; `None` when they cannot.
    Paths give way from the last item backwards. A whole path is cut from the
    left to `…tail`, no shorter than `CWD_MIN` columns; one `short_path` already
    cut (`.../X/Y`) is never cut a second time with another ellipsis -- it can
    only give up its parent, down to `.../Y`."""
    paths = [path for _prefix, path, _suffix in items]
    over = sum(2 + len(p) + len(path) + len(s) for p, path, s in items) - left
    for i in reversed(range(len(paths))):
        if over <= 0:
            break
        path = paths[i]
        if path.startswith(".../"):
            shorter = ".../" + path.rpartition("/")[2]
            if len(shorter) < len(path):
                over -= len(path) - len(shorter)
                paths[i] = shorter
            continue
        spare = len(path) - CWD_MIN
        if spare <= 0:
            continue
        cut = min(spare, over)
        shown = len(path) - cut
        paths[i] = "…" + path[len(path) - (shown - 1):]
        over -= cut
    if over > 0:
        return None
    return [p + path + s for (p, _path, s), path in zip(items, paths)]


def bottom_row(width, quota, now, where=None, path=None):
    """The bottom row as `(x, text, level)` pieces, in this order: `hint_line`,
    the selected plan's path (`path`, already `short_path`ed), the cwd item
    (`where` is `cwd_parts`' `(path, suffix)`), then the quota figures
    right-aligned. `level` is `"hint"`, `"path"` or `"where"` for those, else
    the figure's `pace_level` (`None` when it has no pace).

    Everything fits in `width - 1` columns, never a second line, items two
    columns apart. When it is narrow the paths give way first, the cwd's then
    the plan's, cut from the left to `…tail` down to `CWD_MIN` columns; then
    the budget, a whole figure at a time from the right (a cut `7d 4` would
    read as a different number); then the cwd item, then the plan path,
    altogether. The hint is clipped only once nothing else is left. Pure, so it
    is checkable without curses."""
    room = max(width - 1, 0)
    hint = hint_line()
    pieces = [(0, hint[:room], "hint")] if room else []
    figures = []
    for name, key, window in QUOTA_WINDOWS:
        if quota and key in quota:
            figures.append(("{} {}%".format(name, quota[key]),
                            pace_level(quota[key], quota.get(key + "_resets_at"),
                                       window, now)))

    def usage():
        return len("  ".join(text for text, _ in figures))

    items, levels = [], []
    if path:
        items.append(("", path, ""))
        levels.append("path")
    if where:
        items.append(("cwd: ", where[0], where[1]))
        levels.append("where")
    labels = []
    while items or figures:
        left = room - len(hint) - (usage() + 2 if figures else 0)
        found = fit_items(items, left)
        if found is not None:
            labels = found
            break
        if figures:
            figures.pop()
        else:
            items.pop()
            levels.pop()
    x = len(hint)
    for label, level in zip(labels, levels):
        pieces.append((x + 2, label, level))
        x += 2 + len(label)
    if figures:
        x = room - usage()
        for text, level in figures:
            pieces.append((x, text, level))
            x += len(text) + 2
    return pieces


# Pair number and extra attribute per state -- shared by `session_cells`'s icon
# and model columns and the footer's cue. `handoff` is `busy`'s hue and not
# `needs`'s -- a hand-off in flight is a kind of busy, not a kind of needing you
# -- but bold, because it was byte for byte `busy`'s pair until a live test
# showed the cost: the row said `busy` for fifteen minutes and nothing on screen
# distinguished a session working from one plaude was waiting on. The model
# cell's suffix carries the countdown that says which (see `session_cells`);
# this is only what makes the row worth looking at. `idle` is dimmed rather
# than left in the default foreground: with no word beside it to name the state,
# a plain icon and a yellow one are the only two a glance would tell apart, and
# grey/cyan/yellow is three. `limited` gets the plain foreground `idle` gave up,
# not yellow -- yellow means you can act on it, and a usage-limit wait is the one
# state where you cannot; the model cell's suffix spells the word instead, so
# plain-vs-idle is not asked to carry the distinction alone (see `session_cells`).
WRITING_COLORS = {"idle": (2, curses.A_DIM), "busy": (5, 0),
                  "needs": (4, curses.A_BOLD),
                  "handoff": (5, curses.A_BOLD),
                  "limited": (2, 0),
                  # Dark red, not `needs`'s yellow: a hit session limit is the
                  # one row you want to find from across the tree, and this is
                  # the one limit state you are being asked to do nothing
                  # about until the clock passes -- `limited` keeps the plain
                  # foreground because it resumes on its own. Byte for byte
                  # `expired`'s pair below; the two never share a cell (this is
                  # `session_cells`'s icon column, `expired` the queue's own
                  # footer cue) and `⚠` is common to both, which is what makes
                  # the collision survivable.
                  "session_limit": (3, 0),
                  # A queued prompt's own states -- `queued`/`sending` plain,
                  # the same tier as `busy`/`limited`; the three fates a job
                  # never recovers from on its own get red, `q` being the only
                  # way out of any of them.
                  "queued": (4, 0), "sending": (5, 0),
                  "stranded": (3, curses.A_BOLD), "expired": (3, 0),
                  "failed": (3, curses.A_BOLD)}

# "queued"/"sending" use U+29D7 (a plain hourglass outline), not U+23F3 --
# the latter is emoji-presentation on most terminals (its own fixed colour,
# reads oddly beside everything else here that takes a state colour).
QUEUE_FOOTER_ICONS = {"queued": "⧗", "sending": "⧗",
                      "stranded": "⚠", "expired": "⚠", "failed": "⚠"}


def queue_footer(job):
    """The footer's queued-prompt cue: the conditions (or what happened
    instead) and the head of the prompt -- the one thing about this row
    nothing else on screen says. Pure so the wording is checkable without a
    curses screen.
    Returns `(text, cue)`; `cue` indexes `WRITING_COLORS`."""
    head = describe_action(current_step(job)["do"])
    state = job["state"]
    if state == "queued":
        label = "send now" if job.get("forced") else describe_conditions(job)
    elif state == "sending":
        label = "sending"
    elif state == "stranded":
        label = "stranded -- its session is gone"
    elif state == "expired":
        label = "expired -- " + describe_conditions(job) + " never came true"
    else:
        label = "failed to send"
    return "{} {} -> {}".format(QUEUE_FOOTER_ICONS[state], label, head), state


def session_text(info):
    """One session's icon/model/context cells, run together for the two-sessions
    marquee -- the fixed columns hold them apart only while one alone has to fit.
    The icon glues to the model with no space, matching the columns beside it."""
    icon, model, context = session_cells(info)[:3]
    return icon + " ".join(part for part in (model, context) if part)


def draw_session_columns(stdscr, line, width, block, widths, sessions,
                         is_selected, scroll, key, has_queue=False):
    """This row's session block: its own three columns when it carries one
    session, or both sessions cycled through the note/status marquee when it
    carries two -- and only on the selected row, matching that marquee's own
    scope. A row with none draws nothing; the columns stay reserved but blank.

    `has_queue` prefixes `QUEUE_MARK` onto the model cell (or the marqueed
    text, for two sessions) -- a queued job is about this session, so it
    reads beside the session's own facts rather than the row's name."""
    if not sessions or block <= 0:
        return
    column = width - block
    if len(sessions) == 1:
        icon, model, context, state_attr, context_attr = session_cells(sessions[0])
        if has_queue:
            model = QUEUE_MARK + model
        # The icon and the model carry the state colour -- the block still says
        # its state once, across two cells. `ctx` answers to its own number
        # instead, in the gradient `session_cells` already worked out.
        cells, attrs = (icon, model, context), (state_attr, state_attr, context_attr)
        for slot, (cell, cell_width, lead) in enumerate(zip(cells, widths, SESSION_LEADS)):
            column += lead
            if cell_width and cell and column + cell_width < width:
                text, used = fit_width(cell, cell_width)
                pad = " " * (cell_width - used)
                text = pad + text if SESSION_ALIGN[slot] is str.rjust else text + pad
                stdscr.addnstr(line, column, text, len(text), attrs[slot])
            column += cell_width
        return
    # Two at once: run both sessions' cells together and marquee the whole block,
    # own session first -- the same priority `t` and `x` use. One colour for the
    # crawl, same as the note/status marquee's, taken from the higher-priority one.
    text = MARQUEE_GAP.join(session_text(session) for session in sessions)
    if has_queue:
        text = QUEUE_MARK + text
    color = session_cells(sessions[0])[3]
    if is_selected:
        text = marquee(text, block, scroll, key)
    stdscr.addnstr(line, column, text, block, color)


def footer_for(message, rows, selected, states, drafting, plans, progress, queue,
               default_cwd=None):
    """The footer line's text and attribute, `""` when there is nothing to say.
    A key just pressed still wins (`message`); below that, the cue for the
    selected row, because it is the one thing here you cannot see anywhere
    else -- writing > own > handing off > limited > queued job. The plain path
    is not one of them: it lives on the bottom row (`bottom_row`), so with no
    message and no cue `draw` gives this line back to the tree. No curses
    calls, so `draw` just paints whatever this returns.

    A hand-off outranks a limit because it subsumes one: the poll writes
    `handoff` over whatever state the session was in, so a session handed off
    while waiting out a usage limit reads as handing off here and `limited` is
    already `None` by the time that branch is asked."""
    footer, attr = message, curses.A_DIM
    if footer or not (0 <= selected < len(rows)):
        return footer, attr
    writing = drafting.get(draft_owner(rows[selected], plans))
    own = own_writing(rows[selected], states)
    current = rows[selected]["plan"] or rows[selected]["report"]
    node_job = next((job for job in queue
                     if current and job["node"] == current["plan"]), None)
    own_info = (states.get(rows[selected]["key"])
               if rows[selected]["kind"] in ("plan", "report") else None)
    limited = own_info if own_info and own_info["state"] in (
        "limited", "session_limit") else None
    handing_off = own_info if own_info and own_info["state"] == "handoff" else None
    cue = None
    if writing:
        # `a` on a header or a `+` slot declines and points at <CR>, so the cue
        # has to name the key that row actually attaches through.
        back = "a" if rows[selected]["kind"] in ("plan", "report") else "⏎"
        footer = "a session is writing {} -- {} attaches".format(
            writing["label"], back)
        cue = writing["state"]
    elif own:
        # The columns beside it already say a session is here; what they cannot
        # say is that it was opened on the plan itself rather than on its work.
        footer = "{} this session is editing the plan -- ⏎ attaches".format(
            WRITING_MARK)
        cue = own["state"]
    elif handing_off:
        # The model cell already carries the clock; what it cannot say in seven
        # columns is what the clock is counting towards, which is the whole
        # difference between this row and a busy one.
        deadline = handing_off.get("handoff_deadline")
        if deadline is None:
            footer = "⇥ handing off -- waiting for its record"
        elif deadline > time.time():
            footer = ("⇥ handing off -- waiting for its record, gives up in "
                      + handoff_left(deadline))
        else:
            # Past the deadline only a poll that finds the session idle can act
            # on it, so this, not "gave up", is what is true meanwhile.
            footer = ("⇥ handing off -- overdue by {}, gives up once the session "
                      "is idle".format(handoff_left(deadline).lstrip("+")))
        cue = handing_off["state"]
    elif limited:
        # The two members of the class stop looking alike here: same glyph
        # on the row, same clock when one is known, but only one of them
        # needs you to come back and do anything about it.
        clock = reset_clock(limited.get("resets_at"))
        if limited["state"] == "limited":
            footer = ("⚠ waiting out a usage limit -- resumes {}".format(clock)
                      if clock else "⚠ waiting out a usage limit -- it resumes on its own")
        else:
            footer = ("⚠ waiting out a session limit -- resets {}".format(clock)
                      if clock else "⚠ waiting out a session limit")
        cue = limited["state"]
    elif node_job:
        # It is the one thing about this row nothing else on screen says.
        footer, cue = queue_footer(node_job)
    if cue:
        pair, extra = WRITING_COLORS.get(cue, WRITING_COLORS["needs"])
        attr = curses.color_pair(pair) | extra
    return footer, attr


STYLE_ATTRS = {"wake": curses.A_BOLD, "quiet": curses.A_DIM, "dim": curses.A_DIM,
               "bad": None, "failed": None, "running": curses.A_BOLD,
               "done": curses.A_DIM, "inferred": curses.A_DIM}


def pane_sessions(rows):
    """`{row key: sessionId}` for the tree's rows that have a live plaude session
    (decision T4): Claude's own record, keyed by tmux session name through
    `session_records`, names the session id. Nothing else is read."""
    _, by_tmux = session_records()
    sessions = {}
    for row in rows:
        if row["kind"] in ("plan", "report"):
            session_id = (by_tmux.get(session_name(row["key"])) or {}).get("sessionId")
            if session_id:
                sessions[row["key"]] = session_id
    return sessions


def draw_pane(stdscr, pane, height, width):
    """The events pane: `watch_header` on line 0, then the rows, newest at the
    bottom. `pane` is `(header, rows, top, cursor)`; `rows` are `(text, style)`.
    `bad` is red (pair 3), the rest bold or dim, so no new pairs."""
    header, rows, top, cursor = pane
    stdscr.addnstr(0, 0, header, width - 1, curses.color_pair(6) | curses.A_BOLD)
    if not rows:
        stdscr.addnstr(1, 0, "no events yet", width - 1, curses.A_DIM)
    for i in range(height - 1):
        index = top + i
        if index >= len(rows):
            break
        text, style = rows[index]
        attr = STYLE_ATTRS.get(style)
        if attr is None:
            attr = curses.color_pair(3)
        if index == cursor:
            attr |= curses.A_REVERSE
        stdscr.addnstr(i + 1, 0, text.ljust(width - 1), width - 1, attr)


def draw(stdscr, rows, selected, states, quota, top, message, plans_dir, scroll,
         drafting=None, plans=None, progress=None, queue=(), marked=(), pane=None,
         default_cwd=None):
    drafting, plans, progress = drafting or {}, plans or {}, progress or {}
    stdscr.erase()
    height, width = stdscr.getmaxyx()
    # The footer line holds only a message or the selected row's cue, and only
    # while there is one; otherwise that line goes back to the tree. The plan's
    # path, the cwd and the quota all live on the one bottom row.
    footer, footer_attr = screen_footer(message, rows, selected, states, drafting,
                                        plans, progress, queue, default_cwd,
                                        pane is not None)
    body = tree_height(height, footer)
    if pane is not None:
        rows = []
    if pane is not None:
        # The events pane replaces the tree for this pass; the footer and the
        # bottom row are shared, and with no tree rows the footer is just
        # `message`.
        draw_pane(stdscr, pane, body, width)
    elif not rows:
        for i, line in enumerate(("no plans in " + plans_dir,
                                  "",
                                  "a writes one -- a root plan starts a project.",
                                  "a plan is a .md file whose frontmatter declares",
                                  "`plan:` and `project:`; omit `parent:` for a root.")):
            if i < body:
                stdscr.addnstr(i, 0, line, width - 1, curses.A_DIM)
    widths, block = session_layout(width)
    room = width - block - 1
    tree_width = max(int(room * TREE_SHARE), 10)
    queued_nodes = {job["node"] for job in queue}
    for i in range(body):
        index = top + i
        if index >= len(rows):
            break
        row = rows[index]
        attr = curses.A_REVERSE if index == selected else 0
        sessions = [info for _name, info in carried_sessions(row, states, drafting, plans)]
        if row["kind"] == "header":
            stdscr.addnstr(i, 0, row["text"], width - 1,
                           curses.color_pair(6) | curses.A_BOLD | attr)
        else:
            plan = row["plan"]
            if plan is None:
                color = curses.A_DIM
            else:
                pair, bold = STATUS_COLORS.get(plan.get("status", ""), UNKNOWN_COLOR)
                color = curses.color_pair(pair) | (curses.A_BOLD if bold else 0)
            stdscr.addnstr(i, 0, row["text"][:tree_width].ljust(tree_width), width - 1, color | attr)
            if tree_width + 2 < room:
                space = room - tree_width - 2
                head, sep, tail = row["status"].partition(STATUS_SEPARATOR)
                lead = head + sep
                if index == selected and sep and len(row["status"]) > space > len(lead):
                    stdscr.addnstr(i, tree_width + 2, lead, space, color)
                    rest = space - len(lead)
                    stdscr.addnstr(i, tree_width + 2 + len(lead),
                                   marquee(tail, rest, scroll, row["key"]), rest, color)
                else:
                    stdscr.addnstr(i, tree_width + 2, row["status"], space, color)
        draw_session_columns(stdscr, i, width, block, widths, sessions,
                             index == selected, scroll, row["key"],
                             has_queue=row["key"] in queued_nodes)
    if footer:
        stdscr.addnstr(height - 2, 0, footer[: width - 1], width - 1, footer_attr)
    where = path = None
    if 0 <= selected < len(rows) and (rows[selected]["plan"] or rows[selected]["report"]):
        current = rows[selected]["plan"] or rows[selected]["report"]
        path = short_path(current["path"])
        owner = owning_plan(plans, rows[selected]["plan"], current)
        where = cwd_parts(owner, shared_cwd(plans, owner))
    elif default_cwd:
        where = short_path(default_cwd), " (launch dir)"
    for x, text, level in bottom_row(width, quota, time.time(), where, path):
        # Each figure is its own `addnstr` so each can wear its own pace
        # colour (see `pace_level`); one without a pace, and the hint, stay dim.
        attr = (curses.A_DIM if level in (None, "hint", "path", "where")
                else curses.color_pair(CONTEXT_PAIRS[level]))
        stdscr.addnstr(height - 1, x, text, len(text), attr)
    for y, start, end in marked:
        try:
            stdscr.chgat(y, start, end - start, curses.A_REVERSE)
        except curses.error:
            pass
    stdscr.refresh()


def move_selection(rows, selected, step):
    """One row along, wrapping at both ends.

    The three popup pickers -- the model list, the condition rows, the queued
    jobs -- have always wrapped, with a plain `% len(...)` on each of their own
    `KEY_UP`/`KEY_DOWN`. The tree was the one list that stopped dead instead, so
    this is the outlier joining them rather than a behaviour being invented.

    `KEY_HOME` and `KEY_END` are spelled as a step from just outside the list, and
    still land where they did: `(-1 + 1) % n` is 0, and `(n - 1) % n` is n - 1.
    An empty tree has no row to move to and keeps `selected` untouched, which is
    also what saves the modulo from a zero divisor."""
    if not rows:
        return selected
    return (selected + step) % len(rows)


def tree_height(screen_height, footer):
    """How many screen lines the tree (or the events pane) gets: all but the
    bottom row, and all but the footer line too while `footer` has something to
    say. `draw`, the main loop's scrolling and `mouse_row` all ask this, so what
    is painted, what scrolls into view and what a click lands on agree."""
    return max(screen_height - (2 if footer else 1), 0)


def keep_in_view(top, selected, height):
    """The tree's first shown row, moved only as far as it takes for `selected`
    to sit inside a `height`-line tree (`tree_height`)."""
    top = min(top, selected)
    return max(top, selected - height + 1, 0)


def screen_footer(message, rows, selected, states, drafting, plans, progress,
                  queue, default_cwd, pane):
    """`footer_for` as `draw` asks it: with the events pane up there are no tree
    rows, so only `message` can fill the line."""
    return footer_for(message, [] if pane else rows, selected, states,
                      drafting or {}, plans or {}, progress or {}, queue,
                      default_cwd)


def mouse_row(rows, top, height, y):
    """The row a click landed on, or None if it landed on nothing.

    `draw` puts `rows[top + i]` on screen line `i` for `i` below `height` --
    `tree_height`, so the footer line, when there is one, and the bottom row
    are past it. So the click's own `y` is the
    whole of the arithmetic -- no measuring of text, no guessing from what is
    drawn there. A click past the last row, or on the footer, selects nothing
    rather than the nearest thing.

    `getmouse` raises when the queue has been drained already, which happens when
    a mask is narrowed or an event arrives torn; there is nothing to select then.

    Which events are worth asking about is the caller's: any-event tracking sends
    one report per cell the pointer crosses, and only a button-1 press is a
    selection."""
    index = top + y
    return index if 0 <= y < height and index < len(rows) else None


def drag_spans(anchor, head, height, width):
    """The cells a drag from `anchor` to `head` covers, as `(y, start, end)` per
    screen line with `end` exclusive -- in reading order, the way a terminal's own
    selection runs: the first line from where the drag began to the right edge,
    the lines between whole, the last up to and including the cell let go on."""
    (ax, ay), (hx, hy) = sorted(((min(x, width - 1), min(y, height - 1))
                                 for x, y in (anchor, head)),
                                key=lambda cell: (cell[1], cell[0]))
    return [(y, ax if y == ay else 0, hx + 1 if y == hy else width)
            for y in range(ay, hy + 1)]


def cells(line, start, end):
    """The characters of `line` in columns `start` up to `end`, wide glyphs
    counted as the two columns they are drawn in."""
    kept, column = [], 0
    for ch in line:
        if start <= column < end:
            kept.append(ch)
        column += text_width(ch)
    return "".join(kept)


def drag_text(spans):
    """What the spans cover, read back off this pane rather than off curses:
    `instr` returns bytes a cell at a time and cannot give back `●` or `├`, and
    the pane is what was actually on screen when the drag ended."""
    pane = os.environ.get("TMUX_PANE")
    if not pane or not spans:
        return ""
    status, text = tmux("capture-pane", "-p", "-t", pane,
                        "-S", str(spans[0][0]), "-E", str(spans[-1][0]),
                        ambient=True)
    if status:
        return ""
    lines = text.split("\n")
    return "\n".join(cells(lines[i] if i < len(lines) else "", start, end).rstrip()
                     for i, (_y, start, end) in enumerate(spans))


def copy_to_clipboard(text):
    """Put `text` on the clipboard of the terminal this is drawn in, with OSC 52 --
    what the claude sessions beside this tree do with a drag, and the only way
    that reaches a terminal on another machine. Inside tmux it is wrapped in a
    passthrough DCS, because tmux's `set-clipboard` is `external` here and a bare
    OSC 52 from a pane would stop at tmux."""
    sequence = "\033]52;c;{}\a".format(
        base64.b64encode(text.encode("utf-8")).decode("ascii"))
    if os.environ.get("TMUX"):
        sequence = "\033Ptmux;{}\033\\".format(sequence.replace("\033", "\033\033"))
    try:
        sys.stdout.write(sequence)
        sys.stdout.flush()
    except (IOError, ValueError):
        return False
    return True


# How close two presses on one row have to be to read as a double-click. Timed
# here rather than left to ncurses: asking for `BUTTON1_DOUBLE_CLICKED` puts
# ncurses into click synthesis, and measured under this build that never once
# reported a double-click *and* turned a plain press into `BUTTON1_RELEASED`,
# which is the single click that already works. Half a second is slower than a
# desktop's default so a deliberate double is not missed over a slow link, and a
# second click that late on the same row is not a gesture anyone means as two.
DOUBLE_CLICK_SECONDS = 0.5


def click_key(index, rows, last_click, states, drafting, plans):
    """A click's synthetic keystroke, and the click to remember.

    A single click only moves the cursor, so it has no key. A second click on the
    same row inside `DOUBLE_CLICK_SECONDS` is `t` when that row carries a session
    and `s` when it does not -- which is not a third behaviour but the two that
    are already bound, reached through the same handlers so they cannot drift.
    `row_sessions` is the test because it is the one `attach_row` itself uses, so
    "double-click attaches" is true of exactly the rows where `t` would.

    Returning the key instead of acting means the cursor has already moved to the
    clicked row by the time the handler reads `rows[selected]`, so a double-click
    acts on what was clicked and never on what was selected before."""
    now = time.time()
    was, when = last_click
    if was != index or now - when > DOUBLE_CLICK_SECONDS:
        return -1, (index, now)
    running = row_sessions(rows[index], states, drafting, plans)
    # The pair is cleared, not carried: a third click is a fresh first one, so a
    # slow flurry cannot fire the action once per press.
    return (ord("t") if running else ord("s")), (None, 0.0)


def trash(plan, plans_dir):
    destination = os.path.join(plans_dir, TRASH_DIR)
    os.makedirs(destination, exist_ok=True)
    target = os.path.join(destination, "{}-{}".format(int(time.time()), plan["file"]))
    with planlock.writable(plan["path"]):
        os.rename(plan["path"], target)
    return target


def untrash(entries):
    """Puts one delete back, skipping any name something has since taken."""
    restored, blocked = 0, 0
    for target, original in entries:
        if os.path.exists(original) or not os.path.exists(target):
            blocked += 1
            continue
        with planlock.writable(original):
            os.rename(target, original)
        restored += 1
    return restored, blocked


def held_by_session(node):
    """A session read the file when it started, so an edit under it reaches nobody."""
    return "{} is running on it -- x kills it, c hands it off".format(
        session_name(node["plan"]))


# Claude Code mods plaude ships (`mods/<name>`, each a plugin folder), loaded into
# every session started here by `--plugin-dir`. A mod written in a session lives in
# that session's own `~/.claude/dev-mods/<session id>/` and loads there alone -- a
# new session has a new id, so it never sees it. `--plugin-dir` names the folder in
# this checkout instead: it loads in each session plaude starts, from wherever the
# tools live, and a `git pull` here updates it. An interactive session watches the
# folder and hot-reloads it on a save.
MODS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mods")
MODS = ("footer-gap", "thread-chat")


def mod_flags(mods_dir=None):
    """`--plugin-dir <folder>` for each shipped mod whose folder holds a manifest;
    a mod missing from this checkout is left out rather than failing the launch."""
    base = mods_dir or MODS_DIR
    argv = []
    for name in MODS:
        folder = os.path.join(base, name)
        if os.path.isfile(os.path.join(folder, ".claude-plugin", "plugin.json")):
            argv += ["--plugin-dir", folder]
    return argv


def claude_base(model, flags=()):
    argv = ["claude", "--permission-mode", PERMISSION_MODE] + mod_flags() + list(flags)
    return argv + ["--model", model] if model else argv


def seed_text(plan, seed, **fields):
    """Defaults from the node, which `fields` may override -- a session hosted on a
    record is named by the record but told to read the plan, so `path=` is a field."""
    values = {"path": plan["path"], "plan": plan["plan"],
              "project": plan.get("project") or "",
              "dir": os.path.dirname(plan["path"])}
    values.update(fields)
    return seed.format(**values)


def workflow_seed(plan, plans, plans_dir=None):
    """`(seed, fields)` for a plaude session on `plan`: the workflow seed when the
    node names a `workflow:`, else the plain one. N is `plantree.runnable_children`,
    the rule `plans check` uses. `plansDir` is the tree this process reads `plan`
    from (`plans_dir`, else the one this process is pointed at): the launching
    session's own PLANS_DIR may be another tree, and the workflow's agents would
    read and record there."""
    name = plan.get("workflow")
    if not name:
        root = not plan.get("parent") and "progress_for" not in plan
        return (SEED_ORCHESTRATOR if root else SEED_SESSION), {}
    steps = len(plantree.runnable_children(plans, plan["plan"]))
    max_agents = 4 * steps + 2
    tree = os.path.abspath(plans_dir or _PLANS_DIR)
    args = json.dumps({"parent": plan["plan"], "maxAgents": max_agents,
                       "plansDir": tree})
    return SEED_SESSION_WORKFLOW, {"workflow": name, "steps": steps,
                                   "max_agents": max_agents, "args": args}


def session_label(name):
    """The display name a claude is given: its tmux session without the reserved
    prefix, so `tmux ls`, plaude's rows and Claude Code's own start page all call
    one session by the same thing.

    `-n` is what puts a plaude session in `claude --resume` and on the start page
    under a name instead of a bare uuid, which is the only route back into it if
    plaude itself is not running -- so every session started here gets one, and
    no two sessions get the same one."""
    return name[len(SESSION_PREFIX):] if name.startswith(SESSION_PREFIX) else name


def claude_argv(plan, seed, model, flags=(), **fields):
    return claude_base(model, flags) + [
        "-n", session_label(session_name(plan["plan"])),
        seed_text(plan, seed, **fields),
    ]


def seed_dir(plans_dir, project, parent):
    """Where the plan a new-plan seed asks for should be written.

    One rule -- a plan file lives in its project's directory -- read off three
    ways. A child goes beside the plan it decomposes, which settles it without
    having to know what that project's directory is called. A new root goes in
    its project's. A new project goes beside the *other* projects: the tree
    itself when that is the plans directory, and its parent when the tree is one
    project's directory, so `+ new project` from inside an instance makes a
    project the default tree can still see rather than one buried a level too
    deep for its one-level walk."""
    if parent:
        return os.path.dirname(parent["path"])
    if project:
        return plantree.project_dir(plans_dir, project)
    root = os.path.abspath(plantree.PLANS_DIR)
    here = os.path.abspath(plans_dir)
    return root if os.path.dirname(here) == root else here


def claude_new_argv(seed, model, plans_dir, project=None, parent=None):
    """No plan to name or read yet -- the session's job is to produce one.

    Named for where the plan will go, exactly as its tmux session is: every one
    of these used to be `-n new-plan`, so a start page holding several showed one
    name that many times and none of them said which parent, which project, or
    which was which. `new_plan_session_name` is already that answer."""
    return claude_base(model) + [
        "-n", session_label(new_plan_session_name(project, parent)),
        seed.format(dir=seed_dir(plans_dir, project, parent), project=project,
                    parent=parent["plan"] if parent else None,
                    path=parent["path"] if parent else None),
    ]


def handoff_target(plan_id, plans, progress, seen_plans, seen_reports):
    """Where the restart lands, what it reads, and the record it found.

    A continuation needs no progress file -- the new plan's own opening section is
    the handoff -- so either one ending the wait is correct.

    Returns `(host, subject, report, ambiguous)`. The host names the tmux session
    and owns the row; the subject is what the seed tells the claude to read. When
    only a record landed the record is the host, so the plan's own reserved name
    stays free and <CR> on the plan row still opens a claude on the plan rather
    than on the record. `ambiguous` names the candidates when there is no honest
    way to choose between them, and is empty otherwise.

    Which new plan continues the work is answered by `continues: plan_id` when one
    carries it -- an authored back-reference, already load-bearing in `plans
    check`'s "a continuation is not a sibling" rule -- and only otherwise by the
    looser "landed under me, or beside me" match. The loose match is the one that
    goes wrong: an unrelated plan written elsewhere in the same window shares the
    parent and so matches, and by sorted id it can outrank the real continuation.

    When the preference leaves more than one candidate there is no canonical signal
    left, so this returns no host rather than picking. Waiting is what "nothing has
    landed yet" already does, and a wrong restart costs a turn on the wrong node;
    the candidates ride back so the caller can say what it saw instead of reporting
    the silence it did not find."""
    new_ids = sorted(set(plans) - seen_plans)
    carried = [plans[new] for new in new_ids
               if plans[new].get("continues") == plan_id]
    placed = carried or [plans[new] for new in new_ids
                         if plans[new].get("parent") == plan_id
                         or plans[new].get("parent") == plans[plan_id].get("parent")]
    # Tree order, not file-name order: the two agree only until a record carries
    # `order:`, and the restart must run on the last `·` row actually on screen.
    written = report_files(progress, plan_id) - seen_reports
    fresh = [report for report in reports_of(progress, plan_id)
             if report["file"] in written]
    report = fresh[-1] if fresh else None
    if len(placed) > 1:
        # Not even the record breaks this tie: restarting on it would answer, in
        # the one way still open, the very question just declared unanswerable,
        # and nobody would learn a second candidate existed.
        return None, None, None, [plan["plan"] for plan in placed]
    if placed:
        return placed[0], placed[0], report, []
    if report:
        return report, plans[plan_id], report, []
    return None, None, None, []


# The job states nothing will move off again: whatever put a job here, no
# poll advances it. `q` is what re-targets or drops one.
QUEUE_TERMINAL = ("delivered", "stranded", "expired", "failed")

# Per-poll bookkeeping a step's own conditions read, and the retry count of an
# action in flight -- all of it belongs to the step being worked, so it is
# dropped the moment the next step becomes current rather than being inherited.
STEP_SCRATCH = ("idle_since", "bash_ready", "retried", "placed_seen",
                "placed_ready")


def placed_snapshot(job, plans, progress):
    """The tree as it was when this step became current, by id and filename.

    Taken on the first poll the step is worked and not before: a job can sit
    waiting out a quota for hours, and a snapshot from when it was queued would
    count every unrelated node created in between as this step's own output.
    Ids and filenames rather than positions, so nothing here goes stale when
    the tree is reordered under it."""
    owner = owner_of_id(job["node"], plans, progress)
    plan_id = owner["plan"] if owner else job["node"]
    return {"plan": plan_id, "plans": sorted(plans),
            "reports": sorted(report_files(progress, plan_id))}


def placed_now(job, plans, progress):
    """What has landed under this step's plan since the snapshot, resolved the
    one way `handoff_target` resolves it -- so the condition and the action
    that follows it can never disagree about which node that is."""
    seen = job["placed_seen"]
    return handoff_target(seen["plan"], plans, progress,
                          set(seen["plans"]), set(seen["reports"]))


def track_conditions(job, step, info, quota, now, plans, progress):
    """The per-poll bookkeeping `condition_ready` then reads as a lookup.

    Kept out of the conditions themselves so the judgement stays pure and
    testable by hand: this is the half that watches the clock, shells out and
    reads the tree, `condition_ready` is the half that decides."""
    if info is not None and info["state"] == "idle":
        if job.get("idle_since") is None:
            job["idle_since"] = now
    else:
        job["idle_since"] = None
    bash_cond = next((c for c in step["conditions"] if c["type"] == "bash"), None)
    if bash_cond is not None:
        job["bash_ready"] = run_bash_condition(
            bash_cond["detail"], info, quota, job, now)
    if any(cond["type"] == "placed" for cond in step["conditions"]):
        if job.get("placed_seen") is None:
            job["placed_seen"] = placed_snapshot(job, plans, progress)
        job["placed_ready"] = placed_now(job, plans, progress)[0] is not None


def act_send(job, step, ctx):
    """Type the step's text into the node's session, and confirm it landed.

    Returns `(done, notes)`; `done` says the step is finished and the runner
    may move to the next one. The whole `queued` -> `sending` -> landed
    protocol is this action's own business, including the delivery gate
    (`can_deliver`: an empty prompt box, nothing else mid-hand-off here) -- a
    gate about typing into a session, which is what this action does and not
    what every action must do.

    `sending` is the job state while this action is in flight. It is the only
    action that has an in-flight state today; `restart` completes in the poll
    it starts, so it never sets one.

    Known wrong, and not this function's to fix: `landed` reads a non-empty
    prompt box as proof the text was taken up, so a prompt that was typed and
    never submitted confirms exactly like one that was -- see
    `plaude-prompt-sits-unsent`. A hand-off inherits it at step 0."""
    node, info, now = ctx["node"], ctx["info"], ctx["now"]
    name = session_name(node)
    if job["state"] == "queued":
        pane = capture_pane(window_target(name))
        if not can_deliver(job, info, pane, ctx["queue"]):
            return False, []
        if not send_prompt(name, step["do"]["text"]):
            return False, []
        job["state"], job["since"] = "sending", now
        return False, ["queued prompt sent to " + node]
    landed = info is not None and (
        info["state"] == "busy"
        or not prompt_is_empty(capture_pane(window_target(name))))
    if landed:
        return True, [node + " picked up the queued prompt"]
    if now - job["since"] < QUEUE_DELIVER_GRACE:
        return False, []
    if not job.get("retried"):
        job["retried"], job["since"] = True, now
        send_prompt(name, step["do"]["text"])
        return False, []
    job["state"] = "failed"
    return False, [node + "'s queued prompt failed to land"]


def act_restart(job, step, ctx):
    """Kill the session this job stands on and start one on what it placed.

    Only ever reached with a `placed` condition satisfied, and it resolves the
    target through the same `placed_now` that condition used, so the node it
    restarts on is the node the condition was true about.

    The kill strands every *other* job waiting on this node -- their session is
    about to be gone -- and spares this one, which is the job doing the killing.
    That used to be true only because of the order of two statements."""
    plans, node = ctx["plans"], ctx["node"]
    host, subject, report, _ambiguous = placed_now(job, plans, ctx["progress"])
    if host is None:
        # The condition said otherwise this same poll; nothing to do but wait.
        return False, []
    kill_claude(session_name(node))
    notes = strand_queue(ctx["queue"], (node,), keep=job)
    seed = SEED_FROM_PROGRESS if report else SEED_CARRY_ON
    fields = ({"progress": report["path"], "path": subject["path"]}
              if report else {})
    # Through `start_session`, so the duplicate refusal lives in one place. If
    # it refuses, the record is still on disk and only the restart is lost --
    # clobbering a session the user started would throw away a turn.
    started, problem = start_session(host, seed, step["do"].get("model"),
                                     ctx["default_cwd"], plans, **fields)
    name = session_name(host["plan"])
    notes.append("handed off onto " + name if started else problem)
    return True, notes


# What a step can do, dispatched by `step["do"]["type"]` the same way
# `condition_ready` dispatches what a step can wait for. Both are meant to be
# extended by adding an entry, never by branching on what kind of job this is.
ACTIONS = {"send": act_send, "restart": act_restart}


def restart_step(model):
    """The second half of a hand-off: once something has landed, restart on it.

    `expires` is what `HANDOFF_TIMEOUT` used to mean inside `advance_handoffs`,
    now said as a property of this step rather than of hand-offs. The old grace
    of `HANDOFF_GRACE` has no counterpart and needs none: this step only becomes
    current once the seed has been taken up, which is the thing the grace was
    waiting to find out."""
    return {"conditions": [{"type": "placed", "detail": None}], "match": "all",
            "do": {"type": "restart", "model": model},
            "expires": HANDOFF_TIMEOUT}


def handoff_job(host, owner, model, now):
    """`c`'s whole answer, whatever the session is doing when it is pressed.

    Two steps: ask for the record, then restart on what it placed. There is no
    second shape for a session that is busy or waiting out a limit -- a
    `status` condition already means "once it stops", and on an idle session it
    means "once it has been idle `QUEUE_SETTLE` polls", which is a debounce
    worth having rather than a delay worth avoiding: a turn can pass through
    `idle` for a single tick on its way somewhere else.

    The record is the plan's record whichever session wrote it, so
    `SEED_RECORD` is formatted from the plan and not from the host."""
    return {"node": host["plan"], "step": 0, "state": "queued", "since": now,
            "steps": [one_step([{"type": "status", "detail": None}], "all",
                               seed_text(owner, SEED_RECORD)),
                      restart_step(model)]}


def finish_step(job, now):
    """The current step is done: move to the next one, or finish the job.

    This is the whole of "a job is an ordered list of steps" -- one step is
    the everyday queued prompt and behaves exactly as it did, since there is
    no next step and the job goes straight to `delivered`. A job with a next
    step goes back to `queued` and waits on that step's own conditions, with
    the previous step's scratch dropped so nothing it measured is inherited."""
    if job["step"] + 1 >= len(job["steps"]):
        job["state"] = "delivered"
        return
    job["step"] += 1
    job["state"], job["since"] = "queued", now
    for stale in STEP_SCRATCH:
        job.pop(stale, None)


def advance_queue(queue, states, quota, now, plans, progress, default_cwd):
    """Advance every job by its current step: wait for that step's conditions,
    then run its action, then move to the next step. Mutates `queue` and its
    jobs in place; the caller persists with `save_queue` after.

    One loop, and nothing in it asks what kind of job it is holding: what a
    step waits for is a condition type, what it then does is an action type,
    and a hand-off is two steps where a queued prompt is one.

    A job is looked up by `job["node"]` in `states`, the same dict
    `poll_sessions` built this poll -- `info` is `None` when the node has no
    live session right now."""
    notes = []
    for job in queue:
        if job["state"] in QUEUE_TERMINAL:
            continue
        node = job["node"]
        info = states.get(node)
        step = current_step(job)
        action = ACTIONS.get(step["do"]["type"])
        if action is None:
            # A queue file written by a plaude that knows an action this one
            # does not. Leaving the job alone keeps it for the plaude that
            # does, where dropping it would lose work nothing can recover.
            continue
        if job["state"] == "queued":
            if queue_expired(job, now):
                job["state"] = "expired"
                notes.append("{}'s {} expired -- {} never came true".format(
                    node, action_noun(job), describe_conditions(job)))
                continue
            track_conditions(job, step, info, quota, now, plans, progress)
            if not queue_ready(job, info, quota, now):
                continue
        ctx = {"node": node, "info": info, "now": now, "queue": queue,
               "plans": plans, "progress": progress,
               "default_cwd": default_cwd}
        done, acted = action(job, step, ctx)
        notes.extend(acted)
        if done:
            finish_step(job, now)
    queue[:] = [job for job in queue if job["state"] != "delivered"]
    return notes


def create_plan(stdscr, fallback, plans_dir, project=None, parent=None):
    """A child of the selected plan, or the root a `+` slot says goes there.

    In a session of its own, like every claude plaude starts on a plan: outside
    tmux this one had no bindings either, so `<Left>` never came back and quitting
    it was the only way out. Its seed asks what the plan is for, so this attaches
    rather than starting detached the way `s` does. Returns what to say after."""
    name = new_plan_session_name(project, parent)
    if not session_exists(name):
        if parent:
            question = "write a new plan under {}?".format(parent["plan"])
        elif project:
            question = "write a new root plan in {}?".format(project)
        else:
            question = "write a new root plan, starting a new project?"
        if not ask(stdscr, question):
            return ""
        # The plan's own project decides; a project without a root yet has no folder.
        plans = plantree.load(plans_dir)[0]
        member = parent or next((p for p in plans.values()
                                 if project and p.get("project") == project), None)
        folder = project_folder(plans, member)
        folder = folder if os.path.isdir(folder) else ""
        start = folder or plans_dir
        model, confirmed = choose_model(
            stdscr, fallback, where=(lambda: "starts in: {} ({})".format(
                start, "project folder" if folder else "plans dir"), None))
        if not confirmed:
            return ""
        seed = SEED_NEW_CHILD if parent else (SEED_NEW_ROOT if project else SEED_NEW_PROJECT)
        fence = (plan_fence(parent) if parent else
                 plantree.project_dir(plans_dir, project) if project else None)
        started, problem = new_session(
            name, start, claude_new_argv(seed, model, plans_dir, project, parent),
            fence=fence, memory=memory_dir(folder))
        if not started:
            return problem
    attach_session(stdscr, name)
    # Detach and it keeps running, with no row in the tree pointing at it -- the
    # plan it is writing has no id yet -- so name it while there is a line to say it on.
    return ("{} is still running -- the same key here attaches".format(name)
            if session_exists(name) else "")


def loop(stdscr, args):
    curses.curs_set(0)
    curses.raw()
    curses.use_default_colors()
    # See MOUSE_ON for the modes and why a drag is ours to draw and copy.
    set_mouse(True)
    atexit.register(set_mouse, False)
    for pair, color in ((1, curses.COLOR_GREEN), (2, -1), (3, curses.COLOR_RED),
                        (4, curses.COLOR_YELLOW), (5, curses.COLOR_CYAN),
                        (6, curses.COLOR_CYAN), (7, curses.COLOR_MAGENTA),
                        (8, curses.COLOR_BLUE)):
        curses.init_pair(pair, color, -1)
    # 208 is xterm's 256-colour orange -- there is no such colour among the eight
    # curses names above. Only reachable once `TERM_256_SIBLING` has actually
    # landed a 256-colour terminfo (or the pane already had one); `curses.COLORS`
    # says so without risking `init_pair` on a terminal that would refuse it.
    # `STATUS_COLORS["trial"]` starts as the bold-yellow stand-in and is upgraded
    # here rather than guessed at import time, before any terminal was open to ask.
    if curses.COLORS >= 256:
        curses.init_pair(9, 208, -1)
        STATUS_COLORS["trial"] = (9, False)
    # Same guard, same reason: the eleven-step gradient needs pairs 10-20, and
    # `COLOR_PAIRS` -- 64 under bare `TERM=screen`, measured -- says whether
    # this terminal actually has that many before `init_pair` is asked to
    # hand one out.
    if curses.COLORS >= 256 and curses.COLOR_PAIRS >= CONTEXT_PAIR_BASE + len(CONTEXT_RAMP):
        for step, color in enumerate(CONTEXT_RAMP):
            curses.init_pair(CONTEXT_PAIR_BASE + step, color, -1)
        CONTEXT_PAIRS[:] = [CONTEXT_PAIR_BASE + step for step in range(len(CONTEXT_RAMP))]
    stdscr.timeout(300)
    open_log()
    log("start pid={} TERM={} size={} plans={}".format(
        os.getpid(), os.environ.get("TERM"), stdscr.getmaxyx(), args.plans_dir))

    fallback = default_model()
    default_cwd = os.getcwd()
    collapsed = load_collapsed()
    queue = load_queue()
    undo, scroll, last_click, pressed = [], {}, (None, 0.0), None
    # A drag in progress or just finished: where it began, where the pointer is,
    # and the cells between, drawn reversed until the next press or key.
    anchor, marked = None, []
    selected, top, message = 0, 0, ""
    plans, progress, states, quota, polled = {}, {}, {}, {}, 0.0
    drafting = {}
    rows = []
    reload_now, told = True, False
    # The other projects a band default has to steer clear of, from the plans
    # directory an instance sits in -- read once, since loading every tree is
    # most of a poll's cost; the base tree's own names come with each poll.
    elsewhere = (tree_projects(band_root())
                 if os.path.abspath(band_root()) != os.path.abspath(args.plans_dir) else set())
    bands, painted = {}, None
    # The events pane: `view` is "tree" or "events"; `streams` holds each
    # project's events as read so far (polled every pass whatever the view, so a
    # stream is current when the pane opens); `pane` is the open PaneView.
    view, pane, streams, kinds = "tree", None, {}, {}
    # The newest line number each project's pane has shown, in memory only: a
    # restart counts from the file's end. Set when a stream is first read, on
    # opening the pane, and every pass the pane is up.
    marks = {}
    # A shared tree (plansync) is pulled in the background every TUI_EVERY seconds
    # while plaude runs -- a poll, since nothing tells this host the remote moved.
    synced = 0.0
    sync_tree = (plantree.project_dir(args.plans_dir, args.project) if args.project
                 else args.plans_dir)

    while True:
        now = time.time()
        if now - synced > plansync.TUI_EVERY:
            synced = now
            try:
                if plansync.shared(sync_tree):
                    plansync.spawn(sync_tree)
            except OSError:
                pass
        if reload_now or now - polled > POLL_SECONDS:
            keep = rows[selected]["key"] if rows and 0 <= selected < len(rows) else None
            plans, progress, _ = plantree.load(args.plans_dir)
            # Read every poll, so a colour `b` set in another tree's plaude
            # reaches this server's sessions without a restart here.
            bands = project_bands(elsewhere | {p.get("project") for p in plans.values()}
                                  | {tree_project(args.plans_dir, args.project)})
            if args.project:
                plans = {n: p for n, p in plans.items() if p.get("project") == args.project}
            states, quota, drafting = poll_sessions(plans, progress)
            queue_notes = advance_queue(queue, states, quota, now,
                                        plans, progress, default_cwd)
            # `session_cells` and `footer_for` see only `info`, so the job's own
            # deadline has to ride there for either to show a countdown. Read
            # off the job table, after the runner has moved it, so the number on
            # screen and the step that actually gives up are the same `since`
            # and the same `expires` -- not two readings that can drift apart.
            for plan_id, deadline in handing_off(queue).items():
                if plan_id in states:
                    states[plan_id]["state"] = "handoff"
                    states[plan_id]["handoff_deadline"] = deadline
            if queue_notes:
                message = queue_notes[-1]
            # Cheap and small: written every poll rather than tracked through
            # every mutation path, so a stranding or an expiry is never the
            # one that got missed.
            save_queue(queue)
            polled, reload_now = now, False
            rows = flatten(plans, progress, collapsed, queue,
                           tree_project(args.plans_dir, args.project),
                           not is_instance_tree(args.plans_dir))
            selected = next((i for i, row in enumerate(rows)
                             if row["key"] == keep), None)
            if selected is None:
                selected = move_selection(rows, -1, 1)
            paint_bands(bands, plans, progress)
            kinds = planwatch.kinds(plans)
            watched = (pane.stream.project if pane else
                       row_project(rows[selected] if 0 <= selected < len(rows) else None,
                                   plans) or tree_project(args.plans_dir, args.project))
            if watched:
                if watched not in streams:
                    streams[watched] = planpane.Stream(args.plans_dir, watched)
                stream = streams[watched]
                if pane is not None and pane.stream is stream:
                    was_last = pane.on_last(pane.total())
                    stream.poll()
                    # Runs are read only while the pane is the view, never on the tree.
                    pane.poll_runs(pane_sessions(rows))
                    pane.settle(pane.total(), was_last)
                else:
                    stream.poll()
                marks.setdefault(watched, planpane.last_lineno(stream.lines()))
                if view == "events" and pane.stream is stream:
                    marks[watched] = planpane.last_lineno(stream.lines())

        # A row with no project -- `+ new project` -- leaves the band where it was.
        here = rows[selected] if 0 <= selected < len(rows) else None
        painted = paint_tree_band(
            bands.get(row_project(here, plans) or tree_project(args.plans_dir, args.project)),
            painted)

        footer, _attr = screen_footer(message, rows, selected, states, drafting,
                                      plans, progress, queue, default_cwd,
                                      view == "events")
        height = tree_height(stdscr.getmaxyx()[0], footer)
        top = keep_in_view(top, selected, height)
        pane_args = None
        if view == "events":
            pane_rows = pane.rows(kinds, stdscr.getmaxyx()[1] - 1)
            pane.window(len(pane_rows), height - 1)
            pane_args = (planpane.watch_header(
                args.plans_dir, pane.stream.project, pane.stream.reader.count,
                pane.stream.lines()), pane_rows, pane.top, pane.cursor)
        draw(stdscr, rows, selected, states, quota, top, message, args.plans_dir,
             scroll, drafting, plans, progress, queue, marked, pane_args,
             default_cwd)
        if not told and _START_ID:
            tmux("set-option", "-t", window_target(PLAUDE_SESSION), READY_OPTION, _START_ID)
        told = True

        key = stdscr.getch()
        if key == -1:
            continue
        shown, message = message, ""
        if key != 27:
            log("getch {} name={}".format(key, key_name(key).decode("ascii", "replace")))
        if key == 27:
            sequence = read_escape(stdscr)
            mouse = parse_mouse(sequence)
            if mouse:
                kind, code, x, y = mouse
                if kind == "motion" and code & 3 == 3:
                    # The pointer crossing a cell with no button down: not an
                    # event, and not a reason to wipe what the footer says.
                    message = shown
                    continue
                if kind == "motion" and anchor is not None and not code & 3:
                    # Button 1 held and moving: a drag, drawn as it goes, the
                    # way the claude sessions beside this tree draw theirs.
                    marked = drag_spans(anchor, (x, y), stdscr.getmaxyx()[0],
                                        stdscr.getmaxyx()[1])
                    message = shown
                    continue
                log("mouse {!r}".format(sequence))
                marked = []
                if kind == "wheel":
                    # 64 is up, 65 is down; a notch is a row, and wraps like
                    # every other way of moving.
                    if view == "events":
                        pane.step(len(pane_rows), 1 if code & 1 else -1)
                    else:
                        selected = move_selection(rows, selected, 1 if code & 1 else -1)
                    continue
                if code & 3:
                    # Buttons 2 and 3 are nobody's here.
                    continue
                if kind == "press":
                    # Remembered, not acted on: a press is the first half of a
                    # click *and* of a drag, and only the release can tell which.
                    pressed = (pane.row_at(len(pane_rows), height - 1, y)
                               if view == "events" else mouse_row(rows, top, height, y))
                    anchor = (x, y)
                    continue
                if kind != "release":
                    continue
                landed = (pane.row_at(len(pane_rows), height - 1, y)
                          if view == "events" else mouse_row(rows, top, height, y))
                clicked, pressed = pressed, None
                began, anchor = anchor, None
                if began is not None and began != (x, y):
                    # Let go somewhere else than it began: a drag, and the text
                    # it covered goes to the clipboard. The cells stay reversed
                    # so what was copied is what can be seen.
                    marked = drag_spans(began, (x, y), stdscr.getmaxyx()[0],
                                        stdscr.getmaxyx()[1])
                    text = drag_text(marked)
                    if text and copy_to_clipboard(text):
                        message = "copied {} characters".format(len(text))
                    else:
                        marked, message = [], "nothing copied"
                    log("drag {} -> {} copied {!r}".format(began, (x, y), text))
                    continue
                if clicked is None or landed != clicked:
                    continue
                if view == "events":
                    # A click selects a line; a second click on the same line
                    # inside DOUBLE_CLICK_SECONDS attaches when it is a run or
                    # agent line, and is a second selection on an event line.
                    pane.cursor = clicked
                    was, when = last_click
                    if (was == clicked and time.time() - when <= DOUBLE_CLICK_SECONDS
                            and pane.targets[clicked]):
                        last_click = (None, 0.0)
                        key = ord("t")
                    else:
                        last_click = (clicked, time.time())
                        continue
                key, last_click = click_key(clicked, rows, last_click,
                                            states, drafting, plans)
                log("click row={} -> key={!r}".format(clicked, key))
                selected, message = clicked, ""
                if key == -1:
                    continue
            elif not sequence and view == "events":
                # In the pane a bare <Esc> leaves it; it is not the kill hint.
                view, pane, message = "tree", None, ""
                continue
            elif not sequence:
                # This is PLAUDE_SESSION's only pane (`run` guarantees it), so
                # quitting here would kill the persistent session outright rather
                # than leave a tree to come back to -- tmux's own kill-pane is the
                # right tool for that, not a key plaude reads itself.
                log("escape {!r}".format(sequence))
                message = "to kill plaude: {} x".format(tmux_prefix_label())
                continue
            else:
                log("escape {!r}".format(sequence))
                key = ESCAPE_SEQUENCES.get(sequence)
                if key is None:
                    message = "unhandled: <Esc> {!r}".format(sequence)
                    log(message)
                    continue
        elif key_name(key) == b"kUP5" or key == curses.KEY_SR:
            key = CTRL_UP
        elif key_name(key) == b"kDN5" or key == curses.KEY_SF:
            key = CTRL_DOWN
        # A key is the end of looking at what was copied.
        marked = []
        if view == "events":
            count = len(pane_rows)
            if key in (ord("w"), curses.KEY_LEFT):
                view, pane = "tree", None
            elif key == curses.KEY_DOWN:
                pane.step(count, 1)
            elif key == curses.KEY_UP:
                pane.step(count, -1)
            elif key == curses.KEY_HOME:
                pane.step(count, "home")
            elif key == curses.KEY_END:
                pane.step(count, "end")
            elif key == ord("r"):
                reload_now = True
            elif key == ord("?"):
                show_help(stdscr)
            elif key == ord("u"):
                toggle_mute()  # the tmux status label is the only feedback
            elif key in (10, 13, curses.KEY_ENTER, ord("t")):
                # A run or agent line attaches to the session that owns it, as `t`
                # does on its row; an event line has nothing to attach to.
                owner = (pane.targets[pane.cursor]
                         if pane.cursor is not None and pane.cursor < len(pane.targets)
                         else None)
                if owner:
                    reload_now, message = attach_session(stdscr, session_name(owner)), ""
                else:
                    message = "no session on this line -- <CR> attaches from a run or agent line"
            elif key != curses.KEY_RESIZE:
                message = "events pane: w, <Left> or <Esc> go back"
            continue
        row = rows[selected] if 0 <= selected < len(rows) else None
        plan = row["plan"] if row else None
        report = row["report"] if row else None
        log("  key={!r} selected={} row={}".format(
            key, selected, "{}:{}".format(row["kind"], row["key"]) if row else None))

        def redraw():
            draw(stdscr, rows, selected, states, quota, top, message, args.plans_dir,
                 scroll, drafting, plans, progress, queue, default_cwd=default_cwd)

        if key == ord("?"):
            show_help(stdscr)
        elif key == ord("u"):
            toggle_mute()  # the tmux status label is the only feedback
        elif key == ord("w"):
            watched = (row_project(row, plans)
                       or tree_project(args.plans_dir, args.project))
            if not watched:
                message = "w opens a project's events -- select a row in a project"
            else:
                if watched not in streams:
                    streams[watched] = planpane.Stream(args.plans_dir, watched)
                stream = streams[watched]
                stream.poll()
                # Once per opening, here and never from the poll (decision T3).
                pane = planpane.PaneView(stream)
                pane.poll_runs(pane_sessions(rows))
                pane.settle(pane.total(), True)
                marks[watched] = planpane.last_lineno(stream.lines())
                view, message = "events", pane.message
        elif key == ord("r"):
            reload_now = True
        elif key == curses.KEY_RESIZE:
            # Deliberately *not* `reload_now`. A resize changes the geometry, not
            # the files: `flatten` takes no width, and every width-dependent
            # decision is made inside `draw`, which the foot of this loop reaches
            # on the next pass regardless. Asking for a reload instead put a
            # `plantree.load` of the whole tree plus a `poll_sessions` -- measured
            # at ~156ms together -- between the resize and the first paint, and
            # tmux has already cleared the screen by the time it tells us, so
            # that wait was visible as a blank tree.
            #
            # Which is where the flash on a dying plan session came from: its
            # clients are switched to a tree whose window tmux then resizes to
            # fit them, so the way home went through exactly this path.
            pass
        elif key == curses.KEY_DOWN:
            selected = move_selection(rows, selected, 1)
        elif key == curses.KEY_UP:
            selected = move_selection(rows, selected, -1)
        elif key == curses.KEY_HOME:
            selected = move_selection(rows, -1, 1)
        elif key == curses.KEY_END:
            selected = move_selection(rows, len(rows), -1)
        elif key in (CTRL_UP, CTRL_DOWN) and row:
            step = -1 if key == CTRL_UP else 1
            log("  move step={} kind={} project={!r} parent={!r}".format(
                step, row["kind"], row.get("project"),
                plan.get("parent") if plan else None))
            if plan and plan.get("parent") in plans:
                message = move_sibling(plans, plan, step)
            elif plan:
                message = move_root(plans, plan, step)
            elif row["kind"] == "header":
                message = move_project(plans, row.get("project"), step)
            else:
                message = "nothing to move here"
            reload_now = True
        elif key == curses.KEY_RIGHT:
            # Unfold, or attach -- never descend. Walking to the first child was
            # `<Down>`'s job under another key, and it cost the only arrow that
            # could reasonably mean "go into this one" on a row that has both a
            # session and children. So the fold is answered first, and once the
            # children are already on screen the key means the session.
            if plan and plan["plan"] in collapsed:
                collapsed.discard(plan["plan"])
                save_collapsed(collapsed)
                reload_now = True
            elif row:
                reload_now, message = attach_row(stdscr, row, states, drafting,
                                                 plans)
        elif key == curses.KEY_LEFT:
            if not plan:
                pass
            elif row["has_kids"] and plan["plan"] not in collapsed:
                collapsed.add(plan["plan"])
                save_collapsed(collapsed)
                reload_now = True
            else:
                parent = plan.get("parent")
                for i, other in enumerate(rows):
                    if other["plan"] and other["plan"]["plan"] == parent:
                        selected = i
                        break
        elif key in (ord("a"), 1) or (row and row["kind"] in ("new", "header")
                                      and key in (ord("m"), 10, 13, curses.KEY_ENTER,
                                                  ord("s"), 19)):
            if row and row["kind"] == "header":
                # A project row is not a slot. It names a project that already
                # exists, and every `+ new root in <project>` slot sits at the
                # end of that project's own block, on screen whenever this row
                # is -- so creating from here only ever duplicated the slot, on
                # the one row whose own gesture is moving the project. It still
                # *reaches* a root-drafting session already running under this
                # project -- `draft_owner` puts one on this row, and `t`/`x`
                # already attach to and stop it -- but it starts nothing.
                drafts = row_sessions(row, states, drafting, plans)
                if drafts and key not in (ord("a"), 1):
                    reload_now = attach_session(stdscr, drafts[0][0])
                else:
                    message = "{} writes a root here -- this row only moves the project".format(
                        "+ new root in " + row["project"] if row.get("project")
                        else "+ new project")
            elif row and row["kind"] == "new":
                if key in (ord("a"), 1):
                    message = "<CR> writes the root here -- a writes a child under a plan"
                else:
                    # `s` reaches this too, not just `<CR>`. Starting the session
                    # that writes the root *is* what "start this node's session"
                    # means on a row whose node does not exist yet, and
                    # `new_plan_session_name` is idempotent, so a second press
                    # attaches to the one already writing it -- the same promise
                    # `s` keeps on every other row. Before this, `s` here fell
                    # past every guard to `unhandled key`, on the one row that
                    # was already *drawing* a live session's model and context.
                    message = create_plan(stdscr, fallback, args.plans_dir,
                                          project=row.get("project"))
                    reload_now = True
            else:
                # A progress report stands in for the plan it reports on.
                under = owning_plan(plans, plan, report)
                # With no row to read a project off -- an empty tree, which is
                # what `-n` opens -- the tree's own project is the answer, so the
                # first root lands in it rather than starting a second project
                # beside it.
                message = create_plan(stdscr, fallback, args.plans_dir,
                                      project=None if under else args.project,
                                      parent=under)
                reload_now = True
        elif key in (ord("m"), 10, 13, curses.KEY_ENTER) and (plan or report):
            node = plan or report
            name = session_name(node["plan"])
            if node["plan"] in states or session_exists(name):
                # It already holds the node, and a seed only ever reaches a fresh
                # claude's command line -- typing into a running one is `c`'s job.
                reload_now = attach_session(stdscr, name)
            elif report:
                # Creating here would only re-raise "which seed", and `s` already
                # answers it: the record, then the plan.
                message = "no session on this record -- s starts one"
            elif (problem := ask_folder(stdscr, plans, plan, default_cwd, redraw)):
                message = problem
            else:
                model, confirmed = choose_model(
                    stdscr, fallback, plan,
                    where=session_dir_chooser(
                        stdscr, plan, shared_cwd(plans, plan), redraw))
                if confirmed:
                    seed = SEED_WRITE if plan.get("status") == "draft" else SEED_MODIFY
                    started, problem = start_session(plan, seed, model, default_cwd, plans)
                    if started:
                        attach_session(stdscr, name)
                    else:
                        message = problem
                reload_now = True
        elif key in (ord("n"), 14) and (plan or report):
            node = plan or report
            if node["plan"] in states:
                message = held_by_session(node)
            else:
                with planlock.writable(node["path"]):
                    run_detached(stdscr, EDITOR + [node["path"]])
                reload_now = True
        elif key in (ord("f"), 6) and (plan or report):
            # The only write plaude makes to a plan file itself, and one key of
            # frontmatter at that -- so unlike `n` it is allowed under a running
            # session: a status is the tree's bookkeeping, not that session's
            # context, and marking a plan `redo` while it runs is the point.
            node = plan or report
            status, confirmed = choose_status(stdscr, node.get("status", ""))
            if confirmed and status != node.get("status"):
                try:
                    plantree.set_status(plans, node, status)
                    message = "{} is now {}".format(node["plan"], status)
                except (ValueError, EnvironmentError) as problem:
                    message = "could not set status -- {}".format(problem)
            reload_now = True
        elif key == ord("W") and (plan or report):
            owner = owning_plan(plans, plan, report)
            if owner is None:
                message = "that report's plan is gone"
            else:
                note = session_dir_chooser(
                    stdscr, owner, shared_cwd(plans, owner), redraw)[1]()
                if note:
                    message = note
                    reload_now = True
        elif key in (ord("s"), 19) and (plan or report):
            # The selected node hosts the session, `·` row included; the plan is
            # still needed on a record, but only for what the seed reads and the cwd.
            under = plan or report
            owner = owning_plan(plans, plan, report)
            if owner is None:
                message = "that report's plan is gone"
            else:
                name = session_name(under["plan"])
                if under["plan"] in states:
                    attach_session(stdscr, name)
                elif (problem := ask_folder(stdscr, plans, owner, default_cwd, redraw)):
                    message = problem
                else:
                    model, flags, confirmed = choose_launch(
                        stdscr, fallback, owner,
                        where=session_dir_chooser(
                    stdscr, owner, shared_cwd(plans, owner), redraw))
                    if confirmed:
                        seed, extra = workflow_seed(under, plans, _PLANS_DIR)
                        started, problem = (
                            start_session(under, SEED_FROM_PROGRESS, model,
                                          default_cwd, plans, flags=flags,
                                          progress=report["path"],
                                          path=owner["path"])
                            if report else
                            start_session(under, seed, model, default_cwd, plans,
                                          flags=flags, **extra))
                        message = problem or (
                            "started {} on {}".format(name, report["file"]) if report
                            else "started " + name)
            reload_now = True
        elif key == ord("c") and (plan or report):
            # Accepted on a `·` row too: that is what chains a hand-off, and the
            # record it writes is still `progress_for:` the plan.
            host = plan or report
            owner = owning_plan(plans, plan, report)
            name = session_name(host["plan"])
            if owner is None:
                message = "that report's plan is gone"
            elif host["plan"] not in states:
                message = "no session to hand off -- s starts one"
            elif host["plan"] in handing_off(queue):
                message = "already handing off " + name
            elif (problem := ask_folder(stdscr, plans, owner, default_cwd, redraw)):
                message = problem
            else:
                # One question and one job, whatever the session is doing: the
                # job's own `status` condition is what "when it stops" means,
                # so the wording differs and the machinery does not.
                state = states[host["plan"]]["state"]
                clock = reset_clock(states[host["plan"]].get("resets_at"))
                waiting = " at " + clock if clock else ""
                question = {
                    "busy": name + " is working -- hand off when it stops?",
                    "limited": name + " is waiting out a usage limit -- hand off "
                               "when it resumes" + waiting + "?",
                    "session_limit": name + " is waiting out a session limit -- "
                                     "hand off when it resets" + waiting + "?",
                }.get(state, "hand off {}? it writes its record, then restarts "
                             "on it".format(name))
                if ask(stdscr, question):
                    model, confirmed = choose_model(
                        stdscr, fallback,
                        where=session_dir_chooser(
                    stdscr, owner, shared_cwd(plans, owner), redraw))
                    if confirmed:
                        queue.append(handoff_job(host, owner, model, time.time()))
                        save_queue(queue)
                        message = ("handing off " + name if state == "idle" else
                                   "will hand off " + name + " when it stops")
            reload_now = True
        elif key in (ord("q"), 17) and (plan or report):
            # `c`'s guard, copied in spirit: a queued prompt targets a live
            # session only -- one written for a session that holds a context
            # is meaningless to a fresh claude that holds none.
            host = plan or report
            if host["plan"] not in states:
                message = "no session to queue a prompt for -- s starts one"
            else:
                # The one full redraw everything under `q` composes against --
                # see the note on `redraw` in `text_box` for why this exists:
                # every checkbox/detail/prompt box (and the list itself, when
                # there already is one) repaints the real tree fresh before
                # drawing its own box on top, the same call this file's own
                # main loop already makes on every keypress, rather than each
                # box trying to preserve or patch around whatever came before.
                def redraw():
                    draw(stdscr, rows, selected, states, quota, top, message,
                         args.plans_dir, scroll, drafting, plans, progress, queue,
                         default_cwd=default_cwd)
                if any(job["node"] == host["plan"] for job in queue):
                    message = show_queue_list(stdscr, host, queue, time.time(),
                                              redraw=redraw)
                else:
                    message = compose_queued_prompt(stdscr, host, queue, time.time(),
                                                    redraw=redraw)
            reload_now = True
        elif key in (ord("t"), 20) and row:
            # Own session first, then a child-creation session drafting under this
            # row -- the same priority the marquee and `x` use. `<Right>` on an
            # unfolded row runs the same code.
            reload_now, message = attach_row(stdscr, row, states, drafting, plans)
        elif key in (ord("x"), 24) and report:
            # Context-sensitive: a live session on the row is killed first (its
            # own confirmation), and only once none remain does x delete the file.
            live = live_sessions([row], states, drafting, plans)
            if live:
                result = kill_live_sessions(stdscr, live, queue, (report["plan"],))
                if result:
                    message = result
                    reload_now = True
            elif ask(stdscr, "delete {}?".format(report["file"])):
                original = report["path"]
                undo.append([(trash(report, args.plans_dir), original)])
                strand_queue(queue, (report["plan"],))
                save_queue(queue)
                message = "moved to " + undo[-1][0][0] + " -- z puts it back"
                reload_now = True
        elif key in (ord("x"), 24) and plan:
            kids = [p for p in plans.values() if p.get("parent") == plan["plan"]]
            reports = progress.get(plan["plan"], [])
            report_rows = report_stub_rows(reports)
            group_ids = [plan["plan"]] + [r["plan"] for r in reports]
            # Two scopes, on purpose. The kill takes this row's own sessions and
            # stops there -- a record's session is the record row's business, and
            # nothing about killing a plan's session implies killing the one
            # reading its record. The delete below is the opposite case: it trashes
            # the records' files along with the plan's, so it stays blocked while a
            # session is live on any of them rather than deleting it out from under
            # a running claude.
            live = live_sessions([row], states, drafting, plans)
            held = live_sessions(report_rows, states, drafting, plans)
            if live:
                result = kill_live_sessions(stdscr, live, queue, (plan["plan"],))
                if result:
                    message = result
                    reload_now = True
            elif held:
                message = "deleting takes its record(s) too -- x on {} first".format(
                    ", ".join(name for name, _info in held))
            else:
                question = "delete " + plan["file"]
                if reports:
                    question += " and its {} progress report(s)".format(len(reports))
                if kids:
                    question += " ({} children would lose their parent)".format(len(kids))
                if ask(stdscr, question + "?"):
                    entries = []
                    for doomed in [plan] + reports:
                        original = doomed["path"]
                        entries.append((trash(doomed, args.plans_dir), original))
                    undo.append(entries)
                    strand_queue(queue, group_ids)
                    save_queue(queue)
                    message = "moved to " + entries[0][0]
                    if reports:
                        message = "moved {} files to {}/{}".format(
                            len(entries), args.plans_dir, TRASH_DIR)
                    message += " -- z puts it back"
                    reload_now = True
        elif key in (ord("x"), 24) and row and row["kind"] in ("new", "header"):
            # The kill half of `x`, without the delete half: a slot is not a
            # file. `draft_owner` already puts a root-writing session's block on
            # this row and `t` already attaches to it, so `x` refusing to see it
            # left the one session you could watch here the one you could not
            # stop. No `group_ids` to strand: a plan being written has no id yet,
            # so nothing in the queue can be pointing at it.
            live = live_sessions([row], states, drafting, plans)
            if not live:
                message = "nothing to stop here -- a slot is not a file"
            else:
                result = kill_live_sessions(stdscr, live, queue, ())
                if result:
                    message = result
                    reload_now = True
        elif key == ord("b") and row and row["kind"] == "header" and row.get("project"):
            # Applied here rather than left to the next poll, so the band changes
            # under the finger; the tree's own follows on the next pass.
            project = row["project"]
            bands[project] = next_band(bands.get(project),
                                       {bands[other] for other in bands if other != project})
            save_band(project, bands[project])
            paint_bands(bands, plans, progress)
            message = "{} band: {}".format(project, bands[project])
        elif key == ord("b"):
            message = "b recolours a project's band -- on its project row"
        elif key in (ord("z"), 26):
            if not undo:
                message = "nothing to put back"
            else:
                restored, blocked = untrash(undo.pop())
                message = "put back {} file(s)".format(restored)
                if blocked:
                    message += ", {} could not be -- the name is taken".format(blocked)
                reload_now = True
        else:
            message = "unhandled key {} ({})".format(
                key, key_name(key).decode("ascii", "replace") if isinstance(key, int) else key)
        log("  -> {!r}".format(message))


# tmux falls back to this bare, eight-colour TERM whenever nothing tells it
# otherwise -- `default-terminal` unset -- regardless of what the client actually
# attached with. curses trusts TERM's terminfo entry over the terminal's real
# capability, and won't ask for a colour that entry says is not there. So this
# is checked once, before curses ever looks at TERM: the sibling entry is the
# same eight colours plus the full 256, exists on any system this tool already
# assumes has `screen`, and is a no-op on a TERM that names something else --
# nothing here is downgraded, only a conservative default is upgraded.
TERM_256_SIBLING = {"screen": "screen-256color", "tmux": "tmux-256color"}


def run(plans_dir, project=None):
    """Entry point for `plans tui`, and for `main` below.

    Runs the tree only when this process is already `PLAUDE_SESSION` itself;
    every other call -- a bare terminal, or inside some other tmux session --
    hands off to that one persistent session instead of starting a rival tree."""
    if not os.path.isdir(plans_dir):
        sys.exit("no plans directory: {}".format(plans_dir))
    use_plans_dir(plans_dir)
    refuse_foreign_server()
    if not on_instance_server() or current_tmux_session() != PLAUDE_SESSION:
        hand_off_to_plaude_session(plans_dir, project)
        return
    term = os.environ.get("TERM")
    if term in TERM_256_SIBLING:
        os.environ["TERM"] = TERM_256_SIBLING[term]
    install_tmux_conf(plans_dir)
    install_session_end_hooks()
    curses.wrapper(loop, argparse.Namespace(plans_dir=plans_dir, project=project))


def main():
    return logged(start)


def start():
    global _START_ID
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("-n", "--new", metavar="NAME",
                        help="start a new project: make its tree and open it")
    parser.add_argument("-l", "--list", action="store_true",
                        help="list the projects, with their plan counts and "
                             "live sessions")
    parser.add_argument("-d", "--delete", metavar="NAME",
                        help="delete a project: move its tree to the trash, "
                             "after confirming")
    parser.add_argument("--allow", nargs="+", metavar="ARG",
                        help="PATH PROJECT: let PROJECT's fenced sessions read PATH, "
                             "inside the plans directory; PROJECT alone: show what is "
                             "allowed")
    parser.add_argument("--disallow", nargs=2, metavar=("PATH", "PROJECT"),
                        help="take back what --allow gave")
    parser.add_argument("--log", action="store_true",
                        help="show the last errors and the versions in use, to paste "
                             "in a report")
    parser.add_argument("--start-id", help=argparse.SUPPRESS)
    parser.add_argument("instance", nargs="?",
                        help="the project to open, a directory under the plans "
                             "directory; needed to open one")
    parser.add_argument("--project", help="show only this project's roots")
    parser.add_argument("--plans-dir", default=None)
    parser.add_argument("--key", choices=DETACH_KEYS,
                        help="what the tmux bindings call: decide this key's fate")
    parser.add_argument("--pane", help="with --key: the pane it was pressed in")
    parser.add_argument("--client", help="with --key: the client that pressed it")
    parser.add_argument("--kill-plaude-queue-check", action="store_true",
                        help="exit 0 iff --session is plaude's and its queue is not empty")
    parser.add_argument("--session-ended", action="store_true",
                        help="what the pane-died hook calls: send --session's "
                             "clients back to the tree and kill it")
    parser.add_argument("--session", help="the session --kill-plaude-queue-check "
                                          "is about to kill, or the one "
                                          "--session-ended has lost its claude")
    args = parser.parse_args()
    if args.start_id and re.fullmatch(r"[0-9a-f]{1,32}", args.start_id):
        _START_ID = args.start_id
    explicit = args.plans_dir
    named = (args.instance, args.new, args.project, explicit)
    if args.log:
        if args.list or args.new or args.delete or args.allow or args.disallow \
                or args.instance or args.project:
            parser.error("--log takes only --plans-dir")
        if plantree.fence() is not None:
            trees = [plantree.fenced_or_exit(explicit, None)]
        elif explicit:
            trees = [explicit]
        else:
            trees = [plantree.PLANS_DIR] + list(instance_dirs().values())
        show_log(trees)
        return
    args.plans_dir = explicit or plantree.PLANS_DIR
    if plantree.fence() is not None:
        # A fenced session (PLANS_DIR set) sees its own project only: no listing,
        # making or deleting of trees, and every tree it opens resolved through the
        # one fence check `plans` uses.
        if args.list or args.new or args.delete:
            parser.error("this session is fenced to {} (PLANS_DIR): -l, -n and -d reach "
                         "other projects".format(plantree.fence()))
        if args.allow or args.disallow:
            parser.error("this session is fenced to {} (PLANS_DIR): only the user changes "
                         "what it may read, from a normal terminal".format(plantree.fence()))
        if args.instance:
            if explicit:
                parser.error("give an instance or --plans-dir, not both")
            # not `resolve_instance`: its refusal lists every other tree
            explicit = os.path.join(plantree.PLANS_DIR, args.instance)
            args.instance = None
        args.plans_dir = plantree.fenced_or_exit(explicit, args.project)
    else:
        # unfenced: only the ancestor fence (a tree reaching into a project this
        # process's session is fenced away from) can refuse
        plantree.fenced_or_exit(args.plans_dir, None, default=None)
    if args.allow or args.disallow:
        if (args.allow and args.disallow or args.list or args.new or args.delete
                or args.instance or args.project or args.plans_dir != plantree.PLANS_DIR):
            parser.error("--allow and --disallow take nothing else")
        if args.disallow:
            disallow_path(*args.disallow)
        elif len(args.allow) == 1:
            show_allowed(args.allow[0])
        elif len(args.allow) == 2:
            allow_path(*args.allow)
        else:
            parser.error("--allow takes PATH PROJECT, or PROJECT to list")
        return
    if args.list:
        if args.new or args.delete or args.instance or args.plans_dir != plantree.PLANS_DIR:
            parser.error("-l lists the trees; it takes nothing else")
        list_instances()
        return
    if args.delete:
        if args.new or args.instance or args.plans_dir != plantree.PLANS_DIR:
            parser.error("-d deletes a tree; it takes nothing else")
        delete_instance(args.delete)
        return
    if args.new:
        if args.instance or args.plans_dir != plantree.PLANS_DIR:
            parser.error("-n makes a tree; it takes neither an instance nor --plans-dir")
        args.plans_dir = create_instance(args.new)
        args.project = args.project or args.new
    if not (args.kill_plaude_queue_check or args.session_ended or args.key):
        require_name(*named)
    if args.instance:
        if args.plans_dir != plantree.PLANS_DIR:
            parser.error("give an instance or --plans-dir, not both")
        # Before `use_plans_dir`, so a name that means nothing never gets as far
        # as making a state directory for itself.
        args.plans_dir = resolve_instance(args.instance)
    use_plans_dir(args.plans_dir)
    if args.kill_plaude_queue_check:
        sys.exit(0 if args.session == PLAUDE_SESSION and load_queue() else 1)
    if args.session_ended:
        if not args.session:
            parser.error("--session-ended needs --session")
        open_log()
        session_ended(args.session)
        return
    if args.key:
        if not (args.pane and args.client):
            parser.error("--key needs --pane and --client")
        open_log()
        dispatch_key(args.key, args.pane, args.client)
        return
    if not args.start_id:
        require_folder(args.plans_dir, args.project)
    # A plaude opened from another project's session must not pass that memory on.
    os.environ.pop("PLAUDE_MEMORY_DIR", None)
    run(args.plans_dir, args.project)


if __name__ == "__main__":
    main()

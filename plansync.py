"""A plan tree shared through git: every change is committed and pushed to main, and
everyone pulls.

A tree is *shared* when its directory is the top of a git clone with an `origin`
remote. Nothing else marks it: a tree that is not a clone is untouched by all of
this. The plan-tree repo holds the plan `.md` files; `.plaude/` (queue, folds, log,
events, step-out markers, holds) and `.trash/` are each person's own and git-ignored.

The team's model (plaude-team, decided 2026-10-30): no pull requests for tree
changes. Every write -- the planner's, `plans status` / `plans record`, the TUI's --
is committed and pushed straight away by `sync`, in the background. A push refused
because someone pushed first is a fetch, a rebase and a push again. A rebase that
conflicts is aborted: the local commit stays, `.plaude/sync-conflict` says what
clashed, `plans check` reports it, and a planner resolves it.

When a tree pulls:
  * before each push (the rebase above);
  * when the planner touches a shared tree and the last fetch is older than
    FETCH_EVERY seconds (`pull_if_stale`, from the planner-owns-plans hook);
  * from the TUI every TUI_EVERY seconds while it runs.
GitHub cannot tell a laptop that the remote moved without a server in between, so
the last two are polls, named as such: a fetch at a moment that is an event locally
(a planner about to write) and a slow timer while someone watches the tree.

Sync runs one at a time per tree (`flock` on `.plaude/sync.lock`). A write while a
sync runs leaves `.plaude/sync.again`, and the running sync goes round once more.
"""
import contextlib
import fcntl
import os
import subprocess
import sys
import time

IGNORE = (".plaude/", ".trash/", "*.tmp")
FETCH_EVERY = 60
TUI_EVERY = 120
PUSH_TRIES = 3
TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))


def git(tree, *args, timeout=60):
    try:
        done = subprocess.run(("git", "-C", tree) + args, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as problem:
        return 1, "", str(problem)
    return done.returncode, done.stdout.strip(), done.stderr.strip()


def state(tree, name):
    return os.path.join(tree, ".plaude", name)


def shared(tree):
    """Whether `tree` is the top of a git clone with an `origin` remote."""
    if not tree or not os.path.isdir(os.path.join(tree, ".git")):
        return False
    return git(tree, "remote", "get-url", "origin", timeout=10)[0] == 0


def branch(tree):
    code, out, _ = git(tree, "symbolic-ref", "--short", "HEAD", timeout=10)
    return out if code == 0 and out else "main"


def me(tree):
    """Who this clone commits as: git's `user.name`, else `user.email`, else None."""
    for key in ("user.name", "user.email"):
        code, out, _ = git(tree, "config", key, timeout=10)
        if code == 0 and out:
            return out
    return None


def write_ignore(tree):
    """The tree's `.gitignore` names `.plaude/`, `.trash/` and temp files."""
    import planlock
    path = os.path.join(tree, ".gitignore")
    try:
        with open(path, encoding="utf-8") as handle:
            have = handle.read()
    except OSError:
        have = ""
    lines = have.splitlines()
    missing = [line for line in IGNORE if line not in lines]
    if not missing:
        return False
    lead = "" if not have or have.endswith("\n") else "\n"
    with planlock.writable(path, tree=tree, sync=False):
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(lead + "\n".join(missing) + "\n")
    return True


def message(tree):
    """A commit message from the staged change: which plans, and status moves."""
    code, out, _ = git(tree, "diff", "--cached", "--name-status", timeout=30)
    names = [line.split("\t")[-1] for line in out.splitlines() if line.strip()]
    plans = [name[:-3] for name in names if name.endswith(".md")]
    code, patch, _ = git(tree, "diff", "--cached", "-U0", "--", "*.md", timeout=30)
    moves = []
    current, old = None, None
    for line in patch.splitlines():
        if line.startswith("+++ "):
            current, old = line[6:-3] if line.endswith(".md") else line[6:], None
        elif line.startswith("-status:"):
            old = line.split(":", 1)[1].strip()
        elif line.startswith("+status:") and current:
            new = line.split(":", 1)[1].strip()
            moves.append("{} {}".format(current, "{} -> {}".format(old, new) if old else new))
    head = "plans: " + (", ".join(moves) if moves else ", ".join(plans[:6]) or "tree")
    if not moves and len(plans) > 6:
        head += " and {} more".format(len(plans) - 6)
    return head


def commit_local(tree):
    """Commit whatever changed in the tree; True if a commit was made."""
    git(tree, "add", "-A", timeout=30)
    if git(tree, "diff", "--cached", "--quiet", timeout=30)[0] == 0:
        return False
    return git(tree, "commit", "-q", "-m", message(tree), timeout=30)[0] == 0


def ahead_behind(tree, upstream):
    code, out, _ = git(tree, "rev-list", "--left-right", "--count",
                       "HEAD..." + upstream, timeout=30)
    if code != 0:
        return None, None
    ahead, behind = (int(n) for n in out.split())
    return ahead, behind


def note_conflict(tree, text):
    with open(state(tree, "sync-conflict"), "w", encoding="utf-8") as handle:
        handle.write(text.rstrip("\n") + "\n")


def clear_conflict(tree):
    with contextlib.suppress(OSError):
        os.remove(state(tree, "sync-conflict"))


def stamp_fetch(tree):
    with open(state(tree, "last-fetch"), "w") as handle:
        handle.write(str(time.time()))


def last_fetch(tree):
    try:
        with open(state(tree, "last-fetch")) as handle:
            return float(handle.read().strip() or 0)
    except (OSError, ValueError):
        return 0.0


@contextlib.contextmanager
def one_at_a_time(tree, wait):
    """The tree's sync lock; yields False if it is taken and `wait` is False."""
    os.makedirs(os.path.join(tree, ".plaude"), exist_ok=True)
    handle = open(state(tree, "sync.lock"), "a")
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except OSError:
            yield False
            return
        yield True
    finally:
        handle.close()


def rebasing(tree):
    """Whether a rebase is under way in the clone -- a planner resolving a conflict."""
    return any(os.path.isdir(os.path.join(tree, ".git", name))
               for name in ("rebase-merge", "rebase-apply"))


RESOLVE = ("resolve: git -C {tree} rebase origin/{branch}; edit each conflicted plan to "
           "keep both sides' points; git -C {tree} add -A; GIT_EDITOR=true git -C {tree} "
           "rebase --continue; plans sync")


def sync_once(tree, fetch_timeout=120):
    """Commit, fetch, rebase, push. Returns a one-line outcome."""
    import planlock
    if rebasing(tree):
        return "rebase in progress -- finish it (git rebase --continue), then plans sync"
    upstream_branch = branch(tree)
    upstream = "origin/" + upstream_branch
    with planlock.writable(None, tree=tree, sync=False):
        committed = commit_local(tree)
        for _ in range(PUSH_TRIES):
            code, _, err = git(tree, "fetch", "-q", "origin", timeout=fetch_timeout)
            if code != 0:
                return "fetch failed: " + (err.splitlines() or ["?"])[-1]
            stamp_fetch(tree)
            ahead, behind = ahead_behind(tree, upstream)
            if ahead is None:
                # a fresh remote without the branch yet: push it
                ahead, behind = 1, 0
            if behind:
                code, _, err = git(tree, "rebase", "-q", upstream, timeout=120)
                if code != 0:
                    _, files, _ = git(tree, "diff", "--name-only", "--diff-filter=U")
                    git(tree, "rebase", "--abort", timeout=60)
                    note_conflict(tree, "rebase onto {} conflicts in: {}\n{}".format(
                        upstream, files.replace("\n", ", ") or "?", err))
                    return "conflict: " + (files.replace("\n", ", ") or "?")
            clear_conflict(tree)
            if not ahead:
                return "pulled" if behind else ("in sync" if not committed else "committed")
            code, _, err = git(tree, "push", "-q", "origin", "HEAD:" + upstream_branch,
                               timeout=120)
            if code == 0:
                return "pushed"
        return "push refused {} times: {}".format(PUSH_TRIES, err.splitlines()[-1:] or "")


def sync(tree, wait=True, fetch_timeout=120):
    """`plans sync`: one sync, then another while writes arrived during it."""
    if not shared(tree):
        return "not shared: {} is not a git clone with an origin".format(tree)
    with one_at_a_time(tree, wait) as mine:
        if not mine:
            open(state(tree, "sync.again"), "a").close()
            return "a sync is running; it will go round again"
        outcome = sync_once(tree, fetch_timeout)
        while os.path.exists(state(tree, "sync.again")):
            os.remove(state(tree, "sync.again"))
            outcome = sync_once(tree, fetch_timeout)
        return outcome


def dirty(tree):
    code, out, _ = git(tree, "status", "--porcelain", timeout=30)
    return code == 0 and bool(out)


def spawn(tree):
    """`plans sync` for `tree` in the background, its output in `.plaude/sync.log`."""
    os.makedirs(os.path.join(tree, ".plaude"), exist_ok=True)
    log = open(state(tree, "sync.log"), "a")
    try:
        subprocess.Popen([sys.executable, os.path.join(TOOLS_DIR, "plantree.py"), "sync",
                          "--plans-dir", tree, "--quiet-if-busy"],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         start_new_session=True, close_fds=True)
    finally:
        log.close()


def after_write(tree):
    """A write into `tree` finished: push it, in the background, if it is shared and
    something changed."""
    if shared(tree) and dirty(tree):
        spawn(tree)


def pull_if_stale(tree, every=FETCH_EVERY, fetch_timeout=6):
    """Sync now when the last fetch is older than `every` seconds. The fetch is cut
    short at `fetch_timeout` seconds: the caller is a hook with a deadline."""
    if shared(tree) and time.time() - last_fetch(tree) > every:
        return sync(tree, wait=False, fetch_timeout=fetch_timeout)
    return None


def share(tree, url):
    """Make `tree` a clone of `url`: git init, the ignores, one commit, push to main.
    Refuses a remote that already has commits -- that is a join, not a share."""
    import planlock
    if shared(tree):
        return "already shared with " + git(tree, "remote", "get-url", "origin")[1]
    code, out, err = git(tree, "ls-remote", "--heads", url, timeout=60)
    if code != 0:
        raise ValueError("cannot reach {}: {}".format(url, err))
    if out:
        raise ValueError("{} already has branches: join it into an empty directory "
                         "instead of sharing this tree".format(url))
    with planlock.writable(None, tree=tree, sync=False):
        if not os.path.isdir(os.path.join(tree, ".git")):
            code, _, err = git(tree, "init", "-q", "-b", "main")
            if code != 0:
                raise ValueError("git init failed: " + err)
        write_ignore(tree)
        # The remote is added only after the commit, and removed again if the push
        # fails: `shared()` keys on origin, so a half-done share must not leave it.
        git(tree, "add", "-A")
        code, _, err = git(tree, "commit", "-q", "-m", "plans: the tree, shared")
        # A failed commit leaves no HEAD, and the push would only say "src refspec
        # HEAD does not match any"; nothing to commit in a repo with history is fine.
        if code != 0 and git(tree, "rev-parse", "-q", "--verify", "HEAD")[0] != 0:
            if not me(tree) or "identity" in err:
                raise ValueError("commit failed: git has no user.name/user.email here: set "
                                 "them (git config --global user.name ...; user.email ...) "
                                 "and share again")
            raise ValueError("commit failed: " + err)
        git(tree, "remote", "add", "origin", url)
        code, _, err = git(tree, "push", "-q", "-u", "origin", "HEAD:main", timeout=120)
        if code != 0:
            git(tree, "remote", "remove", "origin")
            raise ValueError("push failed: {} (fix it and share again)".format(err))
    return "shared {} with {}".format(tree, url)


def join(url, tree):
    """Clone the plan-tree repo `url` into `tree`, which must not exist yet."""
    if os.path.exists(tree):
        raise ValueError("{} exists: a join clones into a new directory".format(tree))
    code, _, err = git(os.path.dirname(tree) or ".", "clone", "-q", url, tree, timeout=300)
    if code != 0:
        raise ValueError("clone failed: " + err)
    write_ignore(tree)
    return "joined: {} is a clone of {}".format(tree, url)


def problems(tree):
    """Drift in a shared tree: a conflict a sync could not rebase."""
    try:
        with open(state(tree, "sync-conflict"), encoding="utf-8") as handle:
            first = handle.readline().strip()
    except OSError:
        return []
    return ["shared tree {}: {} -- a planner resolves it. {}".format(
        tree, first, RESOLVE.format(tree=tree, branch=branch(tree)))]

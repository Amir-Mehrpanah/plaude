"""A guarded plan tree is read-only on disk; writers hold it open while they write.

`plans lock` guards a tree: it drops a marker at `<tree>/.plaude/guarded` and takes
the write bits off the tree directory and every regular file at its top level, so
any write into it -- the Edit tool, `cat >`, `sed -i`, a Python script -- fails
with a permission error from the OS. `.plaude/` and `.trash/` keep theirs: they are
plaude's state, not plans.

Writers that may change the tree hold it open around the write:

  * the planner agent, through the `planner-owns-plans` hook (PreToolUse holds,
    PostToolUse / PostToolUseFailure release, keyed by the call's tool_use_id);
  * plaude's own typed writers -- `plans status`, `plans record`, the TUI's
    reorder, trash and editor -- through `writable()`.

A hold is a file in `<tree>/.plaude/unlocked/`, so overlapping writers do not lock
each other out: the tree goes read-only again when the last hold is released. A
hold whose release never ran stays behind; `plans check` reports it and `plans
lock` clears it. Every agent runs as the same Unix user, so an agent that runs
`chmod` itself can still write: this stops every ordinary write, not a deliberate
one.

A tree without the marker is untouched by all of this.
"""
import contextlib
import os
import stat
import time
import uuid

MARK = os.path.join(".plaude", "guarded")
HELD = os.path.join(".plaude", "unlocked")
WRITE_BITS = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
STALE_HOLD = 3600


def guarded(tree):
    return bool(tree) and os.path.exists(os.path.join(tree, MARK))


def tree_of(path):
    """The tree a plan file sits in: plan files live at a tree's top level."""
    return os.path.dirname(os.path.realpath(os.path.expanduser(path)))


def entries(tree):
    """The tree directory and its top-level regular files."""
    out = [tree]
    for name in sorted(os.listdir(tree)):
        full = os.path.join(tree, name)
        if os.path.isfile(full) and not os.path.islink(full):
            out.append(full)
    return out


def set_writable(tree, on):
    for path in entries(tree):
        mode = stat.S_IMODE(os.stat(path).st_mode)
        want = mode | stat.S_IWUSR if on else mode & ~WRITE_BITS
        if want != mode:
            os.chmod(path, want)


def holds(tree):
    try:
        return sorted(os.listdir(os.path.join(tree, HELD)))
    except OSError:
        return []


def hold(tree, key):
    """Open a guarded tree for writing under `key`; False if it is not guarded."""
    if not guarded(tree):
        return False
    held = os.path.join(tree, HELD)
    os.makedirs(held, exist_ok=True)
    open(os.path.join(held, safe(key)), "a").close()
    set_writable(tree, True)
    return True


def release(tree, key):
    """Drop `key`'s hold; the tree goes read-only when no hold is left."""
    if not guarded(tree):
        return
    try:
        os.remove(os.path.join(tree, HELD, safe(key)))
    except OSError:
        pass
    if not holds(tree):
        set_writable(tree, False)


def safe(key):
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in str(key)) or "_"


@contextlib.contextmanager
def writable(path, tree=None, sync=True):
    """Hold `tree` (else the tree `path` sits in) open while the block writes; then,
    unless `sync` is False, push the change if the tree is shared (plansync)."""
    tree = tree or tree_of(path)
    key = "pid-{}-{}".format(os.getpid(), uuid.uuid4().hex[:8])
    held = hold(tree, key)
    try:
        yield
    finally:
        if held:
            release(tree, key)
    if sync:
        import plansync
        plansync.after_write(tree)


def lock(tree):
    """Guard `tree`: marker on, stale holds cleared, write bits off."""
    tree = os.path.realpath(os.path.expanduser(tree))
    os.makedirs(os.path.join(tree, ".plaude"), exist_ok=True)
    open(os.path.join(tree, MARK), "a").close()
    for key in holds(tree):
        os.remove(os.path.join(tree, HELD, key))
    set_writable(tree, False)


def unguard(tree):
    """Take the guard off: marker gone, the owner's write bit back."""
    tree = os.path.realpath(os.path.expanduser(tree))
    try:
        os.remove(os.path.join(tree, MARK))
    except OSError:
        pass
    set_writable(tree, True)


def problems(tree, now=None):
    """Drift in a guarded tree: writable with no hold open, or a hold left behind."""
    if not guarded(tree):
        return []
    now = time.time() if now is None else now
    out = []
    open_holds = holds(tree)
    if not open_holds:
        loose = [p for p in entries(tree) if stat.S_IMODE(os.stat(p).st_mode) & WRITE_BITS]
        if loose:
            out.append("guarded tree {} is writable ({} path(s), first {}) -- run "
                       "`plans lock`".format(tree, len(loose), loose[0]))
    for key in open_holds:
        try:
            age = now - os.path.getmtime(os.path.join(tree, HELD, key))
        except OSError:
            continue
        if age > STALE_HOLD:
            out.append("guarded tree {} has a hold {} left open {} min -- its release "
                       "never ran; `plans lock` clears it".format(tree, key, int(age // 60)))
    return out

"""Which project below <config>/projects/ a session belongs to, for hooks/memory-gate.py.

Claude Code keeps a session's transcript in projects/<slug of the folder it started in>/,
also when the shell or a subagent works elsewhere. Auto-memory goes by the main checkout of
that folder's git repo: its subfolders and worktrees share one memory. So a session owns both
names. A slug does not give its path back; the start folder is looked for among the paths
known of the session, and without it the owner is unknown. PLAUDE_MEMORY_DIR, which plaude
exports with the value of Claude Code's autoMemoryDirectory, comes before all this
(own_projects() in the gate). Nothing here writes a file.
"""
import itertools
import json
import os
import re

import memorylayout


def slug(folder):
    """The name Claude Code gives the folder's project."""
    return re.sub(r"[^a-zA-Z0-9]", "-", folder)


def parents(folder):
    """The full path and the folders above it, nearest first."""
    while folder:
        yield folder
        folder = os.path.dirname(folder) if folder.strip("/") else ""


def checkout(folder):
    """The main checkout of the git repo that holds the folder; the folder without one."""
    for each in parents(folder):
        git = os.path.join(each, ".git")
        if os.path.isdir(git):
            return each
        if os.path.isfile(git):
            link = re.match(r"gitdir: *(.+)", memorylayout.read(git) or "")
            own = os.path.join(each, link[1].strip()) if link else ""
            common = memorylayout.read(os.path.join(own, "commondir")) if own else None
            if not common:                          # a submodule is a repo of its own
                return each
            common = os.path.realpath(os.path.join(own, common.strip()))
            return os.path.dirname(common) if os.path.basename(common) == ".git" else common
    return folder


def recorded_cwd(transcript):
    """The first cwd in the transcript's first lines; "" without one."""
    try:
        with open(transcript, encoding="utf-8", errors="replace") as handle:
            for line in itertools.islice(handle, 50):
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict) and isinstance(entry.get("cwd"), str):
                    return entry["cwd"]
    except OSError:
        pass
    return ""


def owned(name, transcript, cwd):
    """The project names the session owns, whose transcript is in projects/<name>/; None
    when the folder it started in cannot be told."""
    for find in (lambda: os.environ.get("CLAUDE_PROJECT_DIR"), lambda: cwd,
                 lambda: recorded_cwd(transcript)):
        start = find() or ""
        if not start.startswith("/"):
            continue
        for path in (os.path.normpath(start), os.path.realpath(start)):
            for each in parents(path):
                if slug(each) == name:
                    return {name, slug(checkout(each))}
    return None

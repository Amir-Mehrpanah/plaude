"""Repos by name: a shared tree names its code repos, each person maps them locally.

A node's `cwd:` is either a path (`~/x`, `/proj/x`, `$HOME/x`) -- one machine's,
fine in a personal tree -- or a repo name with an optional subdirectory
(`nfl-xai`, `nfl-xai/scripts`). A name is declared once, on a root of the tree:

    repos:
      - nfl-xai git@github.com:org/nfl-xai.git

and each person's own `.plaude/repos.json` (git-ignored with the rest of
`.plaude/`) maps it to their checkout: `{"nfl-xai": "/proj/.../nfl-xai"}`. So a
shared tree commits no one's paths, and a teammate who joins is asked where their
checkout is, or has it cloned from the declared URL.

`plans repo` lists the tree's repos and where each is here; `plans repo NAME PATH`
maps one; `plans repo NAME --clone [DIR]` clones it from its URL and maps it.
"""
import argparse
import json
import os
import subprocess
import sys

MAP = os.path.join(".plaude", "repos.json")
PATH_STARTS = ("~", "/", "$", ".")


def is_path(raw):
    return raw.startswith(PATH_STARTS)


def load_map(tree):
    try:
        with open(os.path.join(tree, MAP), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_map(tree, mapping):
    os.makedirs(os.path.join(tree, ".plaude"), exist_ok=True)
    path = os.path.join(tree, MAP)
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(mapping, handle, indent=1, sort_keys=True)
        handle.write("\n")
    os.replace(path + ".tmp", path)


def resolve(raw, tree):
    """A `cwd:` value as a real path here: a path expanded, a repo name through this
    person's map. None for a name nobody mapped here."""
    raw = (raw or "").strip()
    if not raw:
        return None
    if is_path(raw) or not tree:
        return os.path.realpath(os.path.expanduser(os.path.expandvars(raw)))
    name, _, sub = raw.partition("/")
    base = load_map(tree).get(name)
    if not base:
        return None
    base = os.path.realpath(os.path.expanduser(os.path.expandvars(base)))
    return os.path.join(base, sub) if sub else base


def declared(plans):
    """`{name: url}` from every root's `repos:` lines (`<name> <url>`)."""
    out = {}
    for plan in plans.values():
        if plan.get("parent") or "progress_for" in plan:
            continue
        for line in plan.get("repos") or []:
            words = line.split()
            if words:
                out[words[0]] = words[1] if len(words) > 1 else ""
    return out


def problems(plans, tree, shared):
    """`cwd:` drift: an undeclared or unmapped repo name anywhere; a raw path in a
    shared tree, where a path is one person's and resolves for no one else."""
    names = declared(plans)
    mapping = load_map(tree) if tree else {}
    out = []
    for plan in sorted(plans.values(), key=lambda p: p["plan"]):
        raw = (plan.get("cwd") or "").strip()
        if not raw or "progress_for" in plan:
            continue
        if is_path(raw):
            if shared:
                out.append("  cwd: is one machine's path in a shared tree: {} -> {} -- name "
                           "a repo from the root's repos: instead".format(plan["file"], raw))
            continue
        name = raw.partition("/")[0]
        if name not in names:
            out.append("  cwd: names a repo no root declares: {} -> {} (add `{} <url>` to "
                       "a root's repos:)".format(plan["file"], raw, name))
        elif name not in mapping:
            out.append("  cwd: repo {} has no checkout here: {} -- plans repo {} <path>, or "
                       "plans repo {} --clone".format(name, plan["file"], name, name))
    return out


def clone(tree, name, url, where):
    where = os.path.realpath(os.path.expanduser(where))
    if os.path.exists(where):
        raise ValueError("{} exists: map it with plans repo {} {}".format(where, name, where))
    done = subprocess.run(["git", "clone", "-q", url, where], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True, timeout=600)
    if done.returncode != 0:
        raise ValueError("clone of {} failed: {}".format(url, done.stderr.strip()))
    return where


def set_path(tree, name, path):
    mapping = load_map(tree)
    mapping[name] = os.path.realpath(os.path.expanduser(path))
    save_map(tree, mapping)
    return mapping[name]


def main(argv):
    import plantree
    parser = argparse.ArgumentParser(prog="plans repo",
                                     description="List the tree's repos, or map one to "
                                                 "a checkout here.")
    parser.add_argument("name", nargs="?")
    parser.add_argument("path", nargs="?")
    parser.add_argument("--clone", action="store_true",
                        help="clone NAME from its declared URL (into PATH, default "
                             "the parent of the current directory) and map it")
    parser.add_argument("--plans-dir", default=None)
    parser.add_argument("--project", default=None)
    args = parser.parse_args(argv)
    plans_dir = plantree.fenced_or_exit(args.plans_dir, args.project)
    tree = plantree.project_dir(plans_dir, args.project) if args.project else plans_dir
    plans = plantree.load(tree)[0]
    names = declared(plans)
    mapping = load_map(tree)
    if not args.name:
        if not names:
            print("no root in {} declares repos:".format(tree))
        for name, url in sorted(names.items()):
            print("{}  {}  {}".format(name, url or "(no url)",
                                      mapping.get(name) or "NOT CHECKED OUT HERE"))
        return 0
    if args.name not in names:
        sys.stderr.write("plans repo: no root declares {}; declared: {}\n".format(
            args.name, ", ".join(sorted(names)) or "none"))
        return 2
    try:
        if args.clone:
            where = args.path or os.path.join(os.path.dirname(os.getcwd()), args.name)
            path = clone(tree, args.name, names[args.name], where)
        elif args.path:
            path = args.path
        else:
            print(mapping.get(args.name) or "NOT CHECKED OUT HERE")
            return 0
    except ValueError as problem:
        sys.stderr.write("plans repo: {}\n".format(problem))
        return 2
    print("{} -> {}".format(args.name, set_path(tree, args.name, path)))
    return 0

#!/usr/bin/env python3
"""kw: the user's chat keywords, kept in ~/.claude/keywords.md (or $PLAUDE_KEYWORDS).

    kw.py [list] [--project P] [--all]
                                 the current plaude project's keywords plus the global ones,
                                 one sorted list; --all shows every project under headers
    kw.py show <word>            one keyword (an alias works too) in full, with its ref file's text
    kw.py add <word> [--meaning M] [--alias A ...|--no-alias] [--project P|--global]
              [--ref PATH|--no-ref]
                                 new keyword needs --meaning; on an existing one only the
                                 given fields change (--alias replaces the alias list)
    kw.py remove <word>

The file is plain markdown, one `## <keyword>` section per keyword with `- field: value`
lines, so it reads well by itself. A keyword's `scope` is a plaude project name or
`global`. The current project is found the way plaude's SessionStart briefing finds it:
the session's `PLANS_DIR` fence (~/.claude/plans/demo -> "demo"), else the plan tree whose
root plan's `cwd:` contains the working directory (deepest wins). Writes are atomic (temp file in the same directory,
then os.replace). Standard library only.
"""
import argparse
import datetime
import os
import sys
import tempfile
import textwrap

FIELDS = ("aliases", "scope", "meaning", "ref", "added")
HEADER = ("# Keywords\n\n"
          "Words and phrases defined in chat as shortcuts. Managed by the `/kw` skill\n"
          "(skills/kw/scripts/kw.py); hand edits are fine if each keyword stays a\n"
          "`## <keyword>` section with `- field: value` lines.\n")


def path():
    return os.path.expanduser(os.environ.get("PLAUDE_KEYWORDS") or "~/.claude/keywords.md")


def claude_dir():
    return os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")


def front_matter(file):
    fields = {}
    try:
        with open(file, encoding="utf-8") as handle:
            if handle.readline().strip() != "---":
                return fields
            for line in handle:
                if line.strip() == "---":
                    break
                key, sep, value = line.partition(":")
                if sep:
                    fields[key.strip()] = value.strip()
    except (OSError, UnicodeDecodeError):
        pass
    return fields


def under(here, where):
    return here == where or here.startswith(where.rstrip(os.sep) + os.sep)


def detect_project(cwd=None):
    """The current plaude project's name, or None."""
    plans_root = os.path.join(claude_dir(), "plans")
    fence = os.environ.get("PLANS_DIR")
    if fence:
        tree = os.path.realpath(os.path.expanduser(os.path.expandvars(fence)))
        if os.path.isdir(tree) and tree != os.path.realpath(plans_root):
            return os.path.basename(tree)
    if not os.path.isdir(plans_root):
        return None
    here = os.path.realpath(cwd or os.getcwd())
    best = None
    for name in sorted(os.listdir(plans_root)):
        tree = os.path.join(plans_root, name)
        if name.startswith(".") or not os.path.isdir(tree):
            continue
        for file in sorted(os.listdir(tree)):
            if not file.endswith(".md"):
                continue
            plan = front_matter(os.path.join(tree, file))
            if not plan or plan.get("parent") or "progress_for" in plan or not plan.get("cwd"):
                continue
            where = os.path.realpath(os.path.expanduser(plan["cwd"]))
            if under(here, where) and (best is None or len(where) > best[0]):
                best = (len(where), plan.get("project") or name)
    return best[1] if best else None


def parse(text):
    """Return (header, [entry dicts]) where each entry has 'keyword' and the FIELDS."""
    header, entries, cur = [], [], None
    for line in text.splitlines():
        if line.startswith("## "):
            cur = {"keyword": line[3:].strip()}
            entries.append(cur)
        elif cur is None:
            header.append(line)
        elif line.startswith("- ") and ":" in line:
            key, _, value = line[2:].partition(":")
            key = key.strip().lower()
            if key in FIELDS:
                cur[key] = value.strip()
    return "\n".join(header).rstrip() + "\n", entries


def render(header, entries):
    out = [header.rstrip() + "\n"] if header.strip() else []
    for e in entries:
        out.append(("\n" if out else "") + "## " + e["keyword"] + "\n")
        for key in FIELDS:
            if e.get(key):
                out.append("- %s: %s\n" % (key, e[key]))
    return "".join(out)


def load():
    p = path()
    if not os.path.exists(p):
        return HEADER, []
    with open(p, encoding="utf-8") as handle:
        text = handle.read()
    if not text.strip():
        return HEADER, []
    return parse(text)


def save(header, entries):
    p = path()
    d = os.path.dirname(os.path.abspath(p))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".keywords.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(render(header, entries))
        if os.path.exists(p):
            os.chmod(tmp, os.stat(p).st_mode & 0o777)
        os.replace(tmp, p)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def aliases(e):
    return [a.strip() for a in e.get("aliases", "").split(",") if a.strip()]


def names(e):
    return [e["keyword"].lower()] + [a.lower() for a in aliases(e)]


def find(entries, word):
    word = word.strip().lower()
    for e in entries:
        if word in names(e):
            return e
    return None


LABEL = 7          # width of the longest label, "aliases"
WIDTH = 88         # wrap long values at this column


def block(e, keys, indent, short_ref=False):
    """Labelled field lines for one entry: label column fixed, empty fields left out."""
    lines = []
    lead = " " * indent
    hang = lead + " " * (LABEL + 2)
    for key in keys:
        if key == "aliases":
            value = ", ".join(aliases(e))
        else:
            value = e.get(key, "")
        if key == "ref" and value and short_ref:
            value = os.path.basename(value.rstrip("/")) or value
        if not value:
            continue
        lines.extend(textwrap.wrap(value, WIDTH, initial_indent=lead + key.ljust(LABEL + 2),
                                   subsequent_indent=hang, break_long_words=False,
                                   break_on_hyphens=False) or [lead + key])
    return lines


def entry_lines(e, indent):
    return [" " * indent + e["keyword"]] + block(e, ("aliases", "meaning", "ref"), indent + 2,
                                                  short_ref=True)


def by_keyword(entries):
    return sorted(entries, key=lambda e: e["keyword"].lower())


def cmd_list(args):
    _, entries = load()
    project = None if args.all else (args.project or detect_project())
    out = []
    if project:
        want = project.lower()
        mine = [e for e in entries if (e.get("scope") or "global").lower() in (want, "global")]
        for e in by_keyword(mine):
            if out:
                out.append("")
            out.extend(entry_lines(e, 0))
        if not out:
            print("no keywords yet for %s (%s)" % (project, path()))
            return 0
        print("\n".join(out))
        return 0
    if not args.all:
        print("no plaude project here; showing every project")
    if not entries:
        print("no keywords yet (%s)" % path())
        return 0
    groups = {}
    for e in entries:
        groups.setdefault(e.get("scope") or "global", []).append(e)
    for scope in sorted(groups, key=lambda s: (s != "global", s.lower())):
        if out:
            out.append("")
        out.append(scope)
        for i, e in enumerate(by_keyword(groups[scope])):
            if i:
                out.append("")
            out.extend(entry_lines(e, 2))
    print("\n".join(out))
    return 0


def cmd_show(args):
    _, entries = load()
    e = find(entries, args.word)
    if e is None:
        print("no keyword %r (%s)" % (args.word, path()), file=sys.stderr)
        return 1
    print(e["keyword"])
    print("\n".join(block(e, ("aliases", "scope", "meaning", "ref", "added"), 2)))
    ref = e.get("ref")
    if ref:
        rp = os.path.expanduser(ref)
        if os.path.isfile(rp):
            with open(rp, encoding="utf-8") as handle:
                print("\n--- " + ref + " ---\n" + handle.read().rstrip())
        else:
            print("\n(ref not found: %s)" % ref)
    return 0


def one_line(label, value):
    if value is not None and ("\n" in value or "\r" in value):
        print("%s must be a single line" % label, file=sys.stderr)
        return False
    return True


def cmd_add(args):
    header, entries = load()
    word = args.word.strip()
    checks = [("keyword", args.word), ("--meaning", args.meaning), ("--project", args.project),
              ("--ref", args.ref)] + [("--alias", a) for a in args.alias or []]
    if not all(one_line(label, value) for label, value in checks):
        return 2
    if not word or (args.meaning is not None and not args.meaning.strip()):
        print("keyword and --meaning must not be empty", file=sys.stderr)
        return 2
    old = next((e for e in entries if e["keyword"].lower() == word.lower()), None)
    if old is None and args.meaning is None:
        print("--meaning is required for a new keyword", file=sys.stderr)
        return 2
    if old is None:
        scope = "global" if args.glob else (args.project or detect_project() or "global")
        new = {"scope": scope, "added": datetime.date.today().isoformat()}
    else:
        new = dict(old)
    new["keyword"] = word
    if args.meaning is not None:
        new["meaning"] = " ".join(args.meaning.split())
    if args.glob:
        new["scope"] = "global"
    elif args.project and args.project.strip():
        new["scope"] = args.project.strip()
    if args.no_alias:
        new.pop("aliases", None)
    if args.alias:
        new["aliases"] = ", ".join(a.strip() for a in args.alias if a.strip())
    if args.no_ref:
        new.pop("ref", None)
    if args.ref:
        new["ref"] = args.ref
    clash = set(names(new))
    for e in entries:
        if e is not old and clash & set(names(e)):
            print("%r clashes with keyword %r; remove it first" % (word, e["keyword"]), file=sys.stderr)
            return 1
    if old is None:
        entries.append(new)
    else:
        entries[entries.index(old)] = new
    save(header, entries)
    print(("updated " if old else "added ") + word)
    return 0


def cmd_remove(args):
    header, entries = load()
    e = find(entries, args.word)
    if e is None:
        print("no keyword %r (%s)" % (args.word, path()), file=sys.stderr)
        return 1
    entries.remove(e)
    save(header, entries)
    print("removed " + e["keyword"])
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0].startswith("-"):
        argv.insert(0, "list")
    ap = argparse.ArgumentParser(prog="kw", description="List and edit chat keywords.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list")
    p.add_argument("--project", "--scope", dest="project")
    p.add_argument("--all", action="store_true")
    p.set_defaults(fn=cmd_list)
    p = sub.add_parser("show")
    p.add_argument("word")
    p.set_defaults(fn=cmd_show)
    p = sub.add_parser("add")
    p.add_argument("word")
    p.add_argument("--meaning")
    p.add_argument("--alias", action="append")
    p.add_argument("--no-alias", action="store_true")
    where = p.add_mutually_exclusive_group()
    where.add_argument("--project", "--scope", dest="project")
    where.add_argument("--global", dest="glob", action="store_true")
    p.add_argument("--ref")
    p.add_argument("--no-ref", action="store_true")
    p.set_defaults(fn=cmd_add)
    p = sub.add_parser("remove")
    p.add_argument("word")
    p.set_defaults(fn=cmd_remove)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())

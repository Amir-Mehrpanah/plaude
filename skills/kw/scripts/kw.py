#!/usr/bin/env python3
"""kw: the user's chat keywords, kept in ~/.claude/keywords.md (or $PLAUDE_KEYWORDS).

    kw.py [list] [--scope S]     every keyword, grouped by scope (S keeps one scope plus global)
    kw.py show <word>            one keyword (an alias works too) in full, with its ref file's text
    kw.py add <word> --meaning M [--alias A ...] [--scope S] [--ref PATH]
    kw.py remove <word>

The file is plain markdown, one `## <keyword>` section per keyword with `- field: value`
lines, so it reads well by itself. Writes are atomic (temp file in the same directory,
then os.replace). Standard library only.
"""
import argparse
import datetime
import os
import sys
import tempfile

FIELDS = ("aliases", "scope", "meaning", "ref", "added")
HEADER = ("# Keywords\n\n"
          "Words and phrases defined in chat as shortcuts. Managed by the `/kw` skill\n"
          "(skills/kw/scripts/kw.py); hand edits are fine if each keyword stays a\n"
          "`## <keyword>` section with `- field: value` lines.\n")


def path():
    return os.path.expanduser(os.environ.get("PLAUDE_KEYWORDS") or "~/.claude/keywords.md")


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
    out = [header.rstrip() + "\n"]
    for e in entries:
        out.append("\n## " + e["keyword"] + "\n")
        for key in FIELDS:
            if e.get(key):
                out.append("- %s: %s\n" % (key, e[key]))
    return "".join(out)


def load():
    p = path()
    if not os.path.exists(p):
        return HEADER, []
    with open(p, encoding="utf-8") as handle:
        return parse(handle.read())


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


def cmd_list(args):
    _, entries = load()
    if args.scope:
        want = args.scope.lower()
        entries = [e for e in entries if e.get("scope", "global").lower() in (want, "global")]
    if not entries:
        print("no keywords yet (%s)" % path())
        return 0
    groups = {}
    for e in entries:
        groups.setdefault(e.get("scope") or "global", []).append(e)
    order = sorted(groups, key=lambda s: (s != "global", s.lower()))
    for i, scope in enumerate(order):
        if i:
            print()
        print("[%s]" % scope)
        for e in groups[scope]:
            al = aliases(e)
            name = e["keyword"] + (" (" + ", ".join(al) + ")" if al else "")
            print("  %s: %s" % (name, e.get("meaning", "")))
    return 0


def cmd_show(args):
    _, entries = load()
    e = find(entries, args.word)
    if e is None:
        print("no keyword %r (%s)" % (args.word, path()), file=sys.stderr)
        return 1
    print("## " + e["keyword"])
    for key in FIELDS:
        if e.get(key):
            print("- %s: %s" % (key, e[key]))
    ref = e.get("ref")
    if ref:
        rp = os.path.expanduser(ref)
        if os.path.isfile(rp):
            with open(rp, encoding="utf-8") as handle:
                print("\n--- " + ref + " ---\n" + handle.read().rstrip())
        else:
            print("\n(ref not found: %s)" % ref)
    return 0


def cmd_add(args):
    header, entries = load()
    word = args.word.strip()
    if not word or not args.meaning.strip():
        print("keyword and --meaning must not be empty", file=sys.stderr)
        return 2
    new = {"keyword": word, "meaning": " ".join(args.meaning.split()),
           "scope": args.scope or "global", "added": datetime.date.today().isoformat()}
    if args.alias:
        new["aliases"] = ", ".join(a.strip() for a in args.alias if a.strip())
    if args.ref:
        new["ref"] = args.ref
    clash = set(names(new))
    for i, e in enumerate(entries):
        if e["keyword"].lower() == word.lower():
            new["added"] = e.get("added", new["added"])
            entries[i] = new
            save(header, entries)
            print("updated " + word)
            return 0
        if clash & set(names(e)):
            print("%r clashes with keyword %r; remove it first" % (word, e["keyword"]), file=sys.stderr)
            return 1
    entries.append(new)
    save(header, entries)
    print("added " + word)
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
    p.add_argument("--scope")
    p.set_defaults(fn=cmd_list)
    p = sub.add_parser("show")
    p.add_argument("word")
    p.set_defaults(fn=cmd_show)
    p = sub.add_parser("add")
    p.add_argument("word")
    p.add_argument("--meaning", required=True)
    p.add_argument("--alias", action="append")
    p.add_argument("--scope")
    p.add_argument("--ref")
    p.set_defaults(fn=cmd_add)
    p = sub.add_parser("remove")
    p.add_argument("word")
    p.set_defaults(fn=cmd_remove)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())

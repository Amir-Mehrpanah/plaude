"""Find the project a script runs in: its root, LaTeX root and bib. Reads only, never writes.

root   the nearest directory upward with cited_papers/grounding.json, else the git toplevel
latex  the directory under the root whose .tex holds \\documentclass; with stored records, the one
       their `file` paths belong to (also tried: its parents up to the root)
bib    declared by \\bibliography or \\addbibresource in the main file or a file it loads; when
       several or none are declared, the one holding the stored keys
Several candidates or none: exit with the candidates and the flag to pass. Never a guess.
"""
import os
import re
import sys

import common

STORE = os.path.join("cited_papers", "grounding.json")
RUNS = os.path.join("writing", "grounding")  # run directories: hold candidate bibs
# standalone figures and subfiles are parts of a document, not its main file
MAIN = re.compile(r"\\documentclass\s*(?:\[[^\]]*\])?\s*\{(?!\s*(?:standalone|subfiles)\s*\})")
LOADS = re.compile(r"\\(input|include|subfile|documentclass|LoadClass|usepackage|RequirePackage)\b"
                   r"\s*(?:\[[^\]]*\])?\s*\{([^}]*)\}")
EXT = {"documentclass": ".cls", "LoadClass": ".cls", "usepackage": ".sty", "RequirePackage": ".sty"}
BIBS = re.compile(r"\\(?:bibliography|addbibresource)\s*(?:\[[^\]]*\])?\s*\{([^}]*)\}")


def stop(what, flag, found, base=None):
    """Exit: `what` went wrong, the candidates, the flag that settles it."""
    shown = [os.path.relpath(f, base) if base else f for f in sorted(found)]
    more = ["  ... and {} more".format(len(shown) - 10)] if len(shown) > 10 else []
    sys.exit("\n".join([what + "; pass " + flag] + ["  " + s for s in shown[:10]] + more))


def source(path):
    """The text of a TeX file without its comments."""
    with open(path, encoding="utf-8", errors="replace") as f:
        return re.sub(r"(?<!\\)%.*", "", f.read())


def files(top, root, ext):
    """Files under top ending in ext, outside hidden directories, papers and grounding runs."""
    skip = {os.path.join(root, "cited_papers"), os.path.join(root, RUNS)}
    for d, subs, names in os.walk(top):
        subs[:] = [s for s in subs if not s.startswith(".") and os.path.join(d, s) not in skip]
        for n in names:
            if n.endswith(ext) and os.path.isfile(os.path.join(d, n)):
                yield os.path.join(d, n)


def upward(start):
    while True:
        yield start
        if os.path.dirname(start) == start:
            return
        start = os.path.dirname(start)


def find_root(cwd):
    ups = list(upward(os.path.abspath(cwd)))
    for d in ups:
        if os.path.isfile(os.path.join(d, STORE)):
            return d
    tops = [d for d in ups if os.path.exists(os.path.join(d, ".git"))]
    if not tops:
        stop("no cited_papers/grounding.json and no git repository at or above " + ups[0], "--root DIR", [])
    if len(tops) > 1:
        stop("nested git repositories: several possible project roots", "--root DIR", tops)
    below = [os.path.dirname(os.path.dirname(f)) for f in files(tops[0], tops[0], "grounding.json")
             if f.endswith(os.sep + STORE)]
    if below:  # a new store at the toplevel would be a second one
        stop("grounding.json exists below the git toplevel: several possible project roots",
             "--root DIR", tops + below)
    return tops[0]


def main_files(top, root):
    return [f for f in files(top, root, ".tex") if MAIN.search(source(f))]


def find_latex(root, store):
    dirs = {os.path.dirname(f) for f in main_files(root, root)}
    recs = [(r["file"], r["key"]) for r in store["citations"] if r.get("file") and r.get("key")]
    if recs:
        tried = {root}
        for d in dirs:
            tried.update(u for u in upward(d) if u == root or u.startswith(root + os.sep))
        held = {d: {f for f, _ in recs if os.path.isfile(os.path.join(d, f))} for d in tried}
        have = {d for d in tried if held[d]}
        # of these, the ones whose files still cite a stored key
        citing = {d for d in have if any(f in held[d] and k in source(os.path.join(d, f)) for f, k in recs)}
        have = citing or have
        if not have:
            stop("no directory under {} holds the files named in grounding.json".format(root),
                 "--latex DIR (relative to the root)", dirs, root)
        dirs = have
    if len(dirs) != 1:
        stop("{} LaTeX root under {}".format("more than one possible" if dirs else r"no .tex with \documentclass: no", root),
             "--latex DIR (relative to the root)", dirs, root)
    return dirs.pop()


def declared_bibs(latex, root):
    """Existing bib files declared by the main files of the LaTeX root and what they load."""
    mains = main_files(latex, root)
    todo = [f for f in mains if os.path.dirname(f) == latex] or mains
    seen, bibs = set(), set()

    def resolve(name, ext, here):
        name = name.strip()
        for base in (latex, here):
            for n in (name, name + ext):
                full = os.path.normpath(os.path.join(base, n))
                if n.endswith(ext) and os.path.isfile(full):
                    return full
        return None

    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        text, here = source(path), os.path.dirname(path)
        for m in LOADS.finditer(text):
            todo += filter(None, (resolve(n, EXT.get(m.group(1), ".tex"), here) for n in m.group(2).split(",")))
        for m in BIBS.finditer(text):
            bibs.update(filter(None, (resolve(n, ".bib", here) for n in m.group(1).split(","))))
    return bibs


def find_bib(latex, root, store):
    declared = declared_bibs(latex, root)
    bibs = declared or set(files(latex, root, ".bib"))
    entries = {b: set(common.parse_bib(b)) for b in bibs}
    bibs = {b for b in bibs if entries[b]} or bibs  # a file of @string only is no choice
    if declared and len(bibs) == 1:
        return bibs.pop()
    keys = {r.get("key") for r in store["citations"]} | \
        {k for k, p in store["papers"].items() if not p.get("candidate")}
    if keys:
        fits = [b for b in bibs if keys <= entries[b]] or [b for b in bibs if keys & entries[b]]
        if len(fits) == 1:
            return fits[0]
    stop("{} under {}".format("more than one possible bib" if declared else
                              r"no existing bib is declared (\bibliography, \addbibresource)", latex),
         "--bib FILE (relative to the LaTeX root)", bibs, latex)

"""The layout of auto-memory files, and the check of existing ones.

A note is a .md file directly in the memory folder: frontmatter between `---` lines with
`name:` (the file name without .md, `_` read as `-`; lower-case letters, digits, hyphens),
a one-line `description:` and `metadata:` holding `type:` (TYPES), then a body. Other keys
are allowed: Claude Code adds its own under `metadata`. MEMORY.md, the index, holds only
lines `- [Title](file.md) — hook`, each linking a file directly in the folder.

The global MEMORY.md, directly in the config dir, holds the user's rules for all projects: no
frontmatter, only lines `- <rule>`, each the rule itself and no link. Claude Code does not load
it; global_context() is the text plaude's hooks add to each session and agent.

hooks/memory-gate.py denies a write whose result breaks it (after_write, write_problems);
`memory-gate.py --check` prints what breaks it on disk (check). Frontmatter is read by
line, not as full YAML. Nothing here writes a file.
"""
import os
import re

INDEX = "MEMORY.md"
TYPES = ("user", "feedback", "project", "reference")
LINE = "- [Title](file.md) — hook"
NAME = re.compile(r"[a-z0-9-]+")
KEY = re.compile(r"([\w-]+):(?:[ \t]+(.*))?")
RULE_LINE = "- <rule>"
# not a [link](x), a [[link]] or a lone path or URL
RULE = re.compile(r"- (?!\[\[|\[[^\]]*\]\(|\S+\Z)\S.*")
GLOBAL_MAX = 4000  # characters; hook context is inlined up to 10,000 (planbrief.INLINE_LIMIT)
GLOBAL_HEAD = "**The user's rules for all projects** ({}):\n"
ENTRY = re.compile(r"- \[.+?\]\(([^()/\s]+\.md)\) — \S.*")


def config_dir():
    return os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")


def below_config(path):
    """The full path's part below the config dir, from "/" on; None outside it."""
    for config in (os.path.abspath(config_dir()), os.path.realpath(config_dir())):
        for each in (os.path.normpath(path), os.path.realpath(path)):
            if (each + "/").startswith(config + "/"):
                return each[len(config):] or "/"
    return None


def is_global(path):
    """The full path is the global MEMORY.md."""
    return path.startswith("/") and below_config(path) == "/" + INDEX


def value(raw):
    """A one-line frontmatter value without its quotes."""
    raw = (raw or "").strip()
    if len(raw) > 1 and raw[0] == raw[-1] and raw[0] in "'\"":
        raw = raw[1:-1].strip()
    return raw


def frontmatter(text):
    """({key: (value, its indented lines)}, body), or (None, text) without frontmatter."""
    lines = text.split("\n")
    marks = [i for i, line in enumerate(lines) if line.rstrip() == "---"]
    if marks[:1] != [0] or len(marks) < 2:
        return None, text
    keys, below = {}, []
    for line in lines[1:marks[1]]:
        found = KEY.fullmatch(line.rstrip())
        if found:
            below = []
            keys[found[1]] = (value(found[2]), below)
        elif line.strip():
            below.append(line.strip())
    return keys, "\n".join(lines[marks[1] + 1:])


def note_problems(name, text):
    """What is wrong with the note `name` (its file name) holding `text`."""
    want = name[:-3].replace("_", "-")
    if not name.endswith(".md") or not NAME.fullmatch(want):
        return ["name the file `<name>.md`, in lower-case letters, digits and hyphens"]
    keys, body = frontmatter(text)
    if keys is None:
        return ["start with frontmatter between `---` lines: `name:`, `description:`, "
                "`metadata:` with `type:`"]
    out = []
    if keys.get("name", ("",))[0] != want:
        out.append("set `name: {}`".format(want))
    said, more = keys.get("description", ("", []))
    if not said or more or re.fullmatch(r"[|>][+-]?\d?", said):
        out.append("give `description:` one non-empty line")
    inner = [KEY.fullmatch(line) for line in keys.get("metadata", ("", []))[1]]
    if not any(m and m[1] == "type" and value(m[2]) in TYPES for m in inner):
        out.append("under `metadata:` set `type:` to " + ", ".join(TYPES[:-1]) + " or " + TYPES[-1])
    if not body.strip():
        out.append("add a body after the frontmatter")
    return out


def links(text):
    """The files the index `text` links, in order."""
    found = (ENTRY.fullmatch(line.rstrip()) for line in text.split("\n"))
    return [m[1] for m in found if m]


def index_problems(text, form=ENTRY, line_form=LINE):
    """The form of the index's lines; where they link is dangling()'s."""
    if frontmatter(text)[0] is not None:
        return ["{} takes no frontmatter, only lines `{}`".format(INDEX, line_form)]
    bad = [str(i) for i, line in enumerate(text.split("\n"), 1)
           if line.strip() and not form.fullmatch(line.rstrip())]
    if not bad:
        return []
    more = " and {} more".format(len(bad) - 5) if len(bad) > 5 else ""
    return ["write {} line {}{} as `{}`".format(INDEX, ", ".join(bad[:5]), more, line_form)]


def global_problems(text):
    """What is wrong with the global MEMORY.md holding `text`."""
    return [p if "frontmatter" in p else p + ", the rule itself and no link"
            for p in index_problems(text, RULE, RULE_LINE)]


def global_write_problems(tool, args, path):
    """What the call would break in the global MEMORY.md."""
    if tool == "NotebookEdit":
        return ["{} is no notebook: write it with Edit or Write".format(INDEX)]
    return global_problems(after_write(tool, args, path) or "")


def global_context(config):
    """The global MEMORY.md under a heading, cut at a line end to GLOBAL_MAX characters, which
    the text then says; "" when it is missing, empty or unreadable."""
    path = os.path.join(config, INDEX)
    try:
        if not os.path.isfile(path):
            return ""
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read(GLOBAL_MAX + 1)
    except (OSError, ValueError):
        return ""
    cut = len(text) > GLOBAL_MAX
    if cut and "\n" in text.strip():
        text = text[:text.rstrip().rfind("\n")]
    text = text[:GLOBAL_MAX].strip()
    if not text:
        return ""
    more = "\n(Cut at {} characters: read the rest in the file.)".format(GLOBAL_MAX) if cut else ""
    return GLOBAL_HEAD.format(path) + text + more + "\n"


def dangling(folder, names):
    """The names that are no note in the folder, each once."""
    return [n for n in dict.fromkeys(names)
            if n == INDEX or not os.path.isfile(os.path.join(folder, n))]


def read(path):
    """The file's text; None when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return None


def after_write(tool, args, path):
    """The file's text after the call; None when the tool itself would fail."""
    if tool == "Write":
        text = args.get("content")
        return text if isinstance(text, str) else None
    text = read(path)
    if text is None and not os.path.lexists(path):
        text = ""                               # an empty old_string creates the file
    for edit in args.get("edits") or [] if tool == "MultiEdit" else [args]:
        if not isinstance(edit, dict):
            return None
        old, new = edit.get("old_string"), edit.get("new_string")
        if text is None or not isinstance(old, str) or not isinstance(new, str):
            return None
        if not old:
            if text:
                return None
            text = new
        elif old not in text or text.count(old) > 1 and not edit.get("replace_all"):
            return None
        else:
            text = text.replace(old, new)
    return text


def write_problems(tool, args, path, name):
    """What the call would break; `name` is the file's path below the memory folder."""
    if tool == "NotebookEdit":
        return ["memory holds no notebooks: write a `.md` note with Edit or Write"]
    if not name or "/" in name:
        return ["put the note directly in the memory folder, as `<name>.md`"]
    if name != INDEX and note_problems(name, "")[0].startswith("name the file"):
        return note_problems(name, "")
    text = after_write(tool, args, path)
    if text is None:
        return []
    if name != INDEX:
        return note_problems(name, text)
    before = links(read(path) or "")
    lost = dangling(os.path.dirname(path), [n for n in links(text) if n not in before])
    more = " and {} more".format(len(lost) - 3) if len(lost) > 3 else ""
    return index_problems(text) + (
        ["write the note first, then its index line: {} does not exist".format(
            ", ".join(lost[:3]) + more)] if lost else [])


def check(config):
    """Lines naming what breaks the layout in the global MEMORY.md and in every project's
    memory folder, and a count."""
    projects = os.path.join(config, "projects")
    out, folders, files = [], 0, 0
    path = os.path.join(config, INDEX)
    if os.path.lexists(path):
        text, files = read(path), 1
        wrong = global_problems(text) if text is not None else ["unreadable"]
        if len(text or "") > GLOBAL_MAX:
            wrong.append("only its first {} characters are loaded".format(GLOBAL_MAX))
        out += ["all projects: {}: {}".format(INDEX, w) for w in wrong]
    for project in sorted(os.listdir(projects)) if os.path.isdir(projects) else []:
        folder = os.path.join(projects, project, "memory")
        if not os.path.isdir(folder):
            continue
        folders += 1
        names, found = sorted(os.listdir(folder)), []
        index = read(os.path.join(folder, INDEX))
        linked = links(index or "")
        if index is not None:
            found += index_problems(index)
            found += ["{} links {}, which does not exist".format(INDEX, n)
                      for n in dangling(folder, linked)]
        elif names:
            found.append(INDEX + ": missing or unreadable")
        for name in names:
            path = os.path.join(folder, name)
            files += 1
            if name == INDEX:
                continue
            if os.path.isdir(path):
                found.append(name + "/: a subfolder")
                continue
            text = read(path)
            wrong = note_problems(name, text) if text is not None else ["unreadable"]
            found += ["{}: {}".format(name, w) for w in wrong]
            if name.endswith(".md") and name not in linked:
                found.append(name + ": not in " + INDEX)
        out += ["{}: {}".format(project, line) for line in found]
    return out, "{} memory folders, {} files, {} problems".format(folders, files, len(out))

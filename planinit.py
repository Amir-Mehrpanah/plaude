"""The pure core of `plans init`: load the orchestration template and its sidecar,
validate answers, render the lines, and merge them into a project's root.

Nothing here prompts, runs git, or writes a file. The caller reads a root's text,
gets `merge`'s new text back, and decides whether to write it. Init adds lines to a
root that exists: it creates no node and writes no status.

Init knows the vocabulary of *keys* (it must, to merge them: `plantree.LIST_KEYS`)
and of answer *types*, and no values. Every rule, probe, role, model and check line,
every question and every suggested answer comes from `templates/orchestrate-rules.md`
and `templates/orchestrate-init.json`.

Sidecar entry: `{"name", "question", "type", "suggest"?, "lines"?}`. `type` is
`int:<min>:<max>`, `model`, `command`, `kinds`, `commands` or `yesno`. `lines` are
the repeatable lines, `{"key", "line"}`, written once per item of a list answer, once
for a `yes`, never for a `no`, and once for any other answer. An entry is used when
its name is a placeholder in the template's lines or when it carries `lines`; a list
entry's lines name it as their placeholder (`{gate}`).

Heuristics, named as such (there is no authoritative source for a line's identity):
  * a `check:` line's identity is its event plus the heads of its ` -- `-separated
    segments, a head being the words before the first one that starts with `-` or is
    all digits. Same identity with other text (another `--max`) is a conflict.
  * a `round:` line's identity is its words but the last when it has three or more
    words (`stage implement`), else its first word.
  * a `roles:` line's identity is its first word, a `watch:` line's its argument, a
    `prose_only:` line's its reason.
"""

import difflib
import json
import os
import re

import plantree

PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
INT_TYPE = re.compile(r"^int:(-?\d+):(-?\d+)$")
MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\[\]-]*$")
KIND = re.compile(r"^[A-Z][A-Z0-9_]*$")
LIST_TYPES = ("kinds", "commands")
TYPES = ("model", "command", "yesno") + LIST_TYPES
FENCE = "---"


class InitError(ValueError):
    """A refusal that names what is wrong; the message is for the user."""


def load(template_path, sidecar_path):
    """`spec`: `{"fields": {key: [items]}, "entries": [entry]}`. Raises InitError
    when the sidecar and the template disagree: an unknown type, a repeated name, a
    placeholder with no entry, an entry nothing uses, or a `suggest` that fails its
    own type."""
    fields = plantree.parse_frontmatter(template_path)
    if fields is None:
        raise InitError("{}: no frontmatter".format(template_path))
    with open(sidecar_path, encoding="utf-8") as handle:
        entries = json.load(handle)
    spec = {"fields": {k: list(fields.get(k, [])) for k in plantree.LIST_KEYS},
            "entries": entries}
    problems = spec_problems(spec)
    if problems:
        raise InitError("; ".join(problems))
    return spec


def spec_problems(spec):
    """Every disagreement between the template and the sidecar, as strings."""
    problems = []
    names = [e.get("name") for e in spec["entries"]]
    for entry in spec["entries"]:
        for field in ("name", "question", "type"):
            if not entry.get(field):
                problems.append("sidecar entry without {}: {}".format(field, entry))
        kind = entry.get("type", "")
        if not (INT_TYPE.match(kind) or kind in TYPES):
            problems.append("{}: unknown type {}".format(entry.get("name"), kind))
        for line in entry.get("lines", []):
            if line.get("key") not in plantree.LIST_KEYS or not line.get("line"):
                problems.append("{}: malformed line {}".format(entry.get("name"), line))
    for name in sorted(set(n for n in names if names.count(n) > 1)):
        problems.append("sidecar name repeated: " + name)
    used = set()
    for items in spec["fields"].values():
        for item in items:
            used.update(PLACEHOLDER.findall(item))
    for entry in spec["entries"]:
        for line in entry.get("lines", []):
            used.update(PLACEHOLDER.findall(line.get("line", "")))
    for name in sorted(used - set(names)):
        problems.append("placeholder without a sidecar entry: " + name)
    for entry in spec["entries"]:
        if entry.get("name") not in used and not entry.get("lines"):
            problems.append("sidecar entry nothing uses: {}".format(entry.get("name")))
        if "suggest" in entry and (INT_TYPE.match(entry.get("type", ""))
                                   or entry.get("type") in TYPES):
            problem = validate_answer(entry, entry["suggest"])
            if problem:
                problems.append("suggest of {}: {}".format(entry.get("name"), problem))
    return problems


def validate_answer(entry, value, cwd=None):
    """A problem string, or None. `command` needs `cwd` only to resolve a relative
    path; a CLI answer arrives as text, so `int` takes a numeral too."""
    import planrules
    kind = entry["type"]
    name = entry["name"]
    bad = "{}: {!r} is not a valid {}".format(name, value, kind)
    match = INT_TYPE.match(kind)
    if match:
        low, high = int(match.group(1)), int(match.group(2))
        if isinstance(value, str) and re.match(r"^-?\d+$", value.strip()):
            value = int(value)
        if isinstance(value, bool) or not isinstance(value, int):
            return bad
        return None if low <= value <= high else "{}: {} is outside {}..{}".format(
            name, value, low, high)
    if kind == "model":
        return None if isinstance(value, str) and MODEL.match(value) else bad
    if kind == "command":
        if not isinstance(value, str) or not value.strip():
            return bad
        word = planrules.first_word(value)
        if not planrules.resolves(word, cwd):
            return "{}: {} does not resolve to an executable".format(name, word)
        return None
    if kind == "yesno":
        return None if value in ("yes", "no") else bad
    if kind in LIST_TYPES:
        if not isinstance(value, list):
            return bad
        for item in value:
            if not isinstance(item, str) or not item.strip():
                return bad
            if kind == "kinds" and not KIND.match(item):
                return "{}: {!r} is not an event KIND".format(name, item)
            if kind == "commands":
                problem = validate_answer({"name": name, "type": "command"}, item, cwd)
                if problem:
                    return problem
        return None
    return "{}: unknown type {}".format(name, kind)


def fill(text, values):
    """`text` with each `{name}` replaced from `values` in one pass, so a value
    holding braces is never read as a placeholder. A name with no value raises."""
    def replace(match):
        if match.group(1) not in values:
            raise InitError("no value for {" + match.group(1) + "}")
        return values[match.group(1)]
    return PLACEHOLDER.sub(replace, text)


def render(spec, answers, cwd=None):
    """`{key: [lines]}` for every list key: the template's lines with the answers
    filled in, then each entry's repeatable lines expanded in sidecar order and
    answer order. An unanswered placeholder takes its `suggest`; one with none
    raises InitError naming it, as does an invalid or unknown answer."""
    entries = spec["entries"]
    known = set(e["name"] for e in entries)
    for name in sorted(set(answers) - known):
        raise InitError("no such question: " + name)
    values, problems = {}, []
    for entry in entries:
        name = entry["name"]
        if name in answers:
            value = answers[name]
        elif "suggest" in entry:
            value = entry["suggest"]
        else:
            raise InitError("no answer for {}: {}".format(name, entry["question"]))
        problem = validate_answer(entry, value, cwd)
        if problem:
            problems.append(problem)
        values[name] = value
    if problems:
        raise InitError("; ".join(problems))
    scalars = {n: str(v) for n, v in values.items() if not isinstance(v, list)}
    out = {key: [fill(item, scalars) for item in spec["fields"].get(key, [])]
           for key in plantree.LIST_KEYS}
    for entry in entries:
        value = values[entry["name"]]
        if entry["type"] == "yesno":
            items = [None] if value == "yes" else []
        elif isinstance(value, list):
            items = value
        else:
            items = [None]
        for line in entry.get("lines", []):
            for item in items:
                mine = dict(scalars)
                if item is not None:
                    mine[entry["name"]] = item
                out[line["key"]].append(fill(line["line"], mine))
    return out


def resolve(path):
    return os.path.realpath(os.path.expanduser(path))


def roots_for(plans, project, cwd):
    """The project's roots (`plantree.roots_of`) whose `cwd:` resolves to `cwd`,
    in tree order. `plans` is what `plantree.load` returned first. A root with no
    `cwd:`, or a relative one, is never returned."""
    want = resolve(cwd)
    found = []
    for root in plantree.roots_of(plans):
        own = os.path.expanduser(root.get("cwd") or "")
        if root.get("project") != project or not own:
            continue
        if os.path.isabs(own) and resolve(own) == want:
            found.append(root)
    return found


def quote(item):
    """One block-list item as the template writes it: single quotes, `'` doubled."""
    return "'" + item.replace("'", "''") + "'"


def head(command):
    words = []
    for word in command.split():
        if word.startswith("-") or word.isdigit():
            break
        words.append(word)
    return " ".join(words)


def identity(key, line):
    """What a line is about, so a line with the same identity and other text is a
    conflict. See the module docstring: these are heuristics."""
    import planrules
    import planwatch
    words = line.split()
    if key == "check":
        event, command = planrules.parse_check(line)
        return event + " " + " | ".join(head(p) for p in command.split(" -- "))
    if key == "watch":
        return planwatch.parse_item(line)[1]
    if key == "prose_only":
        return planrules.parse_prose_only(line)[0] or line
    if key == "round" and len(words) >= 3:
        return " ".join(words[:-1])
    return words[0] if words else line


def block_of(lines, key):
    """For `key` in the frontmatter `lines` (fence lines excluded): `(items,
    after, indent, inline)`: the existing item values, the index to insert after
    (the last item of the last block, else its bare line; None when the key has no
    block), the items' indent, and whether the key has an inline value."""
    items, after, indent, inline = [], None, None, False
    index, count = 0, len(lines)
    while index < count:
        name, separator, value = lines[index].partition(":")
        if not (separator and name == key):
            index += 1
            continue
        if value.strip():
            inline = True
            index += 1
            continue
        after = index
        index += 1
        while index < count:
            text = lines[index].rstrip("\r\n")
            item = plantree.LIST_ITEM.match(text)
            if not item:
                break
            items.append(plantree.list_item(item.group(1)))
            if indent is None:
                indent = text[:len(text) - len(text.lstrip())]
            after = index
            index += 1
    return items, after, indent, inline


def merge(text, rendered):
    """`(new_text, added, skipped, conflicts)` for the root file `text`.

    Each rendered line goes into its key's block list: after the last item, or in a
    new bare `key:` block before the closing fence. Every other byte is kept. A
    line already there (compared as the parsed item, so quoting never matters) is
    skipped, a line repeated in `rendered` is added once, and a line whose identity
    matches an existing line with other text is a conflict and is not written.
    `added` and `skipped` are `(key, line)`, `conflicts` `(key, line, existing)`;
    for a key with an inline value `existing` names that and every line of the key
    conflicts. The other lines are still added: the caller refuses to write when it
    wants all or nothing."""
    lines = text.splitlines(True)
    if not lines or lines[0].strip() != FENCE:
        raise InitError("the root file has no frontmatter")
    close = next((i for i in range(1, len(lines)) if lines[i].strip() == FENCE), None)
    if close is None:
        raise InitError("the root file's frontmatter is not closed")
    eol = "\r\n" if lines[0].endswith("\r\n") else "\n"
    front = lines[1:close]
    added, skipped, conflicts = [], [], []
    inserts, tail = [], []
    for key in plantree.LIST_KEYS:
        wanted = rendered.get(key, [])
        if not wanted:
            continue
        items, after, indent, inline = block_of(front, key)
        if inline:
            for line in wanted:
                conflicts.append((key, line, "an inline `{}:` value".format(key)))
            continue
        mine = []
        for line in wanted:
            if line in items:
                skipped.append((key, line))
                continue
            clash = next((i for i in items
                          if identity(key, i) == identity(key, line)), None)
            if clash is not None:
                conflicts.append((key, line, clash))
                continue
            items.append(line)
            mine.append(line)
            added.append((key, line))
        if not mine:
            continue
        pad = indent if indent is not None else "  "
        body = ["{}- {}{}".format(pad, quote(item), eol) for item in mine]
        if after is None:
            tail.extend([key + ":" + eol] + body)
        else:
            inserts.append((after, body))
    for after, body in sorted(inserts, key=lambda pair: -pair[0]):
        front[after + 1:after + 1] = body
    front.extend(tail)
    return "".join(lines[:1] + front + lines[close:]), added, skipped, conflicts


def diff(old, new, name="root"):
    """A unified diff of `old` to `new`; empty when they are equal."""
    return "".join(difflib.unified_diff(
        old.splitlines(True), new.splitlines(True), "a/" + name, "b/" + name))

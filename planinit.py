"""The pure core of `plans init`: load the orchestration template and its sidecar,
validate answers, render the lines, and merge them into a project's root.

The first half prompts nothing, runs no git and writes no file: the caller reads a
root's text, gets `merge`'s new text back, and decides whether to write it. Init adds
lines to a root that exists: it creates no node and writes no status.

The second half (from `ignore_state`) is the side effects: the `.gitignore` offer
(D4), the repo's `plaude.land.*` git config, then route and check. It never prompts
either: a confirmation arrives as a callable, an answer as a value. It writes no
permission rule (I9), no project fence (I8) and no plan-tree status.

Init knows the vocabulary of *keys* (it must, to merge them: `plantree.LIST_KEYS`)
and of answer *types*, and no values. Every rule, probe, role, model and check line,
every question and every suggested answer comes from `templates/orchestrate-rules.md`
and `templates/orchestrate-init.json`.

Sidecar entry kinds. A question: `{"name", "question", "type", "suggest"?, "lines"?}`. `type` is
`int:<min>:<max>`, `model`, `command`, `kinds`, `commands` or `yesno`. `lines` are
the repeatable lines, `{"key", "line"}`, written once per item of a list answer, once
for a `yes`, never for a `no`, and once for any other answer. An entry is used when
its name is a placeholder in the template's lines or when it carries `lines`; a list
entry's lines name it as their placeholder (`{gate}`).
A config entry: `{"config": "plaude.land.<key>", "name", "question", "type",
"suggest"?}`, `type` being `command` or `word`: a git config key init asks about and
sets, with no placeholder and no `lines`. An allow entry: `{"allow": "<permission
rule>"}`: advice only, printed when the rule is not already in a settings file and
never written.

Heuristics, named as such (there is no authoritative source for a line's identity):
  * a `check:` line's identity is its event plus the heads of its ` -- `-separated
    segments, a head being the words before the first one that starts with `-` or is
    all digits. Same identity with other text (another `--max`) is a conflict.
  * a `round:` line's identity is its words but the last when it has three or more
    words (`stage implement`), else its first word.
  * the exception is `git:pre-push`: a root has one, so its identity is the event
    alone, and a second with another command is a conflict.
  * a `roles:` line's identity is its first word, a `watch:` line's its argument, a
    `prose_only:` line's its reason.
"""

import contextlib
import difflib
import io
import json
import os
import re
import sys

import plantree

PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
INT_TYPE = re.compile(r"^int:(-?\d+):(-?\d+)$")
MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\[\]-]*$")
KIND = re.compile(r"^[A-Z][A-Z0-9_]*$")
LIST_TYPES = ("kinds", "commands")
TYPES = ("model", "command", "yesno", "word") + LIST_TYPES
FENCE = "---"
LAND_PREFIX = "plaude.land."
CONFIG_KEY = re.compile(r"^plaude\.land\.[a-z][a-z0-9-]*$")
TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TEMPLATE = os.path.join(TOOLS_DIR, "templates", "orchestrate-rules.md")
DEFAULT_SIDECAR = os.path.join(TOOLS_DIR, "templates", "orchestrate-init.json")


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


def kind_of(entry):
    """`config`, `allow` or `question`: what a sidecar entry is."""
    return "config" if "config" in entry else "allow" if "allow" in entry else "question"


def entries_of(spec, kind):
    return [e for e in spec["entries"] if kind_of(e) == kind]


def default_spec():
    return load(DEFAULT_TEMPLATE, DEFAULT_SIDECAR)


def spec_problems(spec):
    """Every disagreement between the template and the sidecar, as strings."""
    problems = []
    names = [e.get("name") for e in spec["entries"] if "allow" not in e]
    for entry in spec["entries"]:
        kind = kind_of(entry)
        if kind == "allow":
            rule = entry.get("allow")
            if not isinstance(rule, str) or not rule.strip() or len(entry) != 1:
                problems.append("malformed allow entry: {}".format(entry))
            continue
        for field in ("name", "question", "type"):
            if not entry.get(field):
                problems.append("sidecar entry without {}: {}".format(field, entry))
        kind_type = entry.get("type", "")
        if not (INT_TYPE.match(kind_type) or kind_type in TYPES):
            problems.append("{}: unknown type {}".format(entry.get("name"), kind_type))
        if kind == "config":
            if not (isinstance(entry["config"], str) and CONFIG_KEY.match(entry["config"])):
                problems.append("{}: config must be a plaude.land.<key> git key, got {!r}"
                                .format(entry.get("name"), entry["config"]))
            if kind_type not in ("command", "word"):
                problems.append("{}: a config entry's type is command or word".format(
                    entry.get("name")))
            if entry.get("lines"):
                problems.append("{}: a config entry has no lines".format(entry.get("name")))
        for line in entry.get("lines", []):
            if line.get("key") not in plantree.LIST_KEYS or not line.get("line"):
                problems.append("{}: malformed line {}".format(entry.get("name"), line))
    for name in sorted(set(n for n in names if names.count(n) > 1)):
        problems.append("sidecar name repeated: " + name)
    keys = [e["config"] for e in entries_of(spec, "config") if isinstance(e["config"], str)]
    for key in sorted(set(k for k in keys if keys.count(k) > 1)):
        problems.append("config key repeated: " + key)
    used = set()
    for items in spec["fields"].values():
        for item in items:
            used.update(PLACEHOLDER.findall(item))
    for entry in entries_of(spec, "question"):
        for line in entry.get("lines", []):
            used.update(PLACEHOLDER.findall(line.get("line", "")))
    asked = set(e.get("name") for e in entries_of(spec, "question"))
    for name in sorted(used - asked):
        problems.append("placeholder without a sidecar entry: " + name)
    for entry in entries_of(spec, "question"):
        if entry.get("name") not in used and not entry.get("lines"):
            problems.append("sidecar entry nothing uses: {}".format(entry.get("name")))
    for entry in spec["entries"]:
        if kind_of(entry) != "allow" and "suggest" in entry and (
                INT_TYPE.match(entry.get("type", "")) or entry.get("type") in TYPES):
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
    if kind == "word":
        return None if isinstance(value, str) and len(value.split()) == 1 else bad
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
    entries = entries_of(spec, "question")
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
        own = plantree.plan_cwd(root)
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
        if event == "git:pre-push":
            return event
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


# ---- side effects -------------------------------------------------------------

WORKTREES = ".claude/worktrees/"


def git(cwd, args):
    """`(code, stdout, stderr)` of git in `cwd` with every GIT_* variable stripped,
    through `planprobes.clean_git_run`, so a caller's GIT_DIR never redirects it."""
    import planprobes
    return planprobes.clean_git_run(args, cwd)


def toplevel(cwd):
    """The repo's top directory, or None when `cwd` is not in a git repo."""
    code, out, err = git(cwd, ["rev-parse", "--show-toplevel"])
    return out.strip() if code == 0 and out.strip() else None


def ignore_state(cwd):
    """`(ignored, text)`: `plans probe ignored .claude/worktrees` run in `cwd`
    (the probe reads the process's cwd, so it is entered and left again) and
    what it said. Not a git repo is ignored, as the probe says."""
    import planprobes
    here = os.getcwd()
    buffer = io.StringIO()
    os.chdir(cwd)
    try:
        with contextlib.redirect_stdout(buffer):
            code = planprobes.ignored([WORKTREES.rstrip("/")])
    finally:
        os.chdir(here)
    return code == 0, buffer.getvalue().strip()


def offer_gitignore(cwd, confirm):
    """D4: `{"state", "path", "line", "message"}`. `state` is `ignored` (nothing
    asked, nothing written), `no-repo`, `written` or `declined`. When the probe
    says not ignored, `confirm(line, path)` is called once and the line is
    appended to the repo top's `.gitignore` (created if missing) only on a true
    return; other lines are never rewritten. A written line that the probe still
    reads as not ignored raises InitError (not reached by any case measured)."""
    top = toplevel(cwd)
    if top is None:
        return {"state": "no-repo", "path": None, "line": WORKTREES,
                "message": "not a git repo: nothing to ignore"}
    path = os.path.join(top, ".gitignore")
    ignored, text = ignore_state(cwd)
    if ignored:
        return {"state": "ignored", "path": path, "line": WORKTREES,
                "message": WORKTREES + " is already git-ignored"}
    if not confirm(WORKTREES, path):
        return {"state": "declined", "path": path, "line": WORKTREES,
                "message": "not written; spawns stay NO-GO until {} is in {}".format(
                    WORKTREES, path)}
    old = ""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            old = handle.read()
    lead = "" if not old or old.endswith("\n") else "\n"
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(lead + WORKTREES + "\n")
    ignored, text = ignore_state(cwd)
    if not ignored:
        raise InitError("wrote {} to {} but it is still not ignored: {}".format(
            WORKTREES, path, text))
    return {"state": "written", "path": path, "line": WORKTREES,
            "message": "added {} to {}".format(WORKTREES, path)}


def land_entries(spec=None):
    """The sidecar's config entries, in sidecar order: which `plaude.land.*` keys
    init asks about, and in what order, is data."""
    return entries_of(spec or default_spec(), "config")


def land_key(entry):
    return entry["config"][len(LAND_PREFIX):]


def land_config(cwd, spec=None):
    """`{key: value or None}` from the repo's local config, for each config entry."""
    found = {}
    for entry in land_entries(spec):
        code, out, err = git(cwd, ["config", "--local", "--get", entry["config"]])
        found[land_key(entry)] = out.strip() if code == 0 and out.strip() else None
    return found


def prepush_command(plans, cwd):
    """The command of a `git:pre-push` check on a plan whose `cwd:` is `cwd`, the
    first in tree order, or None. Suggested for `plaude.land.test`, never applied.
    A heuristic: the whole text after the event is taken as the command."""
    import planrules
    want = resolve(cwd)
    for plan in planrules.tree_order(plans):
        here = planrules.plan_dir(plan)
        if not here or resolve(here) != want:
            continue
        for value in plan.get("check", []):
            event, command = planrules.parse_check(value)
            if event == "git:pre-push" and command:
                return command
    return None


def land_questions(plans, cwd, spec=None):
    """One `{"key", "entry", "current", "suggest"}` per config entry, in sidecar
    order, for the CLI to ask. `current` is the set value (shown and kept unless a
    new one is typed) or None; `suggest` is the entry's own `suggest`, and for a
    `command` entry with none the command of a `git:pre-push` check read from the
    tree, which is a computed suggestion, not a literal."""
    spec = spec or default_spec()
    current = land_config(cwd, spec)
    out = []
    for entry in land_entries(spec):
        suggest = entry.get("suggest")
        if suggest is None and entry["type"] == "command" and plans:
            suggest = prepush_command(plans, cwd)
        out.append({"key": land_key(entry), "entry": entry,
                    "current": current[land_key(entry)], "suggest": suggest})
    return out


def land_problems(answers, current, cwd, spec=None):
    """Every reason `answers` (`{key: value}`) cannot be written, as strings. A
    key with none set and none answered is a problem (the test command is asked,
    never guessed), and each answer must pass its entry's type: a `command` must
    resolve to an executable, a `word` is one word."""
    entries = dict((land_key(e), e) for e in land_entries(spec))
    problems = ["no such key: " + LAND_PREFIX + k for k in sorted(set(answers) - set(entries))]
    for key, entry in entries.items():
        value = answers.get(key)
        full = entry["config"]
        if value is None:
            if current.get(key) is None:
                problems.append("{} is not set and no value was given".format(full))
        elif not isinstance(value, str) or not value.strip():
            problems.append("{}: {!r} is empty".format(full, value))
        elif entry["type"] == "command":
            problem = validate_answer(entry, value, cwd)
            if problem:
                problems.append(problem.replace(entry["name"] + ":", full + ":", 1))
        elif len(value.split()) != 1:
            problems.append("{}: {!r} is not one word".format(full, value))
    return problems


def apply_land_config(cwd, answers, spec=None):
    """Write the config entries' keys with `git config --local` in `cwd`'s repo and
    return `[(key, value, action)]`, `action` being `set`, `changed` or `kept`. A
    key with no answer keeps its current value; every key must end up with one, so
    an unset key with no answer is refused. All answers are validated before any is
    written (InitError naming each problem), so a refusal leaves the config
    untouched."""
    if toplevel(cwd) is None:
        raise InitError("not a git repo: {}".format(cwd))
    spec = spec or default_spec()
    current = land_config(cwd, spec)
    problems = land_problems(answers, current, cwd, spec)
    if problems:
        raise InitError("; ".join(problems))
    done = []
    for entry in land_entries(spec):
        key = land_key(entry)
        value = answers.get(key)
        value = value.strip() if value is not None else None
        if value is None or value == current[key]:
            done.append((key, current[key], "kept"))
            continue
        code, out, err = git(cwd, ["config", "--local", entry["config"], value])
        if code != 0:
            raise InitError("git config {} failed: {}".format(
                entry["config"], err.strip() or "exit {}".format(code)))
        done.append((key, value, "set" if current[key] is None else "changed"))
    return done


def finish(plans_dir):
    """Route, then check, on the tree as it is now: `(route_code, check_code,
    problems)`. Route prints as `plans route` does. The caller prints `problems`
    (or `plan tree is consistent`), exits with `check_code` as `plans check` does,
    and reports a nonzero `route_code` itself."""
    import planrules
    plans, progress, unmarked = plantree.load(plans_dir)
    route_code = planrules.route(plans, plans_dir)
    plans, progress, unmarked = plantree.load(plans_dir)
    problems = plantree.check(plans, progress, unmarked, [])
    return route_code, 1 if problems else 0, problems


# ---- the CLI ------------------------------------------------------------------
#
# `plans init`: the dialog, `--answer`, `--print` / `--write`. Everything it asks or
# suggests is read from the sidecar; the code knows entry kinds and answer types.
# Per I1, `--write` runs only with a TTY on stdin and confirms each write; without a
# TTY the default is `--print`, which writes nothing and prints what it would do.
# Any merge conflict refuses the whole run: nothing is written, every conflict listed.

GATE_STATUSES = ("live", "trial", "redo")


class Refused(InitError):
    """A refusal of the CLI itself, exit 2, nothing written."""


def parse_args(argv):
    import argparse
    parser = argparse.ArgumentParser(
        prog="plans init",
        description="Add a project's gates, roles, landing contract and default rules "
                    "to its root, set plaude.land.*, then route and check.")
    parser.add_argument("--project", help="the project (default: the tree's only project)")
    parser.add_argument("--cwd", help="the project's directory (default: the current one)")
    parser.add_argument("--root", help="the root plan id, when several match --cwd")
    parser.add_argument("--answer", action="append", default=[], metavar="KEY=VALUE",
                        help="answer a question without asking; repeat a list answer's key")
    parser.add_argument("--print", action="store_true", dest="show",
                        help="write nothing: print the diff and the side effects "
                             "(the default without a TTY)")
    parser.add_argument("--write", action="store_true",
                        help="show the same, then write after each confirmation "
                             "(needs a TTY on stdin)")
    parser.add_argument("--yes", action="store_true",
                        help="answer yes to every confirmation (still needs a TTY)")
    parser.add_argument("--plans-dir", default=None)
    parser.add_argument("--tree-repo", metavar="URL",
                        help="share this project's plan tree through the empty git repo "
                             "URL (asked on a TTY when the tree is not shared)")
    parser.add_argument("--join", metavar="URL",
                        help="join a shared tree: clone the plan-tree repo URL as "
                             "--project's tree, then init as usual")
    return parser.parse_args(argv)


def say(text=""):
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def read_line(prompt):
    sys.stdout.write(prompt)
    sys.stdout.flush()
    line = sys.stdin.readline()
    if not line:
        raise Refused("input ended before every question was answered; nothing written")
    return line.strip()


def confirm(question, yes):
    if yes:
        say("{} yes (--yes)".format(question))
        return True
    return read_line("{} [y/N] ".format(question)).lower() in ("y", "yes")


def parse_answers(spec, pairs, cwd):
    """`({question name: value}, {config name: value})` from `--answer` pairs, each
    validated as the dialog would. A list question's key may repeat; an empty value
    adds nothing, so `--answer gate=` is the empty list."""
    questions = dict((e["name"], e) for e in entries_of(spec, "question"))
    configs = dict((e["name"], e) for e in entries_of(spec, "config"))
    answers, config_answers = {}, {}
    for pair in pairs:
        name, separator, value = pair.partition("=")
        if not separator:
            raise Refused("--answer takes KEY=VALUE, got {!r}".format(pair))
        entry = questions.get(name) or configs.get(name)
        if entry is None:
            raise Refused("no such question: " + name)
        if entry["type"] in LIST_TYPES:
            answers.setdefault(name, [])
            if value.strip():
                answers[name].append(value)
            continue
        problem = validate_answer(entry, value, cwd)
        if problem:
            raise Refused(problem)
        (config_answers if name in configs else answers)[name] = value
    for name, value in answers.items():
        problem = validate_answer(questions[name], value, cwd)
        if problem:
            raise Refused(problem)
    return answers, config_answers


def ask_question(entry, cwd):
    """One question from the dialog. Enter takes the suggestion; with none the
    question is asked again. A list is read one per line until an empty one."""
    name, kind = entry["name"], entry["type"]
    suggest = entry.get("suggest")
    say(entry["question"])
    if kind in LIST_TYPES:
        items = []
        while True:
            line = read_line("  {} (empty line ends): ".format(name))
            if not line:
                return items
            problem = validate_answer(entry, items + [line], cwd)
            if problem:
                say("  " + problem)
            else:
                items.append(line)
    hint = " [{}]".format(suggest) if suggest is not None else ""
    if kind == "yesno":
        hint = " [yes/no]"
    while True:
        line = read_line("  {}{}: ".format(name, hint))
        if kind == "yesno":
            line = {"y": "yes", "n": "no"}.get(line.lower(), line.lower())
        if not line and suggest is not None:
            return suggest
        problem = validate_answer(entry, line, cwd) if line else "an answer is required"
        if problem:
            say("  " + problem)
        else:
            return line


def ask_config(question, suggest, cwd):
    """A config entry's value, or None to keep the current one. Enter keeps a set
    value and takes the suggestion for an unset one."""
    entry, current = question["entry"], question["current"]
    shown = ("set: {}, Enter keeps".format(current) if current is not None
             else "suggested: {}".format(suggest) if suggest is not None else "no default")
    say(entry["question"])
    while True:
        line = read_line("  {} [{}]: ".format(entry["name"], shown))
        value = line or (None if current is not None else suggest)
        if value is None and current is not None:
            return None
        problem = validate_answer(entry, value, cwd) if value else "an answer is required"
        if problem:
            say("  " + problem)
        else:
            return value


def choose_root(plans, project, cwd, roots, named, interactive):
    if named:
        for root in roots:
            if root["plan"] == named:
                return root
        raise Refused("--root {}: not a root of {} whose cwd: is {} ({})".format(
            named, project, cwd, ", ".join(r["plan"] for r in roots) or "none"))
    if not roots:
        mine = ["{} (cwd: {})".format(r["plan"], r.get("cwd") or "none")
                for r in plantree.roots_of(plans) if r.get("project") == project]
        raise Refused(
            "no root of project {} has cwd: {}. Its roots: {}. A root needs a `cwd:` "
            "naming the project's directory; init does not add one.".format(
                project, cwd, "; ".join(mine) or "none"))
    if len(roots) == 1:
        return roots[0]
    names = [r["plan"] for r in roots]
    if not interactive:
        raise Refused("{} roots of {} have cwd: {} ({}); pass --root ID".format(
            len(roots), project, cwd, ", ".join(names)))
    say("Several roots have cwd: {}.".format(cwd))
    for index, root in enumerate(roots, 1):
        say("  {}. {} ({})".format(index, root["plan"], root.get("status")))
    while True:
        line = read_line("Root (no suggestion): ")
        for index, root in enumerate(roots, 1):
            if line in (str(index), root["plan"]):
                return root
        say("  not one of: " + ", ".join(names))


def settings_allow(*paths):
    """Every `permissions.allow` rule in the settings files that exist and read."""
    found = set()
    for path in paths:
        try:
            with open(path, encoding="utf-8") as handle:
                allow = json.load(handle).get("permissions", {}).get("allow", [])
        except (OSError, ValueError, AttributeError):
            continue
        found.update(r for r in allow if isinstance(r, str))
    return found


def has_fence(cwd):
    try:
        with open(os.path.join(cwd, ".claude", "settings.json"), encoding="utf-8") as handle:
            return "PLANS_DIR" in (json.load(handle).get("env") or {})
    except (OSError, ValueError, AttributeError):
        return False


def gate_state(plans_dir, cwd):
    """`plans gate PreToolUse:Agent </dev/null`, as a spawn would see it:
    `(code, text)`."""
    import subprocess
    command = [sys.executable, os.path.join(TOOLS_DIR, "plantree.py"), "gate",
               "PreToolUse:Agent", "--plans-dir", plans_dir, "--cwd", cwd]
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True, timeout=120)
    except subprocess.TimeoutExpired:
        return None, "the gate did not answer within 120s"
    return done.returncode, done.stdout.strip()


def has_pre_push(text):
    """Whether the root's frontmatter in `text` has a `git:pre-push` check."""
    lines = text.splitlines(True)
    close = next((i for i in range(1, len(lines)) if lines[i].strip() == FENCE), len(lines))
    return any(item.split()[:1] == ["git:pre-push"]
               for item in block_of(lines[1:close], "check")[0])


def write_text(path, text):
    import planlock
    with planlock.writable(path), open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def gather(spec, plans, cwd, answers, config_answers, tty):
    """The `plaude.land.*` values to set, `{key: value}`: an `--answer`, else the
    dialog's, else (without a TTY) the suggestion for a key not yet set. An unset
    `command` key suggests the answer to the spec's first `command` question (the
    test command just given) before the tree's own `git:pre-push` command."""
    land = {}
    given = next((answers[e["name"]] for e in entries_of(spec, "question")
                  if e["type"] == "command" and e["name"] in answers), None)
    for question in land_questions(plans, cwd, spec):
        entry, key, current = question["entry"], question["key"], question["current"]
        if entry["name"] in config_answers:
            land[key] = config_answers[entry["name"]]
            continue
        suggest = question["suggest"]
        if current is None and entry["type"] == "command" and given:
            suggest = given
        if tty:
            value = ask_config(question, suggest, cwd)
            if value is not None:
                land[key] = value
        elif current is None and suggest is not None:
            land[key] = suggest
    return land


def join_tree(args):
    """`--join URL`: clone the team's plan-tree repo as this person's tree for
    `--project`. The tree is guarded (`plans lock`) as soon as it lands."""
    import planlock
    import plansync
    if not args.project:
        raise Refused("--join needs --project: the name of the tree to clone into")
    tree = os.path.join(plantree.PLANS_DIR, args.project)
    try:
        plantree.require_in_fence(tree)
    except plantree.Fenced as problem:
        raise Refused(str(problem))
    try:
        say(plansync.join(args.join, tree))
    except ValueError as problem:
        raise Refused(str(problem))
    planlock.lock(tree)
    say("guarded {} -- only the planner and plans' own writers change it".format(tree))
    if not plansync.me(tree):
        say("git has no user.name here: set one (git config --global user.name ...) so "
            "your claims and commits say who you are")
    return tree


def repo_of(path):
    """`(toplevel, name, origin url)` of the git checkout holding `path`, or None."""
    top = toplevel(path) if os.path.isdir(path) else None
    if not top:
        return None
    code, url, _ = git(top, ["remote", "get-url", "origin"])
    return top, os.path.basename(top), url.strip() if code == 0 else ""


def name_repos(tree, tty, yes):
    """Before a tree is shared: offer to turn every path `cwd:` into a repo name, so
    no one's paths are committed (planrepos). Declares each repo on the first root,
    maps it here, rewrites the nodes. Returns the lines to say."""
    import planrepos
    plans = plantree.load(tree)[0]
    found, unconvertible = {}, []
    for plan in sorted(plans.values(), key=lambda p: p["plan"]):
        raw = (plan.get("cwd") or "").strip()
        if not raw or not planrepos.is_path(raw) or "progress_for" in plan:
            continue
        here = plantree.plan_cwd(plan)
        repo = repo_of(here) if here else None
        if not repo:
            unconvertible.append("{} ({})".format(plan["plan"], raw))
            continue
        top, name, url = repo
        sub = os.path.relpath(here, top)
        found[plan["plan"]] = (plan, name + ("" if sub == "." else "/" + sub), name, url, top)
    out = []
    if unconvertible:
        out.append("not in a git checkout, left as paths (plans check will say so): " +
                   ", ".join(unconvertible))
    if not found:
        return out
    repos = sorted(set((name, url, top) for _, _, name, url, top in found.values()))
    say("{} node(s) name a directory on this machine; a shared tree names repos instead:"
        .format(len(found)))
    for name, url, top in repos:
        say("  {} = {} ({})".format(name, url or "no origin url", top))
    if not confirm("Rewrite their cwd: to repo names and declare the repos on the root?",
                   yes):
        out.append("cwd: left as paths -- plans check reports each one in a shared tree")
        return out
    roots = [p for p in plantree.roots_of(plans) if "progress_for" not in p]
    root = roots[0]
    with open(root["path"], encoding="utf-8", newline="") as handle:
        old = handle.read()
    lines = ["{} {}".format(name, url).strip() for name, url, _ in repos]
    new, _, _, conflicts = merge(old, {"repos": lines})
    if conflicts:
        raise Refused("the root already declares a different repos: line for " +
                      ", ".join(c[1].split()[0] for c in conflicts))
    write_text(root["path"], new)
    for name, _, top in repos:
        planrepos.set_path(tree, name, top)
    for plan, value, _, _, _ in found.values():
        plantree.set_field(plan["path"], "cwd", value)
    out.append("cwd: now names repos ({}); your checkouts are mapped in {}".format(
        ", ".join(n for n, _, _ in repos), os.path.join(tree, planrepos.MAP)))
    return out


def map_repos(tree, cwd, tty, yes):
    """After a join: ask where this person's checkout of each declared repo is, or
    clone it from its URL. Returns the lines to say."""
    import planrepos
    plans = plantree.load(tree)[0]
    mapping = planrepos.load_map(tree)
    out = []
    for name, url in sorted(planrepos.declared(plans).items()):
        if name in mapping:
            continue
        default = os.path.join(os.path.dirname(cwd), name)
        if os.path.isdir(cwd) and repo_of(cwd) and repo_of(cwd)[1] == name:
            default = repo_of(cwd)[0]
        answer = ""
        if tty and not yes:
            answer = read_line("Where is your checkout of {} ({})? path, or empty to use "
                               "or clone into {}: ".format(name, url or "no url", default))
        where = os.path.realpath(os.path.expanduser(answer or default))
        if not os.path.isdir(where):
            if not url:
                out.append("{}: no checkout at {} and no url to clone".format(name, where))
                continue
            planrepos.clone(tree, name, url, where)
            out.append("{}: cloned {} into {}".format(name, url, where))
        planrepos.set_path(tree, name, where)
        out.append("{} -> {}".format(name, where))
    return out


def share_step(tree, url, tty, yes):
    """Offer to share `tree` through the empty repo `url` (asked when `url` is None
    and there is a TTY). Returns a line for the user, or None when nothing was asked."""
    import plansync
    if plansync.shared(tree):
        return "plan tree: shared through {}".format(
            plansync.git(tree, "remote", "get-url", "origin")[1])
    if url is None and tty:
        try:
            url = read_line("Is there a git repo for this plan tree (an empty one, e.g. "
                            "on GitHub)? URL, or empty to keep it local: ")
        except Refused:
            url = ""
    if not url:
        return "plan tree: local only (plans init --tree-repo URL shares it later)"
    if not confirm("Share {} through {} -- every plan change is committed and pushed "
                   "to its main?".format(tree, url), yes):
        return "plan tree: not shared"
    for line in name_repos(tree, tty, yes):
        say(line)
    try:
        return plansync.share(tree, url)
    except ValueError as problem:
        raise Refused(str(problem))


def run(args):
    import planwatch
    tty = sys.stdin is not None and sys.stdin.isatty()
    if args.join:
        joined = join_tree(args)
        args.plans_dir = args.plans_dir or joined
        for line in map_repos(joined, resolve(args.cwd or os.getcwd()), tty, args.yes):
            say(line)
    if args.show and args.write:
        raise Refused("--print and --write are exclusive")
    if args.write and not tty:
        raise Refused(
            "plans init --write needs a terminal on stdin: a plan tree is written by a "
            "person at one or by the planner. Run --print and hand its output to the planner.")
    write = args.write or (tty and not args.show)
    try:
        plans_dir = plantree.resolve_plans_dir(args.plans_dir, args.project)
    except plantree.Fenced as problem:
        raise Refused(str(problem))
    if not os.path.isdir(plans_dir):
        raise Refused("no plans directory: {}".format(plans_dir))
    plans = plantree.load(plans_dir)[0]
    project = planwatch.project_of(plans, args.project)
    if not project:
        raise Refused("pass --project: the tree has no single project")
    cwd = resolve(args.cwd or os.getcwd())
    if not os.path.isdir(cwd):
        raise Refused("no such directory: {}".format(cwd))
    spec = default_spec()
    answers, config_answers = parse_answers(spec, args.answer, cwd)
    root = choose_root(plans, project, cwd, roots_for(plans, project, cwd), args.root, tty)

    for entry in entries_of(spec, "question"):
        if entry["name"] not in answers and tty:
            answers[entry["name"]] = ask_question(entry, cwd)
    rendered = render(spec, answers, cwd)
    land = gather(spec, plans, cwd, answers, config_answers, tty)
    current = land_config(cwd, spec)
    problems = land_problems(land, current, cwd, spec)
    if problems:
        raise Refused("; ".join(problems))

    path = root["path"]
    with open(path, encoding="utf-8", newline="") as handle:
        old = handle.read()
    new, added, skipped, conflicts = merge(old, rendered)
    say("project {}, root {} ({}), cwd {}".format(project, root["plan"], root.get("status"), cwd))
    if conflicts:
        say("REFUSED: {} line(s) conflict with the root's own; nothing is written.".format(
            len(conflicts)))
        for key, line, existing in conflicts:
            say("  {}: {}\n    conflicts with: {}".format(key, line, existing))
        say("Change an existing line through the planner, then run init again.")
        return 1
    if root.get("status") not in GATE_STATUSES:
        say("Root status is {}: every gate init adds stays off until it is live, trial or "
            "redo. Init does not change it.".format(root.get("status")))
    if not has_pre_push(new):
        say("This root has no git:pre-push check: its round tasks run implement-only and "
            "are recorded unverified (round R11), unless another live plan with this cwd "
            "declares one.")
    say("\nroot file {}: {} line(s) to add, {} already there".format(
        path, len(added), len(skipped)))
    patch = diff(old, new, os.path.basename(path))
    if patch:
        sys.stdout.write(patch if patch.endswith("\n") else patch + "\n")
    else:
        say("  no change")

    say("\nside effects:")
    if toplevel(cwd) is None:
        say("  .gitignore: {} is not a git repo, nothing to ignore".format(cwd))
    elif ignore_state(cwd)[0]:
        say("  .gitignore: {} is already git-ignored".format(WORKTREES))
    else:
        say("  .gitignore: would ask to add {} (spawns stay NO-GO until it is ignored)".format(
            WORKTREES))
    changing = [e for e in land_entries(spec)
                if land.get(land_key(e)) not in (None, current[land_key(e)])]
    for entry in land_entries(spec):
        key = land_key(entry)
        value = land.get(key)
        if entry in changing:
            action = ("set to {}" if current[key] is None else "changed to {}").format(value)
        else:
            action = "kept {}".format(current[key])
        say("  {}: {}".format(entry["config"], action))
    say("  then: plans route, plans check")
    allowed = settings_allow(os.path.join(plantree.claude_dir(), "settings.json"),
                             os.path.join(cwd, ".claude", "settings.json"),
                             os.path.join(cwd, ".claude", "settings.local.json"))
    missing = [e["allow"] for e in entries_of(spec, "allow") if e["allow"] not in allowed]
    if not has_fence(cwd):
        say("  no project fence: {}/.claude/settings.json has no env.PLANS_DIR "
            "(plaude-project-fence); init does not write it".format(cwd))
    if missing:
        say("  advice, not written (permissions.allow in the user settings; the syntax of "
            "Workflow is unconfirmed, plaude-workflows D6): " + ", ".join(missing))
    if not write:
        say("\n--print: nothing written.")
        return 0

    say("")
    if added and confirm("Write {} line(s) to {}?".format(len(added), path), args.yes):
        write_text(path, new)
        say("wrote " + path)
    elif added:
        say("root file not written")
    result = offer_gitignore(cwd, lambda line, where: confirm(
        "Add {} to {}?".format(line, where), args.yes))
    say(result["message"])
    if changing:
        if confirm("Write {} to the repo's git config?".format(
                ", ".join(e["config"] for e in changing)), args.yes):
            for key, value, action in apply_land_config(cwd, land, spec):
                say("  plaude.land.{}: {} {}".format(key, action, value))
        else:
            say("git config not written; plaude-land refuses without plaude.land.test")
    route_code, check_code, found = finish(plans_dir)
    say("\n".join(found) if found else "plan tree is consistent")
    code, text = gate_state(plans_dir, cwd)
    say("\nGATES a spawn would see now (plans gate PreToolUse:Agent, exit {}):".format(code))
    say(text or "  (no output)")
    # Last, so the tree goes out with init's own lines in it.
    say("")
    say(share_step(plantree.project_dir(plans_dir, project), args.tree_repo, tty, args.yes))
    return check_code or (1 if route_code else 0)


def main(argv):
    args = parse_args(argv)
    try:
        return run(args)
    except InitError as error:
        sys.stderr.write("plans init: {}\n".format(error))
        return 2

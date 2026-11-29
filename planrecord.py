"""`plans record`: write a step's typed hand-off into its plan node.

One JSON object on stdin, `{"handoff": {...}, "verdict": {...}}`, `verdict`
optional. The shapes are the two schemas in `plaude-workflows` ("Step 2" (a)).
From the typed fields alone this sets the node's `status:`, appends an
`## Outcome <date>` block, and sets or removes the `last_attempt:` hold, in one
write. It never reads the node's prose and touches `note:` only when `--note <text>`
is given, in the same write: the caller names the commit there, and makes the `done`
vs `trial` call by passing a flag.

Nothing is written unless every check passes; a refusal is exit 2.
"""

import datetime
import json
import re

COMMIT = re.compile(r"^[0-9a-f]{7,40}$")
BASES = ("read", "inferred", "reported", "untested")
OUTPUT_MAX = 2000


class Refused(Exception):
    """Input or flags that must not be recorded; the message is for the caller."""


def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def is_text(value):
    return isinstance(value, str)


def list_of(test):
    return lambda value: isinstance(value, list) and all(test(item) for item in value)


def check_object(value, where, required, optional, kinds, errors):
    """Appends to `errors` for each way `value` is not `where`'s object: a missing
    required key, an unknown key (the schemas close their objects), or a key whose
    value fails its `kinds` test. False, with one error, if it is not an object."""
    if not isinstance(value, dict):
        errors.append("{}: not an object".format(where))
        return False
    for key in required:
        if key not in value:
            errors.append("{}: missing {}".format(where, key))
    for key in sorted(value):
        if key not in required and key not in optional:
            errors.append("{}: unknown key {}".format(where, key))
        elif key in kinds and not kinds[key](value[key]):
            errors.append("{}: {} has the wrong type".format(where, key))
    return True


def check_items(value, where, required, optional, kinds, errors, extra=None):
    """`check_object` for each element of the list `value`; `extra(item, label,
    errors)` adds a rule the plain key tests cannot say."""
    for i, item in enumerate(value):
        label = "{}[{}]".format(where, i)
        if check_object(item, label, required, optional, kinds, errors) and extra:
            extra(item, label, errors)


def measured_limit(item, label, errors):
    if is_text(item.get("output")) and len(item["output"]) > OUTPUT_MAX:
        errors.append("{}: output is over {} characters".format(label, OUTPUT_MAX))


def handoff_errors(handoff):
    errors = []
    kinds = {
        "plan": is_text, "finished": lambda v: isinstance(v, bool),
        "commit": lambda v: v is None or (is_text(v) and bool(COMMIT.match(v))),
        "files": list_of(is_text), "measured": lambda v: isinstance(v, list),
        "decided": lambda v: isinstance(v, list),
        "unverified": lambda v: isinstance(v, list),
    }
    required = ("plan", "finished", "commit", "files", "measured", "decided", "unverified")
    if not check_object(handoff, "handoff", required, (), kinds, errors):
        return errors
    for key, req, opt, item_kinds, extra in (
            ("measured", ("claim", "command", "exit", "output"), ("cwd",),
             {"claim": is_text, "command": is_text, "cwd": is_text, "exit": is_int,
              "output": is_text}, measured_limit),
            ("decided", ("decision", "why"), ("alternatives",),
             {"decision": is_text, "why": is_text, "alternatives": list_of(is_text)}, None),
            ("unverified", ("claim", "basis"), ("where",),
             {"claim": is_text, "basis": lambda v: v in BASES, "where": is_text}, None)):
        if isinstance(handoff.get(key), list):
            check_items(handoff[key], "handoff." + key, req, opt, item_kinds, errors, extra)
    return errors


def verdict_errors(verdict):
    errors = []
    kinds = {"plan": is_text, "verdict": lambda v: v in ("pass", "fail"),
             "ran": lambda v: isinstance(v, list),
             "disagreements": lambda v: isinstance(v, list),
             "landed": lambda v: v is None or (is_text(v) and COMMIT.match(v) is not None)}
    if not check_object(verdict, "verdict", ("plan", "verdict", "ran", "disagreements"),
                        ("landed",), kinds, errors):
        return errors
    if isinstance(verdict.get("ran"), list):
        check_items(verdict["ran"], "verdict.ran", ("command", "exit", "output"), (),
                    {"command": is_text, "exit": is_int, "output": is_text}, errors)
    if isinstance(verdict.get("disagreements"), list):
        check_items(verdict["disagreements"], "verdict.disagreements",
                    ("field", "item", "observed"), (),
                    {"field": is_text, "item": is_text, "observed": is_text}, errors)
    return errors


def parse(data):
    """The `(handoff, verdict)` in stdin's bytes, or `Refused` naming every fault."""
    try:
        body = json.loads(data.decode("utf-8"))
    except ValueError as error:
        raise Refused("stdin is not JSON: {}".format(error))
    errors = []
    check_object(body, "input", ("handoff",), ("verdict",), {}, errors)
    if errors:
        raise Refused("\n".join(errors))
    errors.extend(handoff_errors(body["handoff"]))
    if "verdict" in body:
        errors.extend(verdict_errors(body["verdict"]))
    if not errors and "verdict" in body and body["verdict"]["plan"] != body["handoff"]["plan"]:
        errors.append("verdict.plan {} is not handoff.plan {}".format(
            body["verdict"]["plan"], body["handoff"]["plan"]))
    if errors:
        raise Refused("\n".join(errors))
    return body["handoff"], body.get("verdict")


def decide(handoff, verdict, done, trial, live=False):
    """`(status, hold)` from the typed fields. `hold` is "fail" to set the key,
    False to remove it, None to leave it. A flag is only the planner's call
    between `done`, `trial` and `live` (one step of a longer node finished) for a
    finished, not-failed step; anywhere else it contradicts the fields and is
    refused rather than ignored."""
    flag = "done" if done else "trial" if trial else "live" if live else None
    failed = verdict is not None and verdict["verdict"] == "fail"
    hold = "fail" if failed else (False if verdict is not None else None)
    if not handoff["finished"] or failed:
        if flag:
            raise Refused("--{} on a step that is not finished and passed".format(flag))
        return "live", hold
    if flag is None:
        raise Refused("a finished step needs --done, --trial or --live")
    return flag, hold


def fence(text):
    """A code fence longer than any backtick run in `text`."""
    longest = max([len(run) for run in re.findall(r"`+", text)] + [2])
    return "`" * (longest + 1)


def output_lines(text):
    marks = fence(text)
    return (["  - output:", "    " + marks] + ["    " + line for line in text.split("\n")]
            + ["    " + marks])


def render(handoff, verdict, date):
    """The `## Outcome` block, from the fields and nothing else."""
    out = ["", "## Outcome " + date, ""]
    out.append("- commit: " + ("`{}`".format(handoff["commit"]) if handoff["commit"]
                               else "none"))
    out.append("- finished: " + ("yes" if handoff["finished"] else "no"))
    if verdict is not None:
        out.append("- verdict: " + verdict["verdict"])
    out += ["", "files:"]
    out.extend("- `{}`".format(path) for path in handoff["files"])
    if not handoff["files"]:
        out.append("- none")
    out += ["", "measured:"]
    for item in handoff["measured"]:
        out.append("- " + item["claim"])
        out.append("  - command: `{}`{}".format(
            item["command"], " (cwd `{}`)".format(item["cwd"]) if "cwd" in item else ""))
        out.append("  - exit: {}".format(item["exit"]))
        out.extend(output_lines(item["output"]))
    if not handoff["measured"]:
        out.append("- none")
    out += ["", "decided:"]
    for item in handoff["decided"]:
        out.append("- {} -- {}".format(item["decision"], item["why"]))
        for alternative in item.get("alternatives", []):
            out.append("  - alternative: " + alternative)
    if not handoff["decided"]:
        out.append("- none")
    out += ["", "unverified:"]
    for item in handoff["unverified"]:
        where = ", " + item["where"] if "where" in item else ""
        out.append("- {} ({}{})".format(item["claim"], item["basis"], where))
    if not handoff["unverified"]:
        out.append("- none")
    if verdict is not None:
        out += ["", "verifier ran:"]
        for item in verdict["ran"]:
            out.append("- `{}`".format(item["command"]))
            out.append("  - exit: {}".format(item["exit"]))
            out.extend(output_lines(item["output"]))
        if not verdict["ran"]:
            out.append("- none")
        out += ["", "disagreements:"]
        for item in verdict["disagreements"]:
            out.append("- {}: {} -- observed {}".format(
                item["field"], item["item"], item["observed"]))
        if not verdict["disagreements"]:
            out.append("- none")
    return "\n".join(out) + "\n"


def recorded(text, commit):
    """Whether an Outcome block in `text` already names `commit`."""
    return commit is not None and "\n- commit: `{}`\n".format(commit) in text


def rewrite(text, updates):
    """`text` with each frontmatter key in `updates` set, or removed when its value
    is None. An existing key keeps its line; a new one goes before the closing fence."""
    lines = text.split("\n")
    if lines[0].strip() != "---":
        raise Refused("no frontmatter")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise Refused("unterminated frontmatter")
    for key, value in updates.items():
        at = [i for i in range(1, end)
              if lines[i].partition(":")[1] and lines[i].partition(":")[0].strip() == key]
        if value is None:
            for i in reversed(at):
                del lines[i]
                end -= 1
        elif at:
            lines[at[0]] = "{}: {}".format(key, value)
        else:
            lines.insert(end, "{}: {}".format(key, value))
            end += 1
    return "\n".join(lines)


def record(plans, data, done, trial, no_hold, today=None, note=None, live=False):
    """Records stdin's `data` into the plan it names, then writes the status roll-up
    of its ancestors (`plantree.with_rollup`); returns the line to print.
    `today` is the heading's date, for tests."""
    handoff, verdict = parse(data)
    plan = plans.get(handoff["plan"])
    if plan is None:
        raise Refused("handoff.plan is not a known plan: {}".format(handoff["plan"]))
    if [done, trial, live].count(True) > 1:
        raise Refused("--done, --trial and --live are exclusive")
    status, hold = decide(handoff, verdict, done, trial, live)
    import plantree
    problems = plantree.status_write_problems(plans, plan["plan"], status)
    if problems:
        raise Refused("refused: setting {} to {} -- {}".format(
            plan["plan"], status, "; ".join(l.strip() for l in problems)))
    with open(plan["path"], encoding="utf-8") as handle:
        text = handle.read()
    if recorded(text, handoff["commit"]):
        raise Refused("{} already records commit {}".format(plan["plan"], handoff["commit"]))
    updates = {"status": status}
    if note is not None:
        if not note.strip() or "\n" in note or "\r" in note:
            raise Refused("--note must be one non-empty line")
        updates["note"] = note.strip()
    if hold == "fail" and not no_hold:
        updates["last_attempt"] = "fail"
    elif hold is not None:
        updates["last_attempt"] = None
    date = today or datetime.date.today().isoformat()
    text = rewrite(text, updates).rstrip("\n") + "\n" + render(handoff, verdict, date)
    import planlock
    with planlock.writable(plan["path"]), open(plan["path"], "w", encoding="utf-8") as handle:
        handle.write(text)
    after = dict(plans)
    after[plan["plan"]] = dict(plan, status=status)
    plantree.write_rollup(plans, plantree.with_rollup(after, [plan["plan"]])[1])
    held = " (held)" if updates.get("last_attempt") else ""
    return "recorded {}: status {}{}".format(plan["plan"], status, held)

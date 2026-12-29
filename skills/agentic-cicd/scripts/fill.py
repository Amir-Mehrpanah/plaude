"""fill.py <values.json> <out dir>: the templates with [[NAME]] replaced by the project's values.
<out>/repo mirrors the repository, <out>/rulesets is for gh api. A list fills a line of its own, one line an item.
BASE is the branch each beta-<issue> starts from and is merged into, main if left out.
TRY is the command that installs a beta, BACK the one that goes back to BASE; git commands if left out.
In YAML and JSON a text is escaped for the double quotes its template puts around it."""
import json
import pathlib
import re
import sys

TEMPLATES = pathlib.Path(__file__).resolve().parent.parent / "templates"
# What agent.md needs in every project. After TEST and AGENT_COMMANDS, it is the list in both agent.md and agent.yml.
COMMANDS = ["git *", "date *", "sleep *", "gh pr create *", "gh pr edit *", "gh pr list *", "gh pr view *",
            "gh pr checks *", "gh pr merge --squash --match-head-commit *",
            "gh run list *", "gh run view *", "gh issue comment *"]
COMMAND = r"""[\w./][^'"`,;&|<>()$\\\n]*"""  # stands in the agent's --allowedTools
BRANCH = r"[\w./@+-]+"  # stands in shell commands
LISTS = {"AGENT_COMMANDS", "AGENT_SETUP", "BUG_FIELDS", "CHECKS", "PROTECTED", "TEST_MATRIX", "TEST_SETUP"}
TEXTS = {"BASE": BRANCH, "FORM_NOTE": ".+", "PROJECT": ".+", "MODEL": r"[\w.-]+",
         "OWNER": r"[\w-]+",  # stands in a workflow expression
         "TEST": COMMAND,
         "TRY": r"[^`\n]*beta-<issue>[^`\n]*", "BACK": r"[^`\n]+"}  # stand between backticks in agent.md


def check(values):
    for name in sorted(LISTS):
        lines = values.get(name)
        if not isinstance(lines, list) or not all(isinstance(line, str) and "\n" not in line for line in lines):
            sys.exit(f"fill.py: {name} must be a list of lines, [] if there are none; it is {json.dumps(lines)}")
    for command in values["AGENT_COMMANDS"]:
        if not re.fullmatch(COMMAND, command):
            sys.exit(f"fill.py: AGENT_COMMANDS must be commands that match {COMMAND}; one is {json.dumps(command)}")
    for name, form in TEXTS.items():
        text = values.get(name)
        if not isinstance(text, str) or not re.fullmatch(form, text):
            sys.exit(f"fill.py: {name} must be one line of text that matches {form}; it is {json.dumps(text)}")


def fill(text, values, quoted):
    checks = [json.dumps({"context": name, "integration_id": 15368}) for name in values["CHECKS"]]  # 15368: GitHub Actions
    commands = [values["TEST"]] + values["AGENT_COMMANDS"] + COMMANDS
    values = dict(values, CHECKS=[check + "," for check in checks[:-1]] + checks[-1:],
                  COMMANDS=commands,
                  ALLOWED=[f'--allowedTools "Bash({command})"' for command in commands])
    text = re.sub(r"(?m)^( *)\[\[([A-Z_]+)\]\]\n",
                  lambda m: "".join((m[1] + line).rstrip() + "\n" for line in values[m[2]]), text)
    return re.sub(r"\[\[([A-Z_]+)\]\]", lambda m: json.dumps(values[m[1]], ensure_ascii=False)[1:-1] if quoted else values[m[1]], text)


if __name__ == "__main__":
    given = {"BASE": "main", **json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))}
    given = {"TRY": "git fetch && git switch --detach origin/beta-<issue>", "BACK": f"git switch {given['BASE']}", **given}
    check(given)
    for source in sorted(p for p in TEMPLATES.rglob("*") if p.is_file()):
        target = pathlib.Path(sys.argv[2]) / source.relative_to(TEMPLATES)
        target.parent.mkdir(parents=True, exist_ok=True)
        quoted = source.suffix in (".yml", ".json")
        target.write_text(fill(source.read_text(encoding="utf-8"), given, quoted), encoding="utf-8")
        print(target)

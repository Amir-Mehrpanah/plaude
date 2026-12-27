"""fill.py <values.json> <out dir>: the templates with [[NAME]] replaced by the project's values.
<out>/repo mirrors the repository, <out>/rulesets is for gh api. A list fills a line of its own, one line an item.
In YAML and JSON a text is escaped for the double quotes its template puts around it."""
import json
import pathlib
import re
import sys

TEMPLATES = pathlib.Path(__file__).resolve().parent.parent / "templates"
LISTS = {"AGENT_SETUP", "BUG_FIELDS", "CHECKS", "PROTECTED", "TEST_MATRIX", "TEST_SETUP"}
TEXTS = {"BETA": ".+", "FORM_NOTE": ".+", "MAIN": ".+", "PROJECT": ".+",
         "OWNER": r"[\w-]+",  # stands in a workflow expression
         "TEST": r"""[^'"`,;&|<>()$\\\n]+"""}  # stands in the agent's --allowedTools


def check(values):
    for name in sorted(LISTS):
        lines = values.get(name)
        if not isinstance(lines, list) or not all(isinstance(line, str) and "\n" not in line for line in lines):
            sys.exit(f"fill.py: {name} must be a list of lines, [] if there are none; it is {json.dumps(lines)}")
    for name, form in TEXTS.items():
        text = values.get(name)
        if not isinstance(text, str) or not re.fullmatch(form, text):
            sys.exit(f"fill.py: {name} must be one line of text that matches {form}; it is {json.dumps(text)}")


def fill(text, values, quoted):
    checks = [json.dumps({"context": name, "integration_id": 15368}) for name in values["CHECKS"]]  # 15368: GitHub Actions
    values = dict(values, CHECKS=[check + "," for check in checks[:-1]] + checks[-1:])
    text = re.sub(r"(?m)^( *)\[\[([A-Z_]+)\]\]\n",
                  lambda m: "".join((m[1] + line).rstrip() + "\n" for line in values[m[2]]), text)
    return re.sub(r"\[\[([A-Z_]+)\]\]", lambda m: json.dumps(values[m[1]], ensure_ascii=False)[1:-1] if quoted else values[m[1]], text)


if __name__ == "__main__":
    given = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
    check(given)
    for source in sorted(p for p in TEMPLATES.rglob("*") if p.is_file()):
        target = pathlib.Path(sys.argv[2]) / source.relative_to(TEMPLATES)
        target.parent.mkdir(parents=True, exist_ok=True)
        quoted = source.suffix in (".yml", ".json")
        target.write_text(fill(source.read_text(encoding="utf-8"), given, quoted), encoding="utf-8")
        print(target)

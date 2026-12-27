"""fill.py <values.json> <out dir>: the templates with [[NAME]] replaced by the project's values.
<out>/repo mirrors the repository, <out>/rulesets is for gh api. A list fills a line of its own, one line an item."""
import json
import pathlib
import re
import sys

TEMPLATES = pathlib.Path(__file__).resolve().parent.parent / "templates"


def fill(text, values):
    checks = [json.dumps({"context": name, "integration_id": 15368}) for name in values["CHECKS"]]  # 15368: GitHub Actions
    values = dict(values, CHECKS=[check + "," for check in checks[:-1]] + checks[-1:])
    text = re.sub(r"(?m)^( *)\[\[([A-Z_]+)\]\]\n",
                  lambda m: "".join((m[1] + line).rstrip() + "\n" for line in values[m[2]]), text)
    return re.sub(r"\[\[([A-Z_]+)\]\]", lambda m: values[m[1]], text)


if __name__ == "__main__":
    given = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
    for source in sorted(p for p in TEMPLATES.rglob("*") if p.is_file()):
        target = pathlib.Path(sys.argv[2]) / source.relative_to(TEMPLATES)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(fill(source.read_text(encoding="utf-8"), given), encoding="utf-8")
        print(target)

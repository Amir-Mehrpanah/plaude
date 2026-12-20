#!/usr/bin/env python3
"""UserPromptSubmit hook: the user's /kw keywords, matched in the prompt without being named.

Loads the keywords visible in the current plaude project (that project's plus the global
ones) through the kw skill's own script (skills/kw/scripts/kw.py: same file, same parser,
same project detection, the hook's `cwd` standing in for the working directory). Each
keyword and alias is matched verbatim: case-insensitive, whole words only, any run of
whitespace standing for a space ("tea break" matches "Tea  break", not "steatea break").
For each matched keyword (once, in prompt order, capped) it adds one line of context:

    Keyword match (from /kw): "<keyword>": <meaning>. Full procedure: <ref>. Follow it.

A prompt that is a /kw command itself is skipped. No match prints nothing. Any error
fails open (exit 0, no output). Standard library only, no network.
"""
import importlib.util
import json
import os
import re
import sys

MAX_MATCHES = 8
MAX_MEANING = 400
MAX_TOTAL = 4000
KW_COMMAND = re.compile(r"\s*/kw(\s|$)")


def load_kw():
    """kw.py from this checkout (hooks/../skills/kw/scripts), else the installed skill."""
    here = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    config = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")
    for path in (os.path.join(here, "skills", "kw", "scripts", "kw.py"),
                 os.path.join(config, "skills", "kw", "scripts", "kw.py")):
        if os.path.isfile(path):
            spec = importlib.util.spec_from_file_location("plaude_kw", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    return None


def pattern(name):
    words = name.split()
    if not words:
        return None
    return re.compile(r"(?<!\w)" + r"\s+".join(re.escape(w) for w in words) + r"(?!\w)",
                      re.IGNORECASE)


def visible(kw, entries, cwd):
    project = kw.detect_project(cwd)
    want = {"global"} | ({project.lower()} if project else set())
    return [e for e in entries if (e.get("scope") or "global").strip().lower() in want]


def matches(kw, entries, prompt):
    """[(position, entry, matched name)], first hit per entry, in prompt order."""
    found = []
    for e in entries:
        best = None
        for name in [e["keyword"]] + kw.aliases(e):
            rx = pattern(name)
            hit = rx.search(prompt) if rx else None
            if hit and (best is None or hit.start() < best[0]):
                best = (hit.start(), e, name)
        if best:
            found.append(best)
    found.sort(key=lambda item: item[0])
    return found[:MAX_MATCHES]


def line(e, name):
    label = '"%s"' % e["keyword"]
    if name.lower() != e["keyword"].lower():
        label = '"%s" (alias of "%s")' % (name, e["keyword"])
    meaning = " ".join((e.get("meaning") or "").split())
    if len(meaning) > MAX_MEANING:
        meaning = meaning[:MAX_MEANING - 3].rstrip() + "..."
    text = "Keyword match (from /kw): %s: %s." % (label, meaning.rstrip(".") or "(no meaning)")
    ref = (e.get("ref") or "").strip()
    if ref:
        text += " Full procedure: %s." % os.path.abspath(os.path.expanduser(ref))
    return text + " Follow it."


def context(data):
    prompt = data.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip() or KW_COMMAND.match(prompt):
        return None
    kw = load_kw()
    if kw is None:
        return None
    _, entries = kw.load()
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else None
    lines, total = [], 0
    for _, e, name in matches(kw, visible(kw, entries, cwd), prompt):
        text = line(e, name)
        if total + len(text) > MAX_TOTAL:
            break
        lines.append(text)
        total += len(text) + 1
    return "\n".join(lines) or None


def main():
    try:
        data = json.loads(sys.stdin.read() or "{}")
        text = context(data) if isinstance(data, dict) else None
        if text:
            sys.stdout.write(json.dumps({"hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit", "additionalContext": text}}) + "\n")
    except BaseException:  # fail open: never block or disturb a prompt
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

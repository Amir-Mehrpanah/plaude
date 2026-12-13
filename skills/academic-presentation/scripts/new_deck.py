#!/usr/bin/env python3
"""Create a new deck folder from the bundled template.

Usage:
    python3 new_deck.py <target_dir> [--title "Talk title"]

Copies assets/deck-template/ (engine, components, starter slides, snap and voice control, serve.py and the
start-deck.command launcher) into <target_dir> and writes a .gitignore for secrets and large downloads.
Refuses to overwrite a non-empty folder.
"""
import argparse
import html
import shutil
import sys
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "deck-template"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="folder to create (e.g. ./presentation)")
    ap.add_argument("--title", default=None, help="text for the <title> tag")
    args = ap.parse_args()

    target = Path(args.target).expanduser().resolve()
    if target.exists() and any(target.iterdir()):
        print(f"error: {target} exists and is not empty", file=sys.stderr)
        return 1
    shutil.copytree(TEMPLATE, target, dirs_exist_ok=True)

    if args.title:
        index = target / "index.html"
        text = index.read_text(encoding="utf-8")
        text = text.replace("<title>Talk Title</title>", f"<title>{html.escape(args.title)}</title>", 1)
        index.write_text(text, encoding="utf-8")

    gi = target / ".gitignore"
    if not gi.exists():
        gi.write_text(".env\ndist/\nassets/vosk*\n.DS_Store\n", encoding="utf-8")
    (target / "start-deck.command").chmod(0o755)

    print(f"created {target}")
    for p in sorted(target.rglob("*")):
        if p.is_file():
            print("  ", p.relative_to(target))
    print("\nnext: edit index.html (slides) and slides.js (animations); preview with")
    print(f"  cd {target} && python3 serve.py 8765 .      (or double-click start-deck.command)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

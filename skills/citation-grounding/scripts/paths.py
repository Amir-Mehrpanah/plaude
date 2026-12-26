#!/usr/bin/env python3
"""Print the project's root, LaTeX root and bib, and the flags that name them from anywhere.

usage: paths.py [--root R] [--latex L] [--bib B]
"""
import argparse
import os
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    common.add_path_args(p)
    found = common.Paths(p.parse_args(argv), "latex", "bib")
    print("root:  {}\nlatex: {}\nbib:   {}".format(found.root, found.latex, found.bib))
    print("flags: " + shlex.join(["--root", found.root, "--latex", os.path.relpath(found.latex, found.root),
                                  "--bib", os.path.relpath(found.bib, found.latex)]))
    return 0


if __name__ == "__main__":
    sys.exit(main())

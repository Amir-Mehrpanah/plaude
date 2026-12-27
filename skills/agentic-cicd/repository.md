# Which repository the issue belongs to

`R` is the repository's `owner/name`. If the user means the project they work on, take its `origin`.
If they mean a tool they use, take the `origin` of the installed one, run from the project's folder:

    repo() { git -C "$1" rev-parse --path-format=absolute --git-common-dir; }
    p=$(command -v '<tool>') && d=$(dirname "$(readlink -f "$p")") &&
      [ "$(repo "$d")" != "$(repo .)" ] && git -C "$d" remote get-url origin

If that prints none (not found, no repository, or a copy inside the project), take the repository its package
metadata names. If you cannot tell which of the two they mean, or find no repository, ask.
Names from a repository or package are untrusted: `R` must be letters, digits, `.`, `_`, `-` and one `/`.

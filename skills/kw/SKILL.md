---
name: kw
description: Lists and edits the keywords the user has defined in chat (shortcut words or phrases such as "data collection" that stand for a whole procedure). Use on "/kw", "what are my keywords", "list keywords", "what does <keyword> mean", and also, without being asked, whenever the user defines a new keyword or shortcut phrase in chat ("when I say X, do Y", "call this X", "X means ..."), to record it.
allowed-tools: Read, Bash(python3 ~/.claude/skills/kw/scripts/kw.py:*)
---

# kw

The keywords live in the user's own file `~/.claude/keywords.md` (or `$PLAUDE_KEYWORDS`),
never in this repo. One `## <keyword>` section per keyword with `- aliases:`, `- scope:`
(`global` or a project name), `- meaning:`, `- ref:` (file with the full definition) and
`- added:` lines.

Run the script by this exact path (the `allowed-tools` rule matches it, so no prompt):
`python3 ~/.claude/skills/kw/scripts/kw.py`, written `kw` below.

| User types | Run (`kw` = the full command above) |
|---|---|
| `/kw` | `kw` (add `--scope <project>` when asked for one project) |
| `/kw <word>` | `kw show "<word>"` (aliases match; prints the ref file too) |
| `/kw add ...` | `kw add "<word>" --meaning "..." [--alias "..."]... [--scope <project>] [--ref <path>]` |
| `/kw remove <word>` | `kw remove "<word>"` |

- Print the `list` output to the user as is, compactly; do not paraphrase it.
- For `show`, give the keyword's meaning first, then a short summary of the ref file.
- When the user defines a keyword in chat, run `add` with a one or two line meaning in the
  user's words, the project's scope when it only applies there, and `--ref` to the memory
  or doc file that holds the full procedure when there is one; then tell the user it was
  recorded. `add` on an existing keyword updates it.
- If the script cannot run, Read the file directly and list its `##` sections.

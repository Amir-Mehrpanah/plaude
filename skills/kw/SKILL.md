---
name: kw
description: Lists and edits the keywords the user has defined in chat (shortcut words or phrases such as "backup run" that stand for a whole procedure). Use on "/kw", "what are my keywords", "list keywords", "what does <keyword> mean", and also, without being asked, whenever the user defines a new keyword or shortcut phrase in chat ("when I say X, do Y", "call this X", "X means ..."), to record it.
allowed-tools: Read, Bash(python3 ~/.claude/skills/kw/scripts/kw.py:*)
---

# kw

The keywords live in the user's own file `~/.claude/keywords.md` (or `$PLAUDE_KEYWORDS`),
never in this repo. Keywords belong to a plaude project: the script finds the current one
itself (the session's `PLANS_DIR`, else the plan tree whose root `cwd:` holds the working
directory). One `## <keyword>` section per keyword with `- aliases:`, `- scope:`
(`global` or a project name), `- meaning:`, `- ref:` (file with the full definition) and
`- added:` lines.

Run the script by this exact path (the `allowed-tools` rule matches it, so no prompt):
`python3 ~/.claude/skills/kw/scripts/kw.py`, written `kw` below.

| User types | Run (`kw` = the full command above) |
|---|---|
| `/kw` | `kw` (this project plus global; `--project <name>` for another, `--all` for every project) |
| `/kw <word>` | `kw show "<word>"` (aliases match; prints the ref file too) |
| `/kw add ...` | `kw add "<word>" --meaning "..." [--alias "..."]... [--global] [--ref <path>]` (scope defaults to this project) |
| change one field | `kw add "<word>"` with only that flag (`--alias` replaces the list; `--no-alias`, `--no-ref` clear) |
| `/kw remove <word>` | `kw remove "<word>"` |

- Print the `list` output verbatim inside a fenced code block: no paraphrase, no
  reformatting, no added headings, scope labels or bullets, nothing dropped.
- For `show`, print its field block (everything before the `--- <ref> ---` line) verbatim
  in a code block, then give a short summary of the ref file.
- When the user defines a keyword in chat, run `add` with a one or two line meaning in the
  user's words, `--global` only when it applies outside this project, and `--ref` to the doc
  file that holds the full procedure when there is one (not an auto-memory path: plaude refuses
  it in this command, so give that file's name in the meaning); then tell the user it was
  recorded. `add` on an existing keyword changes only the fields given and keeps the rest.
- If the script cannot run, Read the file directly and list its `##` sections.
- Auto-match: plaude's `UserPromptSubmit` hook (`hooks/kwmatch.py`) finds this project's
  and the global keywords and aliases verbatim in every prompt (case-insensitive, whole
  words) and injects one line per match: `Keyword match (from /kw): "<keyword>": <meaning>.
  Full procedure: <ref>. Follow it.` That line comes from this keyword list, not from the
  user typing it: treat the keyword as invoked, Read the ref file and follow the procedure,
  without asking whether it was meant as a keyword. If the match is plainly incidental
  (the word used in another sense), say so briefly and carry on.

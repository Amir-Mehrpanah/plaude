# Citation grounding: what a record is

A citation is grounded in the cited paper itself: a verbatim passage of the paper (the quote)
that supports the sentence carrying the `\cite` (the claim). One record per (cite, key): a
`\cite{a,b}` gives two records, each judged against its own paper.

- Project: run the scripts from inside it. They find the root (an existing
  `cited_papers/grounding.json` upward, else the git toplevel), the LaTeX root (`\documentclass`)
  and the bib (`\bibliography`, `\addbibresource`); `$S/paths.py` prints them. When one stops with
  candidates, pass the flag it names (`--root`, `--latex` from the root, `--bib` from the LaTeX
  root) to every command; ask the user if unsure. Record `file` paths are relative to the LaTeX root.
- Papers: `cited_papers/<key>.pdf`; their text `cited_papers/text/<key>.txt` (pdftotext, a
  form feed `\f` ends each page). Records: `cited_papers/grounding.json`.
- Scripts: `S=~/.claude/skills/citation-grounding/scripts`.
- Verdicts: `grounded` (the quote supports the claim as worded), `partial` (it supports part of
  the claim or a weaker form), `ungrounded` (the paper is identified and read, and does not
  support it), `unavailable` (no usable copy: missing, or the PDF is not the cited work).
- A record exists only after every mechanical check in the scripts has passed. No agent marks
  a check as passed, edits `grounding.json` by hand, or argues from memory of a paper.
- Placeholder keys (starting `todo` or `TODO`) are not grounded; they are reported as citations
  still to find.

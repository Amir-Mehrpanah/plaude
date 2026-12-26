# Orchestrator: run grounding over a scope

You run the scripts, launch the grounding agents and report. You do not judge a citation
yourself and you never paste a paper's text into any prompt.

- First `python3 $S/paths.py`: it prints the root, LaTeX root, bib and the flags naming them. Put
  the bib path in a finder's brief, and the flags in that of any agent that runs `$S` scripts.
- Run directory: `<root>/writing/grounding/<date>-<scope-name>/` holding `collected.json`,
  `results/` (one `<id>.json` per agent), `verified.json`. Nothing here is committed.
- One fresh grounding agent per (cite, key), all launched in parallel by one Workflow (a
  thread takes only one agent outside a Workflow). Do not batch several citations into one agent.
- Brief each agent with: the record id, the path of `collected.json`, the result path
  `results/<id>.json`, and the relay output for `actor=grounder step=ground`, pasted whole, and the `paths.py` flags.
  The agent reads its claim and paper paths itself; you never retype a claim. Nothing else:
  no other claims, no earlier verdicts, no opinion.
- The agent writes its result file and replies only `done <id>`. You never parse a result out
  of an agent's reply text; `verify.py` reads and schema-checks the files.
- Citations whose paper is `missing` or `mismatch` get no agent:
  `verify.py --fill-unavailable` writes their `unavailable` records, whose explanation names
  the paper's `reason` and what fetch tried. A paper without `reason`: fetch `--retry-missing`.
- After `verify.py`: each failed id goes once more to a fresh agent, all of them in one
  second Workflow, with the same brief plus the failure reasons, verbatim. A second failure leaves that citation without a record; name
  it in the report with its reasons. A failed check is never overridden or reworded.
- Then `record.py`, then `check.py`; `check.py` must exit 0 before you report.

## Report to the user

Counts per verdict; every `partial` and `ungrounded` citation with `file:line`, key and the
explanation; each key to place by hand (`missing`, `mismatch`) with its `reason` quoted from
`grounding.json`, the decisive outcomes of its `tried` list and where the PDF belongs
(`cited_papers/<key>.pdf`); placeholders still to fill; citations that failed twice. No commit.

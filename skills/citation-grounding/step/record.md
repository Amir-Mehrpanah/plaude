# Step record: write grounding.json

`python3 $S/record.py <run>/verified.json`, then `python3 $S/check.py`.

- `record.py` re-runs every check on the passed records; if any fails it merges nothing and
  prints the reasons. Otherwise it merges under a lock and writes atomically: a record replaces
  the stored one with the same id, and stored records whose cite is gone (file missing, anchor
  no longer in the file, key no longer cited there) are dropped. A record whose sentence changed
  but whose cite remains is kept; it is stale and the next run redoes it.
  A new record drops the stale one of the same file, key and `\cite` (located by the anchors),
  whatever its old id. `papers` not in the bib, not candidates and cited by no record are pruned.
- `check.py` must exit 0. A failure is reported to the user with its reasons, never fixed by
  editing `grounding.json` by hand.
- `cited_papers/*.pdf` and `cited_papers/text/` are git-ignored; `grounding.json` is small and
  may be committed by the user. Do not commit.
- The user's decision overrides the check's verdict only through `accept.py ID --by NAME
  [--note "their words"]` (undo: `--undo`): the record becomes `grounded`, keeps the check's
  verdict in `assessed` and its quote; never edit a verdict by hand.
- Records written while key lists still counted get their id and hash upgraded on load;
  `migrate_keylists.py [--dry-run]` writes that upgrade to the file once, for other readers.

Format: `{"version": 1, "papers": {<key>: ...}, "citations": [...]}`. Any reader may use it (the
review desk, if installed, draws an icon per verdict); nothing here needs one.

- Citation: strings `id`, `file`, `anchor`, `key`, `claim`, `claim_sha256`, `verdict`, `quote`,
  `explanation`, `checked` (YYYY-MM-DD); `line`; `page` (from 1, null without a quote). Accepted
  ones add `accepted` (`{by, date, note}`) and `assessed`. `id`: the first 12 hex digits of the
  sha256 of file, key and claim (key lists emptied), joined by newlines.
- Paper: `pdf` (from the root), `source` (url or empty), `status`; as step fetch says, `reason`,
  `tried`, `candidate`, `candidate_bib`.

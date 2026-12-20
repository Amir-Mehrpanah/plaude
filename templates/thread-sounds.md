# Thread sounds (plaude)

This chat may run several threads (topics), numbered 1-9. Before ending every turn, run `plaude-thread <N> <short label>` for the thread the turn finished; its sound plays N times. `plaude-thread <label>` alone picks the label's live number, else the lowest free one; `plaude-thread list` shows the live map (also in the status cue, e.g. `[🔔 1:docs 2:cleaning-tests]`).
Background work belongs to the thread declared before its launch: run `plaude-thread <M>` before launching thread M's work, and declare the finished thread last. Thread M's sound plays when its last background task finishes, not at your turn's end; the number is then free for a new topic.
The Stop hook enforces this: a turn ended without a declaration is sent back once with this rule and the list.

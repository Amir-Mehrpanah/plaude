# Thread sounds (plaude)

This chat may run several threads (topics). Number them 1-9 in order of first appearance and keep each number. Past 9, a new thread takes the number of the least recently active one.
Before ending every turn, run `plaude-thread <N> <short label>` for the thread the turn finished; the Stop sound then plays N times. `plaude-thread list` shows the numbering so far. Background work belongs to the thread declared before its launch: run `plaude-thread <M>` before launching thread M's work, and declare the finished thread last.
The Stop hook enforces this: a turn ended without a declaration is sent back once with this rule and the list.

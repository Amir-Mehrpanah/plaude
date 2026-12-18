# Batch: several units in one run

## Rules

1. Within a run, units of the same file run in order: each writer sees the previous unit's final
   text. Across runs, two runs never write the same unit, or a unit and one above or below it;
   different paragraphs of one file may be written at once, since each write is an exact
   replacement of the writer's own paragraph or a locked insert.
2. Units of different files may run in parallel.
3. Unit boundaries are fixed for the whole run. A writer edits its own unit only; a problem in a
   neighbour is parked for that neighbour's round, not fixed in place.
4. Every unit has its own ledger and its own cap (writer rounds up to twice its sentence count);
   what is left at the cap is reported, never looped silently.
5. A decision the user settled for one unit holds for every unit of the run; an item that re-asks it
   is dropped.
6. Before a large run (more than about ten units), tell the user the estimated number of agent calls
   and wait for a go-ahead.
7. The report covers every unit, numbered by unit, with questions grouped under the unit they
   concern.
8. A change with several parts is delegated as a chain of small steps, not one long agent: each step
   one concern (one module, one pane, one write path), with its own unit tests and its own commit;
   the next step starts from the previous commit. Fully specified steps run on the cheaper model;
   the orchestrator reports between steps. A step that would run long or touch many files is split
   further before launch.
9. Independent tasks never share one agent: each gets its own agent, launched together in one
   message. A workflow holds one task's own fan-out (one review across dimensions), never unrelated
   jobs. Dependent steps of one task stay a chain (rule 8).
10. Every step must fit in the agent time limit (PLAUDE_AGENT_TIME_LIMIT seconds, default 10 minutes); a hook stops longer agents.

## Workflow code

- Ordering units within a file, fan-out across files, one ledger per unit, the per-unit cap.
- The cost estimate: a count of the planned calls from the number of units, rounds and roles.
- The per-unit write lock (`wfstore.py lock`): a run on a unit, or one above or below it, that another run is writing halts at load; the short per-file lock of each insert (rule 1 across runs).

## Judgement (orchestrating model)

- Whether a neighbour problem belongs to the unit being worked on or is parked.
- Telling the user the estimate and reading the reply.
- Which tasks are independent (own agents, in parallel) and which depend on another (a chain).

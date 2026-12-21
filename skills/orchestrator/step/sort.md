# Sort: user text into threads, tasks and agents

Run on every user message, before any launch. Hooks enforce the names, the one-agent rule and
the ring; this step decides what goes where.

## Judgement (orchestrating model)

1. Split the message into pieces of work. Each piece goes to the live thread whose topic it
   continues (`plaude-thread list`), else to a new thread with a short label.
2. Declare the thread before its work: `plaude-thread N "<label>"`. An agent launch with no
   declaration in the turn is refused.
3. Queue what you, not an agent, still owe the thread: `plaude-thread N --task "<text>"`
   (write the post, report to the user, launch the next round). Close each when done:
   `plaude-thread N --close "<text>"`; `--done` closes all of yours.
4. One agent per thread at a time. Parallel work inside a thread is a Workflow. A piece sorted
   to a thread whose agent still runs goes to that agent with SendMessage; a finished one is
   resumed or relaunched per the rules here. A `[plaude] The user typed this on thread tab N` context
   line (the tui tab the user typed on) is a hint for step 1, not a decision; the tui notices a mismatch itself.
5. Agents: pass the role as `subagent_type`, a short task as `description` (never the agent's name: the list shows it already) and a deliberate
   `model` (fable for writing, haiku or sonnet for simple tasks, opus for complex work); the
   hook runs the thread's own type, `<glyph>-<role>` (`♫♫-implementer`). Never work around a
   refusal.
6. Needs the user: `plaude-thread N --wait "<what you need>"`.

## Workflow code

- The thread's queue: its running agents, workflows and shells, and your open tasks. Its done
  sound plays once, when the queue goes empty; so hold a task while more work is coming.

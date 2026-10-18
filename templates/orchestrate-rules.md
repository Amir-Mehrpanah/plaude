---
plan: orchestrate-rules
project: orchestrate
status: draft
order: 1
title: Default orchestration rules
cwd: .
check:
  - 'PreToolUse:Agent plans probe exempt --roles -- plans probe hold --for {hold_secs} -- plans probe quota --max {quota_max}'
  - 'PreToolUse:Workflow plans probe exempt --resume -- plans probe hold --for {hold_secs} -- plans probe quota --max {quota_max}'
  - 'PreToolUse:Agent plans probe spawn'
  - 'PreToolUse:Edit plans probe scope --strict'
  - 'PreToolUse:Write plans probe scope --strict'
  - 'PreToolUse:MultiEdit plans probe scope --strict'
  - 'PreToolUse:NotebookEdit plans probe scope --strict'
  - 'PreToolUse:Agent plans probe ignored .claude/worktrees'
  - 'PreToolUse:Workflow plans probe ignored .claude/worktrees'
  - 'PreToolUse:Workflow plans round lint --hook'
watch:
  - gate PreToolUse:Agent
  - gate PreToolUse:Workflow
  - wake LAND_FAIL
  - quiet LANDED
roles:
  - 'planner agent=planner gate=no edit=plans'
  - 'implementer model={implementer_model} agent=general-purpose edit=cwd'
  - 'verifier model={verifier_model} agent=general-purpose edit=cwd'
round:
  - stage implement implementer
  - stage verify verifier
prose_only:
  - 'no hook fires for a workflow''s own agent() spawns (A2) and SubagentStart cannot block (probe S) -- a round checks the shared gate before it starts each task, and starts none on NO-GO'
  - 'whether an edit is urgent is a judgement -- never stop a running workflow for a non-urgent edit; a gate decides whether to start, never whether to stop'
  - 'a walker that ignores .gitignore cannot be detected from outside it -- a tool that walks this repo excludes .claude/worktrees, where Claude Code puts agent worktrees'
  - 'whether a loop terminates cannot be read off a command -- every wait is plans wait or a bounded run_in_background call, never a foreground loop past the 600 s Bash cap'
  - 'a round script spawns no agent for a shell command -- implementers never run the gate; on NO-GO the round pauses and the orchestrator waits in shell with plans wait, never in an agent (plans round lint catches the gate-only agent)'
  - 'delegation is a judgement about the work -- the orchestrator delegates, and debugs nothing hands-on'
---

# Default orchestration rules

A template, not a live plan. Init (plaude-orchestrate-init) copies the
`check:`, `watch:`, `roles:`, `round:` and `prose_only:` lines into a project's
tree after filling the placeholders, each described in `orchestrate-init.json`:
`{quota_max}` (the 7-day quota percent above which no agent starts),
`{hold_secs}` (how long a NO-GO must hold before it blocks), and the models of
the implementer and verifier roles. A `git:pre-push` check is not here: the
sidecar's `prepush` answer decides it. Nothing else here
is a rule: single watch, starts-only gating and plan edits through the planner
hold by construction.

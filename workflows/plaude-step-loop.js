export const meta = {
  name: 'plaude-step-loop',
  description: 'Run the runnable children of a plan one at a time: plan, implement in a worktree, verify, judge, shell',
  whenToUse: 'A plaude parent whose backlog children are each one session of work. args: {parent, maxAgents}',
  phases: [
    { title: 'plan', detail: 'planner judges the first runnable child' },
    { title: 'implement', detail: 'one worktree agent per step' },
    { title: 'verify', detail: 'a fresh agent re-checks the hand-off' },
    { title: 'judge', detail: 'planner judges the record, onFail and next; writes no status' },
    { title: 'shell', detail: 'a cheap agent runs plans record, the status flip and the gate' },
  ],
}

// Design: plans plaude-workflows (Step 2, D3, D7, F1, F2) and plaude-workflows-loop
// ("The record pass under shell ownership", R-a). Briefs are short on purpose: every agent
// reads its own node with `plans path <id>` (D1). The script acts on typed fields only; it
// never reads meaning out of onFail.reason.

// The judge's decision. It writes no status; the shell pass runs what this names.
const JUDGE = {
  type: 'object',
  additionalProperties: false,
  required: ['record', 'note', 'noHold', 'onFail', 'next'],
  properties: {
    record: {
      enum: ['done', 'trial', 'live', null],
      description: 'the flag plans record takes on a finished, passed step; null on a fail verdict or when there is nothing to record',
    },
    note: { type: ['string', 'null'], description: 'the note: for the node, or null' },
    noHold: { type: 'boolean', description: 'true only for a retry: no last_attempt hold' },
    onFail: {
      anyOf: [
        { type: 'null' },
        {
          type: 'object',
          additionalProperties: false,
          required: ['action', 'reason'],
          properties: {
            action: { enum: ['retry', 'investigate', 'skip', 'stop'] },
            reason: { type: 'string', maxLength: 200 },
          },
        },
      ],
    },
    next: { type: ['string', 'null'], description: 'id of the child to flip to live next, or null' },
  },
}

// The shell pass's reading, taken from plans after its writes.
const SHELL = {
  type: 'object',
  additionalProperties: false,
  required: ['recorded', 'error', 'gate', 'remaining', 'held', 'tests'],
  properties: {
    recorded: { type: 'boolean', description: 'false when plans record refused or failed; never worked around' },
    error: { type: ['string', 'null'] },
    gate: { enum: ['GO', 'NO-GO'] },
    remaining: { type: 'integer' },
    held: { type: 'array', items: { type: 'string' }, description: 'direct children carrying last_attempt: fail' },
    tests: { type: 'boolean', description: 'an active same-cwd plan declares a check: on git:pre-push' },
  },
}

const HANDOFF = {
  type: 'object',
  additionalProperties: false,
  required: ['plan', 'finished', 'commit', 'files', 'measured', 'decided', 'unverified'],
  properties: {
    plan: { type: 'string', description: 'the plan node id; the script overwrites it with the id it knows' },
    finished: { type: 'boolean' },
    commit: { type: ['string', 'null'], pattern: '^[0-9a-f]{7,40}$' },
    files: { type: 'array', items: { type: 'string' } },
    measured: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['claim', 'command', 'exit', 'output'],
        properties: {
          claim: { type: 'string' },
          command: { type: 'string' },
          cwd: { type: 'string' },
          exit: { type: 'integer' },
          output: { type: 'string', maxLength: 2000 },
        },
      },
    },
    decided: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['decision', 'why'],
        properties: {
          decision: { type: 'string' },
          why: { type: 'string' },
          alternatives: { type: 'array', items: { type: 'string' } },
        },
      },
    },
    unverified: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['claim', 'basis'],
        properties: {
          claim: { type: 'string' },
          basis: { enum: ['read', 'inferred', 'reported', 'untested'] },
          where: { type: 'string' },
        },
      },
    },
  },
}

const VERDICT = {
  type: 'object',
  additionalProperties: false,
  required: ['plan', 'verdict', 'ran', 'disagreements'],
  properties: {
    plan: { type: 'string', description: 'the plan node id; the script overwrites it with the id it knows' },
    verdict: { enum: ['pass', 'fail'] },
    landed: { type: ['string', 'null'], pattern: '^[0-9a-f]{7,40}$', description: 'the sha plaude-land printed after LANDED, or null when nothing was landed' },
    ran: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['command', 'exit', 'output'],
        properties: {
          command: { type: 'string' },
          exit: { type: 'integer' },
          output: { type: 'string', maxLength: 2000 },
        },
      },
    },
    disagreements: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['field', 'item', 'observed'],
        properties: { field: { type: 'string' }, item: { type: 'string' }, observed: { type: 'string' } },
      },
    },
  },
}

const parent = args && args.parent
// Base 4N + 2: 2 to open, 4 per step (implement, verify, judge, shell).
const maxAgents = args && Number.isInteger(args.maxAgents) ? args.maxAgents : 6
// The implementer, the verifier and the shell pass run on their own models; the judge
// passes keep the planner agent's own.
const implementModel = args && typeof args.implementModel === 'string' && args.implementModel ? args.implementModel : 'sonnet'
const verifyModel = args && typeof args.verifyModel === 'string' && args.verifyModel ? args.verifyModel : 'haiku'
const shellModel = args && typeof args.shellModel === 'string' && args.shellModel ? args.shellModel : 'haiku'
let agents = 0
const steps = []
let lastRecorded = null
let pass = null

const result = (stoppedBecause, extra) =>
  Object.assign(
    {
      steps,
      stoppedBecause,
      lastRecorded,
      next: pass ? pass.next : null,
      remaining: pass ? pass.remaining : null,
      held: pass ? pass.held : [],
      agents,
      maxAgents,
    },
    extra || {},
  )

// Budget is checked before every spawn: `need` is this spawn plus the rest of its unit
// (including its judge and shell passes).
const covers = (need) => maxAgents - agents >= need
// Counts the spawn. An agent() that throws or returns null yields null here.
const spawn = async (prompt, opts) => {
  if (!opts.agentType) throw new Error('every spawn sets agentType')
  agents += 1
  try {
    return await agent(prompt, Object.assign({}, opts, { agentType: opts.agentType }))
  } catch (e) {
    return null
  }
}

// The shell pass is mechanical shell the loop owns. It judges nothing: a refusal comes back
// as recorded: false and the script stops.
const shellBrief = (decision, hand, verdict) => {
  const flags = [
    decision.record ? `--${decision.record}` : '',
    decision.noHold ? '--no-hold' : '',
    decision.note ? `--note ${JSON.stringify(decision.note)}` : '',
  ]
    .filter(Boolean)
    .join(' ')
  const record = hand
    ? `Run \`plans record ${flags}\` with this JSON on stdin (a quoted heredoc): ` +
      `${JSON.stringify({ handoff: hand, verdict })}. If it refuses or fails, do not work around it: return ` +
      `recorded false with the refusal in error, and run nothing more. `
    : 'There is nothing to record. '
  const flip = decision.next ? `Then run \`plans status live ${decision.next}\`. ` : ''
  return (
    `You are the loop's shell; judge nothing. ${record}${flip}` +
    `Then run \`plans gate PreToolUse:Workflow\` and read gate. Return the shell schema, read from plans after ` +
    `your writes: recorded (true when there was nothing to record or plans record exited 0), error, gate, ` +
    `remaining, held, tests (an active plan with the same cwd as the next child declares a check: on git:pre-push).`
  )
}

// Folds a judge decision and its shell reading into the loop's pass.
const fold = (decision, shell) => ({
  next: decision.next,
  remaining: shell.remaining,
  held: shell.held,
  gate: shell.gate,
  tests: shell.tests,
  onFail: decision.onFail,
})

if (!parent) return result('error', { error: 'args.parent is required' })

phase('plan')
if (!covers(2)) return result('cap')
const openJudge = await spawn(
  `Plan ${parent}, opening a step loop. Read it with \`plans path ${parent}\` and the tree with \`plans\`. ` +
    `Pick the first runnable direct child (backlog, live or redo, in order; live first; skip any with ` +
    `last_attempt: fail). Write no status. Return the judge schema: record null, note null, noHold false, ` +
    `onFail null, next the child or null.`,
  { agentType: 'planner', schema: JUDGE, label: 'open judge', phase: 'plan' },
)
if (!openJudge) return result('error', { error: 'opening judge returned nothing' })
phase('shell')
const openShell = await spawn(
  shellBrief(openJudge, null, null),
  { agentType: 'general-purpose', model: shellModel, schema: SHELL, label: 'open shell', phase: 'shell' },
)
if (!openShell || !openShell.recorded) {
  return result('error', { error: (openShell && openShell.error) || 'opening shell returned nothing' })
}
pass = fold(openJudge, openShell)

let node = null
let failedVerdict = null

while (true) {
  if (pass.gate === 'NO-GO') return result('no-go')
  if (failedVerdict === null) {
    node = pass.next
    if (node === null) return result(pass.held.length > 0 ? 'held' : 'done')
  }
  // 4 reserved before every implementer, first or retry: implement, verify, judge, shell.
  if (!covers(4)) return result('cap')

  phase('implement')
  const retryNote = failedVerdict
    ? ` This is a retry; the previous attempt's failed verdict: ${JSON.stringify(failedVerdict)}.`
    : ''
  const landing = pass.tests
    ? 'Do not land on main; the verifier lands.'
    : 'This repo declares no tests: after committing, run `plaude-land </dev/null` from your worktree, then `plaude-ff </dev/null`, ' +
      'and put the sha after LANDED in commit (plaude-land rebases, so it is not your commit sha). Never run git merge or commit in the main checkout.'
  const hand = await spawn(
    `Implement plan ${node}. Read it with \`plans path ${node}\`. Work in your worktree; commit with a ` +
      `\`plan: ${node}\` trailer. ${landing}${retryNote} Return the hand-off schema; put in measured only what you ran.`,
    { agentType: 'general-purpose', isolation: 'worktree', model: implementModel, schema: HANDOFF, label: `implement ${node}`, phase: 'implement' },
  )
  if (!hand) return result('error', { error: 'implementer returned nothing', node })
  // Agents were measured filling plan with prose: the script fixes it to the id it knows.
  const handoff = Object.assign({}, hand, { plan: node })

  phase('verify')
  const verifyBrief = pass.tests
    ? `Tests are declared: run the git:pre-push command from the plan's check: entry inside the implementer's worktree at the commit, ` +
      `report it in ran. On pass run \`plaude-land </dev/null\` from that worktree, then \`plaude-ff </dev/null\`, and return the sha after LANDED in landed ` +
      `(null if not landed). Never run git merge or commit in the main checkout.`
    : `No tests are declared; the implementer already landed: check its commit on origin/main. Return landed null.`
  const verdictRaw = await spawn(
    `Verify the hand-off for plan ${node} (read it with \`plans path ${node}\`). You did not write the code. ` +
      `Compare files to \`git show --name-only <commit>\` and re-run each measured command. ${verifyBrief} ` +
      `Hand-off: ${JSON.stringify(handoff)}`,
    { agentType: 'general-purpose', model: verifyModel, schema: VERDICT, label: `verify ${node}`, phase: 'verify' },
  )
  if (!verdictRaw) return result('error', { error: 'verifier returned nothing', node })
  // plaude-land rebases, so the verifier's landed sha replaces the hand-off's commit; plans record
  // closes the verdict object, so landed does not travel in it.
  const { landed } = verdictRaw
  const verdict = Object.assign({}, verdictRaw, { plan: node })
  delete verdict.landed
  if (landed) handoff.commit = landed

  phase('judge')
  const decision = await spawn(
    `Judge the record of plan ${node}. Read the node with \`plans path ${node}\` and the tree with \`plans\`. ` +
      `Hand-off: ${JSON.stringify(handoff)}. Verdict: ${JSON.stringify(verdict)}. ` +
      `You write no status and no Outcome; make any shape call yourself (on investigate, file a draft child under ${node}). ` +
      `Return the judge schema. On a pass: record is done, trial or live (live for a finished step on a multi-step node), ` +
      `note or null, noHold false, onFail null. On a fail: record null, onFail is retry, investigate, skip or stop ` +
      `(reason at most 200 characters), noHold true only for retry. next is the child of ${parent} to run after this one, or null.`,
    { agentType: 'planner', schema: JUDGE, label: `judge ${node}`, phase: 'judge' },
  )
  if (!decision) return result('error', { error: 'judge returned nothing; node left as is', node })

  phase('shell')
  const shell = await spawn(
    shellBrief(decision, handoff, verdict),
    { agentType: 'general-purpose', model: shellModel, schema: SHELL, label: `shell ${node}`, phase: 'shell' },
  )
  if (!shell) return result('error', { error: 'shell returned nothing; node may be unrecorded', node })
  if (!shell.recorded) return result('error', { error: shell.error || 'plans record failed', node })
  pass = fold(decision, shell)
  lastRecorded = node
  steps.push({ plan: node, commit: handoff.commit, verdict: verdict.verdict, onFail: pass.onFail })

  if (pass.gate === 'NO-GO') return result('no-go')

  if (verdict.verdict === 'fail') {
    if (!pass.onFail) return result('inconsistent', { error: 'fail verdict but no onFail' })
    const action = pass.onFail.action
    if (action === 'stop') return result('fail')
    if (action === 'retry') {
      failedVerdict = verdict
      continue
    }
    // investigate | skip: loop on next
    failedVerdict = null
    if (pass.next === node) return result('inconsistent')
    continue
  }

  failedVerdict = null
  if (!handoff.finished) return result('finished-false')
}

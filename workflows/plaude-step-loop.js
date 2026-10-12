export const meta = {
  name: 'plaude-step-loop',
  description: 'Run the runnable children of a plan one at a time: plan, implement in a worktree, verify, record',
  whenToUse: 'A plaude parent whose backlog children are each one session of work. args: {parent, maxAgents}',
  phases: [
    { title: 'plan', detail: 'planner opens the run: gate, first runnable child' },
    { title: 'implement', detail: 'one worktree agent per step' },
    { title: 'verify', detail: 'a fresh agent re-checks the hand-off' },
    { title: 'record', detail: 'planner records, judges onFail, gates, picks next' },
  ],
}

// Design: plans plaude-workflows (Step 2, D3, D7, F1, F2) and plaude-workflows-loop.
// Briefs are short on purpose: every agent reads its own node with `plans path <id>` (D1).
// The script acts on typed fields only; it never reads meaning out of onFail.reason.

const PASS = {
  type: 'object',
  additionalProperties: false,
  required: ['next', 'remaining', 'held', 'gate', 'tests', 'onFail'],
  properties: {
    next: { type: ['string', 'null'], description: 'id of the child now live, or null' },
    remaining: { type: 'integer' },
    held: { type: 'array', items: { type: 'string' }, description: 'direct children carrying last_attempt: fail' },
    gate: { enum: ['GO', 'NO-GO'] },
    tests: { type: 'boolean', description: 'an active same-cwd plan declares a check: on git:pre-push' },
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
  },
}

const HANDOFF = {
  type: 'object',
  additionalProperties: false,
  required: ['plan', 'finished', 'commit', 'files', 'measured', 'decided', 'unverified'],
  properties: {
    plan: { type: 'string' },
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
    plan: { type: 'string' },
    verdict: { enum: ['pass', 'fail'] },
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
const maxAgents = args && Number.isInteger(args.maxAgents) ? args.maxAgents : 4
// The implementer and the verifier run on their own models; the planner passes keep the
// planner agent's own.
const implementModel = args && typeof args.implementModel === 'string' && args.implementModel ? args.implementModel : 'sonnet'
const verifyModel = args && typeof args.verifyModel === 'string' && args.verifyModel ? args.verifyModel : 'haiku'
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
// (including the recording pass).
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

if (!parent) return result('error', { error: 'args.parent is required' })

phase('plan')
if (!covers(1)) return result('cap')
pass = await spawn(
  `Plan ${parent}, opening a step loop. Read it with \`plans path ${parent}\`. Run \`plans gate PreToolUse:Workflow\` and ` +
    `return gate. Flip the first runnable direct child (backlog, live or redo, in order; live first; skip any with ` +
    `last_attempt: fail) to live. Return the pass schema read from the tree: next (that child or null), remaining, ` +
    `held, gate, tests (an active plan with the same cwd as the child declares a check: on git:pre-push), onFail null.`,
  { agentType: 'planner', schema: PASS, label: 'open', phase: 'plan' },
)
if (!pass) return result('error', { error: 'opening pass returned nothing' })

let node = null
let failedVerdict = null

while (true) {
  if (pass.gate === 'NO-GO') return result('no-go')
  if (failedVerdict === null) {
    node = pass.next
    if (node === null) return result(pass.held.length > 0 ? 'held' : 'done')
  }
  if (!covers(3)) return result('cap')

  phase('implement')
  const retryNote = failedVerdict
    ? ` This is a retry; the previous attempt's failed verdict: ${JSON.stringify(failedVerdict)}.`
    : ''
  const landing = pass.tests
    ? 'Do not land on main; the verifier lands.'
    : 'This repo declares no tests: after committing, fast-forward main to your commit (git merge --ff-only), never force.'
  const hand = await spawn(
    `Implement plan ${node}. Read it with \`plans path ${node}\`. Work in your worktree; commit with a ` +
      `\`plan: ${node}\` trailer. ${landing}${retryNote} Return the hand-off schema; put in measured only what you ran.`,
    { agentType: 'general-purpose', isolation: 'worktree', model: implementModel, schema: HANDOFF, label: `implement ${node}`, phase: 'implement' },
  )
  if (!hand) return result('error', { error: 'implementer returned nothing', node })

  phase('verify')
  const verifyBrief = pass.tests
    ? `Tests are declared: run the git:pre-push command from the plan's check: entry inside the implementer's worktree at the commit, ` +
      `report it in ran, and on pass land the commit on main with git merge --ff-only (never force).`
    : `No tests are declared; the implementer already landed: check the commit on main.`
  const verdict = await spawn(
    `Verify the hand-off for plan ${node} (read it with \`plans path ${node}\`). You did not write the code. ` +
      `Compare files to \`git show --name-only <commit>\` and re-run each measured command. ${verifyBrief} ` +
      `Hand-off: ${JSON.stringify(hand)}`,
    { agentType: 'general-purpose', model: verifyModel, schema: VERDICT, label: `verify ${node}`, phase: 'verify' },
  )
  if (!verdict) return result('error', { error: 'verifier returned nothing', node })

  phase('record')
  const rec = await spawn(
    `Record plan ${node}. Hand-off: ${JSON.stringify(hand)}. Verdict: ${JSON.stringify(verdict)}. ` +
      `Set status and write an Outcome block (until \`plans record\` exists, by hand; on fail the node stays live, ` +
      `the verdict goes in its Outcome and last_attempt: fail is set, unless onFail.action is retry). ` +
      `Make the done vs trial call and any shape call. On fail judge onFail: retry, investigate (file a draft child under ${node}), ` +
      `skip or stop; reason at most 200 characters. On pass onFail is null. Then run \`plans gate PreToolUse:Workflow\`, ` +
      `flip the next runnable child of ${parent} to live, and return the pass schema read from the tree after your edits.`,
    { agentType: 'planner', schema: PASS, label: `record ${node}`, phase: 'record' },
  )
  if (!rec) return result('error', { error: 'recording pass returned nothing; node left as is', node })
  pass = rec
  lastRecorded = node
  steps.push({ plan: node, commit: hand.commit, verdict: verdict.verdict, onFail: pass.onFail })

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
  if (!hand.finished) return result('finished-false')
}

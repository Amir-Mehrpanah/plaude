export const meta = {
  name: 'plaude-round',
  description: 'Run a round of plaude nodes at once from a task table: dependencies, locks, one shared gate on NO-GO, batched records',
  whenToUse: 'The JSON of `plans round table <parent>... --json`, plus maxAgents, as args',
  phases: [
    { title: 'open', detail: 'one pass flips every task live and reads the gate' },
    { title: 'run', detail: 'implement and verify each task as its dependencies, locks and the gate allow' },
    { title: 'record', detail: 'unstarted tasks go back to backlog' },
  ],
}

// Design: plans plaude-orchestrate-round (R1-R11), plaude-workflows (Step 2, D1, D3, D7, F1, F2).
// args is exactly `plans round table --json` plus maxAgents; it carries ids, edges, roles and counts,
// never node bodies. Every agent reads its node with `plans path <id>` (D1).
// The script acts on typed fields only; it never reads meaning out of onFail.reason or any prose.
// HANDOFF and VERDICT below are byte-identical copies of plaude-step-loop.js (a script cannot
// import); tests/test_round.py fails on any difference.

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

const GATE = { enum: ['GO', 'NO-GO'] }

const OPEN = {
  type: 'object',
  additionalProperties: false,
  required: ['gate', 'live'],
  properties: { gate: GATE, live: { type: 'array', items: { type: 'string' } } },
}

const VERIFIED = {
  type: 'object',
  additionalProperties: false,
  required: ['verdict', 'land', 'gate'],
  properties: {
    verdict: VERDICT,
    land: {
      type: 'object',
      additionalProperties: false,
      required: ['result', 'sha', 'why'],
      properties: {
        result: { enum: ['LANDED', 'LAND_FAIL', 'none'] },
        sha: { type: ['string', 'null'] },
        why: { type: 'string', maxLength: 200 },
      },
    },
    gate: GATE,
  },
}

const RECORDED = {
  type: 'object',
  additionalProperties: false,
  required: ['results', 'gate'],
  properties: {
    results: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['plan', 'recorded', 'onFail'],
        properties: {
          plan: { type: 'string' },
          recorded: { type: 'boolean' },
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
      },
    },
    gate: GATE,
  },
}

// The shared waiter returns only on GO; its one required field is the gate reading.
const WAITED = {
  type: 'object',
  additionalProperties: false,
  required: ['gate'],
  properties: { gate: GATE },
}

const STAGES = ['open', 'implement', 'verify', 'record', 'wait']

const isCount = (n) => Number.isInteger(n) && n > 0
const isText = (s) => typeof s === 'string' && s.length > 0
const textList = (a) => Array.isArray(a) && a.every(isText)

// A malformed table is refused before any spawn.
const badArgs = (a) => {
  if (!a || typeof a !== 'object') return 'args is not an object'
  if (!Array.isArray(a.tasks)) return 'args.tasks is not a list'
  if (!isCount(a.batch)) return 'args.batch is not a positive integer'
  if (!isCount(a.baseAgents)) return 'args.baseAgents is not a positive integer'
  if (a.maxAgents !== undefined && !isCount(a.maxAgents)) return 'args.maxAgents is not a positive integer'
  if (!isText(a.land)) return 'args.land is not a command'
  if (!isText(a.afterLand)) return 'args.afterLand is not a command'
  if (!a.stages || typeof a.stages !== 'object') return 'args.stages is missing'
  for (const stage of STAGES) {
    const s = a.stages[stage]
    if (!s || typeof s !== 'object' || !isText(s.role) || !isText(s.agentType)) return `args.stages.${stage} needs role and agentType`
    for (const key of ['model', 'effort']) {
      if (s[key] !== undefined && s[key] !== null && typeof s[key] !== 'string') return `args.stages.${stage}.${key} is not text`
    }
  }
  const ids = new Set()
  for (const t of a.tasks) {
    if (!t || !isText(t.id) || !isText(t.cwd)) return 'a task needs id and cwd'
    if (ids.has(t.id)) return `duplicate task ${t.id}`
    ids.add(t.id)
    if (!textList(t.after) || !textList(t.landed) || !textList(t.locks)) return `task ${t.id}: after, landed and locks must be lists of ids`
    if (typeof t.tests !== 'boolean') return `task ${t.id}: tests is not a boolean`
  }
  return null
}

const problem = badArgs(args)
const stages = problem ? {} : args.stages
const batch = problem ? 0 : args.batch
const maxAgents = problem ? 0 : Number.isInteger(args.maxAgents) ? args.maxAgents : args.baseAgents
const land = problem ? '' : args.land
const afterLand = problem ? '' : args.afterLand

// One entry per task; `attempts` is the round's record of it.
const tasks = problem
  ? []
  : args.tasks.map((t) => ({
      id: t.id,
      cwd: t.cwd,
      after: t.after,
      landed: t.landed,
      locks: t.locks,
      tests: t.tests,
      state: 'pending', // pending | running | queued | resolved | prereq
      started: false,
      attempts: [],
      prereq: null,
      error: null,
      hand: null,
      verdictFull: null,
      failed: null,
    }))
const byId = {}
for (const t of tasks) byId[t.id] = t

let agents = 0 // task spawns only: the budget counts these
let waits = 0 // NO-GO waiter spawns, never charged against maxAgents (R7)
const agentsByRole = {}
let gate = 'GO'
let halt = null // 'fail' | 'inconsistent' | 'cap' once set, nothing new starts
let sawError = false
let reserve = 0 // spawns already owed by started tasks (a verifier and a record pass each): reserved in the budget
const queue = [] // tasks awaiting a record pass
const heldLocks = new Set()
const running = new Set() // {kind, p}
let unstarted = []
let backlogged = false

const result = (stoppedBecause, extra) =>
  Object.assign(
    {
      tasks: tasks.map((t) => {
        const row = { plan: t.id, attempts: t.attempts, prereq: t.prereq }
        if (t.error) row.error = t.error
        return row
      }),
      stoppedBecause,
      agents,
      waits,
      agentsByRole,
      maxAgents,
      unstarted,
      backlogged,
    },
    extra || {},
  )

if (problem) return result('bad-args', { error: problem })

// Budget is checked before every spawn: `need` is this spawn plus the rest of its unit
// plus every spawn already owed by a started task: its verifier, and a worst-case record pass of its own.
const covers = (need) => maxAgents - agents >= need
// Counts the spawn, and counts it under its stage's role. An agent() that throws or returns
// null yields null here. The agentType, model and effort come from the role map, never a literal.
const spawn = async (stage, prompt, extra) => {
  const st = stages[stage]
  if (!st.agentType) throw new Error('every spawn sets agentType')
  if (stage === 'wait') waits += 1
  else agents += 1
  agentsByRole[st.role] = (agentsByRole[st.role] || 0) + 1
  const opts = Object.assign({}, extra)
  if (st.model) opts.model = st.model
  if (st.effort) opts.effort = st.effort
  try {
    return await agent(prompt, Object.assign({}, opts, { agentType: st.agentType }))
  } catch (e) {
    return null
  }
}

const noteGate = (reading) => {
  if (reading === 'GO' || reading === 'NO-GO') gate = reading
}

const GATE_CMD = 'plans gate PreToolUse:Agent </dev/null'

// ---- the opening pass -------------------------------------------------------------------

phase('open')
const ids = tasks.map((t) => t.id)
if (ids.length === 0) return result('done')
if (!covers(1)) return result('cap')
const opened = await spawn(
  'open',
  `Open a round of ${ids.length} plaude node(s): ${ids.join(', ')}. Read each with \`plans path <id>\`. ` +
    `Set each one's status to live. Run \`${GATE_CMD}\` and return gate (GO or NO-GO). ` +
    `Return live: the ids you set live.`,
  { schema: OPEN, label: 'open', phase: 'open' },
)
if (!opened) return result('error', { error: 'opening pass returned nothing' })
noteGate(opened.gate)

// ---- the scheduler ----------------------------------------------------------------------

const track = (kind, work) => {
  const entry = { kind }
  entry.p = work().then(
    () => entry,
    () => entry,
  )
  running.add(entry)
  return entry
}
const runningOf = (kind) => [...running].filter((e) => e.kind === kind).length

// `after x`: x's outcome is recorded, whatever it was. `landed x`: x's last attempt landed.
// A target outside the table was `done` when the table was made, so it is satisfied.
const landedOk = (t) => t.attempts.length > 0 && t.attempts[t.attempts.length - 1].land.result === 'LANDED'

// Marks a pending task `prereq` when a target can no longer satisfy it. Repeats until stable,
// because a prereq task is itself a target that never resolves.
const settle = () => {
  let again = true
  while (again) {
    again = false
    for (const t of tasks) {
      if (t.state !== 'pending' || t.started) continue
      for (const x of t.after.concat(t.landed)) {
        const target = byId[x]
        if (!target) continue
        const dead = target.state === 'prereq' || (target.state === 'resolved' && t.landed.indexOf(x) >= 0 && !landedOk(target))
        if (dead) {
          t.state = 'prereq'
          t.prereq = x
          again = true
          break
        }
      }
    }
  }
}

const depsMet = (t) =>
  t.after.concat(t.landed).every((x) => !byId[x] || byId[x].state === 'resolved')
const locksFree = (t) => t.locks.every((l) => !heldLocks.has(l))

const implementBrief = (t) => {
  const landing = t.tests
    ? 'Do not land; the verifier lands.'
    : `This repo declares no tests: after committing, run \`${land}\` from your worktree and, on LANDED, \`${afterLand}\`.`
  const retry = t.failed
    ? ` This is a retry; the previous attempt's failed verdict: ${JSON.stringify(t.failed)}.`
    : ''
  return (
    `Implement plan ${t.id}. Read it with \`plans path ${t.id}\`. Work in your worktree (repo ${t.cwd}); ` +
    `commit with a \`plan: ${t.id}\` trailer. ${landing}${retry} Return the hand-off schema; put in measured only what you ran.`
  )
}

const verifyBrief = (t) => {
  const how = t.tests
    ? `Tests are declared: run the git:pre-push command from the plan's check: entry inside the implementer's worktree at the commit ` +
      `(find it with \`git worktree list\`), report it in ran. On pass run \`${land}\` there and, on LANDED, \`${afterLand}\`.`
    : `No tests are declared; the implementer ran \`${land}\`: check that the commit is on the target branch.`
  return (
    `Verify the hand-off for plan ${t.id} (read it with \`plans path ${t.id}\`). You did not write the code. ` +
    `Compare files to \`git show --name-only <commit>\` and re-run each measured command. ${how} ` +
    `Then run \`plans event LANDED ${t.id} <sha>\` or \`plans event LAND_FAIL ${t.id} <why>\`, then \`${GATE_CMD}\`. ` +
    `Return verdict (the verdict schema), land {result: LANDED, LAND_FAIL or none, sha, why} and gate. ` +
    `Hand-off: ${JSON.stringify(t.hand)}`
  )
}

// implement, then verify, then queue for a record pass.
const runTask = async (t) => {
  const hand = await spawn('implement', implementBrief(t), {
    isolation: 'worktree',
    schema: HANDOFF,
    label: `implement ${t.id}`,
    phase: 'run',
  })
  if (!hand) return unfinished(t, 'implementer returned nothing', 2)
  t.hand = hand
  if (!covers(reserve)) {
    // never reached while the check at start holds; kept so a short budget leaves the node live
    halt = halt || 'cap'
    return unfinished(t, 'budget does not cover the verifier', 2)
  }
  reserve -= 1
  const out = await spawn('verify', verifyBrief(t), { schema: VERIFIED, label: `verify ${t.id}`, phase: 'run' })
  if (!out) return unfinished(t, 'verifier returned nothing', 1)
  noteGate(out.gate)
  t.verdictFull = out.verdict
  t.attempts.push({ commit: hand.commit, verdict: out.verdict.verdict, land: out.land, onFail: null })
  for (const l of t.locks) heldLocks.delete(l)
  t.state = 'queued'
  queue.push(t)
}

// A task that produced nothing recordable stays live in the tree: it is resolved for its
// dependents with no landing, its record reservation is released, and the round says why.
const unfinished = (t, why, owes) => {
  sawError = true
  t.error = why
  for (const l of t.locks) heldLocks.delete(l)
  reserve -= owes
  t.state = 'resolved'
}

const startTasks = () => {
  settle()
  if (halt) return
  const ready = tasks.filter((t) => t.state === 'pending' && depsMet(t))
  // retries first: they already hold a place in the round
  ready.sort((a, b) => (b.failed ? 1 : 0) - (a.failed ? 1 : 0))
  if (ready.length === 0) return
  if (gate === 'NO-GO') {
    // one shared waiter, however many starts pend; it never stops the round (R7)
    if (runningOf('wait') === 0) {
      track('wait', async () => {
        const w = await spawn(
          'wait',
          `Wait for the gate. Loop: run \`${GATE_CMD}\`; when it reads GO return gate GO. Otherwise run ` +
            `\`plans wait --after <n>\` as one bounded Bash call (timeout 600000 ms; start with --after 0, then n is the ` +
            `number it printed, or the number after TIMEOUT), then try the gate again. Repeat until GO. ` +
            `There is no time limit and no try count: return only on GO.`,
          { schema: WAITED, label: 'wait', phase: 'run' },
        )
        // a waiter that returns without GO (an agent error) is replaced on the next pass, without limit
        if (w && w.gate === 'GO') gate = 'GO'
      })
    }
    return
  }
  for (const t of ready) {
    if (!locksFree(t)) continue
    // this task's implement, verify and record pass, and what the started tasks still owe
    if (!covers(3 + reserve)) continue
    for (const l of t.locks) heldLocks.add(l)
    t.state = 'running'
    t.started = true
    t.error = null
    reserve += 2
    track('task', () => runTask(t))
  }
}

const hasWaitingDependent = (t) =>
  tasks.some((o) => o.state === 'pending' && o.after.concat(o.landed).indexOf(t.id) >= 0)

const recordBrief = (items, backlog) => {
  const parts = []
  if (items.length > 0) {
    parts.push(
      `Record these ${items.length} step(s). For each, pipe {"handoff": <hand-off>, "verdict": <verdict>} to \`plans record\` ` +
        `(--done or --trial for a finished passed step: make that call; add --no-hold only when you judge onFail retry), set the node's ` +
        `\`note:\` naming the commit, and make any shape call. On a fail verdict judge onFail: retry, investigate (file a draft child), ` +
        `skip or stop, reason at most 200 characters; on pass onFail is null. Return one result per plan: recorded (false if ` +
        `\`plans record\` refused) and onFail. Steps: ${JSON.stringify(items)}.`,
    )
  }
  if (backlog.length > 0) {
    parts.push(`These nodes were never started: set each one's status back to backlog: ${backlog.join(', ')}.`)
  }
  return parts.join(' ') + ` Then run \`${GATE_CMD}\` and return gate. Read any node with \`plans path <id>\`.`
}

const applyRecord = (batchTasks, rec) => {
  if (!rec) {
    sawError = true
    for (const t of batchTasks) {
      t.error = 'record pass returned nothing; node left as is'
      t.state = 'resolved'
    }
    return
  }
  noteGate(rec.gate)
  for (const t of batchTasks) {
    const r = rec.results.find((x) => x.plan === t.id)
    t.state = 'resolved'
    const attempt = t.attempts[t.attempts.length - 1]
    t.failed = null
    if (!r || !r.recorded) {
      t.error = 'not recorded'
      continue
    }
    attempt.onFail = r.onFail
    if (attempt.verdict !== 'fail') continue
    if (!r.onFail) {
      halt = halt || 'inconsistent'
      continue
    }
    if (r.onFail.action === 'stop') {
      halt = halt || 'fail'
    } else if (r.onFail.action === 'retry') {
      // a retry is three spawns and its own record pass; the budget decides, as with every start
      if (!halt && covers(3 + reserve)) {
        t.failed = t.verdictFull
        t.started = false
        t.state = 'pending'
      } else {
        t.error = 'retry judged, budget does not cover it'
        sawError = true
        halt = halt || 'cap'
      }
    }
  }
}

const startRecord = () => {
  if (runningOf('record') > 0 || queue.length === 0) return
  const taskRunning = runningOf('task') > 0
  const due = queue.length >= batch || queue.some(hasWaitingDependent) || !taskRunning
  if (!due) return
  if (!covers(1)) {
    halt = halt || 'cap'
    return
  }
  // tasks with a dependent waiting go first
  queue.sort((a, b) => (hasWaitingDependent(b) ? 1 : 0) - (hasWaitingDependent(a) ? 1 : 0))
  const take = queue.splice(0, batch)
  reserve -= take.length
  const items = take.map((t) => ({ plan: t.id, handoff: t.hand, verdict: t.verdictFull }))
  track('record', async () => {
    const rec = await spawn('record', recordBrief(items, []), {
      schema: RECORDED,
      label: `record ${take.map((t) => t.id).join(',')}`,
      phase: 'run',
    })
    applyRecord(take, rec)
  })
}

phase('run')
while (true) {
  startTasks()
  startRecord()
  if (running.size === 0) break
  const done = await Promise.race([...running].map((e) => e.p))
  running.delete(done)
}

// Anything still pending now cannot start: a stop, a budget that cannot cover it, or a prereq.
settle()
unstarted = tasks.filter((t) => !t.started && t.attempts.length === 0).map((t) => t.id)
if (!halt && tasks.some((t) => t.state === 'pending' && !t.started)) halt = 'cap'

if (unstarted.length > 0) {
  phase('record')
  if (covers(1)) {
    const rec = await spawn('record', recordBrief([], unstarted), {
      schema: RECORDED,
      label: 'record backlog',
      phase: 'record',
    })
    if (rec) {
      noteGate(rec.gate)
      backlogged = true
    } else {
      sawError = true
    }
  }
}

return result(halt || (sawError ? 'error' : 'done'))

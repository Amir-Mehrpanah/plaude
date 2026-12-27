export const meta = {
  name: 'plaude-round',
  description: 'Run a table of plaude nodes with dependencies among them, each after what it needs; no planner or shell agent; pauses for you on NO-GO or a waiting dependent',
  whenToUse: 'Nodes that depend on each other; independent ones get their own threads. args: `plans round table <parent>... --json` plus maxAgents, gate, answers, plansDir. Pass plansDir (absolute path of the table\'s plans tree) whenever the parent is not in the launching session\'s own PLANS_DIR tree; omit it only when it is. The orchestrator reads the gate, waits, records and sets statuses in shell (README, Rounds); this script spawns only implement and verify agents',
  phases: [
    { title: 'run', detail: 'implement each task, and verify those with tests, as dependencies, locks and the gate allow' },
  ],
}

// Design: plans plaude-orchestrate-round (step 4b), plaude-workflows (Step 2, D1, D3, D7, F1, F2).
// args is `plans round table --json` plus maxAgents, gate (the orchestrator's reading taken right before launch or
// resume) and answers (one entry per pause); it carries ids, edges, roles and counts, never node bodies. Every agent
// reads its node with `plans path <id>` (D1). The script acts on typed fields only; it never reads meaning out of
// onFail.reason or any prose.
// Only `implement` and `verify` are spawned. Waiting, gate reads, status writes and records are shell the orchestrator
// runs: no agent here has a shell command as its job.
// The resume cache key is the prompt text (measured), so no gate reading, time, pause number or race outcome is ever
// interpolated into a prompt. tests/test_round.py pins that.
// HANDOFF and VERDICT below are byte-identical copies of plaude-step-loop.js (a script cannot import);
// tests/test_round.py fails on any difference.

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

const GATE = { enum: ['GO', 'NO-GO'] }

// What a land command's last line says, as a typed field: `LANDED <sha> -> <remote>/<target>` is
// {result: LANDED, sha}, `LAND-FAIL <why>` is {result: LAND_FAIL, why}, and `none` means nothing was landed
// by this agent (a task with tests: the verifier lands).
const LAND = {
  type: 'object',
  additionalProperties: false,
  required: ['result', 'sha', 'why'],
  properties: {
    result: { enum: ['LANDED', 'LAND_FAIL', 'none'] },
    sha: { type: ['string', 'null'] },
    why: { type: 'string', maxLength: 200 },
  },
}

// `plaude.land.mode none`: the work stays uncommitted in its worktree. The implementer says so in one typed field.
const UNCOMMITTED = { type: 'boolean', description: 'true when the work was left uncommitted in the worktree because the repo or its CLAUDE.md says agents do not commit' }

// The implementer's return: the hand-off, and the land command's outcome (`none` for a task with tests).
const IMPLEMENTED = {
  type: 'object',
  additionalProperties: false,
  required: ['handoff', 'land', 'worktree', 'unresolved', 'left', 'uncommitted'],
  properties: {
    handoff: HANDOFF,
    land: LAND,
    worktree: { type: ['string', 'null'], description: 'absolute path of the worktree the implementer made in the task\'s repo; null when it removed it after landing or made none' },
    unresolved: { type: 'boolean', description: 'true when plans path did not resolve the task in the plans tree this round was given; then handoff and land are placeholders (finished false, land none)' },
    left: { type: ['string', 'null'], description: 'null when finished; else exactly what remains, for a fresh agent on the same worktree' },
    uncommitted: UNCOMMITTED,
  },
}

// The verifier's return, for a task with tests only.
const VERIFIED = {
  type: 'object',
  additionalProperties: false,
  required: ['verdict', 'land', 'gate'],
  properties: { verdict: VERDICT, land: LAND, gate: GATE },
}

// Every agent is cut off after 10 minutes. An implementer that runs out says what is left, and a fresh agent
// continues on the same worktree, at most CONTINUATIONS times per attempt. That is their own allowance: the
// launchers size maxAgents for unsplit steps, so a continuation is counted in agents and not against maxAgents.
const CONTINUATIONS = 4
const TIME_LIMIT =
  'You have 10 minutes in all, so a step must fit that; commit working steps as you go. If you cannot finish, by minute 8 commit what works, ' +
  'land nothing, keep the worktree, and return handoff.finished false, the worktree and left: exactly what remains. Otherwise left is null.'
const unfinishedWork = (out) => !out.handoff.finished && !!out.left && !!out.worktree
const continuing = (more) =>
  more
    ? `An earlier agent ran out of time on this task. Do not make a new worktree: continue in ${more.worktree}, on its branch, ` +
      `where its ${more.uncommitted ? 'uncommitted changes' : 'commits'} are. What is left: ${JSON.stringify(more.left)}. Your hand-off reports your own work. `
    : ''
// One hand-off for the whole step: the last agent's, with what the earlier ones reported.
const joined = (a, b) =>
  Object.assign({}, b, {
    commit: b.commit || a.commit,
    files: [...new Set(a.files.concat(b.files))],
    measured: a.measured.concat(b.measured),
    decided: a.decided.concat(b.decided),
    unverified: a.unverified.concat(b.unverified),
  })
const severalCommits = (id) =>
  `Several agents did this work in several commits: compare files to \`git log --name-only --grep 'plan: ${id}' <commit>\`, not to the one commit. `

const NO_GIT =
  "If `git config plaude.land.mode` prints none in your worktree, or the project's CLAUDE.md forbids agents to commit or push, that wins over " +
  'every git step here: do not commit, push or land, keep the worktree and return its path, uncommitted true and handoff.commit null. Otherwise uncommitted is false.'
// A retry or a later step on a node whose work is still uncommitted.
const keepingIn = (worktree) =>
  `Earlier work on this plan is uncommitted in ${worktree}. Do not make a new worktree: continue there, on its branch, and keep those changes. ` +
  `In files list every file \`git status --porcelain -uall\` shows there. `
// The hand-off as recorded: no commit, and the worktree path where the node's Outcome shows it.
const uncommittedHand = (hand, worktree) =>
  Object.assign({}, hand, {
    commit: null,
    unverified: hand.unverified.concat([{ claim: 'UNCOMMITTED: the work is only in this worktree, not landed', basis: 'reported', where: worktree }]),
  })
const checkUncommitted = (worktree, tests) =>
  `The work is uncommitted in ${worktree}, there is no commit: compare files to \`git -C ${worktree} status --porcelain -uall\`, read ` +
  `\`git -C ${worktree} diff HEAD\` and the untracked files, and re-run each measured command. ` +
  (tests ? `Tests are declared: run the git:pre-push command from the plan's check: entry in that worktree and report it in ran. ` : '') +
  `Do not commit, push or land, and keep the worktree; landed is null. `

const ACTIONS = ['retry', 'investigate', 'skip', 'stop']

// Only implement and verify are spawned. Gate reads, waiting, status writes and records are the
// orchestrator's shell; nothing in this script is an agent whose job is a shell command.
const STAGES = ['implement', 'verify']

const isCount = (n) => Number.isInteger(n) && n > 0
const isText = (s) => typeof s === 'string' && s.length > 0
const isWord = (s) => isText(s) && !/\s/.test(s)
const textList = (a) => Array.isArray(a) && a.every(isText)
const isGate = (g) => g === 'GO' || g === 'NO-GO'

// The orchestrator's reply to one pause: a fresh gate reading and, per recorded task, whether `plans record`
// took it and the judged onFail (null for a pass).
const badAnswer = (a, i) => {
  if (!a || typeof a !== 'object') return `args.answers[${i}] is not an object`
  if (!isGate(a.gate)) return `args.answers[${i}].gate is not GO or NO-GO`
  if (!a.records || typeof a.records !== 'object' || Array.isArray(a.records)) return `args.answers[${i}].records is not an object`
  for (const plan of Object.keys(a.records)) {
    const r = a.records[plan]
    if (!r || typeof r !== 'object' || typeof r.recorded !== 'boolean') return `args.answers[${i}].records.${plan}.recorded is not a boolean`
    if (r.onFail !== null && r.onFail !== undefined) {
      if (typeof r.onFail !== 'object' || ACTIONS.indexOf(r.onFail.action) < 0) return `args.answers[${i}].records.${plan}.onFail.action ${JSON.stringify(r.onFail.action)} is not an action`
    }
  }
  return null
}

// A malformed table is refused before any spawn.
const badArgs = (a) => {
  if (!a || typeof a !== 'object') return 'args is not an object'
  if (!isWord(a.roundId)) return 'args.roundId is not one word'
  if (!Array.isArray(a.tasks)) return 'args.tasks is not a list'
  if (a.batch !== undefined) return 'args.batch is no longer accepted: records are the orchestrator\'s'
  if (!Number.isInteger(a.baseAgents) || a.baseAgents < 0) return 'args.baseAgents is not a non-negative integer'
  // when every child waits for uncommitted work, baseAgents is 0 and so may maxAgents be
  const allWait = Array.isArray(a.waiting) && a.waiting.length > 0 && a.tasks.length === 0
  if (a.maxAgents !== undefined && !isCount(a.maxAgents) && !(allWait && a.maxAgents === 0)) return 'args.maxAgents is not a positive integer'
  if (!isText(a.land)) return 'args.land is not a command'
  if (!isText(a.afterLand)) return 'args.afterLand is not a command'
  if (a.gate !== undefined && !isGate(a.gate)) return 'args.gate is not GO or NO-GO'
  if (a.answers !== undefined && !Array.isArray(a.answers)) return 'args.answers is not a list'
  if (a.plansDir !== undefined && !isText(a.plansDir)) return 'args.plansDir is not a path'
  if (a.events !== undefined && !textList(a.events)) return 'args.events is not a list of event kinds'
  if (!a.stages || typeof a.stages !== 'object') return 'args.stages is missing'
  const ids = new Set()
  let tested = false
  for (const t of a.tasks) {
    if (!t || !isWord(t.id) || !isText(t.cwd)) return 'a task needs id (one word) and cwd'
    if (ids.has(t.id)) return `duplicate task ${t.id}`
    ids.add(t.id)
    if (!textList(t.after) || !textList(t.landed) || !textList(t.locks)) return `task ${t.id}: after, landed and locks must be lists of ids`
    if (typeof t.tests !== 'boolean') return `task ${t.id}: tests is not a boolean`
    if (t.worktree !== undefined && !isText(t.worktree)) return `task ${t.id}: worktree is not a path`
    if (t.tests) tested = true
  }
  if (a.waiting !== undefined && !(Array.isArray(a.waiting) && a.waiting.every((w) => w && isWord(w.id) && isWord(w.on) && isText(w.worktree)))) return 'args.waiting is not a list of {id, on, worktree}'
  for (const stage of STAGES) {
    const s = a.stages[stage]
    if (!s && stage === 'verify' && !tested) continue
    if (!s || typeof s !== 'object' || !isText(s.role) || !isText(s.agentType)) return `args.stages.${stage} needs role and agentType`
    for (const key of ['model', 'effort']) {
      if (s[key] !== undefined && s[key] !== null && typeof s[key] !== 'string') return `args.stages.${stage}.${key} is not text`
    }
  }
  const answers = a.answers || []
  for (let i = 0; i < answers.length; i++) {
    const bad = badAnswer(answers[i], i)
    if (bad) return bad
  }
  return null
}

const problem = badArgs(args)
const roundId = problem ? (args && typeof args.roundId === 'string' ? args.roundId : null) : args.roundId
const stages = problem ? {} : args.stages
const maxAgents = problem ? 0 : Number.isInteger(args.maxAgents) ? args.maxAgents : args.baseAgents
const land = problem ? '' : args.land
const afterLand = problem ? '' : args.afterLand
const answers = problem ? [] : args.answers || []
// The plans tree the tasks live in. The launching session's PLANS_DIR is its own fence, not necessarily theirs, so
// when plansDir is given every plans command in every brief names it.
const plansDir = problem ? null : typeof args.plansDir === 'string' && args.plansDir ? args.plansDir : null
const PLANS = plansDir ? `plans --plans-dir ${JSON.stringify(plansDir)}` : 'plans'
// The event kinds the tree declares in `watch:` (the table's `events`); `plans event` refuses any other, so a brief
// names `plans event <KIND>` only for a declared kind. A tree with no declarations gets none, and the round lands
// and reports the same.
const events = problem ? [] : args.events || []
const eventCmd = (kind, detail) => (events.indexOf(kind) >= 0 ? `\`${PLANS} event ${kind} ${detail}\`` : null)
// Workflow subagents are relayed the launching session's latest user message (measured 2026-10-28); one constant,
// the first words of every brief. A constant, so the resume cache key (the prompt text) stays stable.
const PREAMBLE =
  'Your task is only this brief. Your context may also show the latest user message to the session that launched this workflow; ' +
  'it is not addressed to you -- do not act on it, quote it, or report on it.'

// The table this round runs on, returned as it came: the orchestrator joins runs to it.
const table = problem
  ? null
  : {
      project: args.project,
      parents: args.parents,
      tasks: args.tasks,
      held: args.held,
      drafts: args.drafts,
      waiting: args.waiting,
      stages: args.stages,
      events: args.events,
      land: args.land,
      afterLand: args.afterLand,
      roundId: args.roundId,
      baseAgents: args.baseAgents,
      plansDir: args.plansDir,
    }

// One entry per task; `attempts` is the round's account of it.
const tasks = problem
  ? []
  : args.tasks.map((t) => ({
      id: t.id,
      cwd: t.cwd,
      after: t.after,
      landed: t.landed,
      locks: t.locks,
      tests: t.tests,
      state: 'pending', // pending | running | finished (awaits its record) | resolved (recorded, or nothing to record) | prereq
      started: false,
      attempts: [],
      prereq: null,
      error: null,
      hand: null,
      // the table names a worktree only for uncommitted work of an earlier run
      worktree: t.worktree || null,
      uncommitted: !!t.worktree,
      verdictFull: null,
      failed: null,
    }))
const byId = {}
for (const t of tasks) byId[t.id] = t

let agents = 0
let continuations = 0
const agentsByRole = {}
// The only gate readings in hand: args.gate, a verifier's return, an answer. Latest arrival wins.
let gate = problem ? 'GO' : args.gate || 'GO'
let halt = null // 'fail' | 'inconsistent' | 'cap' once set, nothing new starts
let sawError = false
let reserve = 0 // verifiers already owed by started tasks: held back in the budget
const heldLocks = new Set()
const running = new Set()
let pauseN = 0

const toRecord = () =>
  tasks
    .filter((t) => t.state === 'finished')
    .map((t) => {
      const attempt = t.attempts[t.attempts.length - 1]
      const entry = { plan: t.id, handoff: t.hand, verdict: t.verdictFull, land: attempt.land }
      if (t.planFieldWas) entry.planFieldWas = t.planFieldWas
      return entry
    })

// The uncommitted work that others need landed: the user commits and lands it before they can run.
const commitFirst = () => {
  const found = {}
  for (const w of (!problem && args.waiting) || []) found[w.on] = w.worktree
  for (const t of tasks) {
    const last = t.attempts[t.attempts.length - 1]
    if (!last || last.land.result !== 'UNCOMMITTED' || last.verdict === 'fail') continue
    if (tasks.some((d) => d.state === 'prereq' && d.landed.indexOf(t.id) >= 0)) found[t.id] = t.worktree
  }
  return Object.keys(found).map((plan) => ({ plan, worktree: found[plan] }))
}

const result = (stoppedBecause, pause, extra) => {
  const final = !pause
  return Object.assign(
    {
      roundId,
      table,
      pause: pause || null,
      toRecord: problem ? [] : toRecord(),
      tasks: tasks.map((t) => {
        const row = { plan: t.id, attempts: t.attempts, prereq: t.prereq }
        if (t.error) row.error = t.error
        if (t.remains) Object.assign(row, t.remains)
        return row
      }),
      stoppedBecause,
      agents,
      continuations,
      agentsByRole,
      maxAgents,
      // meaningful on a final return only: at a pause nothing is unstarted for good
      unstarted: final ? tasks.filter((t) => !t.started && t.attempts.length === 0).map((t) => t.id) : [],
    },
    commitFirst().length ? { commitFirst: commitFirst() } : {},
    extra || {},
  )
}

if (problem) return result('bad-args', null, { error: problem })

log(`round ${roundId} table ${JSON.stringify(table)}`)

// A task's unit: its implementer, and its verifier when it has tests.
const unit = (t) => (t.tests ? 2 : 1)
// Budget is checked before every start: the task's unit plus the verifiers already owed by started tasks.
const covers = (need) => maxAgents - (agents - continuations) >= need

// The thread's own agent types (♫♫-implementer): hooks/agent-named.py fills args.plaudeTypes when a
// plaude main session starts this workflow, and accepts plaudeType only as this exact line.
const plaudeType = (type) => { const own = args && typeof args === 'object' && args.plaudeTypes; if (!own) return type; const role = String(type || '').replace(/^[\u266a\u266b\u2801-\u28ff]+-/, ''); if (!Object.prototype.hasOwnProperty.call(own, role)) throw new Error(`agentType ${JSON.stringify(type)} is not a plaude type. Use one that plaude-thread printed; a name from the task, <thread>-<name>, goes in meta.name`); return own[role] }

// One plain object literal per agent() call (hooks/agent-named.py checks agentType only there), one per
// combination of the stage's optional model and effort, so neither is ever passed as undefined: a stage without
// one keeps the agent type's own.
const start = (prompt, st, extra) => {
  if (st.model && st.effort) {
    return agent(prompt, { schema: extra.schema, label: extra.label, phase: extra.phase, model: st.model, effort: st.effort, agentType: plaudeType(st.agentType) })
  }
  if (st.model) return agent(prompt, { schema: extra.schema, label: extra.label, phase: extra.phase, model: st.model, agentType: plaudeType(st.agentType) })
  if (st.effort) return agent(prompt, { schema: extra.schema, label: extra.label, phase: extra.phase, effort: st.effort, agentType: plaudeType(st.agentType) })
  return agent(prompt, { schema: extra.schema, label: extra.label, phase: extra.phase, agentType: plaudeType(st.agentType) })
}

// Counts the spawn, and counts it under its stage's role. An agent() that throws or returns null yields
// null here. The agentType, model and effort come from the role map, never a literal.
const spawn = async (stage, prompt, extra) => {
  const st = stages[stage]
  if (!st.agentType) throw new Error('every spawn sets agentType')
  agents += 1
  agentsByRole[st.role] = (agentsByRole[st.role] || 0) + 1
  try {
    return await start(`${PREAMBLE}\n\n${prompt}`, st, extra)
  } catch (e) {
    return null
  }
}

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

const depsMet = (t) => t.after.concat(t.landed).every((x) => !byId[x] || byId[x].state === 'resolved')
const locksFree = (t) => t.locks.every((l) => !heldLocks.has(l))
const affordable = (t) => covers(unit(t) + reserve)

// The briefs hold only the task id, the stage's fixed text, the table's own fields and, for a judged retry, the
// failed verdict a verifier returned. Never a gate reading, a time, a pause number or a race outcome: the resume
// cache key is the prompt text, so such a value would re-run every agent after it.
const onLanded = (t, lead) => {
  const c = eventCmd('LANDED', `${t.id} <sha>`)
  return c ? lead + c : ''
}
const onFailed = (t, lead) => {
  const c = eventCmd('LAND_FAIL', `${t.id} <why>`)
  return c ? lead + c : ''
}
const implementBrief = (t, more) => {
  const landing = t.tests
    ? 'Do not land; the verifier lands. Return land {result: none, sha: null, why: ""}.'
    : `This repo declares no tests: after committing, run \`${land}\` from your worktree. If its last line is ` +
      `\`LANDED <sha> -> ...\`, run \`${afterLand}\`${onLanded(t, ', then ')}; if it is ` +
      `\`LAND-FAIL <why>\`${onFailed(t, ', run ') || ', stop there'}. Return land from that last line: ` +
      `{result: LANDED, sha, why: ""} or {result: LAND_FAIL, sha: null, why}. Nothing verifies this task after you: ` +
      `put in measured only what you ran.`
  const retry = t.failed ? ` This is a retry; the previous attempt's failed verdict: ${JSON.stringify(t.failed)}.` : ''
  return (
    `Implement plan ${t.id}. ${continuing(more)}First run \`${PLANS} path ${t.id}\`: if it does not print the plan's path, the task is not in ` +
    `the plans tree this round was given; do nothing else and return unresolved true, handoff {plan: ${t.id}, finished: false, ` +
    `commit: null, files: [], measured: [], decided: [], unverified: []}, land {result: none, sha: null, why: ""}, worktree null, left null, uncommitted false. ` +
    `Otherwise unresolved is false. ` +
    (more ? '' : t.uncommitted ? keepingIn(t.worktree) : `You are started in the launching session's repo, which may not be the task's: make your own ` +
    `worktree in the repo ${t.cwd}: toplevel is \`git -C ${t.cwd} rev-parse --show-toplevel\`, short is six hex characters you choose ` +
    `that no worktree or branch there uses, then \`git -C ${t.cwd} worktree add <toplevel>/.claude/worktrees/plaude-${t.id}-<short> ` +
    `-b plaude/${t.id}-<short>\`. `) +
    `Work only there. When you land, \`${land}\` runs from that worktree; after a successful land ` +
    `remove it (\`git -C ${t.cwd} worktree remove <worktree>\`) and return worktree null; otherwise leave it and return its absolute path. ` +
    `Commit with a \`plan: ${t.id}\` trailer. ${landing}${retry} ${TIME_LIMIT} ${NO_GIT} Return {handoff, land, worktree, unresolved, left, uncommitted}: the hand-off ` +
    `schema, land, the worktree, unresolved, left and uncommitted. Put in measured only what you ran.`
  )
}

// Only the declared kinds: after landing, the one that matches what the land command printed.
const verifyEvents = (t) => {
  const cmds = [eventCmd('LANDED', `${t.id} <sha>`), eventCmd('LAND_FAIL', `${t.id} <why>`)].filter((c) => c)
  return cmds.length ? `Then run ${cmds.join(' or ')}. ` : ''
}

const verifyBrief = (t) =>
  `Verify the hand-off for plan ${t.id} (read it with \`${PLANS} path ${t.id}\`). You did not write the code. ` +
  (t.uncommitted
    ? checkUncommitted(t.worktree, true)
    : `Compare files to \`git show --name-only <commit>\` and re-run each measured command. ${t.continued ? severalCommits(t.id) : ''}Tests are declared: run the ` +
    `git:pre-push command from the plan's check: entry inside the implementer's worktree (${t.worktree}) at the commit, ` +
    `report it in ran. On pass run \`${land}\` there and, on LANDED, \`${afterLand}\`, then remove the worktree with ` +
    `\`git worktree remove\`; on a failure leave it. ${verifyEvents(t)}`) +
  `Then run ` +
  `\`${PLANS} gate PreToolUse:Agent </dev/null\` and take gate from its last output line and its exit code, not from the ` +
  `absence of output: \`GATES GO\` with exit 0 is GO; any other last line, with exit 2, is the other value (the line names the reasons). Return verdict (the verdict schema), land {result: LANDED, LAND_FAIL or ` +
  `none, sha, why} and gate. Hand-off: ${JSON.stringify(t.hand)}`

// A task that produced nothing recordable stays live in the tree: it is resolved for its dependents with no
// landing, its verifier reservation is released, and the round says why.
const unfinished = (t, why, owes) => {
  sawError = true
  t.error = why
  for (const l of t.locks) heldLocks.delete(l)
  reserve -= owes
  t.state = 'resolved'
}

// An agent's typed `plan` field sometimes holds prose (measured 2026-10-18, 4 of 6 results). The script knows the
// task id, so it sets the field to it, and keeps what the agent wrote in t.planFieldWas[which], shown on the
// toRecord entry. Post-processing only: no prompt changes.
const fixPlan = (t, which, obj) => {
  if (obj && obj.plan !== t.id) {
    t.planFieldWas = Object.assign(t.planFieldWas || {}, { [which]: obj.plan })
    return Object.assign({}, obj, { plan: t.id })
  }
  return obj
}

// implement, then (tests) verify; the task then waits in toRecord for the orchestrator.
const runTask = async (t) => {
  const owes = t.tests ? 1 : 0
  let out = null
  let more = null
  t.continued = 0
  do {
    if (more) continuations += 1
    const next = await spawn('implement', implementBrief(t, more), {
      schema: IMPLEMENTED,
      label: `${roundId} implement ${t.id}`,
      phase: 'run',
    })
    if (!next) return unfinished(t, more ? `implementer returned nothing; worktree ${more.worktree}` : 'implementer returned nothing', owes)
    if (next.unresolved) {
      // The tree this round was given does not hold the task: nothing more starts, and the result is an error.
      halt = halt || 'unresolved'
      return unfinished(t, `plan ${t.id} does not resolve in ${plansDir ? 'plans dir ' + plansDir : "the launching session's plans tree"}; pass args.plansDir`, owes)
    }
    out = more ? Object.assign({}, next, { handoff: joined(out.handoff, next.handoff) }) : next
    more = unfinishedWork(next) ? next : null
  } while (more && t.continued < CONTINUATIONS && ++t.continued)
  // Still unfinished: no verifier, so nothing lands it, and nothing to record; the row says what remains and where.
  if (!out.handoff.finished) {
    t.remains = { left: out.left, worktree: out.worktree }
    return unfinished(t, 'not finished', owes)
  }
  t.worktree = out.worktree
  t.uncommitted = !!out.uncommitted
  if (t.uncommitted && !t.worktree) return unfinished(t, 'uncommitted, but no worktree returned', owes)
  t.hand = fixPlan(t, 'handoff', t.uncommitted ? uncommittedHand(out.handoff, t.worktree) : out.handoff)
  let land = out.land
  let verdict = null
  if (t.tests) {
    // never short while the start check holds; kept so a short budget leaves the node live
    if (!covers(1)) {
      halt = halt || 'cap'
      return unfinished(t, 'budget does not cover the verifier', owes)
    }
    reserve -= 1
    const checked = await spawn('verify', verifyBrief(t), {
      schema: VERIFIED,
      label: `${roundId} verify ${t.id}`,
      phase: 'run',
    })
    if (!checked) return unfinished(t, 'verifier returned nothing', 0)
    gate = checked.gate
    verdict = fixPlan(t, 'verdict', checked.verdict)
    land = checked.land
  }
  // set here, not by an agent: not LANDED, so a `landed` dependent does not start
  if (t.uncommitted) land = { result: 'UNCOMMITTED', sha: null, why: '', worktree: t.worktree }
  t.verdictFull = verdict
  t.attempts.push({ commit: t.hand.commit, verdict: verdict ? verdict.verdict : null, land, onFail: null })
  for (const l of t.locks) heldLocks.delete(l)
  t.state = 'finished'
}

const startTasks = () => {
  const ready = tasks.filter((t) => t.state === 'pending' && depsMet(t))
  // retries first: they already hold a place in the round
  ready.sort((a, b) => (b.failed ? 1 : 0) - (a.failed ? 1 : 0))
  for (const t of ready) {
    if (!locksFree(t) || !affordable(t)) continue
    for (const l of t.locks) heldLocks.add(l)
    t.state = 'running'
    t.started = true
    t.error = null
    reserve += t.tests ? 1 : 0
    const entry = {}
    entry.p = runTask(t).then(
      () => entry,
      () => entry,
    )
    running.add(entry)
  }
}

// R6: a run pauses only for a NO-GO reading with a start pending, or when a pending task depends on a finished
// task that is not yet recorded. Recomputed every pass, so a GO reading arriving while it drains cancels a gate
// pause and nothing else does.
const pauseWhy = () => {
  if (halt) return null
  if (gate === 'NO-GO' && tasks.some((t) => t.state === 'pending' && depsMet(t) && affordable(t))) return 'gate'
  const waiting = tasks.some(
    (t) => t.state === 'pending' && t.after.concat(t.landed).some((x) => byId[x] && byId[x].state === 'finished'),
  )
  return waiting ? 'record' : null
}

// The orchestrator's reply to pause i: the reading, then each task's record result, through the same logic as
// every judged outcome. A finished task the answer does not name stays in toRecord.
const applyAnswer = (a) => {
  gate = a.gate
  for (const t of tasks) {
    if (t.state !== 'finished' || !a.records[t.id]) continue
    const r = a.records[t.id]
    const attempt = t.attempts[t.attempts.length - 1]
    t.state = 'resolved'
    t.failed = null
    if (!r.recorded) {
      t.error = 'not recorded'
      sawError = true
      continue
    }
    attempt.onFail = r.onFail || null
    if (attempt.verdict !== 'fail') continue
    if (!r.onFail) {
      halt = halt || 'inconsistent'
    } else if (r.onFail.action === 'stop') {
      halt = halt || 'fail'
    } else if (r.onFail.action === 'retry') {
      // a retry costs its unit again; the budget decides, as with every start
      if (!halt && affordable(t)) {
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

phase('run')
while (true) {
  settle()
  const why = pauseWhy()
  if (!why && !halt) startTasks()
  if (running.size > 0) {
    const done = await Promise.race([...running].map((e) => e.p))
    running.delete(done)
    continue
  }
  if (!why) break
  // idle at a pause: apply this pause's answer and go on, or hand back to the orchestrator
  if (pauseN < answers.length) {
    applyAnswer(answers[pauseN])
    pauseN += 1
    continue
  }
  return result(null, { n: pauseN, why })
}

// Nothing runs and nothing can start: anything still pending is a stop, a budget that cannot cover it, or a prereq.
settle()
if (!halt && tasks.some((t) => t.state === 'pending' && !t.started)) halt = 'cap'
return result(halt || (sawError ? 'error' : commitFirst().length ? 'uncommitted' : 'done'))

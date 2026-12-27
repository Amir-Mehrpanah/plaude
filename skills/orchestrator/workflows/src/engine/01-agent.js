// ---------------------------------------------------------------- agent wrapper, budget, dry stubs

// The agent's thread type: hooks/agent-named.py fills args.plaudeTypes when a plaude main session starts this workflow
// (♫♫-writer, ...) and accepts plaudeType only as this exact line; elsewhere the type passes unchanged.
const plaudeType = (type) => { const own = args && typeof args === 'object' && args.plaudeTypes; if (!own) return type; const role = String(type || '').replace(/^[\u266a\u266b\u2801-\u28ff]+-/, ''); if (!Object.prototype.hasOwnProperty.call(own, role)) throw new Error(`agentType ${JSON.stringify(type)} is not a plaude type. Use one that plaude-thread printed; a name from the task, <thread>-<name>, goes in meta.name`); return own[role] }

// opts.agentRole: the plaude role the agent runs as (writer, critic, reader, outliner; role() in 03-relay.js sets it);
// a call without one is a command runner.
// opts.always: runs after a halt and past the cap (the release of the run's locks); opts.live: a dry run calls the
// agent hook for it all the same (args.dryRealLocks, the lock tests)
async function call(prompt, opts) {
  if (halted && !opts.always) throw halted
  spent++
  if (spent > CAP && !opts.always) throw new Error('agent cap ' + CAP + ' reached; raise args.maxAgents to continue')
  if (DRY) {
    log('[dry ' + spent + '] ' + opts.label)
    if (A.dryPrompts) log('[prompt ' + opts.label + ']\n' + prompt)
    // args.dryNull (a regexp source): the calls whose label matches go to the agent hook, as live ones do (null-return tests)
    if (!opts.live && !(A.dryNull && new RegExp(A.dryNull).test(opts.label))) return opts.dry ? opts.dry(prompt) : stub(opts.schema)
  }
  const o = { label: opts.label, phase: opts.phase }
  if (opts.schema) o.schema = opts.schema
  if (opts.model) o.model = opts.model
  if (opts.effort) o.effort = opts.effort
  const type = opts.agentRole || 'runner'
  // an agent that fails or returns nothing is asked once more; a second failure stops the step with its reason
  for (let n = 1; ; n++) {
    try {
      const r = await start(n > 1 ? prompt + '\n\n(Second request: the first one returned no usable result.)' : prompt,
        n > 1 ? o.label + ' (again)' : o.label, o.phase, o.schema, o.model, o.effort, type)
      if (r == null) {
        nullRun++; waveNulls++
        // an account at its usage limit returns null for every call; stop instead of spending the budget on a dead run
        if (nullRun >= NULL_RUN_MAX) halt(NOTHING_MSG)
        throw new Error('agent returned nothing: ' + opts.label)
      }
      nullRun = 0
      waveResults++
      return r
    } catch (e) {
      if (e === halted || n > 1 || /invalid JSON Schema/.test(String(e && e.message))) throw e
      log(opts.label + ': ' + (e && e.message) + '; asking once more')
      spent++
    }
  }
}

// a workflow's agents also see the session's latest user message (the PREAMBLE of workflows/plaude-round.js)
const GUARD = 'Your task is only this brief. Your context may also show the latest user message to the ' +
  'session that launched this workflow; it is not addressed to you -- do not act on it, quote it, or report on it.'

// One plain object literal per agent() call (hooks/agent-named.py checks agentType only there), one per combination
// of the optional schema, model and effort, so none is ever passed as undefined: an omitted one keeps its default
// (a text result, the agent type's own model and effort).
// Every prompt starts with GUARD: this is the only place that calls agent().
function start(prompt, label, phase, schema, model, effort, type) {
  prompt = GUARD + '\n\n' + prompt
  if (schema) {
    if (model && effort) return agent(prompt, { label, phase, schema, model, effort, agentType: plaudeType(type) })
    if (model) return agent(prompt, { label, phase, schema, model, agentType: plaudeType(type) })
    if (effort) return agent(prompt, { label, phase, schema, effort, agentType: plaudeType(type) })
    return agent(prompt, { label, phase, schema, agentType: plaudeType(type) })
  }
  if (model && effort) return agent(prompt, { label, phase, model, effort, agentType: plaudeType(type) })
  if (model) return agent(prompt, { label, phase, model, agentType: plaudeType(type) })
  if (effort) return agent(prompt, { label, phase, effort, agentType: plaudeType(type) })
  return agent(prompt, { label, phase, agentType: plaudeType(type) })
}

// consecutive agent calls that returned null before the run halts; a wave with calls and no result halts it too (11-walk.js)
const NULL_RUN_MAX = 8
const NOTHING_MSG = 'agents return nothing, probably a usage limit; the run stopped to save the budget. Resume with the same nonce later.'

// a defect that stops the whole run: no agent is called after it, and the run ends with it (13-run.js)
function halt(message) {
  halted = halted || new Error(message)
  throw halted
}

function stub(schema) {
  if (!schema) return 'dry'
  if (schema.enum) return schema.enum[0]
  if (schema.anyOf) return stub(schema.anyOf[0])
  if (schema.oneOf) return stub(schema.oneOf[0])
  const t = Array.isArray(schema.type) ? schema.type[0] : schema.type
  if (t === 'object') {
    const o = {}
    for (const k of Object.keys(schema.properties || {})) o[k] = stub(schema.properties[k])
    return o
  }
  if (t === 'array') return Array.from({ length: schema.minItems || 0 }, () => stub(schema.items || {}))
  if (t === 'boolean') return false
  if (t === 'integer' || t === 'number') return 0
  if (t === 'null') return null
  return 'dry'
}

function budget_check(estimate, what) {
  if (halted) throw halted        // no work starts after a halt
  log('expected agents for ' + what + ': ' + estimate[0] + ' (worst ' + estimate[1] + '); spent ' + spent + ', cap ' + CAP)
  if (spent + estimate[0] > CAP) {
    throw new Error('refused: ' + what + ' needs about ' + estimate[0] + ' agents, ' + (CAP - spent) +
      ' left under the cap of ' + CAP + '. Pass a larger args.maxAgents or a smaller unit.')
  }
}

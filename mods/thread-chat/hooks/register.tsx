// thread-chat: the main view shows one plaude thread's chat, or the whole main chat.
//
// It stays Claude Code's own view: rows of other threads are drawn as nothing, and the
// thread's agents' messages are drawn under the main row they came after (which row belongs
// to which thread is hooks/threadchat.py's answer). So the prompt box, its draft, scrolling,
// permission prompts and dialogs are Claude Code's own, and changing the chat touches none.
//
// The band (plaude.tmux.conf, bin/plaude-mute) and this mod talk through options of the tmux
// pane claude runs in, and no key is sent to claude:
//   @plaude_req      a request: N, a click on thread N (N shown already: the main chat).
//                    plaude-mute sets it and writes the session's .req file, which this mod
//                    watches; the mod unsets it. While a single agent's own transcript is on
//                    screen it is dropped: a mod may leave that only on the person's own key.
//   @plaude_sel      the thread shown, 0 the main chat; set while the mod runs
//   @plaude_session  the session's id
import { atom, read } from 'claude-code'
import type { EngineInterface, Register, TurnStepChunk } from 'claude-code'

import type { ThreadChatBlock, ThreadChatModel } from '../types'

const selRef = { plugin: 'thread-chat', key: 'sel' } as const
const modelRef = { plugin: 'thread-chat', key: 'model' } as const
const liveRef = { plugin: 'thread-chat', key: 'live' } as const
const viewRef = { plugin: 'thread-chat', key: 'view' } as const
const streamsRef = { plugin: 'thread-chat', key: 'streams' } as const
const EMPTY: ThreadChatModel = {
  session: '', last: '', current: [], rows: {}, labels: {}, agents: {}, tail: {}, foot: {},
}
const selAtom = atom(selRef, 0)
const modelAtom = atom(modelRef, EMPTY)
const liveAtom = atom(liveRef, [] as number[])
const viewAtom = atom(viewRef, null as string | null)
const streamsAtom = atom(streamsRef, {} as Record<string, string>)

/** How often the .req file is looked at, and the transcripts while a thread is shown. */
const WATCH_MS = 100
const REFRESH_MS = 700
/** An agent's text is drawn again at most this often while it writes. */
const STREAM_MS = 250

/** The line that tells Claude where a message was typed; hooks/threadchat.py NOTE reads it. */
export const typedNote = (n: number, label: string): string =>
  `[plaude] The user typed this in the chat of thread ${n} ("${label.replaceAll('"', "'")}"); ` +
  'treat it as a hint for the sort step, the sort decides.'

/** A row's id as hooks/threadchat.py has it: a uuid without its last group, which may be the
 * number of the block the row draws. */
const rowId = (id: string): string => id.replace(/-[0-9a-f]{12}$/, '')
const isLaterBlock = (id: string): boolean => /-0{9}(?!000)[0-9a-f]{3}$/.test(id)

// ---------------------------------------------------------------- module state

let pane = ''
let session = ''
let transcript = ''
let sel = 0
let live: number[] = []
let view: string | null = null
let labels: Record<string, string> = {}
let lastTurn = ''
/** The last turn's opener when the running one was submitted: until the model names a newer
 * one, the running turn is not in the transcript yet. */
let turnAtSubmit = ''
let signature = ''
let ring = ''
let isStarted = false
let refreshing: Promise<void> | null = null
const typed: [string, number][] = []
/** Text waiting in the queue that Claude Code hands over only when its turn comes -> the chat it
 * was sent in, which may be left by then. */
const waiting = new Map<string, number>()
/** The last slash command, the chat it was sent in, and how many are running. */
let commandLine = ''
let commandChat = 0
let commands = 0
const streams: Record<string, string> = {}

const run = ($: EngineInterface, argv: string[]) => $.process.run(argv, { timeoutMs: 20000 })
const root = ($: EngineInterface): string => `${$.plugin.root}/../..`
const log = ($: EngineInterface, text: string) => $.ui.log(text, { to: 'debug' })

/** Tells the band what is shown; the threads left and opened count as seen. */
async function publish($: EngineInterface, seen: number[]): Promise<void> {
  await run($, [
    'tmux', 'set-option', '-p', '-t', pane, '@plaude_sel', String(sel), ';',
    'set-option', '-p', '-t', pane, '@plaude_session', session, ';',
    'if-shell', '-F', `#{==:#{@plaude_band_pane},${pane}}`, `set-option -g @plaude_band_sel ${sel}`,
  ])
  const numbers = [...new Set(seen)].filter(n => n > 0).map(String)
  await run($, ['sh', `${root($)}/bin/plaude-mute`, 'seen', session, ...numbers])
}

async function show($: EngineInterface, n: number): Promise<void> {
  if (n === sel) return
  // The first model, or one gone stale while the main chat was shown, before the switch: else
  // the chat would be drawn from it.
  if (n !== 0) await refresh($)
  if (n !== 0 && labels[String(n)] === undefined) return
  const was = sel
  sel = n
  await $.state.set(selRef, n)
  $.clock.after(0, () => publish($, [was, n]))
}

/** The chat a text was sent in. */
function sentIn(text: string): number {
  const n = waiting.get(text.trim()) ?? sel
  waiting.delete(text.trim())
  return n
}

/** A turn starts from a message sent in chat n. */
async function begin($: EngineInterface, n: number): Promise<void> {
  turnAtSubmit = lastTurn
  live = [n]
  await $.state.set(liveRef, live)
}

/** What changes when the thread record or a transcript does. */
async function stamp($: EngineInterface): Promise<string> {
  const base = transcript.replace(/\.jsonl$/, '')
  const parts = await Promise.all([
    ...[`${records()}/${session}.json`, transcript].map(async path => {
      try {
        const { size, mtimeMs } = await $.fs.stat(path)
        return `${size} ${mtimeMs}`
      } catch {
        return '-'
      }
    }),
    (async () => {
      try {
        return (await $.fs.list(`${base}/subagents`)).map(f => `${f.name} ${f.size}`).sort().join()
      } catch {
        return '-'
      }
    })(),
  ])
  return [...parts, JSON.stringify(typed)].join('|')
}

/** plaude's thread records, in the config folder the transcript lies in. */
const records = (): string => `${transcript.replace(/\/projects\/.*$/, '')}/plaude-threads`

/** Reads the model again if anything changed; one at a time, a caller meanwhile waits for it. */
function refresh($: EngineInterface): Promise<void> {
  refreshing ??= readModel($)
    .catch(error => void log($, `model: ${error}`))
    .finally(() => {
      refreshing = null
    })
  return refreshing
}

async function readModel($: EngineInterface): Promise<void> {
  if (transcript === '') return
  const id = session
  const now = await stamp($)
  if (now === signature) return
  const out = await run($, ['python3', `${root($)}/hooks/threadchat.py`, id, transcript, JSON.stringify(typed)])
  if (out.exitCode !== 0) {
    await log($, `model failed: ${out.stderr.slice(-300)}`)
    return
  }
  if (id !== session) return
  signature = now
  const model = JSON.parse(out.stdout) as ThreadChatModel
  labels = model.labels
  lastTurn = model.last
  if (model.last !== turnAtSubmit && model.current.join() !== live.join()) {
    live = model.current
    await $.state.set(liveRef, live)
  }
  await $.state.set(modelRef, model)
}

/** Follows the session: /clear and /resume change it under a running claude. */
async function follow($: EngineInterface): Promise<void> {
  const path = (await $.session.info()).transcriptPath
  if (path === '' || path === transcript) return
  const isNew = transcript !== ''
  transcript = path
  session = (path.split('/').pop() ?? '').replace(/\.jsonl$/, '')
  signature = ''
  ring = ''
  if (isNew) {
    typed.length = 0
    waiting.clear()
    labels = {}
    sel = 0
    await $.state.set(selRef, 0)
    await $.state.set(modelRef, EMPTY)
  }
  await publish($, [])
}

/** Takes the pane's request, if there is one. */
async function answer($: EngineInterface): Promise<void> {
  const out = await run($, [
    'tmux', 'display-message', '-p', '-t', pane, '#{@plaude_req}', ';',
    'set-option', '-p', '-u', '-t', pane, '@plaude_req',
  ])
  const n = Number(out.stdout.trim())
  if (n >= 1 && n <= 9 && view === null) await show($, n === sel ? 0 : n)
}

/** Whether plaude-mute wrote the .req file since the last look. */
async function rang($: EngineInterface): Promise<boolean> {
  if (session === '') return false
  let now = '-'
  try {
    now = String((await $.fs.stat(`${records()}/${session}.req`)).mtimeMs)
  } catch {
    // none yet
  }
  const isNew = now !== ring // the first look asks too: a request may have come before it
  ring = now
  return isNew
}

/** `work` every `ms`, never twice at once, and never ended by an error. */
function loop($: EngineInterface, ms: number, work: () => Promise<void>): void {
  let isBusy = false
  $.clock.every(ms, async () => {
    if (isBusy) return
    isBusy = true
    try {
      await work()
    } catch (error) {
      await log($, String(error))
    } finally {
      isBusy = false
    }
  })
}

// ---------------------------------------------------------------- hooks

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const started = await next(e)
    if (isStarted) return started
    pane = (await $.env.get('TMUX_PANE')) ?? ''
    if (pane === '') return started
    isStarted = true
    sel = await read($, selAtom) // a reload of the mod keeps the state
    await run($, ['tmux', 'set-option', '-p', '-u', '-t', pane, '@plaude_req']) // a killed claude's
    $.clock.after(0, () => follow($))
    loop($, WATCH_MS, async () => {
      if (await rang($)) await answer($)
    })
    loop($, REFRESH_MS, async () => {
      await follow($)
      // The main chat needs no model: show() reads it when a thread is asked for.
      if (sel !== 0) await refresh($)
    })
    return started
  })

  on('session.end', async ($, e, next) => {
    if (pane !== '') {
      const unset = ['@plaude_sel', '@plaude_session', '@plaude_req'].flatMap(name => [
        ';', 'set-option', '-p', '-u', '-t', pane, name,
      ])
      await run($, ['tmux', 'if-shell', '-F', `#{==:#{@plaude_band_pane},${pane}}`,
        'set-option -gu @plaude_band_sel', ...unset])
      if (ring !== '' && ring !== '-') await $.fs.remove(`${records()}/${session}.req`).catch(() => {})
    }
    return next(e)
  })

  // A message typed in a thread's chat belongs to it, and Claude is told so.
  on('prompt.submit', async ($, e, next) => {
    if (e.origin.kind !== 'composer' || view !== null) return next(e)
    const n = e.command === undefined ? sentIn(e.text) : commandChat
    if (e.turnId === undefined) await begin($, n)
    if (e.command === undefined) typed.push([e.text, n])
    if (n === 0) return next(e)
    return next({ ...e, context: [...(e.context ?? []), typedNote(n, labels[String(n)] ?? '')] })
  })

  // Slash commands and ! lines: most raise no prompt.submit, so their row in the transcript gets
  // a mark, a row neither drawn nor sent to Claude; hooks/threadchat.py reads it.
  on('command.run', async ($, e, next) => {
    if (e.origin.kind !== 'composer') return next(e)
    commandLine = `/${e.command} ${e.args}`.trim()
    commandChat = sentIn(commandLine)
    commands += 1
    try {
      return await next(e)
    } finally {
      commands -= 1
    }
  })
  on('session.append', { door: ['prompt', 'command', 'notice', 'queue'] }, async ($, e, next) => {
    const block = e.message.content[0]
    const text = e.agentId === undefined && block?.type === 'text' ? String(block.text) : ''
    if (e.door === 'queue') {
      if (text !== '' && !text.startsWith('<')) waiting.set(text.trim(), sel)
      return next(e)
    }
    const bash = /^<bash-input>([^]*)<\/bash-input>/.exec(text)
    const isFork = text !== '' && text.trim() === commandLine // a skill run as a fork: no tags
    if (bash === null && !isFork && !/^<command-(name|message)>/.test(text)) return next(e)
    const n = bash === null ? commandChat : sentIn(bash[1] ?? '')
    if (bash !== null) await begin($, n)
    if (isFork) {
      commandLine = ''
      typed.push([text, n])
    }
    const kept = await next(e)
    if (n !== 0) {
      const data = { row: e.uuid, thread: n }
      $.clock.after(0, () => $.session.append({
        message: { type: 'system', name: 'thread-chat.typed', content: [], data },
      }))
    }
    return kept
  })
  // Taken back from the queue into the prompt box, a text is sent anew.
  on('prompt.change', ($, e, next) => {
    for (const text of waiting.keys()) if (e.text.includes(text)) waiting.delete(text)
    return next(e)
  })

  // A reply being streamed is no ui.render row. The main one waits here while the chat of
  // another thread is shown, until its block ends or that chat is left; an agent's is drawn at
  // the foot of its thread's chat, until its transcript holds it.
  on('turn.step', async function* ($, e, next) {
    const stream = next(e)[Symbol.asyncIterator]()
    if (e.agentId !== undefined) {
      const id = e.agentId
      let drawn = 0
      for (;;) {
        const r = await stream.next()
        if (r.done) {
          $.clock.after(0, async () => {
            if (sel !== 0) await refresh($)
            delete streams[id]
            await $.state.set(streamsRef, { ...streams })
          })
          return r.value
        }
        if (r.value.kind === 'text') {
          streams[id] = (streams[id] ?? '') + r.value.text
          if (sel !== 0 && Date.now() - drawn > STREAM_MS) {
            drawn = Date.now()
            await $.state.set(streamsRef, { ...streams })
          }
        }
        yield r.value
      }
    }
    let held: TurnStepChunk[] = []
    for (;;) {
      const r = await stream.next()
      if (r.done) {
        yield* held
        return r.value
      }
      held.push(r.value)
      if (r.value.kind === 'text' && sel !== 0 && !live.includes(sel)) continue
      yield* held
      held = []
    }
  })

  // Which transcript is on screen: the band above the prompt is asked again at every switch.
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const shown = e.props.view.agentId ?? null
    if (shown !== view) {
      view = shown
      $.clock.after(0, () => $.state.set(viewRef, shown))
    }
    return next(e)
  })

  on(
    'ui.render',
    {
      component: [
        'UserMessage', 'AssistantMessage', 'ToolUse', 'ToolResult', 'ToolGroup', 'TurnDuration',
        'CommandOutput', 'InfoNotice', 'Welcome',
      ],
    },
    async ($, e, next) => {
      if (e.component === 'UserMessage' && e.requestId !== 'placeholder') {
        const text = e.props.text.trim()
        const isHeld = text.startsWith('/') || commands > 0
        if (isHeld && !waiting.has(text) && !typed.some(([t]) => t.trim() === text)) waiting.set(text, sel)
      }
      const n = await read($, selAtom)
      if (n === 0 || (await read($, viewAtom)) !== null) return next(e)
      const { Box, Text, Markdown } = $.ui.resolve(e)
      const model = await read($, modelAtom)
      const id = String(e.requestId)
      const calls = e.component === 'ToolGroup' ? e.props.calls.map(c => c.tool_use_id) : []
      // A message still waiting in the queue has no transcript row: it is where it was typed.
      const queued = e.component !== 'UserMessage' ? undefined
        : waiting.get(e.props.text.trim()) ?? typed.findLast(([t]) => t === e.props.text)?.[1]
      const chats = model.rows[calls[0] ?? rowId(id)] ?? (queued === undefined ? await read($, liveAtom) : [queued])
      if (e.component === 'Welcome' || !chats.includes(n)) return <Box />
      const own = await next(e)
      const isBare = isLaterBlock(id) || (e.component === 'ToolUse' && !e.props.isRunning)
      const keys = e.component === 'ToolGroup' ? calls : isBare ? [] : [rowId(id)]
      const blocks = keys.flatMap(k => (k === undefined ? undefined : model.tail[k]) ?? []).filter(b => b.thread === n)
      if (keys.includes(model.foot[String(n)] ?? '')) {
        for (const [agent, text] of Object.entries(await read($, streamsAtom))) {
          const [owner, name] = model.agents[agent] ?? [0, '']
          if (owner === n) blocks.push({ thread: n, kind: 'text', name, text: `${text}…` })
        }
      }
      if (blocks.length === 0) return own
      const draw = (b: ThreadChatBlock) => {
        switch (b.kind) {
          case 'result':
            return <Box marginLeft={2}><Text dimColor>⎿  </Text><Text dimColor>{b.text}</Text></Box>
          case 'note':
            return <Box marginTop={1}><Text dimColor>● {b.name} › {b.text}</Text></Box>
          case 'tool':
            return (
              <Box marginTop={1}>
                <Text color="success">● </Text>
                <Text color="suggestion">{b.name} › </Text>
                <Text bold wrap="truncate-end">{b.text}</Text>
              </Box>
            )
          case 'prompt':
            return (
              <Box marginTop={1} flexDirection="column">
                <Text dimColor>› to {b.name}</Text>
                <Text backgroundColor="userMessageBackground">❯ {b.text}</Text>
              </Box>
            )
          case 'text':
            return (
              <Box marginTop={1} flexDirection="column">
                <Text color="suggestion">● {b.name} ›</Text>
                <Box marginLeft={2}><Markdown text={b.text} /></Box>
              </Box>
            )
        }
      }
      return <Box flexDirection="column">{own}{blocks.map(draw)}</Box>
    },
  )
}

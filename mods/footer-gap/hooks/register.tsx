// footer-gap: fullscreen terminal only.
//
// The engine draws its at-a-glance agent list under the hint line with one
// blank row above it. That row belongs to the list's own container, which no
// `ui.render` component reaches, so this mod hides the engine's rows (an
// `AgentRow` hidden "is left out of the list: of its drawing, its count and
// its keys"; with none left the list, `● main` and the blank row go) and draws
// the same list itself, under the hint line, inside the `PromptHint` answer:
//
// - rows, glyphs and theme colours as the engine draws them (`● main`, `◯`,
//   `❯` pointer, `stopped ·`), elapsed time counted every second;
// - the keys: ↓ from the prompt enters the list, ↑/↓ move, ↑ above `main` or
//   Esc leaves, Enter opens the transcript (`$.ui.view`), x stops a running
//   agent (TaskStop) or clears a stopped one, typing returns to the prompt;
// - the hint line as the engine words it in each state.
//
// While an agent's transcript is on screen the engine's own list is shown
// again: there the engine keeps its `main` row (and so the blank row) whatever
// a mod hides, and `ui.key` is "never raised ... in an agent's view", so only
// the engine's list can take the keys. The empty status line keeps no blank
// row either (anthropics/claude-code#83402).
import { atom, read } from 'claude-code'
import type { AgentInfo, EngineInterface, Register } from 'claude-code'

import type { FooterGapFocus, FooterGapRow, FooterGapSnapshot } from '../types'

const snapshotRef = { plugin: 'footer-gap', key: 'snapshot' } as const
const focusRef = { plugin: 'footer-gap', key: 'focus' } as const
const viewRef = { plugin: 'footer-gap', key: 'view' } as const
const snapshotAtom = atom(snapshotRef, { now: 0, rows: [] } as FooterGapSnapshot)
const focusAtom = atom(focusRef, { isFocused: false, selected: 0 } as FooterGapFocus)
const viewAtom = atom(viewRef, null as string | null)

type Fullscreenable = { surface: string; viewport?: { isFullscreen?: boolean } }

/** The one layout this mod changes: the terminal in fullscreen. */
export const isFullscreenTerminal = (e: Fullscreenable): boolean =>
  e.surface === 'terminal' && e.viewport?.isFullscreen === true

// ---------------------------------------------------------------- formatting

/** Elapsed time as the engine's rows write it: `9s`, `1m 2s`, `1h 2m 3s`. */
export const formatElapsed = (ms: number): string => {
  const total = Math.max(0, Math.floor(ms / 1000))
  const d = Math.floor(total / 86400)
  const h = Math.floor((total % 86400) / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  if (d > 0) return `${d}d ${h}h ${m}m`
  if (h > 0) return `${h}h ${m}m ${s}s`
  if (m > 0) return `${m}m ${s}s`
  return `${s}s`
}

/** Token counts as the engine's rows write them: `950`, `22.0k`, `1.2m`. */
export const formatTokens = (n: number): string =>
  n >= 1_000_000 ? `${(n / 1_000_000).toFixed(1)}m` : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : `${n}`

/** The right-hand column of a row: `[stopped · ]1m 2s · ↓ 22.0k tokens`. */
export const rowMeta = (r: FooterGapRow, now: number): string => {
  const parts: string[] = []
  if (r.state !== 'running') parts.push(r.state)
  parts.push(formatElapsed((r.endTime ?? now) - r.startTime))
  if (r.tokenCount > 0) parts.push(`↓ ${formatTokens(r.tokenCount)} tokens`)
  return parts.join(' · ')
}

/** The left-hand text of a row after its bullet: `general-purpose  label`. */
export const rowTitle = (r: FooterGapRow): string =>
  r.body !== undefined ? (r.body.split('\n')[0] ?? '') : r.label ? `${r.name}  ${r.label}` : r.name

/**
 * The hint line's words while the list has the keys. The engine offers its
 * stop-all chord only while two or more agents run (seen on 2.1.353: one
 * running agent, or one running beside a stopped one, reads `x to stop` alone).
 */
export const focusedHint = (rows: readonly FooterGapRow[], selected: number): string => {
  const row = rows[selected - 1]
  if (!row) return '↑/↓ to select'
  if (row.state !== 'running') return 'enter to view · x to clear'
  const running = rows.filter(r => r.state === 'running').length
  return running >= 2 ? 'enter to view · x to stop · ctrl+x ctrl+k to stop all agents' : 'enter to view · x to stop'
}

/** What the unfocused hint line adds after the engine's words, as the engine would. */
export const restingTail = (rows: readonly FooterGapRow[], isDraft: boolean): string | null => {
  if (isDraft || rows.length === 0) return null
  return rows.some(r => r.state !== 'running') ? '↓ to resume subagent' : '↓ to manage'
}

/**
 * The mode pill the engine draws ahead of a hint line it did not draw itself,
 * by `{ plugin: "engine", key: "mode" }`; its answer starts three cells after
 * it (` · `). Null where the mode draws no pill or is not known.
 */
export const PILLS: Readonly<Record<string, string>> = {
  auto: '⏵⏵ auto mode on',
  acceptEdits: '⏵⏵ accept edits on',
  default: '⏸ manual mode on',
  manual: '⏸ manual mode on',
  plan: '⏸ plan mode on',
  bypassPermissions: '⏵⏵ bypass permissions on',
}

/** Cells between the hint line's start and where a hook's own answer is drawn. */
export const answerOffset = (mode: string | undefined): number => {
  const pill = mode === undefined ? undefined : PILLS[mode]
  return pill === undefined ? 0 : [...pill].length + 3
}

const tailOf = (tail: string | null): { tail?: string } => (tail === null ? {} : { tail })

// ---------------------------------------------------------------- the rows

/** What the AgentRow hook last heard for an agent, before this mod hid it. */
export type Heard = { isHidden: boolean; body?: string; label: string }

const LIVE = new Set<AgentInfo['taskStatus']>(['pending', 'running', 'paused'])

/**
 * The agents the engine's list would draw, parents before their children:
 * live ones, and stopped or failed ones until cleared; none another mod or
 * the person's settings hide.
 */
export const toRows = (
  list: readonly AgentInfo[],
  heard: ReadonlyMap<string, Heard>,
  cleared: ReadonlySet<string>,
  endTimes: ReadonlyMap<string, number>,
): FooterGapRow[] => {
  const shown = list.filter(a => {
    if (!a.hasRow || cleared.has(a.id) || heard.get(a.id)?.isHidden) return false
    return LIVE.has(a.taskStatus) || a.taskStatus === 'killed' || a.taskStatus === 'failed'
  })
  const ids = new Set(shown.map(a => a.id))
  const rows: FooterGapRow[] = []
  const visit = (parentId: string | undefined, depth: number) => {
    for (const a of shown) {
      const parent = a.parentId !== undefined && ids.has(a.parentId) ? a.parentId : undefined
      if (parent !== parentId) continue
      const h = heard.get(a.id)
      const state = LIVE.has(a.taskStatus) ? 'running' : a.taskStatus === 'killed' ? 'stopped' : 'failed'
      const row: FooterGapRow = {
        id: a.id,
        depth,
        name: a.name ?? a.type,
        label: ((h?.label ?? a.label).split('\n')[0] ?? '').trim(),
        startTime: a.startTime,
        tokenCount: a.tokenCount,
        state,
      }
      if (h?.body !== undefined) row.body = h.body
      if (state !== 'running') row.endTime = endTimes.get(a.id) ?? a.startTime
      rows.push(row)
      if (depth < 8) visit(a.id, depth + 1)
    }
  }
  visit(undefined, 0)
  return rows
}

/** The list's answer to one key while it has the keys. */
export type KeyStep =
  | { kind: 'move'; selected: number }
  | { kind: 'leave' }
  | { kind: 'view'; agentId: string }
  | { kind: 'stop'; agentId: string }
  | { kind: 'clear'; agentId: string; selected: number }
  | { kind: 'swallow' }
  | { kind: 'pass' }

export const stepFor = (key: string, rows: readonly FooterGapRow[], selected: number): KeyStep => {
  const row = rows[selected - 1]
  switch (key) {
    case 'down':
      return { kind: 'move', selected: Math.min(rows.length, selected + 1) }
    case 'up':
      return selected === 0 ? { kind: 'leave' } : { kind: 'move', selected: selected - 1 }
    case 'escape':
      return { kind: 'leave' }
    case 'return':
      return row ? { kind: 'view', agentId: row.id } : { kind: 'leave' }
    case 'x':
      if (!row) return { kind: 'swallow' }
      return row.state === 'running'
        ? { kind: 'stop', agentId: row.id }
        : { kind: 'clear', agentId: row.id, selected: Math.max(0, selected - 1) }
    case 'backspace':
    case 'delete':
      return { kind: 'swallow' }
    default:
      return { kind: 'pass' }
  }
}

// ---------------------------------------------------------------- module state

const heard = new Map<string, Heard>()
const cleared = new Set<string>()
const endTimes = new Map<string, number>()
let rowsNow: FooterGapRow[] = []
let focusNow: FooterGapFocus = { isFocused: false, selected: 0 }
let viewNow: string | null = null
let isTicking = false
let lastJson = ''

async function setFocus($: EngineInterface, next: FooterGapFocus): Promise<void> {
  if (next.isFocused === focusNow.isFocused && next.selected === focusNow.selected) return
  focusNow = next
  await $.state.set(focusRef, next)
}

async function tick($: EngineInterface): Promise<void> {
  const list = await $.agent.list()
  for (const a of list) {
    if (!LIVE.has(a.taskStatus) && !endTimes.has(a.id)) endTimes.set(a.id, Date.now())
  }
  const rows = toRows(list, heard, cleared, endTimes)
  rowsNow = rows
  const json = JSON.stringify(rows)
  // With no rows nothing counts, so the clock alone draws nothing again.
  if (rows.length > 0 || json !== lastJson) {
    lastJson = json
    await $.state.set(snapshotRef, { now: Date.now(), rows })
  }
  if (focusNow.isFocused && rows.length === 0) await setFocus($, { isFocused: false, selected: 0 })
  else if (focusNow.selected > rows.length) await setFocus($, { ...focusNow, selected: rows.length })
}

/** Starts the per-second clock once per load of this module. */
function ensureClock($: EngineInterface): void {
  if (isTicking) return
  isTicking = true
  $.clock.after(0, () => tick($))
  $.clock.every(1000, () => tick($))
}

// ---------------------------------------------------------------- hooks

export const register: Register = on => {
  // Which transcript is on screen: the band is asked again at every switch.
  on('ui.render', { component: 'AbovePrompt' }, ($, e, next) => {
    const view = e.props.view.agentId ?? null
    if (view !== viewNow) {
      viewNow = view
      $.clock.after(0, async () => {
        await $.state.set(viewRef, view)
        await setFocus($, { isFocused: false, selected: 0 })
      })
    }
    return next(e)
  })

  on('ui.render', { component: 'AgentRow' }, async ($, e, next) => {
    if (!isFullscreenTerminal(e)) return next(e)
    ensureClock($)
    const h: Heard = { isHidden: e.props.isHidden, label: e.props.label }
    if (e.props.body !== undefined) h.body = e.props.body
    heard.set(e.props.id, h)
    const view = await read($, viewAtom)
    if (view !== null) {
      // An agent's transcript: the engine's list keeps the keys there.
      return next({ ...e, props: { ...e.props, isHidden: e.props.isHidden || cleared.has(e.props.id) } })
    }
    return next({ ...e, props: { ...e.props, isHidden: true } })
  })

  on('ui.render', { component: 'StatusLine' }, ($, e, next) => {
    if (!isFullscreenTerminal(e)) return next(e)
    const hasText = (e.props.text ?? '').trim() !== '' || e.props.isManaged
    if (hasText) return next(e)
    const { Box } = $.ui.resolve(e)
    return <Box />
  })

  on('ui.render', { component: 'PromptHint' }, async ($, e, next) => {
    if (!isFullscreenTerminal(e)) return next(e)
    ensureClock($)
    const [snap, focus, view] = await Promise.all([read($, snapshotAtom), read($, focusAtom), read($, viewAtom)])
    if (view !== null || snap.rows.length === 0) return next(e)
    const { Box, Text } = $.ui.resolve(e)
    const columns = e.viewport?.columns ?? 80
    const isFocused = focus.isFocused
    const selected = Math.min(focus.selected, snap.rows.length)

    // Focused, the engine's line (mode pill and all) gives way to the list's
    // words. A hook's own answer is drawn after the pill, so the answer is
    // moved back over it and blanks it.
    const offset = isFocused ? answerOffset((await $.state.get({ plugin: 'engine', key: 'mode' })).value) : 0
    const line = isFocused ? (
      <Text key="hint" color="inactive" wrap="truncate-end">
        {focusedHint(snap.rows, selected).padEnd(Math.max(0, columns - 4), ' ')}
      </Text>
    ) : (
      await next({ ...e, props: { ...e.props, ...tailOf(restingTail(snap.rows, e.props.isDraft)) } })
    )

    const isMainSelected = isFocused && selected === 0
    const main = (
      <Box key="row:main" marginLeft={-2} width={columns - 2} flexDirection="row">
        {isMainSelected ? <Text color="suggestion">❯ </Text> : <Text>{'  '}</Text>}
        <Text bold color={isMainSelected ? 'suggestion' : undefined}>
          ● main
        </Text>
      </Box>
    )
    const rows = snap.rows.map((r, i) => {
      const isSelected = isFocused && selected === i + 1
      const tone = isSelected ? 'suggestion' : 'inactive'
      return (
        <Box key={`row:${r.id}`} marginLeft={-2} width={columns - 2} flexDirection="row">
          {isSelected ? <Text color="suggestion">❯ </Text> : <Text>{'  '}</Text>}
          <Box flexGrow={1} flexShrink={1}>
            <Text color={tone} wrap="truncate-end">
              {'  '.repeat(r.depth)}
              {r.state === 'running' ? '◯' : <Text color="error">◯</Text>}
              {` ${rowTitle(r)}`}
            </Text>
          </Box>
          <Box flexShrink={0} marginLeft={2}>
            <Text color={tone}>{rowMeta(r, snap.now)}</Text>
          </Box>
        </Box>
      )
    })
    // The engine's own line is taken only under a bare column Box.
    return isFocused ? (
      <Box flexDirection="column" marginLeft={-offset} width={columns - 4}>
        {line}
        {main}
        {rows}
      </Box>
    ) : (
      <Box flexDirection="column">
        {line}
        {main}
        {rows}
      </Box>
    )
  })

  // Typing while the list has the keys returns them to the prompt.
  on('prompt.edit', async ($, e, next) => {
    focusNow = await read($, focusAtom)
    if (focusNow.isFocused) await setFocus($, { isFocused: false, selected: 0 })
    return next(e)
  })

  on(
    'ui.key',
    { component: 'Prompt', key: ['down', 'up', 'escape', 'return', 'x', 'backspace', 'delete'] },
    async ($, e, next) => {
      viewNow = await read($, viewAtom)
      if (viewNow !== null || rowsNow.length === 0 || e.ctrl || e.meta || e.shift) return next(e)
      // A reload keeps $.state and starts the module's copy over: read it back.
      focusNow = await read($, focusAtom)
      if (!focusNow.isFocused) {
        // ↓ where the prompt would go on past its last line enters the list.
        if (e.key === 'down' && e.action === 'history:next') {
          await setFocus($, { isFocused: true, selected: 0 })
          return {}
        }
        return next(e)
      }
      const step = stepFor(e.key, rowsNow, focusNow.selected)
      switch (step.kind) {
        case 'move':
          await setFocus($, { isFocused: true, selected: step.selected })
          return {}
        case 'leave':
          await setFocus($, { isFocused: false, selected: 0 })
          return {}
        case 'view': {
          const r = await $.ui.view({ agentId: step.agentId })
          if (r.deny) await $.ui.log(`footer-gap: view refused: ${r.deny}`, { to: 'debug' })
          await setFocus($, { isFocused: false, selected: 0 })
          return {}
        }
        case 'stop': {
          endTimes.set(step.agentId, Date.now())
          const r = await $.tool.call({ tool: 'TaskStop', task_id: step.agentId })
          const deny = (r as { deny?: string }).deny
          if (deny) {
            endTimes.delete(step.agentId)
            await $.ui.log(`footer-gap: stop refused: ${deny}`, { to: 'debug' })
          }
          await tick($)
          return {}
        }
        case 'clear':
          cleared.add(step.agentId)
          await setFocus($, { isFocused: true, selected: step.selected })
          await tick($)
          return {}
        case 'swallow':
          return {}
        case 'pass':
          return next(e)
      }
    },
  )
}

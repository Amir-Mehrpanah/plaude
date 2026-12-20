import { describe, expect, test } from 'claude-code/testing'
import type { AgentInfo, On, RenderElement } from 'claude-code'

import {
  answerOffset,
  focusedHint,
  formatElapsed,
  formatTokens,
  restingTail,
  rowMeta,
  rowTitle,
  stepFor,
  toRows,
} from '../hooks/register'
import type { Heard } from '../hooks/register'
import type { FooterGapRow } from '../types'

const FULL = { columns: 120, rows: 40, isFullscreen: true }
const MAIN = { columns: 120, rows: 40, isFullscreen: false }

const agent = (id: string, over: Partial<AgentInfo> = {}): AgentInfo =>
  ({
    id,
    description: `task ${id}`,
    type: 'general-purpose',
    status: 'running',
    kind: 'local_agent',
    taskStatus: 'running',
    label: `working on ${id}`,
    startTime: 0,
    cwd: '/',
    tokenCount: 21_962,
    tokenSamples: [21_962],
    hasRow: true,
    ...over,
  }) as AgentInfo

const row = (id: string, over: Partial<FooterGapRow> = {}): FooterGapRow => ({
  id,
  depth: 0,
  name: 'general-purpose',
  label: `working on ${id}`,
  startTime: 0,
  tokenCount: 21_962,
  state: 'running',
  ...over,
})

type RowProps = AgentInfo & { rowIds: string[]; isHidden: boolean; body?: string }

const AGENT_ROW = (a: AgentInfo, over: Partial<RowProps> = {}, viewport = FULL) => ({
  plugin: 'footer-gap',
  component: 'AgentRow' as const,
  requestId: a.id,
  viewport,
  props: { ...a, rowIds: [a.id], isHidden: false, ...over },
})

const STATUS = (text: string | null, isManaged = false) =>
  ({
    plugin: 'footer-gap',
    component: 'StatusLine',
    requestId: 'site:status-line',
    props: { text, isManaged, isWorking: false, maxRows: 5, columns: 120 },
  }) as const

const HINT = {
  plugin: 'footer-gap',
  component: 'PromptHint',
  requestId: 'site:prompt-hint',
  props: { isDraft: false, isWorking: false, hint: '(shift+tab to cycle)' },
} as const

const texts = (node: RenderElement | string): string[] => {
  if (typeof node === 'string') return [node]
  const kids = (node as { children?: (RenderElement | string)[] }).children ?? []
  return kids.flatMap(texts)
}

/** Stands for the engine beneath the mod: records the AgentRow props that reach it. */
const engine = (on: On, seen: RowProps[]) => {
  on('ui.render', ($, e) => {
    const { Box, Text } = $.ui.resolve(e)
    if (e.component === 'AgentRow') {
      seen.push(e.props as RowProps)
      return <Text key="engine-row">engine-row</Text>
    }
    if (e.component === 'StatusLine') {
      const text = (e.props as { text: string | null }).text
      return (
        <Box key="engine-status">
          <Text>{text ?? ' '}</Text>
        </Box>
      )
    }
    if (e.component === 'PromptHint') return <Text key="engine-hint">engine-hint</Text>
    return <Box />
  })
}

describe('rows as the engine words them', () => {
  test('elapsed time and tokens', () => {
    expect(formatElapsed(9_400)).toBe('9s')
    expect(formatElapsed(62_000)).toBe('1m 2s')
    expect(formatElapsed(3_723_000)).toBe('1h 2m 3s')
    expect(formatTokens(950)).toBe('950')
    expect(formatTokens(21_962)).toBe('22.0k')
    expect(formatTokens(1_250_000)).toBe('1.3m')
  })

  test('a running row counts on; a stopped one is frozen and says so', () => {
    expect(rowMeta(row('a'), 56_000)).toBe('56s · ↓ 22.0k tokens')
    expect(rowMeta(row('a', { state: 'stopped', endTime: 86_000 }), 999_000)).toBe(
      'stopped · 1m 26s · ↓ 22.0k tokens',
    )
    expect(rowMeta(row('a', { tokenCount: 0 }), 3_000)).toBe('3s')
    expect(rowTitle(row('a'))).toBe('general-purpose  working on a')
    expect(rowTitle(row('a', { body: 'custom\nsecond' }))).toBe('custom')
  })

  test('live, stopped and failed agents are listed; finished, cleared and hidden ones are not', () => {
    const list = [
      agent('run'),
      agent('done', { taskStatus: 'completed' }),
      agent('stop', { taskStatus: 'killed' }),
      agent('fail', { taskStatus: 'failed' }),
      agent('gone', { taskStatus: 'killed' }),
      agent('norow', { hasRow: false }),
      agent('hid'),
      agent('kid', { parentId: 'run', name: 'helper' }),
    ]
    const heard = new Map<string, Heard>([['hid', { isHidden: true, label: '' }]])
    const rows = toRows(list, heard, new Set(['gone']), new Map([['stop', 5_000]]))
    expect(rows.map(r => [r.id, r.depth, r.state, r.name])).toEqual([
      ['run', 0, 'running', 'general-purpose'],
      ['kid', 1, 'running', 'helper'],
      ['stop', 0, 'stopped', 'general-purpose'],
      ['fail', 0, 'failed', 'general-purpose'],
    ])
    expect(rows.find(r => r.id === 'stop')?.endTime).toBe(5_000)
  })
})

describe('the hint line', () => {
  test('focused words follow the selection', () => {
    const rows = [row('a'), row('b', { state: 'stopped', endTime: 1 })]
    expect(focusedHint(rows, 0)).toBe('↑/↓ to select')
    // one running beside a stopped one: no stop-all chord, as the engine words it
    expect(focusedHint(rows, 1)).toBe('enter to view · x to stop')
    expect(focusedHint(rows, 2)).toBe('enter to view · x to clear')
    expect(focusedHint([row('a')], 1)).toBe('enter to view · x to stop')
  })

  test('the stop-all chord is offered only while two or more agents run', () => {
    const two = [row('a'), row('b')]
    expect(focusedHint(two, 1)).toBe('enter to view · x to stop · ctrl+x ctrl+k to stop all agents')
    expect(focusedHint(two, 2)).toBe('enter to view · x to stop · ctrl+x ctrl+k to stop all agents')
  })

  test('resting words: none with a draft or no rows, resume once one is stopped', () => {
    expect(restingTail([row('a')], false)).toBe('↓ to manage')
    expect(restingTail([row('a')], true)).toBeNull()
    expect(restingTail([], false)).toBeNull()
    expect(restingTail([row('a'), row('b', { state: 'stopped' })], false)).toBe('↓ to resume subagent')
  })

  test('the pill a hook answer is drawn after', () => {
    expect(answerOffset('auto')).toBe(18)
    expect(answerOffset('acceptEdits')).toBe(21)
    expect(answerOffset('somethingNew')).toBe(0)
    expect(answerOffset(undefined)).toBe(0)
  })
})

describe('the keys', () => {
  const rows = [row('a'), row('b', { state: 'stopped', endTime: 1 })]

  test('↑/↓ move, ↑ above main and Esc leave, ↓ stops at the last row', () => {
    expect(stepFor('down', rows, 0)).toEqual({ kind: 'move', selected: 1 })
    expect(stepFor('down', rows, 2)).toEqual({ kind: 'move', selected: 2 })
    expect(stepFor('up', rows, 1)).toEqual({ kind: 'move', selected: 0 })
    expect(stepFor('up', rows, 0)).toEqual({ kind: 'leave' })
    expect(stepFor('escape', rows, 2)).toEqual({ kind: 'leave' })
  })

  test('Enter opens a transcript; x stops a running agent and clears a stopped one', () => {
    expect(stepFor('return', rows, 1)).toEqual({ kind: 'view', agentId: 'a' })
    expect(stepFor('return', rows, 0)).toEqual({ kind: 'leave' })
    expect(stepFor('x', rows, 1)).toEqual({ kind: 'stop', agentId: 'a' })
    expect(stepFor('x', rows, 2)).toEqual({ kind: 'clear', agentId: 'b', selected: 1 })
    expect(stepFor('x', rows, 0)).toEqual({ kind: 'swallow' })
    expect(stepFor('backspace', rows, 1)).toEqual({ kind: 'swallow' })
    expect(stepFor('left', rows, 1)).toEqual({ kind: 'pass' })
  })
})

describe('fullscreen terminal', () => {
  test('engine agent rows are hidden in the main view, body and label kept for the redraw', async ($, on) => {
    const seen: RowProps[] = []
    engine(on, seen)
    const ui = await $.ui.mount({ ...AGENT_ROW(agent('a1'), { body: 'custom body' }), surface: 'terminal' })
    expect(seen.map(p => [p.id, p.isHidden, p.body])).toEqual([['a1', true, 'custom body']])
    await ui.unmount()
  })

  test('with no agents the hint line is the engine’s', async ($, on) => {
    engine(on, [])
    const ui = await $.ui.mount({ ...HINT, surface: 'terminal', viewport: FULL })
    expect(texts(await ui.drawn())).toEqual(['engine-hint'])
    await ui.unmount()
  })

  test('empty status line: the forced blank row is dropped; text passes through', async ($, on) => {
    engine(on, [])
    for (const text of [null, '', '  ']) {
      const ui = await $.ui.mount({ ...STATUS(text), surface: 'terminal', viewport: FULL })
      expect(await ui.find({ key: 'engine-status' })).toBeUndefined()
      await ui.unmount()
    }
    const shown = await $.ui.mount({ ...STATUS('Model (main)'), surface: 'terminal', viewport: FULL })
    expect(texts(await shown.drawn())).toEqual(['Model (main)'])
    await shown.unmount()
  })
})

describe('other layouts are left alone', () => {
  test('main screen: rows, hint and status line are the engine’s', async ($, on) => {
    const seen: RowProps[] = []
    engine(on, seen)
    const r = await $.ui.mount({ ...AGENT_ROW(agent('a1'), {}, MAIN), surface: 'terminal' })
    expect(seen.map(p => p.isHidden)).toEqual([false])
    await r.unmount()
    const h = await $.ui.mount({ ...HINT, surface: 'terminal', viewport: MAIN })
    expect(texts(await h.drawn())).toEqual(['engine-hint'])
    await h.unmount()
    const s = await $.ui.mount({ ...STATUS(null), surface: 'terminal', viewport: MAIN })
    expect(await s.find({ key: 'engine-status' })).toBeDefined()
    await s.unmount()
  })

  test('desktop: agent rows are not hidden', async ($, on) => {
    const seen: RowProps[] = []
    engine(on, seen)
    const r = await $.ui.mount({ ...AGENT_ROW(agent('a1')), surface: 'desktop' })
    expect(seen.map(p => p.isHidden)).toEqual([false])
    await r.unmount()
  })
})

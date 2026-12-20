/** One row of the agent list as footer-gap draws it. */
export type FooterGapRow = {
  id: string
  /** Nesting under another listed agent: 0 for one the main loop spawned. */
  depth: number
  /** `name`, else the agent type. */
  name: string
  /** First line of the engine's label (progress summary or description). */
  label: string
  /** Body text a person's settings or another mod set for the row, if any. */
  body?: string
  startTime: number
  /** When the row stopped counting (stopped or failed), else absent. */
  endTime?: number
  tokenCount: number
  /** `running` counts on; `stopped` and `failed` are frozen and can be cleared. */
  state: 'running' | 'stopped' | 'failed'
}

/** The list as the clock last read it. */
export type FooterGapSnapshot = { now: number; rows: FooterGapRow[] }

/** Keyboard state of the list: `selected` is 0 for `main`, i for the i-th row. */
export type FooterGapFocus = { isFocused: boolean; selected: number }

declare module 'claude-code' {
  interface PluginState {
    'footer-gap': {
      snapshot: FooterGapSnapshot
      focus: FooterGapFocus
      /** The agent whose transcript is on screen; null for the main view. */
      view: string | null
    }
  }
}

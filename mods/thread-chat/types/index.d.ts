/** One message of a thread's agent, drawn under the main row it came after. */
export type ThreadChatBlock = {
  thread: number
  kind: 'prompt' | 'text' | 'tool' | 'result' | 'note'
  /** The agent's name. */
  name: string
  text: string
}

/** What hooks/threadchat.py prints: see its module doc. */
export type ThreadChatModel = {
  session: string
  last: string
  current: number[]
  rows: Record<string, number[]>
  labels: Record<string, string>
  agents: Record<string, [number, string]>
  tail: Record<string, ThreadChatBlock[]>
  foot: Record<string, string>
  waiting: Record<string, string>
}

declare module 'claude-code' {
  interface PluginState {
    'thread-chat': {
      /** The thread whose chat is shown; 0 for the main chat. */
      sel: number
      model: ThreadChatModel
      /** The threads whose chats show the running (or last) turn. */
      live: number[]
      /** The agent whose own transcript is on screen; null for the main view. */
      view: string | null
      /** What each running agent is writing, until its transcript holds it. */
      streams: Record<string, string>
    }
  }
}

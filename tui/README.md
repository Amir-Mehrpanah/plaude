# claude-tui

A terminal interface that replaces Claude Code's interactive TUI. It looks and
behaves like Claude Code 2.1.353, with one difference: **no blank row between the
status/mode rows and the background-agent list** (upstream #83402, #60850).

## Run

    cd <this repo> && npm install --ignore-scripts
    node /path/to/claude-tui/bin/claude-tui.js            # in place of `claude`
    alias claude-tui='node /path/to/claude-tui/bin/claude-tui.js'

Flags passed through: `-r/--resume [id]`, `-c/--continue`, `--model`,
`--permission-mode`, `--dangerously-skip-permissions`, a positional first prompt.
`--inline` (or `CLAUDE_CODE_NO_FLICKER=0`) uses normal (non-fullscreen) mode.
`-p`, `--version`, `--help` and subcommands (`mcp`, `plugin`, `doctor`...) go
straight to the real `claude`.

## Architecture

    bin/claude-tui.js  terminal setup (alt screen, raw mode, bracketed paste), arg parsing
    src/engine.js      engine = the installed `claude` binary (resolved from PATH each start),
                       driven by @anthropic-ai/claude-agent-sdk over its stream-json control protocol
    src/app.js         state, transcript rendering, spinner, permission prompts, agent view, keys
    src/footer.js      input box, status line, mode/hint row, agent list (pure, unit-tested)
    src/editor.js      prompt editor: multiline, history, word ops, image attachments
    src/keys.js        raw input parser (CSI, kitty/xterm modified keys, paste)
    src/settings.js    reads the same settings/history/transcript files the CLI uses

The engine is Claude Code itself (`settingSources: user, project, local`, the
`claude_code` system-prompt and tool presets). Hooks, plugins, skills, agents,
compaction, permission rules and the transcript in `~/.claude/projects` are all
produced by the CLI, so tools reading them see the same events and files. The
TUI only renders SDK messages and answers `canUseTool` with its own prompt.

## Surviving updates

- No binary patch. `pathToClaudeCodeExecutable` is the realpath of `claude` on
  PATH at launch, so the auto-updater's new version is picked up on the next start.
- Only the public SDK surface is used (`query`, `canUseTool`, `setPermissionMode`,
  `stopTask`, `interrupt`, `supportedCommands`, `initializationResult`, typed
  `system/task_*` messages). Unknown message types are ignored.
- Keep the SDK package roughly in step: `npm update @anthropic-ai/claude-agent-sdk`.
  Set `CLAUDE_TUI_ENGINE=/path/to/claude` to pin an engine.
- `npm test` (unit + side-by-side e2e against real `claude`) flags drift in the
  footer: it diffs the real footer and ours, expecting only the blank row to differ.

## Feature checklist

| Feature | Status | Evidence / note |
|---|---|---|
| Footer identical except no blank row | done | e2e `footers identical apart from the blank row`; docs/captures/*-1-agents.txt |
| Hooks from settings/plugins (SessionStart, UserPromptSubmit, PreToolUse, Stop, SubagentStop) | done | run by the CLI; e2e hooks log, stubbed `paplay` called from Stop hook |
| Background agents list: ● main, rows, per-second timers, tokens | done | e2e `agents listed`, `timers tick` (tokens: see the token row below) |
| ↓ to manage, Enter to open transcript, x to stop, x to clear, ctrl+x ctrl+k stop all | done | e2e captures 3-5 |
| Skills and slash commands (user, project, plugin) | done | list from `supportedCommands()`; `/ping` user command e2e |
| Permission modes (shift+tab cycle), auto mode, permission prompts | done | `setPermissionMode`; prompt via `canUseTool`, "don't ask again" uses the CLI's suggestions |
| AskUserQuestion prompts | done | answered through `canUseTool` |
| Plugins | done | loaded by the CLI from settings |
| Mods | partial | mods that change the engine apply (same binary); mods that patch Claude Code's own TUI rendering do not apply to this TUI |
| Fullscreen and normal mode | done | default fullscreen (alt screen); `--inline` normal mode |
| Status line command from settings | done | run with the documented JSON on stdin, refreshed on changes and every `refreshInterval` s |
| tmux | done | tested in private tmux servers; tmux config untouched |
| Resume / continue / compaction / transcript file | done | `--resume`, `--continue`, `/resume` picker, `/compact` passes to the CLI; transcript written by the CLI |
| Prompt history, multiline (shift/alt+enter, ctrl+j, `\`+enter), `!` shell, @ files | done | unit tests; history in the CLI's `history.jsonl` |
| Images | done | ctrl+v from clipboard (wl-paste/xclip), pasted image paths |
| Key bindings: esc interrupt, ctrl+c x2 exit, ctrl+d, ctrl+a/e/u/k/w, PgUp/PgDn | done | |
| Messaging a running subagent from its view | missing | 2.1.353 queues the text on the viewed task in-process (`viewingAgentTaskId`); SDK 0.3.353 has no control request or user-message field that targets a task (control subtypes checked: none besides `stop_task`), so the input still goes to main |
| ctrl+o transcript mode, ctrl+r history search, vim mode, /config, /model pickers and other built-in interactive screens | missing | these are Claude Code UI screens, not engine features; `/model`, `/config` text forms go to the CLI |
| `entrypoint` field in transcripts | differs | the CLI records `sdk-ts` instead of `cli`; tools that filter on it need to accept both |
| Token counts on agent rows | partial | same formula as Claude Code (`task_progress` total_tokens = latest usage input + cache + output), fed by `task_progress`/`task_notification` and by `forwardSubagentText` subagent messages. While a subagent's first response is still streaming the SDK forwards nothing, so the row shows 0 where Claude Code shows the request's input tokens (100 on the fake API) |

## Tests

    npm test        # unit tests + test/e2e.sh (needs tmux and real `claude`; uses a fake API, throwaway CLAUDE_CONFIG_DIR, stubbed sound players)

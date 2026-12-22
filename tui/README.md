# claude-tui

A terminal interface that replaces Claude Code's interactive TUI. It looks and
behaves like Claude Code 2.1.353, with one difference: **no blank row between the
status/mode rows and the background-agent list** (upstream #83402, #60850).

## Run

    cd <this repo> && npm install --ignore-scripts
    node /path/to/claude-tui/bin/claude-tui.js            # in place of `claude`
    alias claude-tui='node /path/to/claude-tui/bin/claude-tui.js'

Part of plaude (`tui/`): `install.sh` runs the npm install, and plaude starts its
sessions here by default; `PLAUDE_UI=claude` or the tmux option `@plaude_ui claude`
selects stock Claude Code instead (see plaude's README).

Flags it acts on: `-r/--resume [id]`, `-c/--continue` (both draw the earlier
conversation from the transcript), `--model`, `--permission-mode`,
`--dangerously-skip-permissions`, a positional first prompt. Every other argument
is appended to the engine's command line (src/args.js; how many values a flag takes
is read from `claude --help`), so `-n/--name`, `--chrome`, `--add-dir` and flags
added to Claude Code later work unchanged.
`--inline` (or `CLAUDE_CODE_NO_FLICKER=0`) uses normal (non-fullscreen) mode.
`-p`, `--version`, `--help` and subcommands (`mcp`, `plugin`, `doctor`...) go
straight to the real `claude`.

## Architecture

    bin/claude-tui.js  terminal setup (alt screen, raw mode, bracketed paste), arg parsing
    src/engine.js      engine = the installed `claude` binary (resolved from PATH each start),
                       driven by @anthropic-ai/claude-agent-sdk over its stream-json control protocol
    src/ask.js         AskUserQuestion: the prompt and its lists in the chat
    src/plan.js        leaving plan mode: the plan and its options, the approved or rejected plan in the chat
    src/textfield.js   a text input inside a prompt
    src/extedit.js     ctrl+g: the external editor and its name
    src/drafts.js      the draft's hints, stash, ctrl+c/Escape, the `?` list
    src/undo.js        undo, kill ring, word steps
    src/menu.js        the menus over the input: commands and their values, files, folders and agents; unknown commands
    src/commandlist.js the commands' texts, order and values
    src/fuzzy.js       fuzzy search with Fuse.js's scores
    src/historysearch.js  ctrl+r
    src/attached.js    "Read a.py (7 lines)" under a prompt with @a.py
    src/suspend.js     ctrl+z
    src/app.js         state, transcript rendering, spinner, permission prompts, agent view, keys
    src/md.js          assistant text: markdown -> styled lines (main chat, thread tabs, agent view, ctrl+o)
    src/workflows.js   dynamic workflows: prompt, row with its bar, /workflows panel, lines in the chat
    src/workflowscript.js  a workflow script's meta and agent() calls, read without running it
    src/footer.js      input box, status line, mode/hint row, agent list (pure, unit-tested)
    src/agentrows.js   when a finished agent's row goes, its line in the chat, clicks and hover on rows and input
    src/editor.js      prompt editor: multiline, history, word ops
    src/pastes.js      pasted text and images as chips in the input, and what the model reads for them
    src/queue.js       prompts sent while Claude works: shown, taken back, sent now
    src/keywords.js    ultracode, ultrathink and /commands coloured in the input
    src/inputwrap.js   soft wrap of the prompt input: rows, cursor mapping, viewport
    src/keys.js        raw input parser (CSI, kitty/xterm modified keys, paste)
    src/settings.js    reads the same settings/history/transcript files the CLI uses
    src/plaude.js      under plaude: what <Left> means here, kept in the tmux pane option @plaude_left;
                       the selected thread tab (@plaude_sel), the tab each message was typed on (@plaude_tab_<hash>,
                       read by hooks/tabhint.py), tab-switch requests (@plaude_req), the Claude session
                       id (@plaude_session, by which `plaude-mute sync` finds this pane) and, while this pane
                       is the band's, the server options @plaude_band_pane / @plaude_band_sel it mirrors the tab into
    src/statusjson.js  the statusLine command's JSON, from the engine's reports
    src/statusline.js  runs that command: when, for how long, which rows are kept
    src/gitinfo.js     branch, linked worktree and origin for that JSON, read from git's files
    src/results.js     tool results, `!` output, interruptions: wording and the "… +N lines" cut
    src/diff.js        what an Edit or Write changes: its prompt, title and result, in every view
    src/patch.js       the difference of two texts, line by line and word by word
    src/highlight.js   code colours of one line, per language
    src/hold.js        a permission prompt that comes while a message is half typed; second ctrl+c
    src/invisible.js   characters nobody sees, taken out of what is sent
    src/promptrows.js  permission prompts and questions: their whole text, wrapped
    src/tabs.js        thread tabs: the selected thread and its chat (from hooks/threadview.py)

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
| When a row goes; the mouse on rows and input | done | as Claude Code 2.1.354 in a private tmux: a completed agent's row goes at once, a failed or stopped one's after 30 s, an open transcript keeps its row until it is left. Click on a row opens its transcript, hover shades it, click in the input moves the cursor. Esc in a running agent's transcript stops the agent, afterwards goes back to main (as does Enter on its row). src/agentrows.js, test/agentrows.test.js |
| Skills and slash commands (user, project, plugin) | done | list from `supportedCommands()`; `/ping` user command e2e |
| Menus after `/` and `@`, argument hints, unknown commands | done | as Claude Code 2.1.354 on the fake API (`test/parity/driver.py ... menus`): five rows over the input, fuzzy, hover selects, a click or Tab fills in, Enter runs, Escape closes; the values of /model, /effort, /color, /config, /mcp and /code-review. Commands come from `supportedCommands()`, files from the engine (`file_suggestions`, not among the SDK's public methods), paths from the disk. An unknown or disabled command is answered here and costs no turn. Files named with `@` are listed under the prompt, read from the session's transcript. Differs: only commands that work here are listed; past the first few, fuzzy matches can stand in another order; the agent claude-code-guide is missing (the engine does not report it). test/menu.test.js |
| ctrl+r prompt search | done | as Claude Code 2.1.354 at 60 to 200 columns: everywhere, session, project; the draft as first filter; Tab or Enter takes the entry. src/historysearch.js, test/menu.test.js |
| Permission modes (shift+tab cycle), auto mode, permission prompts | done | `setPermissionMode`; prompt via `canUseTool`, "don't ask again" uses the CLI's suggestions. As Claude Code 2.1.354: a half-typed message keeps its keys until it is sent, cleared or stashed (ctrl+s) and 700 ms longer; Enter and digits count 150 ms after the prompt shows, and not in text read at once; ctrl+c asks for a second press; a prompt taller than the screen says `↑ N more lines` and scrolls. src/hold.js, test/guard.test.js |
| Edits and new files as a numbered diff | done | src/diff.js, cell for cell as Claude Code 2.1.354 (`test/parity/driver.py ... edit-perm diff`, 53-* and 54-* of the audit): before approval and after, live, resumed, in ctrl+o, thread chats and agents' transcripts. Differs: escape codes inside a file show as `�` under a result too (real lets colours through there). NotebookEdit keeps its raw form |
| AskUserQuestion prompts | done | src/ask.js, as Claude Code 2.1.354 on the fake API (`test/parity/driver.py ... ask`): tab line, descriptions, several answers, "Type something else" (src/textfield.js, ctrl+g opens the editor), the review page, clicks and hover, the lists in the chat. The answers go back through `canUseTool` (`answers`, one string per question; text typed beside a chosen option as `annotations[question].notes`) and Claude reads the same result. Questions with previews are turned down as Claude Code does. Differs: a question taller than the screen scrolls with the chat, without "↑ N more" |
| Plan approval | done | src/plan.js, as Claude Code 2.1.354 on the fake API (`test/parity/driver.py ... plan`; prompts `x:plan`, `x:plan2`, `x:planlong`, `x:planbare`): "Ready to code?" with the plan scrolling in its own place, the options for the modes that are allowed, text for Claude with a No or (shift+tab) with a Yes, ctrl+g on the plan's file, "Exit plan mode?" without a plan, `showClearContextOnPlanAccept`. A Yes sets the mode with `updatedPermissions` (`setMode`). Text typed with a Yes has no field in the SDK's answer: it is sent as a message just before it, so it reaches Claude in the same request, beside the tool's result, but in the words Claude Code uses for a message sent mid-turn. Two texts stock adds for Claude are left out by the SDK's engine: the plan once more, and `[Tool call refused by user]`. Differs: `/plan`, which the chat names as stock does, is not there (the engine refuses it outside its own interface) |
| Plugins | done | loaded by the CLI from settings |
| Mods | partial | mods that change the engine apply (same binary); mods that patch Claude Code's own TUI rendering do not apply to this TUI |
| Fullscreen and normal mode | done | default fullscreen (alt screen); `--inline` normal mode |
| Mouse wheel, scroll keys | done | as Claude Code 2.1.354 in a private tmux: a row a notch, faster when spun (src/wheel.js; `CLAUDE_CODE_SCROLL_SPEED`), wherever the pointer is; PageUp/PageDown half a page, ctrl+home/ctrl+end the ends, and the transcript's own keys (`?`). Scrolled up, the text stays put while output arrives or the width changes, the prompt it belongs to is held on the first row, and the last row shows `Jump to bottom`, `N new messages` or `Waiting for your answer` `(ctrl+end) ↓`; both rows are clickable. Sending returns to the bottom, typing does not. A permission or AskUserQuestion prompt scrolls with the chat. The wheel does nothing on ctrl+r, /model, /config and /resume. Fullscreen turns on mouse reporting (SGR: clicks, wheel and motion), so the tui selects text itself (next row); Shift+drag (Option+drag on macOS) uses the terminal's own selection. `--inline` leaves the mouse to the terminal. Under tmux it needs `mouse on`. Not done: `{`/`}`, `/` search and `[` in the transcript. test/tabs.test.js, test/wheel.test.js, test/scroll-tmux.sh |
| Select and copy with the mouse | done | as Claude Code 2.1.354 in a private tmux: drag, double click (word or web address), triple click (row), a drag held at the top row or under the chat scrolls it; copied on release through OSC 52, xclip (pbcopy on macOS; neither over ssh) and, in tmux, a buffer. The gutter is left out and soft-wrapped rows are joined, except in the input. shift+arrows/home/end and shift+click move the end; in the input Backspace deletes the selection. "Copy on select" in /config (`copyOnSelect`); off, ctrl+c copies. A click, typing or right click clears it, the wheel and Escape do not. src/select.js, src/clipboard.js, test/select.test.js |
| Status line command from settings | done | run with Claude Code's JSON on stdin (src/statusjson.js: 5h/7d limits, context, cost; without `prompt_cache`, which the engine does not report), refreshed on changes and every `refreshInterval` s |
| tmux | done | tested in private tmux servers; tmux config untouched |
| Resume / continue / compaction / transcript file | done | `--resume`, `--continue`, `/resume` picker, `/compact` passes to the CLI; transcript written by the CLI |
| Prompt history, multiline (shift/alt+enter, ctrl+j, `\`+enter), `!` shell, @ files | done | unit tests; history in the CLI's `history.jsonl` |
| Pasted text and images | done | as Claude Code 2.1.354 in a private tmux: more than 800 characters or two line ends fold into `[Pasted text #1 +29 lines]`, the same paste again writes it out; ctrl+v and right click from the clipboard, middle click from the selection (wl-paste/xclip); pasted absolute image paths; an image whose chip was deleted is not sent. Differs: beside a pasted path's image the model is told the path of the engine's copy, not the file's own (the engine takes only the data). src/pastes.js, test/inputbox.test.js |
| Prompts sent while Claude works | done | they stand under the chat; Up takes them back, ctrl+x ctrl+s sends them now, Escape before any reply puts the prompt back and out of the conversation (control request `rewind_conversation`, which `sdk.d.ts` names but `Query` has no method for). /clear and /resume wait their turn too. Missing: `/cost` at once, a reply to a queued `!` command. src/queue.js, test/inputbox.test.js |
| ultracode, ultrathink, prompt suggestions | done | coloured, with the note above the input and alt+w; a suggestion is taken with Tab or Right. src/keywords.js |
| Key bindings: esc interrupt, ctrl+c x2 exit, ctrl+d x2 exit, ctrl+x ctrl+k x2 stop the agents, ctrl+a/e/u/k/w, PgUp/PgDn | done | |
| Editing keys and drafts | done | as Claude Code 2.1.354 in a private tmux: alt+b/f/d, alt+backspace and ctrl/alt+arrows by word part, ctrl+y and alt+y paste what was deleted, ctrl+_ undoes; Escape twice or ctrl+c clears a draft (into the history; after ctrl+c Up brings it back, and it stays out of `history.jsonl`), `History 3/4` in the border, ctrl+s stash (back after the next message), ctrl+g editor, alt+p model, ctrl+z suspend, `?` shortcuts. The `?` list is stock's and names keys the tui does not have yet: ctrl+t, ctrl+], /btw and /keybindings. src/drafts.js, src/undo.js, src/suspend.js, test/drafts.test.js |
| Thread tabs: alt+1..9 tab N, alt+0 main, alt+\` last tab (`~/.claude/tui-keys.json` `tab.goto` / `tab.last` override); click on a thread on the tmux band | added | tab 0 = the full main chat; tab N = plaude thread N's main-chat turns and its agents' transcripts, by time, agent messages labelled `name ›`. There is no tab row: the threads to click are on plaude's tmux band, which also colours the one shown. A click there shows the thread, a click on the thread already shown goes back to main, and a double click counts once. A finished thread stays on the band until its chat is left. While a thread is shown the hint row starts with `thread N · <label> · Alt+0 main`. Model: hooks/threadview.py, rerun when the record or a transcript changes. Keys parsed as ESC+key, CSI-u and xterm modifyOtherKeys forms (test/tabkeys.test.js, test/tabs.test.js, test/tabs-capture.sh, test/band-tmux.sh). ctrl+tab / ctrl+digit are not defaults (VS Code keeps ctrl+digit, sends ctrl+tab as tab); probe: test/keyprobe.sh |
| Messaging a running subagent from its view | missing | 2.1.353 queues the text on the viewed task in-process (`viewingAgentTaskId`); SDK 0.3.353 has no control request or user-message field that targets a task (control subtypes checked: none besides `stop_task`), so the input still goes to main |
| ctrl+o transcript mode (scroll, `v` opens transcript in $EDITOR, `?` shortcuts panel) | partial | implemented; not checked against a 2.1.353 capture: the shortcuts panel text is our own, what `v` opens is unconfirmed, per-message timestamp/model headers and the fuller transcript detail are missing |
| vim editor mode (`editorMode: "vim"`) | partial | NORMAL/INSERT, motions, d/c/y/x/u, i/a/A/I/o, D/C; unit tests in test/vim.test.js; no capture against the real one and no e2e step |
| End-of-turn summary `✻ Crunched for <dur> · done HH:MM` | partial | wording from the brief; no capture reached the summary line, so the verb is unconfirmed |
| Dynamic workflows | partial | as captured from 2.1.354 (docs/captures/workflow; `x:wf*` prompts of the fake API): the prompt with phases, raw script, amend and ctrl+g; a row per run with its bar, kept 31 s after the end; the panel (Enter on a row, or /workflows) with phases, agents, one agent's prompt, tool calls and result, x to stop a run or one agent, f to filter, s to save; runs of earlier processes of the session. Fed by `workflow_progress` on the SDK's `task_progress` messages, which its types do not declare, and by the run's files. `p` pauses a run and resumes a paused, stopped or failed one, with stock's prompt to Claude for the resume. To the engine a pause is a stop, so Claude reads "was stopped by the user or by the app connected to this session" where stock says "was paused by the user", the files of the run say `killed`, and agents that run again are given the resume prompt as the user's request, which stock leaves out. Missing because the SDK has no call for it: `r` (restart an agent). While /workflows is open, what the engine does when a background task ends (its line, the turn it starts) is kept and drawn at closing; the engine itself does not wait, as stock does. Text typed with Yes reaches Claude in the same turn, but as a message sent mid-turn; text typed with No only in the refusal, where stock repeats it as a message. Also: a permission prompt does not name its workflow or count the ones waiting (`1 of 2`). test/workflows.test.js |
| /model picker | done | rows 5-35 of model.ansi byte-identical to the 2.1.353 capture; result line and header identical; saves `model` and `modelSettings[...].effortLevel` like the real one. Unconfirmed: `s` (session-only) result text, "Effort not supported" wording, ←/→ wrap at ends, no `max` |
| /config screen | partial | Config tab rows 3-32 identical to capture; search, scrolling, tab order and the autoCompactEnabled/verbose toggles confirmed. Missing: 12 rows after "Output style" (real shows ↓ 17 more, ours ↓ 5), unknown settings keys for several toggles (`key: null`), `›`/enum sub-menus, Status tab rows, Usage tab data (shows zeros), Stats tab heatmap/totals |
| Other built-in interactive screens | missing | not implemented; their text forms go to the CLI |
| Header/logo details | differs | logo not coloured (174 on 16); blank rows around the header differ (real 1 before, 2 after; ours 0 and 1); prompt uses `❯ ` where real uses `❯` + no-break space; real hides "(shift+tab to cycle)" after a slash command |
| `entrypoint` field in transcripts | differs | the CLI records `sdk-*` instead of `cli` and hooks see `CLAUDE_CODE_ENTRYPOINT=sdk-*`; the CLI also sets `CLAUDE_CODE_SESSION_ATTENDED=0`. The engine gets `CLAUDE_TUI=<tui pid>`: a hook whose nearest Claude Code ancestor is that pid's child is the replica's attended session (a nested `claude -p` inherits the variable but is not that child) |
| Markdown in assistant text | partial | cell-for-cell (text, bold/italic/underline, colours, links) equal to 2.1.354 captures of three sample replies at 80 and 44 columns: test/md.test.js, docs/captures/md. Differs: no syntax colours in code blocks with a language; inside a quote, wrapped list items hang under their text and nested tables are drawn as tables; link titles are left out |
| Replies while they stream | done | as Claude Code 2.1.354 step by step (src/stream.js, test/stream.test.js): a row shows once it is full or its line has ended, list markers at once, quotes letter by letter, a table from its first finished row; the spinner goes once a line has ended; ctrl+o shows finished messages only. Scrolled up, the view stays still; Escape keeps the partial line. A thread's chat shows its own turn's reply too. Only blocks that can still change are laid out again, at most every 50 ms and 1/8 of the time: with a 2000-line reply streaming a typed key shows after 5 to 25 ms (idle: 7 to 15). Differs for one step: indented code (four columns further right in Claude Code until it ends), and a table without rows inside a list item (still text there) |
| Token counts on agent rows | partial | same formula as Claude Code (`task_progress` total_tokens = latest usage input + cache + output), fed by `task_progress`/`task_notification` and by `forwardSubagentText` subagent messages. While a subagent's first response is still streaming the SDK forwards nothing, so the row shows 0 where Claude Code shows the request's input tokens (100 on the fake API) |

## Tests

    npm test        # unit tests + test/e2e.sh (needs tmux and real `claude`; uses a fake API, throwaway CLAUDE_CONFIG_DIR, stubbed sound players)

Side by side with stock Claude Code, for one screen at a time (same fake API, private tmux,
throwaway HOME; it stops only what it started):

    python3 test/parity/driver.py --dir /tmp/parity [--ref <captures>] [--only stock|tui] start edit-perm

Captures go to `/tmp/parity/cap/NAME.{real,tui}.{txt,ansi}` (`real` is stock); `--ref` compares
the stock ones with earlier captures and never writes there. `--tui` runs another checkout's tui,
`--port` fixes the fake API's ports. Scenarios: test/parity/scenarios.py; scripted replies
(`x:edit`, `x:ask`, ...): test/parity/replies.js.

## Before you launch any agent (plaude's hooks refuse what breaks these rules)
1. **Thread.** Each launch needs a thread declared since the user's last message: `plaude-thread N "<label>"` (Bash; N 1..9), one per topic. `plaude-thread N --task "<text>"` / `--close "<text>"` queue or close your own work; `--task "<text>" --after <thread | plan-id>` work that waits: plaude says when it is ready, the launch on its thread clears it.
2. **One agent per thread**, live or ended: continue it with SendMessage, never relabel to launch another. More work there is one Workflow.
3. **Role and model.** Launch a named role, never general-purpose, with the type the declaration printed. Set `model`: haiku or sonnet for simple tasks, opus for complex work, fable for writing.
4. **Workflow.** Run `plaude-thread workflow N <saved name | path | run id> <task-name>`: pass the `scriptPath` it prints and merge its `args` into yours. Re-run or resume on the same thread. An inline script needs `<glyph>-<task-name>` as `meta.name`, a direct `agent()` call with a literal `agentType` from the declaration each time, and the printed `plaudeTypes` map in `args`.
5. **SendMessage** that resumes an agent needs a thread too: its own, or a declared one. Messages to a running agent, to `main` or to another session do not.
6. **Agents** launch no agents and no workflows: they report the need to you.
7. **Files.** You write none, with Edit/Write (except your memory files) or with Bash (`>`, `>>`, `tee`, `sed -i`, `perl -i`; except under `/tmp` and `/dev`). An agent makes the edit.
8. **Ending.** A turn that worked on a thread ends it with `plaude-thread N --done`, or `--wait "<what you need>"` if the user must act, when nothing of it still runs. Nor does it end with a ready task, or one on such a thread, not started, closed, held (`--hold "<why>"`) or waiting on the user.
9. A refusal that names a broken hook is not a rule: do what it says or tell the user.

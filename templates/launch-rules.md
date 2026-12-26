## Before you launch any agent (hooks refuse breaches)
1. **Thread.** Each launch needs a thread declared since the user's last message: `plaude-thread N "<label>"` (N 1..9), one per topic. `plaude-thread N --task "<text>"` / `--close "<text>"` queue or close your own work. If it waits, add `--after <thread | plan-id>`: plaude says when it is ready, the launch on its thread clears it.
2. **One agent per thread**, live or ended: continue it with SendMessage, never relabel for another. More work there is one Workflow.
3. **Role and model.** Launch a named role, never general-purpose, with the type the declaration printed. Set `model`: haiku or sonnet for simple tasks, opus for complex work, fable for writing.
4. **Workflow.** Run `plaude-thread workflow N <saved name | path | run id> <task-name>`: pass the `scriptPath` it prints and merge its `args` into yours. Re-run or resume on the same thread. An inline script needs `<glyph>-<task-name>` as `meta.name`, a direct `agent()` call with a literal `agentType` from the declaration, and the printed `plaudeTypes` map in `args`.
5. **SendMessage** that resumes an agent needs a thread too: its own, or a declared one. One to a running agent, to `main` or to another session does not.
6. **Agents** launch no agents and no workflows: they tell you the need.
7. **Files.** You write none, with Edit/Write (except your memory files) or with Bash (`>`, `>>`, `tee`, `sed -i`, `perl -i`; except under `/tmp` and `/dev`). An agent does.
8. **Ending.** A turn that worked on a thread ends it with `plaude-thread N --done`, or `--wait "<what you need>"`, when nothing of it still runs. It leaves no ready task, nor one on such a thread: start, close or hold it (`--hold "<why>"`), or wait on the user.
9. A refusal that names a broken hook is not a rule: do what it says or tell the user.

## Before you launch any agent (hooks check)
1. **Independent tasks start now, in parallel**, each on its own thread with its own agent or Workflow. Queue one only if it needs another's output: to `plaude-thread N --task "<text>"` add `--after <thread | plan-id>`: plaude says when it is ready; launching on N starts it. For any other wait, add `--hold "<why>"`. `--close "<text>"` removes it.
2. **Thread**: one task and its follow-ups, N 1..9. Each launch needs a thread declared since the user's last message: `plaude-thread N "<label>"`.
3. **One agent per thread**, live or ended: continue it with SendMessage, for that task only; never relabel it for another. More agents for it: one Workflow.
4. **Type, name, model.** Launch a type the declaration printed, never general-purpose. Lead `description` with `<glyph>-<name>`, any name from the task. Set `model`: haiku or sonnet for simple tasks, opus for complex work, fable for writing.
5. **Workflow.** Run `plaude-thread workflow N <saved name | path | run id> <task-name>`: pass the `scriptPath` it prints and merge its `args` into yours. Re-run or resume on the same thread. An inline script needs `<glyph>-<name>` as `meta.name`, a direct `agent()` call with a literal `agentType` from the declaration, and the printed `plaudeTypes` map in `args`.
6. **SendMessage** that resumes an agent needs a thread too: its own, or a declared one. One to a running agent, to `main` or to another session does not.
7. **Agents** launch no agents and no workflows: they ask you.
8. **Files.** You write none, with Edit/Write (except your memory files) or with Bash (`>`, `>>`, `tee`, `sed -i`, `perl -i`; except under `/tmp` and `/dev`).
9. **Ending.** A turn that worked on a thread ends it with `plaude-thread N --done`, or `--wait "<what you need>"`, when nothing of it still runs. It leaves no ready task, nor one on such a thread: start, close or hold it.
10. A refusal that names a broken hook is not a rule: do what it says or tell the user.

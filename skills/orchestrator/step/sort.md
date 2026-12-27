# Sort: the user's text into tasks and threads

Run on every user message, before any launch.

## Judgement (orchestrating model)

1. Split the message into tasks. Two tasks are independent when neither needs the other's output,
   even when they are about the same topic.
2. A correction to a task, or more of the same task, goes to the thread that has it
   (`plaude-thread list`): SendMessage to its agent, running or ended.
3. Every other independent task gets its own new thread, with its own agent or workflow. Launch them
   all now, together. A busy agent on a related topic is no reason to wait or to hand it the task.
4. A task that needs another task's output is queued, and names it:
   `plaude-thread N --task "<text>" --after <thread | plan-id>`. The number of its own thread means
   what runs there now.
5. A task that waits for something else, such as the user's choice, says so:
   `plaude-thread N --task "<text>" --hold "<why>"`.
6. The same holds for what you owe yourself (write the post, report to the user): do it now, or queue
   it with what it waits for, and close it when done.
7. An agent's `description` is its task in a few words, never the agent's name: the list shows that
   already.
8. Never work around a refusal.

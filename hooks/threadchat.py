#!/usr/bin/env python3
"""The thread chats of one session, for the Claude Code mod mods/thread-chat.

    python3 threadchat.py SESSION TRANSCRIPT [TYPED]

prints one JSON object. The mod draws a thread's chat in Claude Code's own main view: it
leaves out the rows of other threads and puts the agents' messages under the main row they
came after. Which thread a turn and an agent belong to is hooks/threadview.py's answer; the
ids Claude Code gives its rows are the transcript's (an entry's uuid, a tool call's id). A row
id here is a uuid without its last group: from the first message of several blocks on (one with
an image), Claude Code draws each block as a row and puts the block's number there.

A message typed in a thread's chat keeps its turn in that chat, whatever thread Claude goes on
to declare for it (the turn is then in both chats): the mod tells Claude so in a line of context
(NOTE), which Claude Code keeps in the transcript, so it outlives a restart. TYPED, {row id:
thread (0 main)} as JSON, are the mod's own marks of this run, for a message whose line is not
in the transcript yet. A slash command or a `!` line has a mark in the
transcript instead (MARK), which names its row; its output follows it.

    session, last (the last turn's opener), current (the threads whose chats show it)
    rows    {row id: [thread, ...]}
    labels  {thread: label}
    agents  {agent id: [thread, name]}
    tail    {row id: [{thread, kind: prompt|text|tool|result|note, name, text}, ...]}: the agents'
            messages drawn under that row
    foot    {thread: the id of its last drawn row}
    waiting {thread: the question, "" if none was given}: the threads parked on the user
            (`--wait`), whose chats end with it
"""
import bisect
import json
import os
import re
import sys

if os.path.dirname(os.path.realpath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import threads  # noqa: E402
import threadview  # noqa: E402

# mods/thread-chat/hooks/register.tsx writes this line
NOTE = re.compile(r"\[plaude\] The user typed this in the chat of thread ([1-9])\b")
MARK = "thread-chat.typed"  # and this row's name
OUTPUT = ("<local-command-std", "<bash-std")
FORK = re.compile(r'<forked-skill-launch>.*?"agentId":\s*"([^"]+)"')
LAST_GROUP = re.compile(r"-[0-9a-f]{12}$")  # register.tsx rowId cuts it too
RESULT_LINES = 3


def read(path):
    """The transcript's entries; a line that is no JSON object (one still being written) is
    left out."""
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict):
                    out.append(entry)
    except OSError:
        pass
    return out


def blocks(entry):
    """The content blocks of a user or assistant entry."""
    if entry.get("type") not in ("user", "assistant"):
        return []
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def note_thread(entry):
    """The thread a prompt's context line names (NOTE), else None."""
    attachment = entry.get("attachment")
    if not isinstance(attachment, dict) or attachment.get("type") != "hook_additional_context":
        return None
    content = attachment.get("content")
    for text in content if isinstance(content, list) else [content]:
        found = NOTE.search(text) if isinstance(text, str) else None
        if found:
            return int(found.group(1))
    return None


def message_of(entry, by_id):
    """The uuid of the message a context line is about. What Claude Code adds to a message (a
    file it names, other hooks' output, an image's source) is chained between the two."""
    uid = entry.get("parentUuid")
    while uid and uid in by_id:
        above = by_id[uid]
        kind = (above.get("attachment") or {}).get("type")
        if not above.get("isMeta") and (above.get("type") != "attachment" or kind == "queued_command"):
            break
        uid = above.get("parentUuid")
    return uid


def marks(entries):
    """{entry uuid: the thread whose chat it was typed in}, from the context lines and the
    marks. A mark's own uuid is in it too: the output may hang on either."""
    out, by_id = {}, {}
    for entry in entries:
        by_id[entry.get("uuid")] = entry  # a parent comes before its child: no loops
        row = entry.get("pluginRow")
        if isinstance(row, dict) and row.get("name") == MARK:
            out[row["data"]["row"]] = out[entry.get("uuid")] = row["data"]["thread"]
        elif note_thread(entry):
            out[message_of(entry, by_id)] = note_thread(entry)
    return out


def result_text(block):
    """A tool result, cut to RESULT_LINES lines."""
    lines = threads.entry_text(block.get("content")).strip().split("\n")
    more = len(lines) - RESULT_LINES
    return "\n".join(lines[:RESULT_LINES] + (["\u2026 +{} lines".format(more)] if more > 0 else []))


def told(entries):
    """[(timestamp, kind, text)] an agent's transcript shows, each tool result right after
    its own call."""
    results = {}
    for entry in entries:
        for block in blocks(entry):
            if block.get("type") == "tool_result":
                results[block.get("tool_use_id")] = result_text(block)
    out = []
    for entry in entries:
        if entry.get("isMeta"):
            continue
        at = entry.get("timestamp") or ""
        for block in blocks(entry):
            text = block.get("text")
            if block.get("type") == "text" and isinstance(text, str):
                text = text.strip()
                if not text or text.startswith("<system-reminder>"):
                    continue
                if text.startswith("<task-notification>"):
                    text = text.partition("<summary>")[2].partition("</summary>")[0]
                    out.append((at, "note", text or "background task"))
                else:
                    out.append((at, "text" if entry["type"] == "assistant" else "prompt", text))
            elif block.get("type") == "tool_use":
                args = block.get("input") if isinstance(block.get("input"), dict) else {}
                shown = next((str(args[k]) for k in ("command", "file_path", "pattern", "description")
                              if args.get(k)), "")
                out.append((at, "tool", "{}({})".format(block.get("name"), shown[:200])))
                if results.get(block.get("id")):
                    out.append((at, "result", results[block["id"]]))
    return out


def model(session, transcript, typed=None):
    """The module doc's object."""
    view = threadview.view(session, transcript)
    entries = read(view["transcript"]) if view["transcript"] else []
    marked = marks(entries)
    turns = {t["uuid"]: t["thread"] for t in view["turns"]}
    rows, anchors, chats, last = {}, {}, [], ""
    forks = {}  # the agent of a skill run as a fork -> the thread it was typed in
    for entry in entries:
        uid, parts = entry.get("uuid"), blocks(entry)
        if uid in turns:
            last = uid
            chats = [turns[uid]] if turns[uid] else []
        if not uid or entry.get("isSidechain"):
            continue
        row_id = LAST_GROUP.sub("", uid)
        queued = entry.get("attachment")
        if isinstance(queued, dict) and queued.get("type") == "queued_command":
            prompt = queued.get("prompt")
        else:
            prompt = threads.entry_text((entry.get("message") or {}).get("content")) if uid in turns else None
        said = threads.entry_text(entry.get("content") or (entry.get("message") or {}).get("content"))
        n = marked.get(uid) or (marked.get(entry.get("parentUuid")) if said.startswith(OUTPUT) else None)
        fork = FORK.search(said) if n else None
        if fork:
            forks[fork.group(1)] = n
        if isinstance(prompt, str):  # a message: it, and what follows it, stay where it was typed
            n = n or forks.get(threadview.reported_task(entry, "notification")) or (typed or {}).get(row_id)
            if n and n not in chats:
                chats = chats + [n]
        calls = [b["id"] for b in parts if b.get("type") == "tool_use" and b.get("id")]
        for row in [row_id, "collapsed-" + row_id] + calls:
            rows[row] = chats if not n or n in chats else [n]
        # A row that is drawn, so that an agent's message can stand under it. The Agent
        # launch is none: Claude Code redraws it as the agent works.
        said = any(b.get("type") == "text" and str(b.get("text") or "").strip() for b in parts)
        is_result = any(b.get("type") == "tool_result" for b in parts)
        anchor = None
        if said and not is_result and not entry.get("isMeta"):
            anchor = row_id
        elif calls and not any(b.get("name") == "Agent" for b in parts):
            anchor = calls[0]
        for n in chats if anchor else ():
            anchors.setdefault(n, []).append((entry.get("timestamp") or "", anchor))
    tail, agents = {}, {}
    for key, info in view["threads"].items():
        at = anchors.get(int(key))
        for agent in info["agents"]:
            name = agent["name"] or agent["role"] or agent["id"][:8]
            agents[agent["id"]] = [int(key), name]
            if not at or not agent["transcript"]:
                continue
            for when, kind, text in told(read(agent["transcript"])):
                i = max(0, bisect.bisect_right(at, (when, "~")) - 1)
                tail.setdefault(at[i][1], []).append(
                    (when, {"thread": int(key), "kind": kind, "name": name, "text": text}))
    return {"session": session, "last": last, "current": chats, "rows": rows,
            "labels": {k: t["label"] for k, t in view["threads"].items()}, "agents": agents,
            "tail": {row: [b for _, b in sorted(found, key=lambda pair: pair[0])]
                     for row, found in tail.items()},
            "foot": {str(n): found[-1][1] for n, found in anchors.items()},
            "waiting": {k: t["reason"] for k, t in view["threads"].items()
                        if t["state"] == threads.WAIT and not t["free"]}}


def main(argv):
    if len(argv) not in (2, 3):
        sys.stderr.write("usage: threadchat.py SESSION TRANSCRIPT [TYPED]\n")
        return 2
    json.dump(model(argv[0], argv[1], json.loads(argv[2]) if len(argv) == 3 else None), sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

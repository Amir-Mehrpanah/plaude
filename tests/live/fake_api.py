"""A scripted Anthropic Messages API on localhost, for running the real `claude` with no
model call and no credential.

A prompt that holds `x:<name> <args>` (the last one in it counts) is answered by
REPLIES[name](args): a list of steps, each a list of content blocks; step i answers the i-th
request of that turn (0: the prompt, 1: its first tool results, ...). A text block with
"slow": S is streamed over S seconds. Anything else gets a short text. Every request body is
kept in Fake.bodies."""
import http.server
import json
import re
import threading
import time
import uuid

NAMED = re.compile(r"x:(\w+)[ ]?([^\n<]*)")


def text(words, slow=0):
    return {"type": "text", "text": words, "slow": slow}


def tool(name, **inputs):
    return {"type": "tool_use", "id": "toolu_" + uuid.uuid4().hex[:20], "name": name, "input": inputs}


def thread(args):
    """`N label`: declares thread N, held open by a task, and answers."""
    n, _, label = args.partition(" ")
    return [[tool("Bash", command='plaude-thread {} "{}" --task "open" --hold "a test"'.format(n, label),
                  description="Declare the thread")],
            [text("Main reply for **{}**.".format(label))]]


def launch(args):
    """`N label seconds`: declares thread N and launches an agent that writes for that long."""
    n, label, seconds = args.split()
    return [[tool("Bash", command='plaude-thread {} "{}"'.format(n, label),
                  description="Declare the thread")],
            [text("Launching for {}.".format(label)),
             tool("Agent", description=label + " job", prompt="x:work {} {}".format(label, seconds),
                  subagent_type="implementer", model="sonnet", run_in_background=True)],
            [text("Launched for {}.".format(label))]]


def work(args):
    label, seconds = args.split()
    return [[text("Agent starts on {}.".format(label)),
             tool("Bash", command="echo out-{}; echo two".format(label), description="Look")],
            [text("Agent of {} writes slowly. ".format(label) * 12, slow=float(seconds))]]


def queue(args):
    """`seconds`: a workflow on thread 5, declared done while it runs, and a task queued on
    thread 2 that waits for it."""
    script = ("export const meta = { name: '\u266b\u266b\u266a-parser', description: 'A test.' }\n"
              "return await agent('x:work parser %s', { agentType: '\u266b\u266b\u266a-implementer', "
              "model: 'sonnet' })\n" % args)
    return [[tool("Bash", command="plaude-thread 5 parser", description="Declare the thread")],
            [tool("Workflow", script=script)],
            [tool("Bash", command='plaude-thread 2 docs --task "write the docs" --after 5',
                  description="Queue the task")],
            [tool("Bash", command="plaude-thread 5 --done", description="Close the thread")],
            [text("Queued it.")]]


REPLIES = {
    "queue": queue,
    "thread": thread,
    "launch": launch,
    "work": work,
    "say": lambda a: [[text("Said: " + a)]],
    "done": lambda a: [[tool("Bash", command="plaude-thread {} --done".format(a),
                             description="Close the thread")], [text("Closed it.")]],
    "stream": lambda a: [[text("\n\n".join("Stream line {}.".format(i + 1) for i in range(40)),
                               slow=float(a or 8))]],
    "long": lambda a: [[text("\n\n".join("Long line {}.".format(i + 1) for i in range(100)))]],
    "perm": lambda a: [[tool("Bash", command="touch " + a, description="Make a file")],
                       [text("Perm turn over.")]],
    "ask": lambda a: [[tool("AskUserQuestion", questions=[
        {"question": "Which colour?", "header": "Colour", "multiSelect": False, "options": [
            {"label": "Red", "description": "Warm"}, {"label": "Blue", "description": "Cool"}]}])],
        [text("Ask turn over.")]],
    "plan": lambda a: [[tool("ExitPlanMode", plan="# The plan\n\n1. Do this")], [text("Plan turn over.")]],
}


def own_text(message):
    """A user message's own text; "" for tool results and reminders."""
    content = message.get("content")
    if isinstance(content, str):
        return content
    return "\n".join(b["text"] for b in content if b.get("type") == "text"
                     and not b["text"].lstrip().startswith("<system-reminder>"))


def scripted(body):
    messages = body.get("messages") or []
    for i in range(len(messages) - 1, -1, -1):
        if messages[i]["role"] != "user":
            continue
        words = own_text(messages[i])
        found = NAMED.findall(words)
        if found:
            step = sum(1 for m in messages[i + 1:] if m["role"] == "assistant")
            steps = REPLIES[found[-1][0]](found[-1][1].strip())
            return steps[step] if step < len(steps) else [text("Done.")]
        if words.strip():
            break
    return [text("Hello from the fake model.")]


class Fake:
    def __init__(self):
        self.bodies = []
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def reply(self, data):
                raw = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_HEAD(self):
                self.send_response(200)
                self.send_header("content-length", "0")
                self.end_headers()

            def do_GET(self):
                self.reply({})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                if "count_tokens" in self.path:
                    return self.reply({"input_tokens": 10})
                if "/messages" not in self.path:
                    return self.reply({})
                fake.bodies.append(body)
                # a side request (a title, a classifier) offers no tools
                blocks = scripted(body) if body.get("tools") else [text("Fake title")]
                stop = "tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn"
                usage = {"input_tokens": 100, "output_tokens": 10,
                         "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
                message = {"id": "msg_" + uuid.uuid4().hex[:20], "type": "message",
                           "role": "assistant", "model": body.get("model"), "content": [],
                           "stop_reason": None, "stop_sequence": None, "usage": usage}
                if not body.get("stream"):
                    clean = [{k: v for k, v in b.items() if k != "slow"} for b in blocks]
                    return self.reply(dict(message, content=clean, stop_reason=stop))
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("connection", "close")
                self.end_headers()
                try:
                    self.stream(message, blocks, stop)
                except OSError:
                    pass  # claude hung up: interrupted
                self.close_connection = True

            def event(self, kind, **data):
                self.wfile.write("event: {}\ndata: {}\n\n".format(
                    kind, json.dumps(dict(data, type=kind))).encode())
                self.wfile.flush()

            def stream(self, message, blocks, stop):
                self.event("message_start", message=message)
                for i, block in enumerate(blocks):
                    if block["type"] == "text":
                        self.event("content_block_start", index=i,
                                   content_block={"type": "text", "text": ""})
                        parts = re.findall(r"(?s).{1,16}", block["text"])
                        for part in parts:
                            if block["slow"]:
                                time.sleep(block["slow"] / len(parts))
                            self.event("content_block_delta", index=i,
                                       delta={"type": "text_delta", "text": part})
                    else:
                        self.event("content_block_start", index=i,
                                   content_block=dict(block, input={}))
                        self.event("content_block_delta", index=i, delta={
                            "type": "input_json_delta", "partial_json": json.dumps(block["input"])})
                    self.event("content_block_stop", index=i)
                self.event("message_delta", delta={"stop_reason": stop, "stop_sequence": None},
                           usage={"output_tokens": 10})
                self.event("message_stop")

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

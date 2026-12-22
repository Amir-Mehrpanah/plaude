"""What driver.py can capture. Each is (rows, function of a driver.Screen); capture
names are the audit's (/home/amir/temp/tuiparity-2.1.354/cap), so --ref can compare them."""
import json
import time


def allow(s):
    if s.find("Do you want"):
        s.k("Enter", w=3)


def start(s):
    s.cap("00-start")


def edit_perm(s):
    """The edit prompt, after the turns the audit had above it."""
    s.k("Escape", w=1)   # stock's auto-mode offer
    s.say("x:bash", 3)
    allow(s)
    more = s.find("… +")
    if more:
        s.click(*more, w=1)
    s.say("x:bashfail", 3)
    allow(s)
    s.say("x:multi", 4)
    read = s.find("Read 2") or s.find("Read")
    if read:
        s.click(*read, w=1)
    s.say("x:edit", 4)
    s.cap("53-edit-perm")


def diff(s):
    """An edit approved, a new file approved and refused; then a change in every place, and in two
    far apart, of a longer file, and a file written over."""
    s.k("Escape", w=1)
    s.say("x:edit", 4)
    s.k("Enter", w=3)
    s.cap("53-edit")
    s.say("x:write", 4)
    s.cap("54-write-perm")
    s.k("Escape", w=2)
    s.cap("54-write-rejected")
    path = s.sandbox + "/proj/long.txt"
    lines = ["line {}{}\n".format(i, " has foo" if i % 40 == 5 else "") for i in range(1, 131)]
    with open(path, "w") as f:
        f.writelines(lines)
    call(s, "Edit", {"file_path": path, "old_string": "foo", "new_string": "bar baz", "replace_all": True})
    s.cap("diff-all-perm")
    s.k("Enter", w=2)
    s.cap("diff-all")
    call(s, "Write", {"file_path": path, "content": "".join(lines).replace("line 5 ", "five ").replace("line 99\n", "")})
    s.cap("diff-over-perm")
    s.k("Enter", w=2)
    s.cap("diff-over")


def call(s, name, args):
    """Send x:feed: a Read of the file, then the call `name` on it."""
    n = time.time_ns()
    blocks = [{"type": "tool_use", "id": "toolu_{}{}".format(i, n), "name": t, "input": a}
              for i, (t, a) in enumerate((("Read", {"file_path": args["file_path"]}), (name, args)))]
    with open(s.sandbox + "/proj/feed.json", "w") as f:
        json.dump({"blocks": blocks[:1], "then": blocks[1:]}, f)
    s.say("x:feed", 4)


def workflow(s):
    """The prompt, the row while it runs, one 25 s and one 40 s after the end, /workflows."""
    s.k("Escape", w=1)
    s.say("x:wf", 4)
    s.cap("a5-wf")
    s.k("Enter", w=3)
    s.cap("a5-wf-row")
    s.k("Down", "Enter", w=1)
    s.cap("a5-wf-panel")
    s.k("Enter", "Enter", w=1)
    s.cap("a5-wf-agent")
    s.k("Escape", "Escape", "Escape", w=30)
    s.cap("a5-wf-ended")
    time.sleep(12)
    s.cap("a5-wf-end")
    s.say("/workflows", 2)
    s.cap("a5-wf-command")


def ask(s):
    """AskUserQuestion: typed text, several answers, the review, declining, a click."""
    s.k("Escape", w=1)
    s.say("x:ask", 4)
    s.cap("60-ask")
    s.k("Down")
    s.cap("60-ask-down")
    s.k("Down")
    s.l("my own colour")
    s.cap("60-ask-typed")
    s.k("Enter", w=1)
    s.cap("60-q2")
    s.k("Space", "Down", "Space")
    s.cap("60-q2-sel")
    s.k("Tab", w=.6)
    s.cap("60-q2-tab")
    s.k("Enter", w=2)
    s.cap("60-answered")
    s.say("x:preview", 4)
    s.cap("61-declined")   # stock turns previews down itself; the audit's name for it
    s.say("x:ask", 4)
    x, y = s.find("2. Blue")
    s.click(x + 3, y, w=1)
    s.cap("62-click-option")


def feed(s, text, slow):
    """Send x:feed: `text` as the reply, streamed over `slow` seconds."""
    with open(s.sandbox + "/proj/feed.json", "w") as f:
        json.dump({"slow": slow * 1000, "blocks": [{"type": "text", "text": text}]}, f)
    s.say("x:feed", 0)


def stream(s):
    """A reply while it is written: growing, scrolled up, interrupted; then one streamed and whole."""
    s.k("Escape", w=1)
    s.say("hello", 3)
    s.say("x:stream", 4.5)
    s.cap("15-streaming")
    for _ in range(8):
        s.mouse(64, 60, 10, w=.12)
    s.cap("23-scrolled-stream0")
    time.sleep(3)
    s.cap("23-scrolled-stream1")
    time.sleep(6)
    s.cap("23-done")
    s.say("x:stream", 3.3)
    s.k("Escape", w=1.5)
    s.cap("16-interrupt")
    text = "Some **bold\nwords**.\n\n- one\n- two\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n```\ncode\n```\n\nEnd."
    for name, slow in (("stream-whole", 0), ("stream-grown", 3)):
        s.say("/clear", 2)
        feed(s, text, slow)
        time.sleep(slow + 3)
        s.cap(name)


def inputbox(s):
    """Folded pastes, a tall draft, the queue taken back; api-*.jsonl has the requests."""
    s.k("Escape", w=1)
    s.say("hello", 3)
    for name, text in (("03-paste30", "\n".join(f"line {i}" for i in range(30))), ("04-paste2", "one\ntwo"), ("05-paste1200", "z" * 1200)):
        s.paste(text, .6)
        s.cap(name)
        for _ in range(3):
            s.k("C-u", w=.1)
    s.say("x:stream", 4)
    s.say("queued msg one", .3)
    s.say("queued msg two", .6)
    s.cap("15-queued")
    s.k("Up", w=1)
    s.cap("15-queued-up")
    s.k("Escape", w=1)
    s.cap("15-queued-esc")
    s.k("C-u")
    s.k("BSpace")
    s.k("C-u", w=.3)
    s.l("!l")
    for i in range(30):
        s.k("C-j", w=0)
        s.l(f"l{i}", 0)
    time.sleep(.5)
    s.cap("91-tall-shell")


def plan(s):
    """Leaving plan mode: the plan, text typed under it, each Yes and the prompt after it."""
    def on():
        for _ in range(5):
            if s.find("plan mode on"):
                return
            s.k("S-Tab", w=.6)

    def ask(prompt):
        s.say(prompt, 1)
        for _ in range(40):
            if s.find("Ready to code?"):
                break
            time.sleep(.2)
        time.sleep(.5)

    s.k("Escape", w=1)
    on()
    s.say("x:plan", 4)
    s.cap("65-plan")
    s.say("x:planbare", 4)
    s.cap("92-plan-none")
    s.k("Escape", w=2)
    ask("x:plan2")
    s.cap("92-plan")
    s.k("Escape", w=2)
    s.cap("92-plan-esc")
    ask("x:plan2")
    s.k("Down", "Down")
    s.l("shorter")
    s.cap("92-plan-typed")
    s.k("Enter", w=4)
    s.cap("92-plan-typed-sent")
    ask("x:plan2")
    s.k("Down")
    s.l("also test")
    s.k("S-Tab", w=4)
    s.cap("92-plan-with")
    s.say("x:bashperm", 4)
    s.cap("92-plan-auto-next")
    s.k("Escape", w=2)
    on()
    ask("x:plan2")
    s.k("2", w=4)
    s.cap("92-plan-manual")
    s.say("x:write", 4)
    s.cap("92-plan-manual-next")
    s.k("Escape", w=2)
    on()
    ask("x:planlong")
    s.cap("92-plan-long")
    s.k("NPage", w=.5)
    s.mouse(65, 10, 10, w=.5)
    s.cap("92-plan-long-down")
    s.k("C-End", w=.5)
    s.cap("92-plan-long-end")
    s.k("1", w=4)
    s.cap("92-plan-long-yes")
    s.k("C-u")
    s.say("/exit", 3)


def menus(s):
    """The menus after "/" and "@", unknown commands, what an @file adds to the chat, ctrl+r."""
    clear = lambda: s.k("C-u", "C-u", w=.3)

    def typed(text, name, *keys, w=.6):
        s.l(text, w)
        if keys:
            s.k(*keys, w=w)
        s.cap(name)

    def try_(text, name, *keys, w=.6):
        typed(text, name, *keys, w=w)
        clear()
    s.k("Escape", w=1)
    s.say("hello", 3)
    typed("/", "70-slash")
    typed("co", "70-slash-co")
    x, y = s.find("/context")
    s.mouse(35, x + 3, y, w=.6)
    s.cap("70-menu-hover")
    s.click(x + 3, y, w=.8)
    s.cap("70-menu-click")
    clear()
    typed("/mode", "70-fuzzy-mode")
    s.k("Tab", w=.6)
    s.cap("70-tab")
    clear()
    try_("/pact", "70-fuzzy-pact")
    try_("/", "70-dn2", "Down", "Down")
    try_("/", "70-up", "Up")
    try_("/co", "70-esc", "Escape")
    try_("/set", "70-alias")
    try_("fix /co", "70-mid", "Down")
    try_("fix /comp", "70-mid-tab", "Tab")
    try_("/zzqq", "70-nomatch")
    try_("/effort ", "70-effort", *["Down"] * 5)
    try_("/effort h", "70-effort-tab", "Tab")
    try_("/config ", "70-config")
    try_("/config editor=", "70-config-editor")
    try_("/code-review --f", "70-flag")
    try_("/ping x", "70-args")
    try_("see @targ", "71-at")
    try_("see @targ", "71-at-tab", "Tab")
    try_("@sub/", "71-at-dir")
    try_("@a", "71-at-a")
    try_("@", "71-at-dn", "Down")
    try_("@Pla", "71-at-agent", "Tab")
    try_("@/usr/l", "71-at-abs", "Tab")
    try_("@zzqq", "71-at-none")
    s.say("/zzznope foo", 2)
    s.say("/modle", 2)
    s.cap("70-unknown")
    s.say("look @b.txt#L1-1 and @sub and @a.py ok", 4)
    s.cap("71-at-sent")
    s.l("keep", .3)
    s.k("C-r", w=.8)
    s.cap("25-none")
    s.k("C-u", w=.5)
    s.cap("25-open")
    s.k("C-s", "Up", w=.5)
    s.cap("25-scope")
    s.k("Tab", w=.5)
    s.cap("25-tab")
    clear()


SCENARIOS = {"start": (35, start), "edit-perm": (45, edit_perm), "diff": (45, diff), "workflow": (35, workflow), "ask": (45, ask),
             "stream": (35, stream), "plan": (35, plan), "inputbox": (35, inputbox),
             "menus": (35, menus)}

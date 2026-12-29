#!/usr/bin/env python3
"""The band's thread chats, end to end in the installed `claude`: python3 tests/live/threadchat.py

About ten minutes; needs tmux and claude, no credential and no network. plaude is installed
by install.sh in a throwaway home and started as a user starts it; every key and click goes in
as a terminal sends it (sandbox.py), and the answers come from fake_api.py. Not part of
tests/run.sh. Prints one line per check and exits 1 if one failed.
PLAUDE_LIVE_CAPTURES=DIR keeps the screen after each check there."""
import base64
import json
import os
import re
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_api  # noqa: E402
import sandbox  # noqa: E402

CAPTURES = os.environ.get("PLAUDE_LIVE_CAPTURES")
AGAIN = 0.5  # past tmux's double-click time


class Run:
    def __init__(self):
        self.box, self.failed, self.count = None, 0, 0

    def check(self, name, ok, detail=""):
        self.count += 1
        print("{} - {}{}".format("ok" if ok else "not ok", name, " ({})".format(detail) if detail else ""),
              flush=True)
        if CAPTURES:
            os.makedirs(CAPTURES, exist_ok=True)
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            with open(os.path.join(CAPTURES, "{:02d}-{}.txt".format(self.count, slug)), "w") as handle:
                handle.write(self.box.screen())
        if not ok:
            self.failed += 1
            print("\n".join("    | " + line for line in self.box.screen().split("\n") if line.strip()))

    def wait(self, test, seconds=8.0):
        """Milliseconds until test() holds, or None."""
        start = time.time()
        while time.time() - start < seconds:
            if test():
                return int((time.time() - start) * 1000)
            time.sleep(0.02)
        return None

    def sees(self, name, *words, seconds=8.0):
        """The screen comes to hold every word, and none given as "!word"."""
        def test():
            screen = self.box.screen()
            return all((w[1:] not in screen) if w.startswith("!") else w in screen for w in words)
        took = self.wait(test, seconds)
        self.check(name, took is not None, "{} ms".format(took) if took is not None else repr(words))

    def shown(self):
        return self.box.option("@plaude_sel")

    def turn(self, prompt, *words):
        self.box.say(prompt)
        self.sees("answered: " + prompt, *words)
        time.sleep(1)

    def click(self, label):
        time.sleep(AGAIN)
        self.box.click(label)

    def open_chat(self, n, label):
        """Thread n's chat, whatever is shown."""
        if self.shown() != str(n):
            self.click(label)
        self.check("on the chat of " + label, self.wait(lambda: self.shown() == str(n)) is not None)

    def main_chat(self):
        """The main chat, by the band: a click on the thread that is shown."""
        names = {"1": "alpha", "2": "beta", "3": "gamma", "4": "delta"}
        if self.shown() != "0":
            self.click(names[self.shown()])
        self.check("on the main chat", self.wait(lambda: self.shown() == "0") is not None)

    def page_up(self, word):
        for _ in range(40):
            if word in self.box.screen():
                break
            self.box.keys("PageUp")
            time.sleep(0.2)

    def dismiss(self, word):
        """Esc until the dialog is gone: one more would open the rewind menu."""
        for _ in range(3):
            self.box.keys("Escape")
            if self.wait(lambda: word not in self.box.screen(), 1.5) is not None:
                break
        time.sleep(1)

    def agent_chat(self):
        """Opens the first agent's own chat from the list under the prompt."""
        for key in ("Down", "Down", "Enter"):
            self.box.keys(key)
            time.sleep(0.4)
        self.sees("a single agent's own chat", "From main")

    def leave_agent_chat(self):
        """Back to the main view, as a user goes: main in the same list."""
        self.box.keys("Down")
        time.sleep(0.4)
        self.box.keys("Enter")
        self.sees("the user leaves it", "!From main")

    def dialog(self):
        """The dialog on screen, without the counters around it."""
        lines = self.box.screen().split("\n")
        rules = [i for i, line in enumerate(lines) if line.startswith(("\u2500" * 20, "\u2594" * 20))]
        return "\n".join(lines[rules[0]:-2]) if rules else ""


def start(run, mod=True, **options):
    run.box = box = sandbox.Sandbox(**options)
    box.open("plaude demo")
    run.wait(lambda: "demo (root)" in box.screen())
    time.sleep(0.5)
    for key in ("Down", "Enter"):
        box.keys(key)
        time.sleep(0.6)
    box.keys("Enter")  # the model picker's default
    run.sees("plaude starts claude", "Hello from the fake model", "manual mode", seconds=30)
    if mod:
        run.check("the mod publishes its session", run.wait(lambda: run.shown() == "0") is not None)


def clicks(run):
    box = run.box
    run.check("mouse on from plaude's own config", box.inner("show-options", "-gv", "mouse") == "on")
    run.turn("x:thread 1 alpha", "Main reply for alpha")
    run.turn("x:launch 2 beta 25", "Launched for beta", "beta", "implementer")

    box.type("half a dra")
    run.click("alpha")
    run.sees("a click opens the thread, the draft stays", "Main reply for alpha", "half a dra",
             "!Launched for beta")
    run.check("the band marks it", run.wait(lambda: re.search(
        r"\x1b\[[0-9;]*102m[^\x1b]*alpha", box.screen(True))) is not None)
    box.type("ft")
    run.click("alpha")
    run.sees("a second click returns", "Main reply for alpha", "Launched for beta", "half a draft")
    run.click("beta")
    run.sees("an agent's messages and tool calls", "!Main reply for alpha", "implementer \u203a",
             "Bash(echo out-beta; echo two)", "out-beta", "half a draft")
    run.sees("its text while it writes", "Agent of beta writes slowly", "\u2026")
    run.click("alpha")
    run.sees("from one thread to another", "Main reply for alpha", "!Launched for beta")
    run.main_chat()
    time.sleep(AGAIN)
    at = box.band().index("alpha") + 1
    box.mouse(at, box.height - 1)
    box.mouse(at, box.height - 1)
    time.sleep(1)
    run.check("a double click is one click", run.shown() == "1")
    run.main_chat()

    run.agent_chat()
    run.click("alpha")
    time.sleep(1)
    run.check("a click over an agent's own chat does nothing",
              run.shown() == "0" and "From main" in box.screen() and "half a draft" in box.screen())
    run.leave_agent_chat()
    run.click("alpha")
    run.sees("and works again after it", "Main reply for alpha", "!Launched for beta", "half a draft")
    run.main_chat()
    box.keys("C-u")


def typing(run):
    box = run.box
    run.open_chat(1, "alpha")
    run.turn("x:say hello from alpha", "Said: hello from alpha", "Main reply for alpha",
             "!Launched for beta")
    sent = json.dumps(box.api.bodies[-1])
    run.check("Claude is told where it was typed",
              "[plaude] The user typed this in the chat of thread 1" in sent)
    run.turn("x:thread 2 beta", "x:thread 2 beta", "Main reply for beta", "Said: hello from alpha")
    run.click("beta")
    run.sees("a message Claude sorts elsewhere is in both chats", "Main reply for beta",
             "!Said: hello from alpha")
    run.open_chat(1, "alpha")
    run.turn("x:long", "Long line 100.")
    for _ in range(4):
        box.mouse(40, 10, 64)
    run.sees("the wheel scrolls the thread's chat", "!Long line 100.")
    run.page_up("Main reply for alpha")
    run.sees("PageUp to its first message", "x:thread 1 alpha", "!Launched for beta")
    box.keys("C-End")
    run.sees("and back to the end", "Long line 100.")
    run.main_chat()

    box.say("x:stream 14")
    run.sees("Claude is busy", "esc to interrupt", "Stream line 2.")
    box.type("busy dra")
    run.click("alpha")
    run.sees("a click while busy", "Long line 100.", "busy dra", "!Stream line 40.")
    run.click("alpha")
    run.sees("and back while busy", "Stream line", "busy dra", "!Stream line 40.")
    run.sees("the turn ends undisturbed", "Stream line 40.", "!esc to interrupt", seconds=20)
    box.keys("C-u")

    box.say("x:stream 8")
    run.sees("busy again", "esc to interrupt")
    run.click("alpha")
    run.sees("in the thread", "Long line 100.", "!Stream line")
    box.say("x:say queued in alpha")
    run.sees("a message sent while busy shows at once", "x:say queued in alpha")
    run.sees("and stays, with its answer", "x:say queued in alpha", "Said: queued in alpha",
             "!esc to interrupt", seconds=25)
    time.sleep(1.5)
    run.sees("for good", "x:say queued in alpha", "Said: queued in alpha")
    run.main_chat()


def band(run):
    box = run.box
    flag = os.path.join(box.config, "plaude-muted")
    run.click("demo")
    run.check("a click on the head mutes", run.wait(lambda: os.path.exists(flag)) is not None)
    run.sees("braille while muted", "\u2801alpha")
    run.click("alpha")
    run.sees("a thread opens while muted", "Long line 100.", "!Stream line")
    run.main_chat()
    run.click("demo")
    run.check("a second click unmutes", run.wait(lambda: not os.path.exists(flag)) is not None)
    run.sees("notes again", "\u266aalpha")
    run.turn("x:thread 3 gamma", "Main reply for gamma")
    run.turn("x:done 3", "Closed it.")
    blink = lambda: re.search(r"\x1b\[(?:[0-9;]*;)?5m[^\x1b]*gamma",
                              box.screen(True).rstrip("\n").split("\n")[-1])
    run.check("a finished thread blinks", run.wait(blink) is not None)
    run.click("gamma")
    run.sees("a click opens it", "Main reply for gamma", "!Main reply for alpha")
    run.check("and it has been seen", run.wait(lambda: not blink()) is not None and "gamma" in box.band())
    run.click("gamma")
    run.check("left, it leaves the band", run.wait(lambda: "gamma" not in box.band()) is not None)


def dialogs(run):
    """A click over a dialog: it stays as it is, and answers as before after."""
    box = run.box
    made = os.path.join(box.project, "made.txt")

    def poke(name, agent=False):
        time.sleep(0.8)
        before = run.dialog()
        for label in ("alpha", "alpha", "beta") if not agent else ("alpha",):
            run.click(label)
        time.sleep(0.8)
        after = run.dialog()
        run.check(name + " is untouched", before != "" and before == after, "thread " + run.shown())

    box.say("x:perm made.txt")
    run.sees("a permission prompt", "Do you want to proceed?")
    poke("a permission prompt")
    run.check("nothing ran", not os.path.exists(made))
    box.keys("Tab")
    time.sleep(0.3)
    box.type("a note")
    poke("a permission prompt being amended")
    run.dismiss("Do you want to proceed?")
    run.sees("Esc still refuses it", "!Do you want to proceed?")
    run.check("and it did not run", not os.path.exists(made))
    time.sleep(1)
    run.main_chat()
    box.say("x:perm made.txt")
    run.sees("another", "Do you want to proceed?")
    run.click("beta")
    time.sleep(0.6)
    box.keys("Enter")
    run.check("approved by the user's own Enter from a thread's chat",
              run.wait(lambda: os.path.exists(made)) is not None)
    time.sleep(1.5)
    run.main_chat()

    box.say("x:ask")
    run.sees("a question", "Which colour?")
    poke("a question")
    box.keys("Down")
    box.keys("Down")
    time.sleep(0.3)
    box.type("gre")
    poke("a question with a typed answer")
    run.dismiss("Which colour?")
    run.sees("dismissed by the user's own Esc", "!Which colour?")
    box.keys("C-u")  # Claude Code puts the typed answer in the prompt box
    time.sleep(1)
    run.main_chat()

    box.type("/mo")
    time.sleep(0.6)
    run.sees("the slash menu", "/model")
    poke("the slash menu")
    box.keys("C-u")
    time.sleep(0.6)
    run.main_chat()
    box.say("/config")
    run.sees("/config opens", "Auto-compact")
    poke("/config")
    run.dismiss("Auto-compact")
    run.main_chat()

    run.turn("x:launch 4 delta 45", "Launched for delta")  # one agent per thread
    box.say("x:stream 10")
    time.sleep(0.6)
    box.say("x:perm later.txt")  # queued: its prompt comes up over the agent's chat
    run.agent_chat()
    run.sees("a permission prompt over an agent's chat", "Do you want to proceed?", seconds=15)
    poke("a permission prompt over an agent's chat", agent=True)
    run.check("nothing ran there", not os.path.exists(os.path.join(box.project, "later.txt")))
    run.dismiss("Do you want to proceed?")
    run.sees("the user's Esc", "!Do you want to proceed?")
    time.sleep(1)
    run.click("alpha")
    time.sleep(1)
    run.check("a click there still does nothing", run.shown() == "0" and "From main" in box.screen())
    run.leave_agent_chat()


def tree(run):
    """<Left> and <Esc> back to plaude's tree, from the main chat and a thread's."""
    box = run.box
    here = lambda: "demo (root)" in box.screen() and "manual mode" not in box.screen()
    # while an agent runs the session is busy, and plaude hands Esc to claude
    run.check("the agent has ended", run.wait(lambda: "-implementer" not in "".join(
        box.screen().rstrip("\n").split("\n")[-5:]), 60) is not None)
    time.sleep(3)
    for chat in ("0", "1"):
        for key in ("Left", "Escape"):
            run.open_chat(1, "alpha") if chat == "1" else run.main_chat()
            time.sleep(0.8)
            box.keys(key)
            run.check("{} from chat {} goes to the tree".format(key, chat), run.wait(here, 6) is not None)
            time.sleep(0.5)
            box.keys("Enter")
            run.wait(lambda: "manual mode" in box.screen())
            time.sleep(0.8)
    run.main_chat()


def restart(run):
    """plaude quits (prefix x, y) and starts again; the claude session lives on."""
    box = run.box
    flag = os.path.join(box.config, "plaude-muted")
    run.main_chat()
    box.keys("Left")
    run.sees("the tree", "demo (root)", "!manual mode")
    time.sleep(0.5)
    box.keys("C-b")
    box.keys("x")
    time.sleep(1)
    box.keys("y")
    run.check("plaude has quit", run.wait(lambda: not box.screen().strip()) is not None)
    box.open("plaude demo")
    run.sees("plaude again", "demo (root)")
    time.sleep(0.5)
    box.keys("Down")
    time.sleep(0.6)
    box.keys("Enter")
    run.sees("the same claude", "manual mode")
    run.click("alpha")
    run.check("the first click opens the thread", run.wait(lambda: run.shown() == "1") is not None)
    run.check("and does not mute", not os.path.exists(flag))
    run.main_chat()


def resume(run):
    """A new claude on the same session: the chats are back, typed messages included."""
    box = run.box
    session = box.session()
    argv = box.inner("display-message", "-p", "-t", box.pane(), "#{pane_start_command}")
    box.keys("C-c")
    time.sleep(0.3)
    box.keys("C-c")
    run.check("claude ends", run.wait(lambda: not box.pane()) is not None, argv[:60])
    box.tmux(sandbox.OUTER, "kill-server")
    time.sleep(0.5)
    import plantui
    command = plantui.claude_base(None) + ["--resume", session]
    box.tmux(box.socket, "new-session", "-d", "-s", "plan-again", "-x", "120", "-y", "40", "-c",
             box.project, " ".join(command))
    box.open("tmux -S {} attach -t plan-again".format(box.path(box.socket)))
    run.check("the mod is back", run.wait(lambda: run.shown() == "0", 20) is not None)
    time.sleep(2)
    run.click("alpha")
    run.sees("a message typed in a thread before the restart is still there", "Long line 100.",
             "!Stream line")
    run.page_up("Main reply for alpha")
    run.sees("and the thread's first", "x:thread 1 alpha")


def override(run):
    """The user's own ~/.tmux-plaude.conf wins."""
    start(run, tmux_plaude_conf="set -g mouse off")
    run.check("their mouse setting wins", run.box.inner("show-options", "-gv", "mouse") == "off")


def commands(run):
    """A slash command or ! line sent in a thread's chat: its answer is there too."""
    start(run)
    box = run.box
    run.turn("x:thread 1 alpha", "Main reply for alpha")
    run.turn("x:thread 2 beta", "Main reply for beta")
    run.open_chat(1, "alpha")
    box.say("/context")  # the first one takes a while
    time.sleep(0.5)
    box.say("x:say behind it")
    time.sleep(0.5)
    run.click("beta")
    run.sees("a message sent while a command runs", "!esc to interrupt", seconds=40)
    time.sleep(2)
    run.sees("is not in the chat shown when its turn comes", "!Said: behind it", "!Context usage")
    run.click("alpha")
    run.sees("but where it was sent", "Said: behind it", "Context usage")

    for line, answer in (("/foo one", "Said: foo got one"), ("/bar two", "Said: bar got two"),
                         ("! echo bang", "Hello from the fake model."), ("/context", "Context usage"),
                         ("/fork three", 'Agent "/fork three" finished')):
        run.main_chat()
        run.turn("x:thread 2 beta", "Main reply for beta")  # the last turn is another thread's
        run.open_chat(1, "alpha")
        box.say(line)
        run.sees(line + " is answered in the chat", line.lstrip("! "), answer, "!esc to interrupt", seconds=40)
        time.sleep(1.5)
        run.sees("and stays", answer)
        run.click("beta")
        run.sees("not in another", "Main reply for beta", "!" + answer)
    run.open_chat(1, "alpha")
    run.turn("x:say after commands", "Said: after commands")

    run.main_chat()
    box.say("x:stream 8")
    run.sees("busy", "esc to interrupt")
    run.open_chat(1, "alpha")
    box.say("/foo queued")
    time.sleep(0.5)
    box.say("! echo waits")
    time.sleep(0.5)
    run.sees("queued in the chat", "/foo queued", "echo waits")
    run.click("beta")  # left before their turn comes
    run.sees("they run", "!esc to interrupt", seconds=25)
    time.sleep(2)
    run.sees("their answers are not in the chat shown then", "!Said: foo got queued",
             "!Hello from the fake model.")
    run.click("alpha")
    run.sees("but where they were sent", "Said: foo got queued", "Hello from the fake model.")

    box.say("x:stream 9")
    run.sees("busy once more", "esc to interrupt")
    box.say("/bar anew")
    time.sleep(0.5)
    box.keys("Up")
    run.sees("taken back from the queue", "/bar anew", "!Press up to edit")
    run.open_chat(2, "beta")
    box.keys("Enter")
    run.sees("and sent in another chat, it is answered there", "Said: bar got anew", seconds=25)
    time.sleep(1.5)
    run.click("alpha")
    run.sees("and there alone", "Stream line 40.", "!Said: bar got anew")
    run.main_chat()


def same_words(run):
    """The same words sent again: each is in the chat it was sent in, however it was queued."""
    start(run, height=200)
    box = run.box
    said = "\u25cf Hello from the fake model."

    def count(words):
        return len(re.findall("^" + re.escape(words) + r"\s*$", box.screen(), re.M))

    def shows(name, words, alpha, beta):
        """How often `words` is a line of each chat."""
        for n, label, want in ((1, "alpha", alpha), (2, "beta", beta)):
            run.open_chat(n, label)
            run.wait(lambda: count(words) == want, 4)
            run.check("{}: {} in {}".format(name, want, label), count(words) == want, str(count(words)))

    def counts(words):
        out = []
        for n, label in ((1, "alpha"), (2, "beta")):
            run.open_chat(n, label)
            time.sleep(1.5)
            out.append(count(words))
        return out

    def send(n, label, *lines):
        run.open_chat(n, label)
        for line in lines:
            box.say(line)
            time.sleep(0.7)

    def busy(seconds):
        """From the main chat: its long answer would push the others off the screen."""
        run.main_chat()
        box.say("x:stream {}".format(seconds))
        time.sleep(0.7)

    def idle():
        time.sleep(1)  # right after text was in the prompt box, a busy claude does not say so
        run.sees("idle", "!esc to interrupt", seconds=30)
        time.sleep(1.5)

    run.turn("x:thread 1 alpha", "Main reply for alpha")
    run.turn("x:thread 2 beta", "Main reply for beta")

    busy(5)
    send(1, "alpha", "go on")
    idle()
    send(2, "beta", "go on")
    idle()
    sent = json.dumps([b for b in box.api.bodies if b.get("tools")][-1]["messages"])
    run.check("Claude is told the right thread of the same words sent later",
              [sent.count("in the chat of thread %d" % n) for n in (1, 2)] == [1, 1])
    shows("sent later while idle", "\u276f go on", 1, 1)
    shows("its answer", said, 1, 1)
    run.turn("x:say between", "Said: between")
    shows("a turn later", "\u276f go on", 1, 1)

    # Claude Code draws the row of a slash command or a ! line itself, in every chat: the answer
    # tells whose it is.
    for line, words in (("carry on", "\u276f carry on"), ("/foo twice", "\u25cf Said: foo got twice"),
                        ("! echo both", said)):
        alpha, beta = counts(words)
        busy(8)
        send(1, "alpha", line)
        send(2, "beta", line)
        if line == "carry on":
            shows("queued in both chats, " + line, words, 1, 1)
        idle()
        shows("answered in both chats, " + line, words, alpha + 1, beta + 1)
    busy(6)
    send(1, "alpha", "once more", "once more")
    idle()
    shows("queued twice in one chat", "\u276f once more", 2, 0)

    for line, words in (("taken back", "\u276f taken back"), ("/bar back", "\u25cf Said: bar got back"),
                        ("! echo back", said)):
        alpha, beta = counts(words)
        busy(8)
        send(1, "alpha", line)
        box.keys("Up")
        time.sleep(0.5)
        send(2, "beta")
        box.keys("Enter")
        idle()
        shows("taken back and sent in the other chat, " + line, words, alpha, beta + 1)
        send(1, "alpha", line)
        idle()
        shows("and sent again later, " + line, words, alpha + 1, beta + 1)
    run.main_chat()


def attachments(run):
    """What Claude Code writes between a message and plaude's line about it (a named file, a
    changed mode, a hook's output, an image) does not take the message out of its chat."""
    start(run, height=200, hooks={"UserPromptSubmit": [{"hooks": [
        {"type": "command", "command": "if grep -q withhook; then echo my own context; fi"}]}]})
    box = run.box
    with open(os.path.join(box.project, "notes.txt"), "w") as handle:
        handle.write("a note\n")
    image = os.path.join(box.project, "dot.png")
    with open(image, "wb") as handle:
        handle.write(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
                                      "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="))
    run.turn("x:thread 1 alpha", "Main reply for alpha")
    run.turn("x:thread 2 beta", "Main reply for beta")
    run.open_chat(1, "alpha")
    run.turn("look at @notes.txt x:say named", "Said: named")
    run.turn("x:say withhook", "Said: withhook")
    box.paste(image)
    run.sees("an image", "[Image #1]")
    run.turn(" x:say pictured", "Said: pictured")
    box.keys("BTab")
    box.keys("BTab")
    time.sleep(0.7)
    run.turn("x:say planned", "Said: planned")
    for _ in range(5):
        if "manual mode" in box.screen():
            break
        box.keys("BTab")
        time.sleep(0.5)
    box.say("x:stream 6")
    run.sees("busy", "esc to interrupt")
    box.say("look at @notes.txt x:say waited")
    time.sleep(0.5)
    run.click("beta")
    box.say("look at @notes.txt x:say other")
    run.sees("both queued ones are answered", "!esc to interrupt", "Said: other", seconds=25)
    time.sleep(1.5)
    run.main_chat()
    run.turn("x:launch 3 gamma 1", "Launched for gamma")
    time.sleep(8)  # its agent ends: plaude's own hook then has a line on the open thread
    run.open_chat(1, "alpha")
    run.turn("x:say reminded", "Said: reminded")
    run.check("plaude's own hook had a line", "empty queue" in json.dumps(box.api.bodies[-3:]))
    run.main_chat()
    run.turn("x:say later", "Said: later")
    run.open_chat(1, "alpha")
    for word in ("named", "withhook", "pictured", "planned", "reminded"):
        run.sees(word + " is still in its chat", "x:say " + word, "Said: " + word, "!Said: later")
    run.sees("so is a queued one", "x:say waited")
    run.click("beta")
    run.sees("each in its own chat alone", "x:say other", "Said: other", "!x:say named", "!x:say reminded")


def waiting(run):
    """A waiting thread's chat ends with its question, with rows of its own or none."""
    ask = "which of the two files should be kept " * 4 + "lastword"
    fake_api.REPLIES["wait"] = lambda a: [[fake_api.tool(
        "Bash", command='plaude-thread 3 gamma --wait; plaude-thread 1 alpha --wait "{}"'.format(a),
        description="Ask")], [fake_api.text("I asked you.")]]
    start(run)
    run.turn("x:wait " + ask, "I asked you.")
    run.sees("the main chat has no such line", "I asked you.", "!Waiting for you")
    run.open_chat(1, "alpha")
    run.sees("the question under the reply that asked, wrapped", "I asked you.", "? Waiting for you: which",
             "lastword")
    # the band is cut at half the height; the question, a row of the chat, is not
    for width, height in ((80, 16), (50, 20)):
        run.box.tmux(sandbox.OUTER, "resize-window", "-t", "t", "-x", str(width), "-y", str(height))
        time.sleep(1.5)  # redrawn
        screen = run.box.screen()
        run.check("the question's end on a {}x{} terminal".format(width, height),
                  len(screen.rstrip("\n").split("\n")) <= height
                  and "lastword" in screen.rpartition("I asked you.")[2])
    run.box.tmux(sandbox.OUTER, "resize-window", "-t", "t", "-x", "120", "-y", "40")
    time.sleep(1.5)
    run.sees("and on the large one again", "? Waiting for you: which", "lastword")
    run.click("gamma")
    run.sees("a chat with no rows, no reason given", "? Waiting for you", "!Waiting for you:",
             "!I asked you.")
    run.open_chat(1, "alpha")
    run.turn("x:thread 1 alpha", "Main reply for alpha")
    run.sees("gone once it no longer waits", "Main reply for alpha", "!Waiting for you")


def broken(run):
    """The mod does not load: claude starts and works, and a click does no harm."""
    root = os.path.join(tempfile.mkdtemp(prefix="pl-"), "plaude")
    shutil.copytree(sandbox.ROOT, root, ignore=shutil.ignore_patterns(".git", "__pycache__", "types"))
    with open(os.path.join(root, "mods", "thread-chat", "hooks", "register.tsx"), "w") as handle:
        handle.write("export const register = (((\n")
    try:
        start(run, mod=False, root=root)
        run.turn("x:thread 1 alpha", "Main reply for alpha")
        run.box.type("a draft")
        run.click("alpha")
        time.sleep(1)
        run.sees("a click does nothing", "Main reply for alpha", "a draft")
        run.box.keys("C-u")
        run.turn("x:say still here", "Said: still here")
        run.click("demo")
        run.sees("the head still mutes", "\u2801alpha")
    finally:
        shutil.rmtree(os.path.dirname(root), ignore_errors=True)


def main(argv):
    sys.path.insert(0, sandbox.ROOT)
    run, keep = Run(), "--keep" in argv
    names = [a for a in argv if not a.startswith("-")]
    try:
        start(run)
        parts = (clicks, typing, band, dialogs, tree, restart, resume)
        for part in parts:
            if not names or part.__name__ in names or part is clicks:
                part(run)
        with open(run.box.debug, errors="replace") as handle:
            bad = [line.strip()[:300] for line in handle if "thread-chat" in line and re.search(
                r"hook (failed|skipped)|model( failed)?:|threw", line)]
        run.check("no error of the mod in the debug log", not bad, "; ".join(bad[:3]))
        run.box.close(keep)
        for part in (commands, same_words, attachments, waiting, override, broken):
            if not names or part.__name__ in names:
                part(run)
                run.box.close(keep)
    except BaseException:
        run.box.close(keep)
        raise
    print("{} checks, {} failed{}".format(run.count, run.failed, "; kept " + run.box.dir if keep else ""))
    return 1 if run.failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

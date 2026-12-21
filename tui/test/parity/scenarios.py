"""What driver.py can capture. Each is (rows, function of a driver.Screen); capture
names are the audit's (/home/amir/temp/tuiparity-2.1.354/cap), so --ref can compare them."""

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


SCENARIOS = {"start": (35, start), "edit-perm": (45, edit_perm), "workflow": (35, workflow), "ask": (45, ask)}

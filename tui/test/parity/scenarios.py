"""What driver.py can capture. Each is (rows, function of a driver.Screen); capture
names are the audit's (/home/amir/temp/tuiparity-2.1.354/cap), so --ref can compare them."""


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


SCENARIOS = {"start": (35, start), "edit-perm": (45, edit_perm)}

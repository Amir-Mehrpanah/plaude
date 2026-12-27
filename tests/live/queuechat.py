#!/usr/bin/env python3
"""A queued task becomes ready while the session is idle, in the installed `claude`:
python3 tests/live/queuechat.py

About a minute; needs tmux and claude, no credential and no network (sandbox.py, fake_api.py).
A workflow on thread 5 ends with nobody typing; the request Claude Code then makes must name
thread 2's task, and the turn that ignores it is sent back. Not part of tests/run.sh. Prints
one line per check and exits 1 if one failed."""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import threadchat  # noqa: E402

SECONDS = 12  # the workflow's agent writes this long
READY = "2 write the docs (ready: thread 5, parser, finished)"


def main(argv):
    run, keep = threadchat.Run(), "--keep" in argv
    print(subprocess.run(["claude", "--version"], stdout=subprocess.PIPE,
                         universal_newlines=True).stdout.strip(), flush=True)
    try:
        threadchat.start(run)
        box = run.box

        def sent(*words):
            """The requests so far that hold every word."""
            return [i for i, body in enumerate(list(box.api.bodies))
                    if all(w in json.dumps(body, ensure_ascii=False) for w in words)]

        box.say("x:queue {}".format(SECONDS))
        asks = "Run a dynamic workflow?"
        run.check("claude asks before the workflow", run.wait(
            lambda: asks in box.screen(), 15) is not None)
        time.sleep(1.5)  # a key right after the dialog opens is dropped
        box.keys("Enter")
        run.sees("a workflow runs and a task waits for it", "Queued it.", seconds=20)
        run.check("no request names the task as ready yet", not sent(READY))
        run.check("the session is idle", run.wait(
            lambda: "esc to interrupt" not in box.screen(), 5) is not None)
        took = run.wait(lambda: sent("<task-notification>", "Queued tasks not started", READY),
                        SECONDS + 30)
        run.check("the workflow's end makes a request with the ready notice", took is not None,
                  "" if took is None else "{} ms".format(took))
        run.check("the turn that ignores it is sent back", run.wait(
            lambda: sent("Task(s) not started", READY), 15) is not None)
        for i in sent(READY)[:1]:
            words = json.dumps(box.api.bodies[i], ensure_ascii=False)
            at = words.index("Queued tasks not started")
            print("    " + words[max(0, at - 30):at + 160])
    finally:
        if run.box:
            run.box.close(keep)
    print("{} checks, {} failed{}".format(run.count, run.failed,
                                          "; kept " + run.box.dir if keep else ""))
    return 1 if run.failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

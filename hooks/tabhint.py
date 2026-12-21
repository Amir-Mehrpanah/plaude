#!/usr/bin/env python3
"""UserPromptSubmit hook: the thread tab the user typed on, as a hint for the sort.

The plaude tui publishes its selected tab on its own tmux pane as `@plaude_sel` ("0"
main, "1".."9" thread N; tui/src/plaude.js), and the claude it runs inherits its
TMUX_PANE. When that pane's tab is a thread, this hook hands Claude one line of context:

    [plaude] The user typed this on thread tab N ("<label>"); treat it as a hint for the
    sort step, the sort decides.

The message text itself stays as typed (slash commands, /kw matching, the resume list
and the transcript never see the hint). Nothing outside tmux, on tab 0 or an unset
option, for a slash command, a subagent, a harness-started turn or the autosync planner
run. One tmux call; any error fails open (exit 0, no output).
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

SEL_OPTION = "@plaude_sel"


def selected_tab(pane):
    """The tab the tui on `pane` shows, 1..9, else None (main, unset, no tmux)."""
    if not pane:
        return None
    try:
        out = subprocess.run(["tmux", "display-message", "-p", "-t", pane,
                              "#{%s}" % SEL_OPTION], capture_output=True, text=True,
                             timeout=2, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    value = out.stdout.strip() if out.returncode == 0 else ""
    return int(value) if value in tuple("123456789") else None


def label_of(session, n):
    try:
        import threads
        info = threads.load(session).get("threads", {}).get(str(n)) or {}
        label = " ".join((info.get("label") or "").split())
        return label[:80]
    except Exception:
        return ""


def context(data, env=os.environ):
    if env.get("PLAUDE_AUTOSYNC_CHILD", "").strip() not in ("", "0"):
        return None
    prompt = data.get("prompt")
    if (data.get("agent_id") or data.get("source") or not isinstance(prompt, str)
            or not prompt.strip() or prompt.lstrip().startswith("/")):
        return None
    try:
        import threads
        if threads.harness_text(prompt):
            return None
    except Exception:
        pass
    n = selected_tab(env.get("TMUX_PANE"))
    if n is None:
        return None
    label = label_of(data.get("session_id"), n) if data.get("session_id") else ""
    name = ' ("%s")' % label.replace('"', "'") if label else ""
    return ("[plaude] The user typed this on thread tab {}{}; treat it as a hint for the "
            "sort step, the sort decides.".format(n, name))


def main():
    try:
        data = json.loads(sys.stdin.read() or "{}")
        text = context(data) if isinstance(data, dict) else None
        if text:
            sys.stdout.write(json.dumps({"hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit", "additionalContext": text}}) + "\n")
    except BaseException:  # fail open: never block or disturb a prompt
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

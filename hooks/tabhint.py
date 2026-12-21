#!/usr/bin/env python3
"""UserPromptSubmit hook: the thread tab the user typed a message on, as a hint for the sort.

When the user submits a message on thread tab N, the plaude tui records that tab for that
exact message on its own tmux pane: the pane option `@plaude_tab_<h>` = N, where <h> is
threads.prompt_hash of the text it sends (tui/src/route.js promptHash is the same
function). The claude it runs inherits its TMUX_PANE. This hook hashes the incoming
prompt the same way, reads that option and unsets it, in one tmux call, and when it holds
a thread tab hands Claude one line of context:

    [plaude] The user typed this on thread tab N ("<label>"); treat it as a hint for the
    sort step, the sort decides.

The tab is the one the message was typed on, not the one shown when Claude Code starts
the turn (the tui queues sends while busy; the user may switch tabs meanwhile). No
per-message option, no hint: there is no fallback to the tab now shown, so a plain claude
later run in a pane a crashed tui left behind gets none. The message text itself stays as
typed. Nothing outside tmux, for a slash command, a subagent, a harness-started turn or
the autosync planner run. Any error fails open (exit 0, no output).
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

TAB_OPTION = "@plaude_tab_"  # + the prompt hash; tui/src/plaude.js TAB_OPTION


def typed_tab(pane, text_hash):
    """The tab, 1..9, the tui on `pane` recorded for the message hashing to `text_hash`,
    else None (none recorded, main, no tmux). The record is unset in the same call."""
    if not pane or not text_hash:
        return None
    option = TAB_OPTION + text_hash
    try:
        out = subprocess.run(["tmux", "display-message", "-p", "-t", pane, "#{%s}" % option,
                              ";", "set-option", "-p", "-u", "-t", pane, option],
                             capture_output=True, text=True, timeout=2,
                             stdin=subprocess.DEVNULL)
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
        text_hash = threads.prompt_hash(prompt)
    except Exception:
        return None
    n = typed_tab(env.get("TMUX_PANE"), text_hash)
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

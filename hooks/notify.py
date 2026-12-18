#!/usr/bin/env python3
"""Stop / Notification hook: a desktop notification when Claude is done or needs you.

Stop: "<project> . done" (skipped when the turn took less than PLAUDE_NOTIFY_MIN_SECONDS,
default 20, measured from the last real user message in the transcript; 0 notifies
every time; an unreadable transcript notifies). Notification: a critical
"<project> . needs you" carrying the message.
Muted while the file <config dir>/plaude-muted exists (`plaude-mute` toggles it;
CLAUDE_CONFIG_DIR honoured, default ~/.claude).
notify-send, else osascript on macOS, else nothing. Always exits 0, silently.
"""
import datetime
import json
import os
import shutil
import subprocess
import sys

DOT = "\u00b7"


def flag_path():
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return os.path.join(home, "plaude-muted")


def turn_seconds(path):
    """Seconds since the last user prompt in the transcript, or None."""
    with open(path, "rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        handle.seek(max(0, size - 4000000))
        lines = handle.read().decode("utf-8", "replace").splitlines()
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("type") != "user" or entry.get("isSidechain"):
            continue
        content = (entry.get("message") or {}).get("content")
        if isinstance(content, list):
            if any(isinstance(p, dict) and p.get("type") == "tool_result" for p in content):
                continue
        stamp = entry.get("timestamp")
        if not stamp:
            return None
        then = datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        return (datetime.datetime.now(datetime.timezone.utc) - then).total_seconds()
    return None


def send(title, body, critical):
    if shutil.which("notify-send"):
        cmd = ["notify-send"] + (["-u", "critical"] if critical else []) + ["-a", "Claude Code", title, body]
    elif sys.platform == "darwin" and shutil.which("osascript"):
        esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
        cmd = ["osascript", "-e", 'display notification "{}" with title "{}"'.format(esc(body), esc(title))]
    else:
        return
    subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=10)


def main():
    if os.path.exists(flag_path()):
        return
    data = json.load(sys.stdin)
    project = os.path.basename((data.get("cwd") or os.getcwd()).rstrip("/")) or "claude"
    event = data.get("hook_event_name")
    if event == "Stop":
        try:
            minimum = float(os.environ.get("PLAUDE_NOTIFY_MIN_SECONDS", "20"))
        except ValueError:
            minimum = 20.0
        if minimum > 0 and data.get("transcript_path"):
            try:
                took = turn_seconds(data["transcript_path"])
            except Exception:
                took = None
            if took is not None and took < minimum:
                return
        send("{} {} done".format(project, DOT), "Waiting for you", False)
    elif event == "Notification":
        send("{} {} needs you".format(project, DOT), data.get("message") or "", True)


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        pass
    sys.exit(0)

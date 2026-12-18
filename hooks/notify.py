#!/usr/bin/env python3
"""Stop / Notification hook: a desktop notification when Claude is done or needs you.

Stop: "<project> . done" (skipped when the turn took less than PLAUDE_NOTIFY_MIN_SECONDS,
default 20, measured from the last real user message in the transcript; 0 notifies
every time; an unreadable transcript notifies). Notification: a critical
"<project> . needs you" carrying the message.
Muted while the file <config dir>/plaude-muted exists (`plaude-mute` toggles it;
CLAUDE_CONFIG_DIR honoured, default ~/.claude).
notify-send, else osascript on macOS, else nothing. Always exits 0, silently.

Sound: Stop plays "complete", Notification plays "dialog-warning" (freedesktop sound
theme). Player chain: canberra-gtk-play -i <id> (follows the desktop theme and volume),
pw-play <file>, paplay <file>, afplay Glass.aiff on macOS, else silent. The player is
started detached and never waited for. notify-send also gets -h string:sound-name:<id>;
GNOME Shell ignores it, so the explicit player stays the primary source of sound (a
daemon that honoured the hint would double it; none of the common ones do).
PLAUDE_NOTIFY_SOUND=0 disables only the sound; the mute flag silences both.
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


SOUND_DIR = "/usr/share/sounds/freedesktop/stereo"


def play(sound):
    """Start a sound player detached; never waits, never raises."""
    if os.environ.get("PLAUDE_NOTIFY_SOUND", "1").strip() == "0":
        return
    path = os.path.join(SOUND_DIR, sound + ".oga")
    for cmd in (["canberra-gtk-play", "-i", sound], ["pw-play", path], ["paplay", path]):
        if shutil.which(cmd[0]):
            break
    else:
        if sys.platform == "darwin" and shutil.which("afplay"):
            cmd = ["afplay", "/System/Library/Sounds/Glass.aiff"]
        else:
            return
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def send(title, body, critical, sound):
    play(sound)
    if shutil.which("notify-send"):
        cmd = (["notify-send"] + (["-u", "critical"] if critical else [])
               + ["-h", "string:sound-name:" + sound, "-a", "Claude Code", title, body])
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
        send("{} {} done".format(project, DOT), "Waiting for you", False, "complete")
    elif event == "Notification":
        send("{} {} needs you".format(project, DOT), data.get("message") or "", True, "dialog-warning")


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        pass
    sys.exit(0)

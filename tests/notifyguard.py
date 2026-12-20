"""Suite-wide guard: no test may reach the real desktop notifier or sound player.

Every test module imports this first (``import notifyguard``), so the guard holds under
``sh tests/run.sh``, ``python3 -m unittest discover -s tests`` and a single module run from
tests/.  On first import it

1. prepends a temp dir of stub notify-send, canberra-gtk-play, pw-play, paplay, afplay and
   osascript to PATH; each stub only appends its argv to the file in PLAUDE_TEST_NOTIFY_LOG;
2. sets PLAUDE_NOTIFY_SOUND=0;
3. points TMUX_TMPDIR at a temp dir and drops TMUX, so `plaude-mute` (which sets
   @plaude_mute on every plaude tmux server it finds) and any test tmux server see only
   the suite's own sockets, never the user's running plaude servers.

Both go into os.environ, so every subprocess that inherits or copies the environment gets
them.  Tests that need their own stubs (test_notify) still override PATH themselves.
"""

import atexit
import os
import shutil
import tempfile

import hermetic  # noqa: F401  (temp HOME/CLAUDE_CONFIG_DIR, no PLANS_DIR, git identity)

STUBS = ("notify-send", "canberra-gtk-play", "pw-play", "paplay", "afplay", "osascript")

if "PLAUDE_TEST_NOTIFY_GUARD" not in os.environ:
    BIN = tempfile.mkdtemp(prefix="plaude-notifyguard-")
    LOG = os.path.join(BIN, "calls.log")
    for _name in STUBS:
        _path = os.path.join(BIN, _name)
        with open(_path, "w", encoding="utf-8") as _handle:
            _handle.write('#!/bin/sh\necho "$(basename "$0") $*" >> "${PLAUDE_TEST_NOTIFY_LOG:-/dev/null}" '
                          '2>/dev/null\nexit 0\n')
        os.chmod(_path, 0o755)
    atexit.register(shutil.rmtree, BIN, True)
    os.environ["PLAUDE_TEST_NOTIFY_GUARD"] = BIN
    os.environ["PLAUDE_TEST_NOTIFY_LOG"] = LOG
    os.environ["PATH"] = BIN + os.pathsep + os.environ.get("PATH", os.defpath)
else:
    BIN = os.environ["PLAUDE_TEST_NOTIFY_GUARD"]
    LOG = os.environ["PLAUDE_TEST_NOTIFY_LOG"]
os.environ["PLAUDE_NOTIFY_SOUND"] = "0"
if "PLAUDE_TEST_TMUX_TMPDIR" not in os.environ:
    _TMUXDIR = tempfile.mkdtemp(prefix="plaude-tmuxguard-")
    atexit.register(shutil.rmtree, _TMUXDIR, True)
    os.environ["PLAUDE_TEST_TMUX_TMPDIR"] = _TMUXDIR
os.environ["TMUX_TMPDIR"] = os.environ["PLAUDE_TEST_TMUX_TMPDIR"]
os.environ.pop("TMUX", None)

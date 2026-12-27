"""Suite-wide environment: the same result inside a fenced Claude session as outside it,
and never a touch of the real ~/.claude.

Imported first by every test module (through ``notifyguard``), so it holds under
``sh tests/run.sh``, ``python3 -m unittest discover -s tests`` and a single module run.
On first import it puts into os.environ, which every subprocess inherits or copies:

- HOME and CLAUDE_CONFIG_DIR: fresh temp dirs, so no code path falls back to the real
  ~/.claude, and the test trees sit outside the real plans root, which is all an
  ancestor session's PLANS_DIR fence binds (plantree.ancestor_walls);
- no PLANS_DIR: a fenced session's own fence is not handed to the code under test;
- PLAUDE_TOOLS: this checkout, so the CLIs and shims resolve to the code under test;
- a git identity in $HOME/.gitconfig (not GIT_CONFIG_GLOBAL: many tests strip GIT_*
  from the environment they hand to git), so commits work on a machine without one;
- PLAUDE_INSTALL_NO_DOCTOR=1: install.sh skips its closing `plans doctor`;
- TMUX_TMPDIR: a temp dir, and no TMUX: `plaude-mute sync` (run by the notify hook and
  plaude-thread on every thread change) sets @plaude_mute on every plaude tmux server in
  tmux's socket dir and on the one $TMUX names, and any test tmux server lands there too,
  so tests see only the suite's own sockets, never the user's running servers;
- TMPDIR: a temp dir, so per-user state hooks keep under ${TMPDIR:-/tmp} (the agent
  time limit's first-seen stamps) is the suite's own, never a stale real entry;
- PLAUDE_SESSION_PID: the suite's own process, so every thread record a test saves
  names a running session (hooks/threads.py session_process) whether or not the suite
  runs under Claude Code: the band shows it; a test of an ended session names another pid;
- this checkout's own plaude commands first on PATH, never the installed ones, which may
  be missing or older; plaude-mute is a decoy;
- stub aplay first on PATH (notifyguard stubs the other players and notify-send).
"""

import atexit
import os
import shutil
import tempfile

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

if "PLAUDE_TEST_HERMETIC" not in os.environ:
    _BASE = os.path.realpath(tempfile.mkdtemp(prefix="plaude-hermetic-"))
    atexit.register(shutil.rmtree, _BASE, True)
    _HOME = os.path.join(_BASE, "home")
    _CONFIG = os.path.join(_HOME, ".claude")
    _BIN = os.path.join(_BASE, "bin")
    for _dir in (_CONFIG, _BIN):
        os.makedirs(_dir)
    with open(os.path.join(_HOME, ".gitconfig"), "w", encoding="utf-8") as _handle:
        _handle.write("[user]\n\tname = plaude test\n\temail = test@example.invalid\n"
                      "[init]\n\tdefaultBranch = main\n")
    for _name in ("aplay",):
        _path = os.path.join(_BIN, _name)
        with open(_path, "w", encoding="utf-8") as _handle:
            _handle.write('#!/bin/sh\necho "$(basename "$0") $*" >> "${PLAUDE_TEST_NOTIFY_LOG:-/dev/null}" '
                          '2>/dev/null\nexit 0\n')
        os.chmod(_path, 0o755)
    # As install.sh links them.
    for _name, _file in (("plaude", "plaude-shim"), ("plans", "plaude-shim"),
                         ("plaude-land", "plaude-land"), ("plaude-ff", "plaude-ff"),
                         ("plaude-thread", "plaude-thread")):
        os.symlink(os.path.join(TOOLS, "bin", _file), os.path.join(_BIN, _name))
    # A decoy plaude-mute ahead of any installed copy (~/.local/bin): plaude must call
    # its own bin/plaude-mute by path, so a call that reaches PATH is a bug -- logged,
    # never an older version redrawing a test server's band.
    _path = os.path.join(_BIN, "plaude-mute")
    with open(_path, "w", encoding="utf-8") as _handle:
        _handle.write('#!/bin/sh\necho "plaude-mute(PATH) $*" >> "${PLAUDE_TEST_NOTIFY_LOG:-/dev/null}" '
                      '2>/dev/null\nexit 0\n')
    os.chmod(_path, 0o755)
    os.environ["PLAUDE_TEST_PATH_MUTE"] = _path
    _TMUXDIR = os.path.join(_BASE, "tmux")
    os.makedirs(_TMUXDIR)
    os.environ["PLAUDE_TEST_TMUX_TMPDIR"] = _TMUXDIR
    _TMP = os.path.join(_BASE, "tmp")
    os.makedirs(_TMP)
    os.environ["TMPDIR"] = _TMP
    os.environ["PLAUDE_TEST_HERMETIC"] = _BASE
    os.environ["PLAUDE_SESSION_PID"] = str(os.getpid())
    os.environ["HOME"] = _HOME
    os.environ["CLAUDE_CONFIG_DIR"] = _CONFIG
    os.environ["PATH"] = _BIN + os.pathsep + os.environ.get("PATH", os.defpath)
os.environ.pop("PLANS_DIR", None)
os.environ.pop("XDG_CONFIG_HOME", None)
os.environ["PLAUDE_TOOLS"] = TOOLS
os.environ["PLAUDE_INSTALL_NO_DOCTOR"] = "1"
os.environ["TMUX_TMPDIR"] = os.environ["PLAUDE_TEST_TMUX_TMPDIR"]
os.environ.pop("TMUX", None)

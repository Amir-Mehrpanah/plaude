"""Which tmux plaude runs: $PLAUDE_TMUX, else the one install.sh's wrapper names, else, with
no wrapper, the `tmux` on $PATH. fp_tmux in bin/plaude-findpython is the same rule in sh."""
import functools
import os
import shutil

WRAPPER = "~/.local/bin/plaude-tmux"


@functools.lru_cache()
def _saved(wrapper):
    """(the tmux a wrapper of install.sh's execs, the one chosen before it), "" for none.
    Read once: a plaude already running keeps its tmux, as its server does."""
    now = before = ""
    try:
        with open(wrapper, encoding="utf-8", errors="surrogateescape") as handle:
            for line in handle.read().splitlines():
                if line.startswith("# previous: "):
                    before = line[len("# previous: "):]
                elif line.startswith("exec '") and line.endswith("' \"$@\""):
                    now = line[len("exec '"):-len("' \"$@\"")].replace("'\\''", "'")
    except OSError:
        pass
    return now, before


def binary():
    """The tmux to run: a path, or a bare name that is looked up on $PATH."""
    named = os.environ.get("PLAUDE_TMUX")
    if named:
        return named
    wrapper = os.path.expanduser(WRAPPER)
    if os.path.lexists(wrapper):
        return _saved(wrapper)[0] or wrapper
    return "tmux"


def previous():
    """The tmux chosen before the present one, "" when there was none."""
    wrapper = os.path.expanduser(WRAPPER)
    return _saved(wrapper)[1] if os.path.lexists(wrapper) else ""


def found():
    """binary() as an absolute path, or None when it is not there."""
    path = shutil.which(binary())
    return os.path.abspath(path) if path else None


def gone():
    """What to say when a chosen tmux is not there; "" when it is, or none was chosen."""
    if found() or binary() == "tmux":
        return ""
    return "plaude: its tmux is gone: {}. Run plaude's install.sh again.".format(binary())

"""The data side of plaude's events pane: reads, returns plain rows, draws nothing.

No `curses` import: the pane's readings and rendering rules are testable without a
terminal, and `plantui` maps a row's style name to a curses attribute.

A row is `(text, style_name)`, `style_name` one of STYLES. Every state a row shows
names its source, and the sources here are:

  * `planwatch.kinds`  -- which KIND wakes and which is quiet (the tree's `watch:`
    declarations plus the built-ins); events are coloured and counted by the KIND
    field alone, never by a pattern over the detail text;
  * the events file    -- the lines, through `planwatch.line_kind`;
  * `watch.json`       -- the last gate verdict per event (labelled `(watch.json)`);
  * the watch lock     -- whether a watch runs and its pid (`planwatch.lock_held`).

The module only reads. It never starts the watch; `planwatch.ensure` is the pane's
one allowed write and is called by `plantui`, once per opening.
"""

import calendar
import os
import time
import unicodedata

import planwatch

STYLES = ("wake", "quiet", "bad", "dim", "running", "done", "failed", "inferred")

SHRANK = "events file shrank -- re-read from the start"

# Copied from plantui.text_width / fit_width, because importing plantui imports
# curses. The rule must stay the same as theirs: a wide glyph is two columns and
# is dropped rather than half-drawn.
WIDE_EAW = ("W", "F")


def fit_width(text, columns):
    """`text` cut to whole glyphs fitting `columns` terminal columns."""
    kept, used = [], 0
    for ch in text:
        step = 2 if unicodedata.east_asian_width(ch) in WIDE_EAW else 1
        if used + step > columns:
            break
        kept.append(ch)
        used += step
    return "".join(kept)


class EventReader(object):
    """Incremental reader of the append-only events file, by byte offset.

    `read_new()` returns `[(lineno, line)]` for the newline-terminated lines
    appended since the last call; a half-written tail is held back until its
    newline arrives (the rule `plans wait` uses). Line numbers count as read, from
    1, so they are the addresses `plans wait --after` takes."""

    def __init__(self, path):
        self.path = path
        self.offset = 0
        self.count = 0
        self.notices = []

    def read_new(self):
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return []
        if size < self.offset:
            # The file is append-only, so this should never happen; say so.
            self.notices.append((SHRANK, "bad"))
            self.offset = 0
            self.count = 0
        if size == self.offset:
            return []
        try:
            with open(self.path, "rb") as handle:
                handle.seek(self.offset)
                data = handle.read(size - self.offset)
        except IOError:
            return []
        end = data.rfind(b"\n") + 1
        out = []
        for raw in data[:end].split(b"\n")[:-1]:
            self.count += 1
            out.append((self.count, raw.decode("utf-8", "replace")))
        self.offset += end
        return out

    def take_notices(self):
        """Rows for what the reader noticed about the file itself, once each."""
        notices, self.notices = self.notices, []
        return notices


def parse_line(line):
    """`(when, kind, detail)`: the line's fields. The KIND comes from
    `planwatch.line_kind`; `kind` is "" when the line has none."""
    fields = line.split(" ", 2)
    kind = planwatch.line_kind(line)
    detail = fields[2] if len(fields) > 2 else ""
    return fields[0], kind, detail


def local_clock(when):
    """`HH:MM:SS` local time of a `<UTC ISO>` stamp, or the stamp as given when it
    does not parse (a bad stamp is shown, not hidden)."""
    try:
        return time.strftime("%H:%M:%S", time.localtime(
            calendar.timegm(time.strptime(when, "%Y-%m-%dT%H:%M:%SZ"))))
    except ValueError:
        return when


def event_style(kind, kinds):
    """`(style_name, suffix)` from the KIND field only: `bad` for a malformed
    kind, `wake` / `quiet` from `kinds`, `quiet` plus `(undeclared)` for a
    well-formed kind the table does not know."""
    if not planwatch.KIND.match(kind):
        return "bad", " (malformed kind)"
    if kind not in kinds:
        return "quiet", " (undeclared)"
    return ("wake" if kinds[kind] else "quiet"), ""


def event_rows(lines, kinds, width):
    """One row per `(lineno, line)`: `<lineno> <local HH:MM:SS> KIND detail`, cut
    to `width` columns; the style comes from the KIND field via `kinds`."""
    rows = []
    for lineno, line in lines:
        when, kind, detail = parse_line(line)
        style, suffix = event_style(kind, kinds)
        if style == "bad" and not kind:
            text = "{} {}".format(lineno, line)
        else:
            text = "{} {} {} {}".format(lineno, local_clock(when), kind, detail)
        rows.append((fit_width(text.rstrip(" ") + suffix, width), style))
    return rows


def last_gate_reasons(lines, event):
    """The reasons of the newest `GATE_CHANGE <event> <verdict> <reasons>` line in
    `lines`, found by its KIND field and its first detail word; "" if none."""
    for _lineno, line in reversed(list(lines)):
        _when, kind, detail = parse_line(line)
        if kind != "GATE_CHANGE":
            continue
        words = detail.split(" ", 2)
        if words[0] == event:
            return words[2] if len(words) > 2 else ""
    return ""


def watch_header(plans_dir, project, count=None, lines=()):
    """The pane's top line: `watch <pid> -- line <n>` or `no watch running -- line
    <n>` (source: the lock file and the events file), then each event's last gate
    verdict, `gate <event> <verdict> (watch.json)`. watch.json holds verdicts only,
    so a NO-GO's reasons come from the newest GATE_CHANGE line in `lines` and are
    labelled `(event)`. `count` is the reader's line count; counted off the file
    when not given."""
    if count is None:
        try:
            with open(planwatch.events_path(plans_dir, project), "rb") as handle:
                count = planwatch.count_lines(handle.read())
        except IOError:
            count = 0
    lock = planwatch.state_path(plans_dir, project, planwatch.LOCK_FILE)
    if planwatch.lock_held(lock):
        pid = planwatch.lock_pid(lock, patience=0.0)
        head = "watch {}".format(pid if pid is not None else "?")
    else:
        head = "no watch running"
    parts = ["{} -- line {} (lock)".format(head, count)]
    state = planwatch.read_state(planwatch.state_path(plans_dir, project,
                                                      planwatch.STATE_FILE))
    gates = state.get("gates")
    for event in sorted(gates) if isinstance(gates, dict) else ():
        part = "gate {} {} (watch.json)".format(event, gates[event])
        reasons = last_gate_reasons(lines, event) if gates[event] == "NO-GO" else ""
        if reasons:
            part += " {} (event)".format(reasons)
        parts.append(part)
    return "  |  ".join(parts)


# ---------------------------------------------------------------------------
# The pane as a view: what `plantui` keeps between passes of its loop.

# The newest lines kept in memory; older ones are dropped from the front, and the
# line numbers of the rest are unchanged.
MAX_LINES = 5000


class Stream(object):
    """One project's events as read so far: the reader plus the items it produced.

    An item is `(lineno, line)` for an event, or `(None, text)` for a notice about
    the file itself (shown `bad`). `poll()` is what the loop calls every pass,
    whatever the view, so the stream is current the moment the pane opens."""

    def __init__(self, plans_dir, project):
        self.project = project
        self.plans_dir = plans_dir
        self.reader = EventReader(planwatch.events_path(plans_dir, project))
        self.items = []
        self.version = 0
        self._cache = None

    def poll(self):
        """Read what was appended; returns the number of new items."""
        new = self.reader.read_new()
        notices = self.reader.take_notices()
        added = [(None, text) for text, _style in notices] + new
        if added:
            self.items.extend(added)
            del self.items[:-MAX_LINES]
            self.version += 1
        return len(added)

    def count(self):
        """How many display rows there are: one per item."""
        return len(self.items)

    def lines(self):
        return [item for item in self.items if item[0] is not None]

    def rows(self, kinds, width):
        """The display rows, one per item, cached until the items, `width` or
        `kinds` change."""
        key = (self.version, width, tuple(sorted(kinds.items())))
        if self._cache is not None and self._cache[0] == key:
            return self._cache[1]
        rows, run = [], []
        for item in self.items + [(None, None)]:
            if item[0] is not None:
                run.append(item)
                continue
            rows.extend(event_rows(run, kinds, width))
            run = []
            if item[1] is not None:
                rows.append((fit_width(item[1], width), "bad"))
        self._cache = (key, rows)
        return rows


class PaneView(object):
    """The events pane's cursor and window over a `Stream`. No curses.

    Opening it calls `ensure(plans_dir, project)` -- `planwatch.ensure` -- exactly
    once, here and nowhere else; `message` is its status line (or why it failed).
    The cursor follows new lines only while it sits on the last row."""

    def __init__(self, stream, ensure=planwatch.ensure):
        self.stream = stream
        self.top = 0
        self.cursor = None
        try:
            self.message = ensure(stream.plans_dir, stream.project)
        except (OSError, IOError, ValueError) as problem:
            self.message = "watch not started -- {}".format(problem)

    def rows(self, kinds, width):
        return self.stream.rows(kinds, width)

    def settle(self, count, was_last):
        """Keep the cursor valid; a cursor that was on the last row (or none yet)
        stays on the last row as it grows."""
        if count == 0:
            self.cursor = None
        elif self.cursor is None or was_last:
            self.cursor = count - 1
        else:
            self.cursor = min(self.cursor, count - 1)

    def on_last(self, count):
        return self.cursor is None or self.cursor >= count - 1

    def step(self, count, delta):
        """One row along, wrapping like the tree's `move_selection`; `delta` of
        `"home"` / `"end"` jump."""
        if not count:
            return
        if delta == "home":
            self.cursor = 0
        elif delta == "end":
            self.cursor = count - 1
        else:
            self.cursor = ((self.cursor if self.cursor is not None else count - 1)
                           + delta) % count

    def window(self, count, room):
        """`top` for `room` visible event rows, keeping the cursor in view."""
        cursor = self.cursor if self.cursor is not None else 0
        self.top = max(0, min(self.top, cursor), cursor - room + 1)
        self.top = min(self.top, max(count - room, 0))
        return self.top

    def row_at(self, count, room, y):
        """The row a click on screen line `y` landed on, or None: line 0 is the
        header, the event rows start at line 1, `room` of them."""
        index = self.top + y - 1
        return index if 1 <= y <= room and 0 <= index < count else None


def unseen_wakes(lines, kinds, mark):
    """How many `(lineno, line)` after line number `mark` are wake lines, by the
    KIND field through `kinds` alone; quiet, undeclared and malformed ones are not
    counted."""
    return sum(1 for lineno, line in lines if lineno > mark
               and event_style(parse_line(line)[1], kinds)[0] == "wake")


def last_lineno(lines):
    """The newest line number in `lines`, 0 when there are none."""
    return lines[-1][0] if lines else 0


def pane_hint():
    return "↑↓ move  home/end jump  wheel  click select  drag copy  r reload  w ← esc back  ? keys"

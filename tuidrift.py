#!/usr/bin/env python3
"""The tui's daily drift check against Claude Code.

`tui/` imitates Claude Code's interface as of one version, recorded as data in
tui/baseline.json ("claudeCode", "agentSdk"). Once a day, started from the SessionStart
hook (planbrief.main -> kick()), a detached background process compares that baseline
with what is installed and published:

- `claude --version` (the engine the tui drives, and the interface it imitates);
- `npm view @anthropic-ai/claude-code version` and `... claude-agent-sdk version`;
- the installed SDK's package.json "version" and "claudeCodeVersion" (tui/node_modules).

On a difference it pulls the Claude Code changelog sections between the baseline and the
newest version seen and flags the UI-relevant lines (UI_WORDS); when the installed
`claude` itself moved it also reruns the capture harness (tui/test/e2e.sh, OUT=a temp
dir) and diffs the fresh real-*.txt against tui/docs/captures/real-*.txt. The result goes
to <claude dir>/plaude-tuidrift/report.json, a desktop pop-up (drift only) and a
`plans doctor` line (doctor_finding()). It never modifies the tui: the user decides the
update, then the baseline is bumped.

Never blocks or fails a session: kick() only checks a stamp file and forks; every
command and fetch has a short timeout; an unreachable npm registry or changelog is
recorded as "unreachable", not an error. Off in a sandbox (a test's temp HOME, see
hooks/threadsound.sandboxed) and with PLAUDE_TUIDRIFT=0.

    python3 tuidrift.py check [--no-captures] [--no-notify]   run now (ignores the stamp)
    python3 tuidrift.py status                                 the last report, one line
"""

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(TOOLS, "hooks"))

DAY = 24 * 3600
CMD_TIMEOUT = 8
FETCH_TIMEOUT = 10
CAPTURE_TIMEOUT = 300
CHANGELOG_URL = "https://raw.githubusercontent.com/anthropics/claude-code/main/CHANGELOG.md"
UI_WORDS = ("footer", "agent", "keybinding", "shortcut", "/model", "/config", "status line",
            "statusline", "transcript", "prompt input", "spinner", "tui", "fullscreen",
            "scroll", "mode indicator", "theme", "render")

# what each observed version is compared with: (key in gather(), label, baseline key)
CHECKS = (
    ("claude", "installed claude", "claudeCode"),
    ("npm_claude_code", "npm @anthropic-ai/claude-code", "claudeCode"),
    ("npm_agent_sdk", "npm @anthropic-ai/claude-agent-sdk", "agentSdk"),
    ("sdk_installed", "installed agent SDK", "agentSdk"),
    ("sdk_claude_code", "installed SDK's claudeCodeVersion", "claudeCode"),
)


def claude_dir():
    return os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")


def state_dir():
    return os.path.join(claude_dir(), "plaude-tuidrift")


def state(name):
    return os.path.join(state_dir(), name)


# --- the once-a-day gate (as plansync.stamp_fetch / last_fetch) ---------------------------

def stamp(now=None):
    os.makedirs(state_dir(), exist_ok=True)
    with open(state("last-check"), "w") as handle:
        handle.write(str(time.time() if now is None else now))


def last_check():
    try:
        with open(state("last-check")) as handle:
            return float(handle.read().strip() or 0)
    except (OSError, ValueError):
        return None


def due(now=None):
    now = time.time() if now is None else now
    last = last_check()
    if last is None:
        return True
    return last > now or now - last >= DAY  # a stamp from the future (clock moved) is stale


def disabled():
    """Why kick() does nothing here, else None."""
    if os.environ.get("PLAUDE_TUIDRIFT", "").strip() == "0":
        return "PLAUDE_TUIDRIFT=0"
    try:
        import threadsound
        why = threadsound.sandboxed()
    except Exception:
        why = None
    if why and os.environ.get("PLAUDE_TUIDRIFT_SANDBOX_OK") != "1":
        return "sandbox: " + why
    return None


def kick(now=None, argv=None):
    """SessionStart: start the check in the background if a day has passed. Returns
    whether it started one. Never raises, never waits."""
    try:
        if disabled() or not due(now):
            return False
        stamp(now)  # before the fork: concurrent session starts start one check
        subprocess.Popen(argv or [sys.executable, os.path.abspath(__file__), "check"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        return True
    except Exception:
        return False


# --- versions ------------------------------------------------------------------------------

def parse_version(text):
    """(major, minor, patch) from the first x.y.z in text, else None."""
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(n) for n in match.groups()) if match else None


def show(version):
    return ".".join(str(n) for n in version) if version else "?"


def baseline(tools=TOOLS):
    with open(os.path.join(tools, "tui", "baseline.json"), encoding="utf-8") as handle:
        data = json.load(handle)
    return {key: data[key] for key in ("claudeCode", "agentSdk")}


def run(argv, timeout=CMD_TIMEOUT):
    """A command's stdout, or None if it could not run, failed or timed out."""
    try:
        done = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, universal_newlines=True,
                              timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def gather(tools=TOOLS, timeout=CMD_TIMEOUT, runner=run):
    """Every version the check compares; None where it could not be learned."""
    found = {
        "claude": runner(["claude", "--version"], timeout),
        "npm_claude_code": runner(["npm", "view", "@anthropic-ai/claude-code", "version"],
                                  timeout),
        "npm_agent_sdk": runner(["npm", "view", "@anthropic-ai/claude-agent-sdk", "version"],
                                timeout),
        "sdk_installed": None, "sdk_claude_code": None,
    }
    path = os.path.join(tools, "tui", "node_modules", "@anthropic-ai", "claude-agent-sdk",
                        "package.json")
    with contextlib.suppress(OSError, ValueError):
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        found["sdk_installed"] = data.get("version")
        found["sdk_claude_code"] = data.get("claudeCodeVersion")
    return {key: show(parse_version(value)) if parse_version(value) else None
            for key, value in found.items()}


def compare(base, found):
    """The differences from the baseline: [{"what", "found", "baseline", "direction"}].
    A version that could not be learned is no difference (offline is not drift)."""
    drift = []
    for key, label, base_key in CHECKS:
        have, want = parse_version(found.get(key)), parse_version(base.get(base_key))
        if have is None or want is None or have == want:
            continue
        drift.append({"what": label, "found": show(have), "baseline": show(want),
                      "direction": "newer" if have > want else "older"})
    return drift


# --- changelog ------------------------------------------------------------------------------

def fetch(url=CHANGELOG_URL, timeout=FETCH_TIMEOUT):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.read(2_000_000).decode("utf-8", "replace")
    except Exception:
        return None


def ui_relevant(line):
    low = line.lower()
    return any(word in low for word in UI_WORDS)


def changelog_between(text, old, new):
    """Changelog entries of versions in (old, new]: [{"version", "line", "ui"}]."""
    old, new = parse_version(old), parse_version(new)
    out, current = [], None
    for raw in (text or "").splitlines():
        head = re.match(r"^#{1,3}\s*\[?v?(\d+\.\d+\.\d+)", raw)
        if head:
            version = parse_version(head.group(1))
            current = version if old and new and old < version <= new else None
            continue
        line = raw.strip()
        if current and line.startswith(("-", "*")):
            line = line.lstrip("-* ").strip()
            out.append({"version": show(current), "line": line, "ui": ui_relevant(line)})
    return out


# --- captures ------------------------------------------------------------------------------

def normalise(text):
    """A capture with the numbers masked: timers and token counts move every run."""
    return [re.sub(r"\d+", "N", line.rstrip()) for line in text.splitlines()]


def diff_captures(fresh_dir, kept_dir):
    """[{"file", "changed"}] for each kept real-*.txt whose fresh capture differs."""
    out = []
    for name in sorted(os.listdir(kept_dir)):
        if not (name.startswith("real-") and name.endswith(".txt")):
            continue
        try:
            with open(os.path.join(kept_dir, name), encoding="utf-8") as handle:
                kept = normalise(handle.read())
            with open(os.path.join(fresh_dir, name), encoding="utf-8") as handle:
                fresh = normalise(handle.read())
        except OSError:
            out.append({"file": name, "changed": None})
            continue
        changed = sum(1 for a, b in zip(kept, fresh) if a != b) + abs(len(kept) - len(fresh))
        if changed:
            out.append({"file": name, "changed": changed})
    return out


def run_captures(tools=TOOLS, timeout=CAPTURE_TIMEOUT):
    """Rerun the side-by-side harness into a temp dir and diff the real Claude Code
    captures against the kept ones. None when the harness could not run."""
    script = os.path.join(tools, "tui", "test", "e2e.sh")
    if not os.path.exists(script):
        return None
    with tempfile.TemporaryDirectory(prefix="plaude-tuidrift-") as out:
        env = dict(os.environ, OUT=out)
        try:
            subprocess.run(["bash", script], env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=timeout)
        except (OSError, subprocess.SubprocessError):
            return None
        if not any(n.startswith("real-") for n in os.listdir(out)):
            return None
        return diff_captures(out, os.path.join(tools, "tui", "docs", "captures"))


# --- the check and its report ------------------------------------------------------------

def summary(report):
    """One line for a pop-up, `status` and the doctor."""
    when = time.strftime("%Y-%m-%d", time.localtime(report.get("checked", 0)))
    base = report.get("baseline", {}).get("claudeCode", "?")
    if report.get("drift"):
        parts = ["{} {} (baseline {})".format(d["what"], d["found"], d["baseline"])
                 for d in report["drift"]]
        ui = sum(1 for e in report.get("changelog") or [] if e["ui"])
        if ui:
            parts.append("{} UI-relevant changelog line{}".format(ui, "" if ui == 1 else "s"))
        caps = report.get("captures")
        if caps:
            parts.append("captures differ: " + ", ".join(c["file"] for c in caps))
        return "drift: " + "; ".join(parts) + " -- checked " + when
    unknown = [label for key, label, _ in CHECKS
               if report.get("found", {}).get(key) is None]
    line = "no drift: Claude Code {} = tui baseline -- checked {}".format(base, when)
    if unknown:
        line += " (not learned: {})".format(", ".join(unknown))
    return line


def popup(title, body):
    try:
        import threadsound
        if not threadsound.desktop_ok("notify-send"):
            return False
        subprocess.run(["notify-send", "-a", "Claude Code", title, body],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=10)
        return True
    except Exception:
        return False


def check(tools=TOOLS, now=None, gatherer=gather, fetcher=fetch, captures=run_captures,
          notify=popup):
    """Run the check, save the report, pop up on drift. Returns the report."""
    base = baseline(tools)
    found = gatherer(tools)
    drift = compare(base, found)
    report = {"checked": time.time() if now is None else now, "baseline": base,
              "found": found, "drift": drift, "changelog": None, "captures": None}
    if drift:
        newest = max((parse_version(d["found"]) for d in drift
                      if d["what"].endswith("claude-code") or d["what"] == "installed claude"),
                     default=None)
        if newest and newest > parse_version(base["claudeCode"]):
            text = fetcher()
            report["changelog"] = (changelog_between(text, base["claudeCode"], show(newest))
                                   if text is not None else None)
            if text is None:
                report["changelog_error"] = "unreachable"
        if captures and any(d["what"] == "installed claude" for d in drift):
            report["captures"] = captures(tools)
    os.makedirs(state_dir(), exist_ok=True)
    with open(state("report.json"), "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=1)
    if drift and notify:
        notify("plaude tui drift", summary(report) + "\n" + state("report.json"))
    return report


def last_report():
    try:
        with open(state("report.json"), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def doctor_finding():
    """(drifted, detail) for `plans doctor`, from the saved report only (no network)."""
    report = last_report()
    if report is None:
        return False, "not checked yet (runs once a day from the SessionStart hook)"
    return bool(report.get("drift")), summary(report)


def main(argv):
    parser = argparse.ArgumentParser(prog="tuidrift", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("check", help="run the check now")
    one.add_argument("--no-captures", action="store_true")
    one.add_argument("--no-notify", action="store_true")
    sub.add_parser("status", help="the last report, one line")
    sub.add_parser("kick", help="what the SessionStart hook does")
    args = parser.parse_args(argv)
    if args.command == "check":
        report = check(captures=None if args.no_captures else run_captures,
                       notify=None if args.no_notify else popup)
        print(summary(report))
        for entry in report.get("changelog") or []:
            if entry["ui"]:
                print("  ui  {}  {}".format(entry["version"], entry["line"]))
        return 0
    if args.command == "status":
        print(doctor_finding()[1])
        return 0
    print("started" if kick() else "not due ({})".format(disabled() or "checked today"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

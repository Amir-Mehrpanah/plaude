"""Tests for the settings.json merge in install.sh, run against temp dirs only.

Run from anywhere:

    python3 -m unittest discover -s ~/.claude/tools/tests
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import hermetic
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES = ["Bash(plaude-land:*)", "Bash(plaude-ff:*)", "Workflow(plaude-step-loop)",
         "Bash(plaude-thread:*)"]
WRAPPER = "~/.local/bin/plaude-python"
HOOKS = ["planner-owns-plans.py", "plans-fence.py", "orchestrator-no-edits.py", "memory-gate.py", "agent-named.py", "agent-time-limit.py", "strays.py"]


sys.path.insert(0, os.path.join(TOOLS, "hooks"))
import hooktable  # noqa: E402

CLOSED = hooktable.command_for(TOOLS, "hooks/agent-named.py", closed=True)


def guarded(script, args=""):
    """The fail-open command install.sh writes for `script` (relative to TOOLS)."""
    path = os.path.join(TOOLS, script)
    return "[ -f {0} ] || exit 0; [ -x {2} ] || exit 0; {2} {0}{1}".format(path, args, WRAPPER)


BRIEF = hooktable.command_for(TOOLS, "plantree.py", " brief --hook")


def old_guarded(script, args="", tools=TOOLS):
    return "[ -f {0}/{1} ] || exit 0; python3 {0}/{1}{2}".format(tools, script, args)


class InstallSettings(unittest.TestCase):

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        self.config = os.path.join(self.home, "cfg")
        os.makedirs(self.config)
        self.path = os.path.join(self.config, "settings.json")

    def install(self, *flags):
        env = dict(os.environ, HOME=self.home, CLAUDE_CONFIG_DIR=self.config,
                   PLAUDE_TOOLS=TOOLS)
        return subprocess.run(["sh", os.path.join(TOOLS, "install.sh")] + list(flags), env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True,
                              cwd=self.home).stdout

    def read(self):
        with open(self.path, encoding="utf-8") as handle:
            return handle.read()

    def test_rules_added_when_absent_then_already_and_not_rewritten(self):
        out = self.install()
        for rule in RULES:
            self.assertIn("added          allow " + rule, out)
        self.assertEqual(json.loads(self.read())["permissions"]["allow"], RULES)
        before = self.read()
        mtime = os.stat(self.path).st_mtime_ns
        out = self.install()
        for rule in RULES:
            self.assertIn("already        allow " + rule, out)
        self.assertEqual(self.read(), before)
        self.assertEqual(os.stat(self.path).st_mtime_ns, mtime)

    def commands(self):
        return [entry["command"] for group in json.loads(self.read())["hooks"]["PreToolUse"]
                for entry in group["hooks"]]

    def starts(self):
        return [entry["command"] for group in json.loads(self.read())["hooks"]["SessionStart"]
                for entry in group["hooks"]]

    def subagent_stops(self):
        return [entry["command"] for group in json.loads(self.read())["hooks"]["SubagentStop"]
                for entry in group["hooks"]]

    def prompts(self):
        return [entry["command"] for group in json.loads(self.read())["hooks"]["UserPromptSubmit"]
                for entry in group["hooks"]]

    def test_every_hook_added_once(self):
        # PreToolUse, SessionStart and UserPromptSubmit hooks: added on the first run,
        # "already" and unchanged on the second.
        # HOME is a temp dir, so the checkout is outside it and the paths stay absolute.
        out = self.install()
        self.assertIn("added          the planner hook on PreToolUse", out)
        self.assertIn("added          hook orchestrator-no-edits.py", out)
        self.assertIn("added          hook agent-named.py", out)
        self.assertIn("added          hook agent-named.py on TaskStop", out)
        self.assertIn("added          hook agent-time-limit.py", out)
        self.assertIn("added          hook plans-fence.py", out)
        self.assertIn("added          the orchestrator briefing on SessionStart", out)
        self.assertIn("added          hook kwmatch.py on UserPromptSubmit", out)
        # notify.py on UserPromptSubmit and SessionStart: the idle-thread reminder
        self.assertIn("added          hook notify.py on UserPromptSubmit", out)
        self.assertIn("added          hook notify.py on SessionStart", out)
        self.assertIn("added          hook memory-gate.py on SubagentStart", out)
        # notify.py on SubagentStop: a background agent's end rings its thread at once
        self.assertIn("added          hook notify.py on SubagentStop", out)
        want_subagent = [guarded("hooks/strays.py"), guarded("hooks/notify.py")]
        want = [CLOSED if s == "agent-named.py" else guarded(os.path.join("hooks", s))
                for s in HOOKS]
        want_starts = [guarded("hooks/strays.py"), BRIEF, guarded("hooks/notify.py")]
        want_prompts = [guarded("hooks/strays.py"), guarded("hooks/kwmatch.py"),
                        guarded("hooks/notify.py")]
        self.assertEqual(self.commands(), want)
        self.assertEqual(self.starts(), want_starts)
        self.assertEqual(self.prompts(), want_prompts)
        self.assertEqual(self.subagent_stops(), want_subagent)
        out = self.install()
        self.assertIn("already        the planner hook on PreToolUse", out)
        self.assertIn("already        hook orchestrator-no-edits.py", out)
        self.assertIn("already        hook agent-time-limit.py", out)
        self.assertIn("already        the orchestrator briefing on SessionStart", out)
        self.assertIn("already        hook kwmatch.py on UserPromptSubmit", out)
        self.assertIn("already        hook notify.py on UserPromptSubmit", out)
        self.assertIn("already        hook notify.py on SessionStart", out)
        self.assertEqual(self.commands(), want)
        self.assertEqual(self.starts(), want_starts)
        self.assertEqual(self.prompts(), want_prompts)
        self.assertIn("already        hook notify.py on SubagentStop", out)
        self.assertEqual(self.subagent_stops(), want_subagent)

    def test_hook_entry_user_edited_is_kept_and_other_hooks_survive(self):
        original = {"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": "mine.sh"}]},
            {"matcher": "Edit", "hooks": [{"type": "command",
                                           "command": "python3.11 /elsewhere/orchestrator-no-edits.py"}]}],
            "SessionStart": [{"hooks": [{"type": "command", "command": "start.sh"}]}]}}
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(original, handle)
        out = self.install()
        self.assertIn("kept           your edited hook python3.11 /elsewhere/orchestrator-no-edits.py", out)
        self.assertNotIn("already        hook orchestrator-no-edits.py", out)
        self.assertIn("added          the planner hook on PreToolUse", out)
        data = json.loads(self.read())
        self.assertEqual(data["hooks"]["SessionStart"][:1], original["hooks"]["SessionStart"])
        self.assertEqual(self.commands(), [
            "mine.sh", "python3.11 /elsewhere/orchestrator-no-edits.py",
            guarded("hooks/planner-owns-plans.py"), guarded("hooks/plans-fence.py"),
            guarded("hooks/memory-gate.py"), CLOSED,
            guarded("hooks/agent-time-limit.py"),
            guarded("hooks/strays.py")])

    def test_old_orchestrator_session_start_is_replaced(self):
        # plaude's earlier role-only hook, as a script or an inline copy, gives way to
        # the briefing, which loads the role; a user's own entry stays.
        inline = 'python3 "$HOME"/.claude/skills/relay/scripts/relay.py resolve orchestrator step=fix'
        original = {"hooks": {"SessionStart": [
            {"hooks": [{"type": "command", "command": inline}]},
            {"hooks": [{"type": "command", "command": "start.sh"},
                       {"type": "command", "command": "sh ~/.claude/tools/hooks/orchestrator-session-start.sh"}]}]}}
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(original, handle)
        out = self.install()
        self.assertIn("removed        the old orchestrator SessionStart hook", out)
        self.assertEqual(self.starts(), [
            "start.sh", guarded("hooks/strays.py"), BRIEF,
            guarded("hooks/notify.py")])

    def test_plain_entries_are_rewritten_fail_open(self):
        plain = "python3 " + os.path.join(TOOLS, "hooks", "orchestrator-no-edits.py")
        edited = "python3 -u " + os.path.join(TOOLS, "hooks", "planner-owns-plans.py")
        original = {"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": plain}]},
            {"matcher": "Edit", "hooks": [{"type": "command", "command": edited}]}]}}
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(original, handle)
        out = self.install()
        self.assertIn("updated        hook orchestrator-no-edits.py on PreToolUse", out)
        self.assertEqual(self.commands()[:2],
                         [guarded("hooks/orchestrator-no-edits.py"), edited])

    def test_an_update_puts_the_web_tools_under_the_hook(self):
        def group():
            return [g for g in json.loads(self.read())["hooks"]["PreToolUse"]
                    if "orchestrator-no-edits" in g["hooks"][0]["command"]]
        env = dict(os.environ, HOME=self.home, CLAUDE_CONFIG_DIR=self.config)
        def doctor():
            return subprocess.run([sys.executable, "-c", "import plandoctor; "
                                   "print(plandoctor.check_web()[0])"], cwd=TOOLS, env=env,
                                  stdout=subprocess.PIPE, universal_newlines=True).stdout
        self.install()
        web = "Edit|Write|NotebookEdit|MultiEdit|Bash|WebSearch|WebFetch"
        self.assertEqual([g["matcher"] for g in group()], [web])
        self.assertIn("go through agents", doctor())
        data = json.loads(self.read())
        for g in data["hooks"]["PreToolUse"]:
            if "orchestrator-no-edits" in g["hooks"][0]["command"]:
                g["matcher"] = web.replace("|WebSearch|WebFetch", "")
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        self.assertIn("no hook keeps", doctor())
        self.assertIn("updated        hook orchestrator-no-edits.py on PreToolUse (matcher)",
                      self.install())
        self.assertEqual([g["matcher"] for g in group()], [web])
        agents = os.path.join(self.config, "agents")
        for name in ("researcher", "\u266a-researcher", "\u266b\u266b-researcher"):
            with open(os.path.join(agents, name + ".md"), encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn("\nname: " + name + "\n", text)
            self.assertIn("\ntools: WebSearch, WebFetch, Read, Bash, Grep, Glob\n", text)
        os.remove(os.path.join(agents, "researcher.md"))
        self.assertIn("is missing", doctor())

    def test_an_entry_of_plaudes_on_another_python_is_rewritten(self):
        script = os.path.join(TOOLS, "hooks", "planner-owns-plans.py")
        theirs = "/usr/bin/python3 /srv/mine.py"
        for python in ("/usr/bin/python3", "python3.6", "/opt/bin/python3.11", "python"):
            with self.subTest(python):
                with open(self.path, "w", encoding="utf-8") as handle:
                    json.dump({"hooks": {"PreToolUse": [{"hooks": [
                        {"type": "command", "command": command}]}
                        for command in (theirs, python + " " + script)]}}, handle)
                self.assertIn("updated        hook planner-owns-plans.py on PreToolUse (command)",
                              self.install())
                self.assertEqual(self.commands()[:2],
                                 [theirs, guarded("hooks/planner-owns-plans.py")])
                self.assertEqual(sum("planner-owns" in c for c in self.commands()), 1)
                before = self.read()
                self.install()
                self.assertEqual(self.read(), before)

    def test_an_earlier_install_is_migrated_in_place(self):
        # a fresh install, its commands turned back into the old ones, alternately plain
        # and guarded, beside the user's own hooks: one install restores it
        self.install()
        fresh = json.loads(self.read())
        old, number = json.loads(self.read()), 0
        prefix = "[ -x {0} ] || exit 0; {0} ".format(WRAPPER)
        for groups in old["hooks"].values():
            for group in groups:
                for entry in group["hooks"]:
                    if entry["command"] == CLOSED:
                        entry["command"] = guarded("hooks/agent-named.py")
                        continue
                    if entry["command"] == BRIEF:
                        entry["command"] = guarded("plantree.py", " brief --hook")
                        continue
                    command = entry["command"].replace(prefix, "python3 ")
                    self.assertNotEqual(command, entry["command"])
                    number += 1
                    entry["command"] = command.split("exit 0; ")[-1] if number % 2 else command
        mine = [{"matcher": "Bash", "hooks": [{"type": "command", "command": command}]}
                for command in ("python3 /srv/mine.py",
                                old_guarded("hooks/notify.py") + " --mine")]
        for data in (old, fresh):
            data["hooks"]["PreToolUse"] = mine[:1] + data["hooks"]["PreToolUse"] + mine[1:]
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(old, handle)
        out = self.install()
        self.assertNotIn("\n  added  ", out)
        self.assertEqual(json.loads(self.read()), fresh)
        before, mtime = self.read(), os.stat(self.path).st_mtime_ns
        self.install()
        self.assertEqual((self.read(), os.stat(self.path).st_mtime_ns), (before, mtime))

    def test_a_repeated_old_entry_is_not_kept_twice(self):
        script = "hooks/memory-gate.py"
        entry = lambda command: {"type": "command", "command": command}
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"hooks": {"PreToolUse": [
                {"matcher": "Edit", "hooks": [entry("python3 {}/{}".format(TOOLS, script))]},
                {"matcher": "Edit", "hooks": [entry("mine.sh"), entry(old_guarded(script))]},
                {"matcher": "Edit", "hooks": [entry(old_guarded(script))]}]}}, handle)
        self.install()
        groups = json.loads(self.read())["hooks"]["PreToolUse"]
        self.assertEqual(groups[:2], [
            {"matcher": hooktable.EDITS, "hooks": [entry(guarded(script))]},
            {"matcher": "Edit", "hooks": [entry("mine.sh")]}])
        self.assertEqual(self.commands().count(guarded(script)), 1)

    def test_commands_run_the_wrapper_and_pass_without_it(self):
        self.install()
        wrapper = os.path.join(self.home, ".local", "bin", "plaude-python")
        ran = os.path.join(self.home, "ran")
        with open(wrapper, "w", encoding="utf-8") as handle:
            handle.write('#!/bin/sh\necho "$*" >> "{}"\n'.format(ran))
        commands = [entry["command"] for groups in json.loads(self.read())["hooks"].values()
                    for group in groups for entry in group["hooks"]]
        for command in commands:
            self.run_command(command, {})
        with open(ran, encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines(),
                             [os.path.join(TOOLS, "hooks/agent-named.py") if command == CLOSED
                              else command.split(WRAPPER + " ")[-1] for command in commands])
        os.remove(wrapper)
        for command in commands:
            if command == CLOSED:
                continue
            done = self.run_command(command, {})
            if command == BRIEF:
                self.assertEqual((done.returncode, done.stderr), (0, ""))
                said = json.loads(done.stdout)
                self.assertEqual(list(said), ["systemMessage"])
                for part in ("hooks are off", "plans fence", "install.sh"):
                    self.assertIn(part, said["systemMessage"])
                continue
            self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""), command)

    def run_command(self, command, event, tools=TOOLS):
        """Run a settings command as Claude Code does: a shell, the event on stdin."""
        return subprocess.run(["sh", "-c", command.replace(TOOLS, tools)],
                              input=json.dumps(event), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True,
                              env=dict({k: v for k, v in os.environ.items()
                                        if k not in ("CLAUDE_ALLOW_DIRECT_EDITS", "PLANS_DIR")},
                                       HOME=self.home, CLAUDE_CONFIG_DIR=self.config))

    def test_every_hook_command_behaves_and_fails_open(self):
        self.install()
        hooks = json.loads(self.read())["hooks"]
        main_write = {"tool_name": "Write", "hook_event_name": "PreToolUse",
                      "tool_input": {"file_path": "/home/x/a.txt", "content": "x"}}
        commands = {(event, entry["command"]) for event, groups in hooks.items()
                    for group in groups for entry in group["hooks"]}
        # notify.py on SubagentStop, UserPromptSubmit and SessionStart, agent-named.py on Post*
        self.assertEqual(len(commands), 26)
        logged = os.path.getsize(notifyguard.LOG) if os.path.exists(notifyguard.LOG) else 0
        for event, command in sorted(commands):
            present = self.run_command(command, dict(main_write, hook_event_name=event,
                                                     cwd=self.home))
            self.assertEqual(present.returncode, 0, command + present.stderr)
            if "orchestrator-no-edits" in command:
                self.assertEqual(json.loads(present.stdout)["hookSpecificOutput"]
                                 ["permissionDecision"], "deny")
            elif command.endswith(" brief --hook"):  # not the path: a checkout may be named *brief*
                json.loads(present.stdout)  # the role, from the linked skills
            elif event == "SubagentStart":
                self.assertIn("Auto-memory", present.stdout)
            else:
                self.assertEqual(present.stdout, "")
            if command == CLOSED:
                continue
            missing = self.run_command(command, main_write,
                                       tools=os.path.join(self.home, "gone"))
            self.assertEqual((missing.returncode, missing.stdout, missing.stderr),
                             (0, "", ""), command)
        # notify.py ran past the mute check for Stop and Notification, into the guard's stub;
        # its SubagentStop (no record, no agent_id) notifies nothing
        with open(notifyguard.LOG, encoding="utf-8") as handle:
            handle.seek(logged)
            self.assertEqual([c.split()[0] for c in handle.read().splitlines()],
                             ["notify-send", "notify-send"])

    def refused(self, command, cause, tools=TOOLS):
        for tool in ("Agent", "Workflow", "SendMessage"):
            done = self.run_command(command, {"tool_name": tool, "tool_input": {},
                                              "hook_event_name": "PreToolUse"}, tools=tools)
            self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
            self.assertEqual(done.stderr.count("\n"), 1, done.stderr)
            for part in (cause, "broken hook", "install.sh", "remove this row"):
                self.assertIn(part, done.stderr)

    def test_the_thread_check_blocks_when_it_cannot_run(self):
        self.install()
        command = [c for c in self.commands() if "agent-named" in c][0]
        self.assertEqual(command, CLOSED)
        # a working script answers for itself
        done = self.run_command(command, {"tool_name": "Read", "hook_event_name": "PreToolUse"})
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        copy = os.path.join(self.home, "copy")
        self.refused(command, "agent-named.py is missing", copy)
        os.makedirs(os.path.join(copy, "hooks"))
        script = os.path.join(copy, "hooks", "agent-named.py")
        for text, code in (("def (:\n", 1), ("import sys\nsys.exit(3)\n", 3),
                           ("import os\nos.kill(os.getpid(), 9)\n", 137)):
            with open(script, "w", encoding="utf-8") as handle:
                handle.write(text)
            self.refused(command, "agent-named.py failed (exit {})".format(code), copy)
        wrapper = os.path.join(self.home, ".local", "bin", "plaude-python")
        with open(wrapper, "w", encoding="utf-8") as handle:  # its Python was removed
            handle.write('#!/bin/sh\nexec /gone/python3 "$@"\n')
        self.refused(command, "agent-named.py failed (exit 127)")
        os.remove(wrapper)
        self.refused(command, "plaude-python is missing")

    def test_own_matchers_follow_the_table_and_the_users_stay(self):
        entry = lambda command: {"type": "command", "command": command, "timeout": 7}
        mine = {"matcher": "Agent", "hooks": [entry("mine.sh")]}
        edited = {"matcher": "Read", "hooks": [
            entry("python3 -u " + os.path.join(TOOLS, "hooks/memory-gate.py"))]}
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"hooks": {"PreToolUse": [
                mine, edited,
                {"matcher": "Agent|Workflow", "hooks": [entry(guarded("hooks/agent-named.py"))]},
                {"matcher": "Bash", "hooks": [entry("mine2.sh"),
                                              entry(guarded("hooks/strays.py"))]}],
                "PostToolUse": [{"matcher": "Agent|Workflow", "hooks": [
                    entry("mine3.sh"), entry(guarded("hooks/agent-named.py"))]}]}}, handle)
        out = self.install()
        self.assertIn("updated        hook agent-named.py on PreToolUse (matcher)", out)
        hooks = json.loads(self.read())["hooks"]
        named = "Agent|Workflow|SendMessage"
        self.assertEqual(hooks["PreToolUse"][:5], [
            mine, edited, {"matcher": named, "hooks": [entry(CLOSED)]},
            {"matcher": "Bash", "hooks": [entry("mine2.sh")]},
            {"hooks": [entry(guarded("hooks/strays.py"))]}])
        self.assertEqual(hooks["PostToolUse"][:2], [
            {"matcher": "Agent|Workflow", "hooks": [entry("mine3.sh")]},
            {"matcher": named, "hooks": [entry(guarded("hooks/agent-named.py"))]}])
        before, mtime = self.read(), os.stat(self.path).st_mtime_ns
        self.assertNotIn("updated ", self.install())
        self.assertEqual((self.read(), os.stat(self.path).st_mtime_ns), (before, mtime))

    def test_existing_entries_and_non_ascii_are_preserved(self):
        original = ('{\n  "zeta": "a — b",\n  "permissions": {\n    "allow": [\n'
                    '      "Bash(zz:*)",\n      "Bash(aa:*)",\n      "Bash(plaude-ff:*)"\n'
                    '    ],\n    "deny": ["Bash(rm:*)"]\n  },\n  "alpha": 1\n}\n')
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(original)
        out = self.install()
        self.assertIn("already        allow Bash(plaude-ff:*)", out)
        self.assertIn("added          allow Bash(plaude-land:*)", out)
        text = self.read()
        self.assertIn("a — b", text)
        self.assertNotIn("\\u", text)
        data = json.loads(text)
        self.assertEqual(list(data)[:3], ["zeta", "permissions", "alpha"])
        self.assertEqual(data["permissions"]["allow"],
                         ["Bash(zz:*)", "Bash(aa:*)", "Bash(plaude-ff:*)", "Bash(plaude-land:*)",
                          "Workflow(plaude-step-loop)", "Bash(plaude-thread:*)"])
        self.assertEqual(data["permissions"]["deny"],
                         ["Bash(rm:*)"])
        with open(self.path + ".before-plaude-install", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), original)

    def template(self):
        with open(os.path.join(TOOLS, "templates", "settings.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_nothing_of_the_template_without_a_terminal_or_flag(self):
        out = self.install()
        for flag in ("--with-denies", "--with-preferences"):
            self.assertEqual(out.count("to add them: install.sh " + flag), 1)
        data = json.loads(self.read())
        self.assertEqual(sorted(data), ["hooks", "permissions", "statusLine"])
        self.assertEqual(data["permissions"], {"allow": RULES})
        # never asked, so it is said again, and a flag adds one group only
        self.assertIn("install.sh --with-denies", self.install())
        self.assertNotIn("--with-denies", self.install("--with-denies"))
        data["permissions"]["deny"] = self.template()["permissions"]["deny"]
        self.assertEqual(json.loads(self.read()), data)

    def test_an_unknown_flag_writes_nothing(self):
        self.assertIn("usage: install.sh", self.install("--with-everything"))
        self.assertEqual(os.listdir(self.config), [])

    def test_a_removed_entry_returns_only_with_the_flag(self):
        # an earlier plaude added all of it and kept no record
        original = self.template()
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(original, handle)
        self.assertNotIn("not added", self.install())
        data = json.loads(self.read())
        for key, value in original.items():
            if key != "permissions":
                self.assertEqual(data[key], value)
        self.assertEqual(data["permissions"]["deny"], original["permissions"]["deny"])
        gone = data["permissions"]["deny"].pop(0)
        del data["theme"], data["skillOverrides"]["docs"]
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        self.assertNotIn("not added", self.install())
        self.assertEqual(json.loads(self.read()), data)
        out = self.install("--with-denies", "--with-preferences")
        for name in ("deny " + gone, "theme", "skillOverrides.docs"):
            self.assertIn("added          " + name + " in ", out)

    def status(self, line=None):
        """The statusLine in settings.json, after writing `line` as all of it."""
        if line is not None:
            with open(self.path, "w", encoding="utf-8") as handle:
                json.dump({"statusLine": line}, handle)
        return json.loads(self.read())["statusLine"]

    def test_another_statusline_is_replaced_only_with_the_flag(self):
        other = self.status({"type": "command", "command": "npx other", "padding": 1})
        for _ in range(2):
            out = self.install()
            self.assertEqual(out.count("kept           your statusLine: plaude cannot show"), 1)
            self.assertIn("install.sh --with-statusline", out)
            self.assertEqual(self.status(), other)
        self.install("--with-statusline")
        script = os.path.join(self.config, "statusline-command.sh").replace(self.home, "~", 1)
        self.assertEqual(self.status(), {"type": "command", "command": "bash " + script})
        self.assertIn("already        statusLine", self.install())

    def test_plaudes_older_statusline_is_updated(self):
        self.install()
        now = self.status()
        path = os.path.join(self.config, "statusline-command.sh")
        for old in (path, "bash " + path, "sh $HOME/cfg/statusline-command.sh",
                    "bash " + os.path.join(TOOLS, "statusline-command.sh")):
            self.status({"type": "command", "command": old, "padding": 0})
            self.assertIn("set            statusLine", self.install())
            self.assertEqual(self.status(), dict(now, padding=0))
        edited = self.status({"type": "command", "command": "bash " + path + " | tr a b"})
        self.assertIn("kept           your edited statusLine", self.install("--with-statusline"))
        self.assertEqual(self.status(), edited)

    def test_a_script_of_the_users_under_plaudes_name_stays(self):
        path = os.path.join(self.config, "statusline-command.sh")
        with open(os.path.join(TOOLS, "statusline-command.sh"), encoding="utf-8") as handle:
            edited = handle.read() + "echo mine\n"
        mine = "# my line, shows plaude tree too\necho mine\n"
        for text in (edited, mine):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            other = self.status({"type": "command", "command": "bash " + path})
            self.assertIn("kept           your statusLine", self.install())
            self.assertEqual(self.status(), other)
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text)
        self.install("--with-statusline")
        self.assertEqual(self.status()["command"],
                         "bash " + os.path.join(TOOLS, "statusline-command.sh"))
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), mine)
        self.assertIn("already        statusLine", self.install())

    def test_an_earlier_shipped_script_is_updated(self):
        def git(*args):
            return subprocess.run(["git", "-C", TOOLS] + list(args), stdout=subprocess.PIPE,
                                  check=True).stdout
        name = "statusline-command.sh"
        old = git("show", git("log", "--format=%h", "--", name).decode().split()[-1] + ":" + name)
        path = os.path.join(self.config, name)
        with open(os.path.join(TOOLS, name), "rb") as handle:
            self.assertNotEqual(handle.read(), old)
        with open(path, "wb") as handle:
            handle.write(old)
        self.install()
        self.assertEqual(os.readlink(path), os.path.join(TOOLS, name))

    def test_a_file_moved_aside_never_overwrites_an_earlier_copy(self):
        path = os.path.join(self.config, "agents", "planner.md")
        os.makedirs(os.path.dirname(path))
        for text in ("first", "second", "third"):
            if os.path.lexists(path):
                os.remove(path)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            self.install()
        for end, text in (("", "first"), ("-2", "second"), ("-3", "third")):
            with open(path + ".before-plaude-install" + end, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text)

    def test_each_changing_install_keeps_its_own_copy(self):
        self.status({"type": "command", "command": "npx other"})
        texts = []
        for flags in ((), (), ("--with-denies",), ("--with-statusline",)):
            before = self.read()
            self.install(*flags)
            if self.read() != before:
                texts.append(before)
        self.assertEqual(len(texts), 3)
        for text, end in zip(texts, ("", "-2", "-3")):
            with open(self.path + ".before-plaude-install" + end, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text)
        self.assertFalse(os.path.exists(self.path + ".before-plaude-install-4"))

    def test_template_added_to_empty_settings(self):
        out = self.install("--with-denies", "--with-preferences")
        template = self.template()
        data = json.loads(self.read())
        for key, value in template.items():
            if key != "permissions":
                self.assertEqual(data[key], value)
        self.assertEqual(data["permissions"]["deny"], template["permissions"]["deny"])
        self.assertIn("added          theme", out)
        for banned in ("autoMode", "statusLine"):
            self.assertNotIn(banned, template)

    def test_template_never_overwrites_user_values(self):
        entry = next(iter(self.template()["skillOverrides"]))
        original = {"theme": "light", "skillOverrides": {entry: "on", "mine": "off"}}
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(original, handle)
        out = self.install("--with-preferences")
        data = json.loads(self.read())
        self.assertEqual(data["theme"], "light")
        self.assertEqual(data["skillOverrides"][entry], "on")
        self.assertEqual(data["skillOverrides"]["mine"], "off")
        self.assertIn("already        theme", out)
        self.assertIn("already        skillOverrides." + entry, out)
        for name, value in self.template()["skillOverrides"].items():
            self.assertIn(name, data["skillOverrides"])
        self.assertEqual(data["enabledPlugins"], self.template()["enabledPlugins"])

    def test_deny_entries_are_unioned_without_duplicates(self):
        want = self.template()["permissions"]["deny"]
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"permissions": {"deny": ["Bash(rm:*)", want[0]]}}, handle)
        out = self.install("--with-denies")
        deny = json.loads(self.read())["permissions"]["deny"]
        self.assertEqual(deny, ["Bash(rm:*)"] + want)
        self.assertIn("already        deny " + want[0], out)
        self.assertEqual(len(deny), len(set(deny)))
        self.install()
        self.assertEqual(json.loads(self.read())["permissions"]["deny"], deny)


class RemovedInterface(unittest.TestCase):
    """An install that had plaude's removed interface: install.sh, run from a throwaway
    checkout in a throwaway HOME, drops its hook and leftovers and nothing else."""

    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        self.config = os.path.join(self.home, ".claude")
        self.tools = os.path.join(self.config, "tools")
        hermetic.copy_checkout(self.tools)
        self.outside = os.path.join(self.home, "elsewhere")
        self.put(self.outside, "sdk.js")
        self.tui = os.path.join(self.tools, "tui")
        self.put(self.tui, "node_modules/pkg/index.js")
        os.symlink(self.outside, os.path.join(self.tui, "node_modules", "@linked"))

    def put(self, base, name):
        path = os.path.join(base, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("x\n")
        return path

    def install(self):
        env = dict(os.environ, HOME=self.home, CLAUDE_CONFIG_DIR=self.config,
                   PLAUDE_TOOLS=self.tools)
        done = subprocess.run(["bash", os.path.join(self.tools, "install.sh")], env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True, cwd=self.home)
        self.assertEqual(done.returncode, 0, done.stdout)
        return done.stdout

    def settings(self, prompts=None):
        path = os.path.join(self.config, "settings.json")
        if prompts is not None:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"hooks": {"UserPromptSubmit": prompts}}, handle)
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)["hooks"]["UserPromptSubmit"]

    def test_hook_and_leftovers_go_and_nothing_else(self):
        script = "~/.claude/tools/hooks/tabhint.py"
        absolute = os.path.join(self.tools, "hooks", "notify.py")
        run = lambda command: {"type": "command", "command": command, "timeout": 10}
        mine = run("echo tabhint.py")
        edited = run("python3 -u " + script)
        self.settings([{"hooks": [run("[ -f {0} ] || exit 0; python3 {0}".format(script))]},
                       {"hooks": [mine, run("python3 " + script)]},
                       {"hooks": [edited]},
                       {"hooks": [run("python3 " + absolute)]}])
        pyc = [self.put(self.tools, name) for name in (
            "__pycache__/tuidrift.cpython-310.pyc", "hooks/__pycache__/tabhint.cpython-310.pyc")]
        other = [self.put(self.tools, name) for name in (
            "__pycache__/plantree.cpython-2.pyc", "hooks/__pycache__/threads.cpython-2.pyc",
            "skills/kw/node_modules/a.js")]
        out = self.install()
        self.assertEqual(out.count("removed        hook tabhint.py on UserPromptSubmit"), 2)
        self.assertIn("kept           your edited hook python3 -u " + script, out)
        self.assertIn("removed        {}/node_modules".format(self.tui), out)
        prompts = self.settings()
        self.assertEqual(prompts[:2], [{"hooks": [mine]}, {"hooks": [edited]}])
        self.assertEqual(len(prompts), 5)  # and notify.py, strays.py, kwmatch.py
        # an old entry with `~` spelled out is plaude's too
        notify = "~/.claude/tools/hooks/notify.py"
        self.assertEqual(prompts[2]["hooks"][0]["command"],
                         "[ -f {0} ] || exit 0; [ -x {1} ] || exit 0; {1} {0}".format(notify, WRAPPER))
        self.assertFalse(os.path.lexists(self.tui))
        self.assertEqual([p for p in pyc if os.path.exists(p)], [])
        for path in other + [os.path.join(self.outside, "sdk.js")]:
            self.assertTrue(os.path.exists(path), path)
        out = self.install()
        self.assertNotIn("removed  ", out)
        self.assertEqual(self.settings(), prompts)

    def test_a_file_of_the_users_in_tui_stays(self):
        note = self.put(self.tui, "notes.txt")
        self.assertIn("kept           " + self.tui, self.install())
        self.assertEqual(os.listdir(self.tui), ["notes.txt"])
        self.assertTrue(os.path.exists(note))

    def test_a_tui_not_pulled_away_is_left_alone(self):
        self.put(self.tui, "package.json")
        self.assertNotIn(self.tui, self.install())
        self.assertTrue(os.path.exists(os.path.join(self.tui, "node_modules", "pkg")))


if __name__ == "__main__":
    unittest.main()

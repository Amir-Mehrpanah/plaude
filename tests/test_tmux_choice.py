"""install.sh asks which tmux runs plaude, and every call uses it. Stub tmux programs, a
throwaway HOME and private socket directories; no real tmux runs."""
import os
import re
import socket
import subprocess
import sys
import unittest
from unittest import mock
import notifyguard  # noqa: F401

import test_install_choice as base

sys.path.insert(0, base.base.TOOLS)
sys.path.append(os.path.join(base.base.TOOLS, "hooks"))
import plandoctor  # noqa: E402
import plantui  # noqa: E402
import tmuxpath  # noqa: E402

TOOLS = base.base.TOOLS
ASK = base.ASK
STUB = """#!/bin/sh
echo "{path} $*" >> "{log}"
[ "$1" = -V ] && {{ echo "tmux {version}"; exit; }}
{body}
case "$*" in
    *version*) echo "{serves}" ;;
    *@plaude_project*) echo demo ;;
esac
"""
MISMATCH = "echo 'protocol version mismatch (client 8, server 7)' >&2; exit 1"


class TmuxChoice(base.InstallChoice):

    def setUp(self):
        super().setUp()
        self.env.update(TMUX_TMPDIR=self.tmp)
        self.env.pop("TMUX", None)
        self.tmux_wrapper = os.path.join(self.home, ".local", "bin", "plaude-tmux")
        self.tmux_log = os.path.join(self.tmp, "tmux.log")
        self.python = self.stub("py/python3", (3, 12, 0))

    def tmux(self, where, version="3.4", body="", on_path=True, serves=None):
        path = os.path.join(self.tmp, where)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(STUB.format(path=path, log=self.tmux_log, version=version, body=body,
                                     serves=serves or version))
        os.chmod(path, 0o755)
        if on_path:
            self.env["PATH"] += os.pathsep + os.path.dirname(path)
        return path

    def server(self, name="plaude"):
        folder = os.path.join(self.tmp, "tmux-%d" % os.getuid())
        os.makedirs(folder, 0o700, exist_ok=True)
        link = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(link.close)
        link.bind(os.path.join(folder, name))
        link.listen(1)

    def picked(self):
        return self.read(self.tmux_wrapper).split("exec '")[1].split("' \"$@\"")[0].replace("'\\''", "'")

    def here(self, **env):
        """This process as a command of the throwaway HOME."""
        keep = {key: value for key, value in self.env.items() if key != "PLAUDE_TOOLS"}
        patch = mock.patch.dict(os.environ, dict(keep, **env), clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        tmuxpath._saved.cache_clear()
        self.addCleanup(tmuxpath._saved.cache_clear)

    # ---- the installer

    def test_menu_number_and_enter(self):
        first = self.tmux("a/tmux", "3.4")
        second = self.tmux("b/it's/tmux", "2.7")
        out = self.ask("", "2")
        self.assertRegex(out, r"\n \* 1  %s  3\.4\n   2  %s  2\.7\n" % (re.escape(first), re.escape(second)))
        self.assertEqual(self.picked(), second)
        self.assertEqual(self.run_(self.tmux_wrapper, "-V").stdout, "tmux 2.7\n")
        again = self.ask("", "")
        self.assertEqual(again.count(ASK), 2)
        self.assertIn("already        " + self.tmux_wrapper, again)
        self.assertEqual(self.picked(), second)

    def test_no_terminal(self):
        saved = self.tmux("a/tmux")
        self.assertIn(self.tmux_wrapper + " -> " + saved, self.quiet())
        self.env["PATH"] = self.tools
        other = self.tmux("b/tmux")
        self.quiet()
        self.assertEqual(self.picked(), saved)
        self.quiet(PLAUDE_TMUX=other)
        self.assertEqual(self.picked(), other)

    def test_unusable_named_one(self):
        self.assertIn("$PLAUDE_TMUX is /no/tmux: not there", self.quiet(2, PLAUDE_TMUX="/no/tmux"))
        self.assertEqual(os.listdir(self.home), [])

    def test_none_is_a_warning(self):
        self.assertIn("no tmux found", self.quiet())
        self.assertFalse(os.path.exists(self.tmux_wrapper))
        self.assertEqual(self.ask("").count(ASK), 1)

    def test_a_change_names_the_projects_still_running(self):
        old = self.tmux("a/tmux", "2.7")
        self.quiet()
        new = self.tmux("b/tmux", "3.4")
        self.server()
        out = self.quiet(PLAUDE_TMUX=new)
        self.assertIn("Still running under the old tmux: demo\n", out)
        self.assertIn("PLAUDE_TMUX=%s plaude" % old, out)
        self.assertLess(out.index("Still running"), out.index("wrote"))
        self.assertIn("\n# previous: %s\n" % old, self.read(self.tmux_wrapper))
        self.assertNotIn("kill", self.read(self.tmux_log))
        out = self.quiet()
        self.assertNotIn("Still running", out)
        self.assertIn("already        " + self.tmux_wrapper, out)

    def test_a_first_choice_other_than_the_one_on_path(self):
        self.tmux("a/tmux", "2.7")
        self.server()
        self.assertIn("Still running", self.quiet(PLAUDE_TMUX=self.tmux("b/tmux", on_path=False)))

    # ---- the resolvers

    def sh(self, **env):
        return self.run_("sh", "-c", '. "$1"; fp_tmux; echo "$? $FP_TMUX"', "sh",
                         os.path.join(self.copy, "bin", "plaude-findpython"), **env).stdout.strip()

    def test_python_and_sh_agree(self):
        on_path = self.tmux("a/tmux")
        named = self.tmux("else/tmux", on_path=False)
        self.here()
        self.assertEqual(self.sh(), "0 " + on_path)
        self.assertEqual(tmuxpath.found(), on_path)
        chosen = self.tmux("it's/tmux", on_path=False)
        self.quiet(PLAUDE_TMUX=chosen)
        self.assertEqual(self.sh(), "0 " + chosen)
        self.assertEqual(tmuxpath.found(), chosen)
        self.assertEqual(self.sh(PLAUDE_TMUX=named), "0 " + named)
        with mock.patch.dict(os.environ, PLAUDE_TMUX=named):
            self.assertEqual(tmuxpath.found(), named)
        os.remove(chosen)
        self.assertEqual(self.sh(), "1 " + chosen)
        self.assertIsNone(tmuxpath.found())

    # ---- plaude

    def test_a_gone_one_stops_the_start_and_nothing_else(self):
        self.tmux("a/tmux")
        chosen = self.tmux("b/tmux", on_path=False)
        self.quiet(PLAUDE_TMUX=chosen)
        os.remove(chosen)
        self.here()
        with mock.patch.object(plantui, "_SOCKET", "plaude"), self.assertRaises(SystemExit) as caught:
            plantui.refuse_foreign_server()
        self.assertIn(chosen, str(caught.exception))
        self.assertIn("install.sh", str(caught.exception))
        done = self.run_("sh", os.path.join(self.copy, "bin", "plaude-mute"), "sync")
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(plandoctor.check_tmux()[0][0], plandoctor.FAIL)

    def test_a_server_the_new_one_cannot_read(self):
        old = self.tmux("a/tmux", "2.7", body="case $* in *base-index*) echo 0;; esac")
        self.quiet()
        self.quiet(PLAUDE_TMUX=self.tmux("b/tmux", "3.4", body=MISMATCH, on_path=False))
        self.here()
        with mock.patch.object(plantui, "_SOCKET", "plaude"), \
                mock.patch.object(plantui, "use_plans_dir"), \
                mock.patch.object(plantui, "server_binary", return_value=None), \
                self.assertRaises(SystemExit) as caught:
            plantui.run(self.tmp)
        self.assertRegex(str(caught.exception), "PLAUDE_TMUX=%s plaude" % re.escape(old))
        self.assertIn("kill-server", str(caught.exception))
        self.assertNotIn("new-session", self.read(self.tmux_log))

    def test_keys_keep_the_servers_own_tmux(self):
        self.here(PLAUDE_TMUX=self.tmux("my tmux/tmux", on_path=False))
        run = plantui.key_runner(self.tmp)
        self.assertTrue(run.startswith("env PLAUDE_TMUX='%s/my tmux/tmux' " % self.tmp), run)
        self.assertIn(os.path.join(TOOLS, "plantui.py"), plantui.run_paths(run))

    def test_doctor_names_a_server_of_another_version(self):
        self.server("plaude-demo")
        self.here(PLAUDE_TMUX=self.tmux("a/tmux", "3.4", serves="2.7"))
        found = plandoctor.check_servers(tmuxpath.found(), "3.4")
        self.assertEqual([name for _, name, _ in found], ["tmux server"])
        self.assertIn("plaude-demo runs 2.7", found[0][2])
        self.assertEqual(plandoctor.check_servers(tmuxpath.found(), "2.7"), [])

    def test_mute_passes_a_call_on(self):
        """What mods/thread-chat runs."""
        path = self.tmux("a/tmux", on_path=False)
        self.run_("sh", os.path.join(self.copy, "bin", "plaude-mute"), "tmux", "set-option", "a b",
                  PLAUDE_TMUX=path)
        self.assertEqual(self.read(self.tmux_log), path + " set-option a b\n")

    # ---- the source

    def test_no_bare_call_is_left(self):
        names = subprocess.run(["git", "-C", TOOLS, "ls-files"], stdout=subprocess.PIPE,
                               universal_newlines=True, check=True).stdout.split("\n")
        verbs = (r"(?:-[LSVfu]\b|\$|(?:set|show|has|list|new|display|kill|attach|switch|select|send|"
                 r"capture|if|run|source)-)")
        bare = re.compile(r"""\[\s*["']tmux["']\s*[,\]]|which\(["']tmux["']|_ask_tmux\(["']|"""
                          r"""execvpe?\(["']tmux|\$run tmux|^\s*["']tmux["'], ["']|"""
                          r"(?:^|[;&|('\"]\s*)tmux " + verbs, re.M)
        for name in names:
            if not name or name.startswith("tests/") or name.endswith(".md") \
                    or not os.path.isfile(os.path.join(TOOLS, name)):
                continue
            with open(os.path.join(TOOLS, name), encoding="utf-8", errors="replace") as handle:
                code = "\n".join(line for line in handle.read().split("\n")
                                 if not line.lstrip().startswith(("#", "//")))
            found = [hit.group(0) for hit in bare.finditer(code)]
            found = [hit for hit in found if hit not in ('"tmux -L', '"tmux attach-')]  # messages
            self.assertEqual(found, [], name)
        for old in ('subprocess.run(["tmux"] + x)', "$run tmux -S x", "if-shell 'tmux has-session'",
                    "    'tmux', 'set-option'"):
            self.assertRegex(old, bare)


for _name in dir(base.InstallChoice):  # its tests run in their own module
    if _name.startswith("test"):
        if _name not in vars(TmuxChoice):
            setattr(TmuxChoice, _name, None)
del _name


if __name__ == "__main__":
    unittest.main()

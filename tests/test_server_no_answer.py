"""A start whose server cannot be asked stops and says why: another tmux version, no
reply in time, no permission, a tmux that cannot run, or tmux's own text. Real tmux on
a scratch TMUX_TMPDIR; the user's servers are never seen."""

import os
import re
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import plantui  # noqa: E402

TMUX = shutil.which("tmux")


def tmux_version():
    said = subprocess.run([TMUX, "-V"], stdout=subprocess.PIPE,
                          universal_newlines=True).stdout if TMUX else ""
    found = re.search(r"(\d+)\.(\d+)", said)
    return tuple(map(int, found.groups())) if found else (0, 0)


class OldServer(threading.Thread):
    """What a tmux 2.7 server does on its socket, from its server-client.c: the text of a
    command goes out as MSG_STDOUT or MSG_STDERR, which later clients refuse
    or skip, then the status as MSG_EXIT. ANSWERS: option or variable name -> (status, text)."""

    HEADER = "=IHHII"  # imsg: type, length, flags, protocol version, pid
    COMMAND, EXIT, EXITED, EXITING, STDERR, STDOUT = 200, 203, 204, 205, 211, 213

    def __init__(self, path, answers):
        super().__init__(daemon=True)
        self.answers, self.asked = answers, []
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(path)
        self.listener.listen(5)

    def run(self):
        while True:
            try:
                link = self.listener.accept()[0]
            except OSError:
                return
            with link:
                try:
                    self.serve(link)
                except OSError:
                    pass

    def send(self, link, kind, data=b""):
        size = struct.calcsize(self.HEADER)
        link.sendall(struct.pack(self.HEADER, kind, size + len(data), 0, 8, os.getpid()) + data)

    def serve(self, link):
        size, held = struct.calcsize(self.HEADER), b""
        while True:
            more = link.recv(65536)
            if not more:
                return
            held += more
            while len(held) >= size:
                kind, length = struct.unpack_from(self.HEADER, held)[:2]
                if len(held) < length:
                    break
                data, held = held[size:length], held[length:]
                if kind == self.COMMAND:
                    words = data[4:].decode().split("\0")[:-1]
                    self.asked.append(words)
                    status, text = self.answers.get(words[-1], (0, "0\n"))
                    if text:
                        text = text.encode()
                        self.send(link, self.STDERR if status else self.STDOUT,
                                  struct.pack("=q", len(text)) + text.ljust(8192, b"\0"))
                    self.send(link, self.EXIT, struct.pack("=i", status))
                elif kind == self.EXITING:
                    self.send(link, self.EXITED)


@unittest.skipUnless(TMUX, "no tmux")
class NoAnswer(unittest.TestCase):

    def setUp(self):
        self.base = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        self.socket = "plaude-quiet-" + uuid.uuid4().hex[:8]
        env = mock.patch.dict(os.environ, TMUX_TMPDIR=self.base)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("TMUX", None)
        name = mock.patch.object(plantui, "_SOCKET", self.socket)
        name.start()
        self.addCleanup(name.stop)
        self.path = plantui.server_socket_path()
        os.mkdir(os.path.dirname(self.path), 0o700)

    def said(self, ask=plantui.refuse_foreign_server):
        with self.assertRaises(SystemExit) as caught:
            ask()
        said = str(caught.exception)
        self.assertIn("tmux server {} did not answer: ".format(self.socket), said)
        self.assertLessEqual(len(said.splitlines()), 3, said)
        return said

    def fake_tmux(self, body):
        folder = os.path.join(self.base, "bin")
        os.mkdir(folder)
        with open(os.path.join(folder, "tmux"), "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\n" + body + "\n")
        os.chmod(os.path.join(folder, "tmux"), 0o755)
        patch = mock.patch.dict(os.environ, PATH=folder + os.pathsep + os.environ["PATH"])
        patch.start()
        self.addCleanup(patch.stop)

    def start_server(self, binary):
        subprocess.run([binary, "-L", self.socket, "-f", "/dev/null", "new-session", "-d",
                        "-s", "t"], stdin=subprocess.DEVNULL, check=True)
        self.addCleanup(subprocess.run, [TMUX, "-L", self.socket, "kill-server"],
                        stderr=subprocess.DEVNULL)

    def old_server(self, answers):
        server = OldServer(self.path, answers)
        server.start()
        self.addCleanup(server.listener.close)
        return server

    @unittest.skipIf(tmux_version() < (3, 2), "this tmux still reads the old messages")
    def test_text_lost_between_versions_is_not_an_unset_option(self):
        """Marked, yet the client gives no value; it may even exit 0."""
        server = self.old_server({"@plaude_config_dir": (0, "/theirs\n")})
        self.assertEqual(plantui._ask_tmux("tmux", "show-options", "-gqv",
                                           "@plaude_config_dir").stdout, "")
        self.assertIn("another tmux version", self.said())
        self.assertEqual(server.asked[-1], list(plantui.SERVER_PROBE))

    @unittest.skipIf(tmux_version() < (3, 2), "this tmux still reads the old messages")
    def test_error_text_lost_between_versions(self):
        self.old_server({"NAME": (1, "unknown variable: NAME\n")})
        self.assertIn("another tmux version", self.said(lambda: plantui.server_env("NAME")))

    def test_a_client_that_drops_the_text_in_silence(self):
        for status in (0, 1):
            with self.subTest(status=status), mock.patch.object(
                    plantui, "_ask_tmux", return_value=subprocess.CompletedProcess(
                        [], status, "", "")):
                self.assertIn("another tmux version", self.said())

    def test_protocol_mismatch_is_another_version(self):
        self.fake_tmux("echo 'protocol version mismatch (client 8, server 7)' >&2; exit 1")
        said = self.said()
        self.assertIn("whose binary could not be found", said)
        self.assertIn("next: ", said)

    @unittest.skipUnless(os.path.isdir("/proc/self"), "no /proc")
    def test_the_commands_name_the_binary_of_the_server(self):
        """Its own binary answers where the one on PATH hangs. The commands work."""
        other = os.path.join(self.base, "other tmux")
        shutil.copy(TMUX, other)
        self.start_server(other)
        self.fake_tmux("exec sleep 5")
        with mock.patch.object(plantui, "SERVER_TIMEOUT", 0.5):
            first, attach, end = self.said().splitlines()
        self.assertIn("another tmux version, " + other, first)
        call = "{} -L {} ".format(shlex.quote(other), self.socket)
        self.assertTrue(attach.endswith(": " + call + "attach"), attach)
        self.assertIn("ends all its sessions", end)
        self.assertTrue(end.endswith(": " + call + "kill-server"), end)
        listed = [other, "-L", self.socket, "list-sessions"]
        self.assertEqual(subprocess.run(listed, stdout=subprocess.DEVNULL).returncode, 0)
        subprocess.run(shlex.split(end.split(": ", 1)[1]), check=True)
        self.assertNotEqual(subprocess.run(listed, stderr=subprocess.DEVNULL).returncode, 0)

    @unittest.skipUnless(os.path.isdir("/proc/self"), "no /proc")
    def test_a_replaced_binary_still_runs_through_proc(self):
        other = os.path.join(self.base, "tmux")
        shutil.copy(TMUX, other)
        self.start_server(other)
        pid = plantui.server_pid()
        self.assertEqual(plantui.server_binary(pid), other)
        os.remove(other)
        shutil.copy(shutil.which("true"), other)
        binary = plantui.server_binary(pid)
        self.assertEqual(binary, "/proc/{}/exe".format(pid))
        self.assertEqual(plantui._ask_tmux(binary, *plantui.SERVER_PROBE).stdout, "0\n")

    def test_no_reply_in_time(self):
        self.fake_tmux("exec sleep 5")
        with mock.patch.object(plantui, "SERVER_TIMEOUT", 0.5):
            said = self.said()
        self.assertIn("no reply in 0.5 s\nnext: ", said)

    def test_no_permission(self):
        self.fake_tmux("echo 'error connecting to {} (Permission denied)' >&2; exit 1"
                       .format(self.path))
        said = self.said()
        self.assertIn("no permission", said)
        self.assertIn("ls -ld " + self.path, said)

    def test_a_tmux_that_cannot_run(self):
        with mock.patch.dict(os.environ, PATH=self.base):
            said = self.said()
        self.assertIn("tmux cannot run (No such file or directory)\nnext: ", said)

    def test_an_unknown_error_is_shown_as_tmux_said_it(self):
        self.fake_tmux("printf 'some new error\\nand more\\n' >&2; exit 1")
        said = self.said()
        self.assertIn("tmux said: some new error\nnext: ", said)
        self.assertNotIn("and more", said)

    def test_a_server_that_does_not_keep_the_marks(self):
        with mock.patch.object(plantui, "refuse_foreign_server"), \
                mock.patch.object(plantui, "_server_ask", return_value=""), \
                mock.patch.object(plantui, "server_marks", return_value=("", "")):
            said = self.said(plantui.claim_server)
        self.assertIn("it did not keep plaude's marks\nnext: see its options: "
                      "tmux -L {} show-options -g".format(self.socket), said)

    def test_sessions_that_cannot_be_listed_are_not_none(self):
        """`-l` says so, and `-d` keeps the project: it may have live sessions."""
        plans = os.path.join(self.base, "plans")
        tree = os.path.join(plans, "demo")
        os.makedirs(tree)
        answers = (subprocess.CompletedProcess([], 0, "", ""),
                   subprocess.CompletedProcess([], 1, "", "server version is too old for client"),
                   subprocess.TimeoutExpired("tmux", 5))
        for answer in answers:
            with self.subTest(answer=answer), \
                    mock.patch.object(plantui.plantree, "PLANS_DIR", plans), \
                    mock.patch.object(plantui, "_ask_tmux", side_effect=[answer, answer]), \
                    mock.patch("builtins.input", return_value="y"):
                with self.assertRaises(SystemExit) as caught:
                    plantui.delete_instance("demo")
                self.assertIn("did not answer", str(caught.exception))
                self.assertTrue(os.path.isdir(tree))
        with mock.patch.object(plantui.plantree, "PLANS_DIR", plans), \
                mock.patch.object(plantui, "instance_sessions", return_value=None), \
                mock.patch("builtins.print") as shown:
            plantui.list_instances()
        self.assertIn("sessions unknown", str(shown.call_args_list))

    def test_sessions_of_a_server_that_answers_or_is_not_up(self):
        with mock.patch.object(plantui, "instance_socket", return_value=self.socket):
            self.assertEqual(plantui.instance_sessions("any"), [])
            self.start_server(TMUX)
            self.assertEqual(plantui.instance_sessions("any"), ["t"])

    def test_an_empty_answer_of_a_server_that_can_be_heard_is_unset(self):
        self.start_server(TMUX)
        self.assertEqual(plantui.server_marks(), ("", ""))
        self.assertEqual(plantui.server_env("NO_SUCH_NAME"), "")


if __name__ == "__main__":
    unittest.main()

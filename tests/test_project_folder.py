"""The root plan's `cwd:` is where a project's sessions start and what names its memory."""
import json
import os
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import plantree  # noqa: E402
import plantui  # noqa: E402

PLAN = "---\nplan: {}\nproject: p\nstatus: live\n{}title: t\n---\nbody\n"


class ProjectFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tree = os.path.join(self.tmp.name, "tree")
        self.work = os.path.join(os.path.realpath(self.tmp.name), "my_work.d")
        self.sub = os.path.join(self.work, "sub")
        os.makedirs(self.tree)
        os.makedirs(self.sub)

    def plans(self, cwd="", child=""):
        for name, extra in (("a", cwd), ("b", "parent: a\n" + child)):
            with open(os.path.join(self.tree, name + ".md"), "w") as handle:
                handle.write(PLAN.format(name, extra))
        return plantree.load(self.tree)[0]

    def started(self, plans, name="b"):
        with mock.patch.object(plantui, "tmux", return_value=(0, "")) as tmux, \
                mock.patch.object(plantui, "session_exists", return_value=False), \
                mock.patch.object(plantui, "mark_commands", return_value=[]), \
                mock.patch.object(plantui, "install_session_end_hook"), \
                mock.patch.object(plantree, "take_claim"):
            result = plantui.start_session(plans[name], "{path}", None, "/launch", plans)
        return result, list(tmux.call_args[0]) if tmux.called else []

    def test_child_starts_in_the_roots_folder(self):
        (ok, _), argv = self.started(self.plans("cwd: {}\n".format(self.work)))
        self.assertTrue(ok)
        self.assertEqual(argv[argv.index("-c") + 1], self.work)

    def test_one_memory_folder_also_from_a_subfolder(self):
        plans = self.plans("cwd: {}\n".format(self.work), "cwd: {}\n".format(self.sub))
        name = "".join(c if c.isascii() and c.isalnum() else "-" for c in self.work)
        want = os.path.join(os.path.abspath(plantree.claude_dir()), "projects", name, "memory")
        for plan in ("a", "b"):
            _, argv = self.started(plans, plan)
            self.assertEqual(json.loads(argv[argv.index("--settings") + 1]),
                             {"autoMemoryDirectory": want})
            self.assertIn("PLAUDE_MEMORY_DIR=" + want, argv)
            self.assertEqual(argv.count("--settings"), 1)
        self.assertEqual(argv[argv.index("-c") + 1], self.sub)

    def test_no_or_missing_folder_starts_nothing(self):
        for cwd, said in (("", "no project folder"), ("cwd: /no/such\n", "not an existing")):
            (ok, problem), argv = self.started(self.plans(cwd))
            self.assertFalse(ok)
            self.assertIn(said, problem)
            self.assertNotIn("\n", problem)
            self.assertEqual(argv, [])

    def test_opening_without_a_terminal_refuses(self):
        for cwd in ("", "cwd: /no/such\n"):
            self.plans(cwd)
            with mock.patch.object(plantui.sys, "stdin", mock.Mock(isatty=lambda: False)), \
                    self.assertRaises(plantui.Refused):
                plantui.require_folder(self.tree)

    def test_opening_asks_once_and_records(self):
        self.plans()
        tty = mock.Mock(isatty=lambda: True)
        with mock.patch.object(plantui.sys, "stdin", tty), \
                mock.patch.object(plantui.sys, "stdout", tty), \
                mock.patch.object(plantui.os, "getcwd", return_value=self.work), \
                mock.patch("builtins.input", return_value="") as asked:
            plantui.require_folder(self.tree)
            plantui.require_folder(self.tree)
        self.assertEqual(asked.call_count, 1)
        self.assertEqual(plantree.load(self.tree)[0]["a"]["cwd"], self.work)

    def test_an_empty_tree_opens(self):
        plantui.require_folder(self.tree)

    def test_the_tree_asks_too(self):
        plans = self.plans()
        with mock.patch.object(plantui, "text_box", return_value=(self.work, True)):
            self.assertEqual(plantui.ask_folder(None, plans, plans["b"], "/launch"), "")
        self.assertEqual(plantui.node_cwd(plans["b"], plans, "/launch"), self.work)


if __name__ == "__main__":
    unittest.main()

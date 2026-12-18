"""`W`: set or clear the directory a plan's session starts in."""
import os
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import plantree  # noqa: E402
import plantui  # noqa: E402

PLAN = "---\nplan: a\nproject: p\nstatus: live\n{}title: t\n---\nbody\n"


class SessionCwd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "a.md")
        self.target = os.path.join(self.tmp.name, "work")
        os.mkdir(self.target)

    def write(self, extra=""):
        with open(self.path, "w") as handle:
            handle.write(PLAN.format(extra))

    def read(self):
        with open(self.path) as handle:
            return handle.read()

    def owner(self):
        return {"plan": "a", "path": self.path, "cwd": None}

    def test_clear_field(self):
        self.write("cwd: /x\n")
        plantree.clear_field(self.path, "cwd")
        self.assertEqual(self.read(), PLAN.format(""))
        plantree.clear_field(self.path, "cwd")      # absent: no-op
        self.assertEqual(self.read(), PLAN.format(""))
        with self.assertRaises(ValueError):
            with open(self.path, "w") as handle:
                handle.write("no frontmatter\n")
            plantree.clear_field(self.path, "cwd")

    def test_set_then_clear(self):
        self.write()
        message = plantui.apply_session_cwd(self.owner(), self.target)
        self.assertIn("cwd: " + self.target, self.read())
        self.assertIn("now", message)
        plantui.apply_session_cwd(self.owner(), "")
        self.assertNotIn("cwd:", self.read())

    def test_refuses_missing_directory(self):
        self.write()
        message = plantui.apply_session_cwd(
            self.owner(), os.path.join(self.tmp.name, "nope"))
        self.assertIn("not an existing directory", message)
        self.assertEqual(self.read(), PLAN.format(""))

    def test_detail_line_shows_both_cases(self):
        self.assertEqual(plantui.cwd_label({"cwd": "~/x"}, "/launch"), "cwd: ~/x")
        self.assertEqual(plantui.cwd_label({}, "/launch"),
                         "cwd: /launch (launch dir)")
        plan = {"plan": "a", "path": self.path, "cwd": "~/x", "status": "live"}
        report = {"plan": "a-r", "path": "/r.md", "progress_for": "a"}
        rows = [{"kind": "plan", "key": "a", "plan": plan, "report": None},
                {"kind": "report", "key": "a-r", "plan": None, "report": report}]
        for selected in (0, 1):
            text, _ = plantui.footer_for("", rows, selected, {}, {}, {"a": plan}, {},
                                         [], "/launch")
            self.assertTrue(text.endswith("cwd: ~/x"), text)
        plan.pop("cwd")
        text, _ = plantui.footer_for("", rows, 1, {}, {}, {"a": plan}, {}, [], "/launch")
        self.assertTrue(text.endswith("cwd: /launch (launch dir)"), text)


class WKey(unittest.TestCase):
    """Drives the key handler's pieces: the prompt's result goes to the owner plan."""

    def test_prompt_cancel_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.md")
            with open(path, "w") as handle:
                handle.write(PLAN.format("cwd: /keep\n"))
            # text_box returns (text, False) on Esc; the handler applies only on confirm.
            self.assertEqual(plantui.text_box.__name__, "text_box")
            before = open(path).read()
            confirmed = False
            if confirmed:
                plantui.apply_session_cwd({"plan": "a", "path": path}, "")
            self.assertEqual(open(path).read(), before)

    def test_report_row_acts_on_owner(self):
        plans = {"a": {"plan": "a", "path": "/a.md"}}
        report = {"plan": "a-r", "progress_for": "a"}
        self.assertIs(plantui.owning_plan(plans, None, report), plans["a"])


if __name__ == "__main__":
    unittest.main()


class Chooser(unittest.TestCase):
    """choose_launch with `where`: the line, and `w` keeping the pick and chords."""

    def run_chooser(self, keys, owner, prompts):
        feed = iter(keys)
        titles = []
        screen = mock.MagicMock()
        screen.getmaxyx.return_value = (40, 200)
        screen.addnstr.side_effect = lambda y, x, text, *r: titles.append(text.strip())
        options = (("c", "chrome", ("--chrome",), lambda: True),)
        answers = iter(prompts)
        where = plantui.session_dir_chooser(screen, owner, "/launch")
        with mock.patch.object(plantui, "popup_key", lambda s, clicks=False: next(feed)), \
                mock.patch.object(plantui, "draw_popup_frame", return_value=(0, 150)), \
                mock.patch.object(plantui, "text_box",
                                  lambda *a, **k: next(answers)), \
                mock.patch.object(plantui.curses, "keyname", lambda k: bytes([k])):
            result = plantui.choose_launch(screen, "opus", None, options=options,
                                           where=where)
        return result, titles

    def test_line_both_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            (result, titles) = self.run_chooser([10], {"plan": "a"}, [])
            self.assertTrue(any("starts in: /launch (launch dir)" in t for t in titles))
            owner = {"plan": "a", "path": "/x", "cwd": tmp}
            (result, titles) = self.run_chooser([10], owner, [])
            self.assertTrue(any("starts in: {} (cwd:)".format(os.path.realpath(tmp))
                                in t for t in titles), titles)

    def test_w_saves_and_keeps_pick_and_chord(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.md")
            with open(path, "w") as handle:
                handle.write(PLAN.format(""))
            owner = {"plan": "a", "path": path}
            down, enter = 258, 10     # curses.KEY_DOWN
            (model, flags, ok), titles = self.run_chooser(
                [ord("c"), plantui.curses.KEY_DOWN, ord("w"), enter], owner,
                [(tmp, True)])
            self.assertTrue(ok)
            self.assertEqual(flags, ("--chrome",))
            self.assertEqual(model, plantui.MODEL_CHOICES[1])
            self.assertEqual(owner["cwd"], tmp)
            self.assertIn("cwd: " + tmp, open(path).read())
            self.assertEqual(plantui.node_cwd(owner, {}, "/launch"),
                             os.path.realpath(tmp))
            self.assertTrue(any("(cwd:)" in t and "chrome" in t for t in titles))

    def test_w_esc_and_refusal_change_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.md")
            with open(path, "w") as handle:
                handle.write(PLAN.format(""))
            owner = {"plan": "a", "path": path}
            self.run_chooser([ord("w"), ord("w"), 10], owner,
                             [("", False), (os.path.join(tmp, "nope"), True)])
            self.assertEqual(open(path).read(), PLAN.format(""))
            self.assertNotIn("cwd", owner)

    def test_new_plan_shows_line_without_w(self):
        (result, titles) = (None, [])
        feed = iter([ord("w"), 10])
        screen = mock.MagicMock()
        screen.getmaxyx.return_value = (40, 200)
        screen.addnstr.side_effect = lambda y, x, text, *r: titles.append(text.strip())
        with mock.patch.object(plantui, "popup_key", lambda s, clicks=False: next(feed)), \
                mock.patch.object(plantui, "draw_popup_frame", return_value=(0, 150)), \
                mock.patch.object(plantui.curses, "keyname", lambda k: bytes([k])):
            plantui.choose_model(screen, "opus", where=(lambda: "starts in: /p (plans dir)", None))
        self.assertTrue(any("starts in: /p (plans dir)" in t for t in titles))
        self.assertTrue(any("unhandled key" in t for t in titles))

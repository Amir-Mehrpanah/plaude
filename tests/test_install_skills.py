"""install.sh links each skills/<name> into ~/.claude/skills, against a throwaway HOME only:
a fresh install, a second run, a user's own skill, the claude.ai sync's folder, a same-name copy
(identical, then edited), a link pointing elsewhere, and a dangling link of ours. Then the relay
of the shipped skills passes `check --strict` through the installed links."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIPPED = sorted(n for n in os.listdir(os.path.join(TOOLS, "skills"))
                 if os.path.isfile(os.path.join(TOOLS, "skills", n, "SKILL.md")))


class InstallSkills(unittest.TestCase):

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        self.skills = os.path.join(self.home, ".claude", "skills")

    def install(self):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        env.update(HOME=self.home, PLAUDE_TOOLS=TOOLS)
        return subprocess.run(["sh", os.path.join(TOOLS, "install.sh")], env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True,
                              cwd=self.home).stdout

    def target(self, name):
        return os.path.join(TOOLS, "skills", name)

    def linked(self, name):
        path = os.path.join(self.skills, name)
        return os.path.islink(path) and os.readlink(path) == self.target(name)

    def write(self, rel, text):
        path = os.path.join(self.skills, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_ships_the_nine_skills(self):
        self.assertEqual(SHIPPED, ["academic-critique", "academic-presentation", "academic-writing",
                                   "citation-grounding", "kw", "orchestrator", "pedagogical-explanation",
                                   "relay", "rigorous-math"])

    def test_thread_agents_in_both_forms(self):
        """Each role's per-thread copy is written as notes and as braille (used muted)."""
        out = self.install()
        agents = os.path.join(self.home, ".claude", "agents")
        for name in ("\u266b\u266a-implementer", "\u2807-implementer", "\u266a-planner",
                     "\u2801-planner", "\u28ff-auditor"):
            path = os.path.join(agents, name + ".md")
            self.assertTrue(os.path.isfile(path), out)
            with open(path, encoding="utf-8") as handle:
                self.assertIn("\nname: " + name + "\n", handle.read())

    def test_fresh_then_idempotent(self):
        out = self.install()
        for name in SHIPPED:
            self.assertTrue(self.linked(name), out)
            self.assertTrue(os.path.isfile(os.path.join(self.skills, name, "SKILL.md")))
        listing = sorted(os.listdir(self.skills))
        out = self.install()
        for name in SHIPPED:
            self.assertIn("already        " + os.path.join(self.skills, name), out)
        self.assertEqual(sorted(os.listdir(self.skills)), listing)

    def test_user_skill_and_synced_folder_are_kept(self):
        self.write("mine/SKILL.md", "---\nname: mine\n---\nmy own\n")
        self.write("synced/org_acct/relay/SKILL.md", "synced copy\n")
        self.write(".trash/x/old/SKILL.md", "trashed\n")
        self.install()
        self.install()
        with open(os.path.join(self.skills, "mine", "SKILL.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "---\nname: mine\n---\nmy own\n")
        self.assertFalse(os.path.islink(os.path.join(self.skills, "mine")))
        with open(os.path.join(self.skills, "synced", "org_acct", "relay", "SKILL.md")) as handle:
            self.assertEqual(handle.read(), "synced copy\n")
        self.assertTrue(os.path.isfile(os.path.join(self.skills, ".trash", "x", "old", "SKILL.md")))
        self.assertTrue(self.linked("relay"))

    def test_identical_copy_is_replaced_and_kept_aside(self):
        shutil.copytree(self.target("relay"), os.path.join(self.skills, "relay"),
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        os.makedirs(os.path.join(self.skills, "relay", "scripts", "__pycache__"), exist_ok=True)
        out = self.install()
        self.assertTrue(self.linked("relay"), out)
        aside = os.path.join(self.home, ".claude", "skills.before-plaude-install", "relay", "SKILL.md")
        self.assertTrue(os.path.isfile(aside))

    def test_edited_copy_and_foreign_link_are_left(self):
        shutil.copytree(self.target("relay"), os.path.join(self.skills, "relay"))
        self.write("relay/SKILL.md", "edited\n")
        elsewhere = os.path.join(self.home, "elsewhere", "orchestrator")
        os.makedirs(elsewhere)
        os.symlink(elsewhere, os.path.join(self.skills, "orchestrator"))
        out = self.install()
        self.assertIn("differs from", out)
        with open(os.path.join(self.skills, "relay", "SKILL.md")) as handle:
            self.assertEqual(handle.read(), "edited\n")
        self.assertEqual(os.readlink(os.path.join(self.skills, "orchestrator")), elsewhere)

    def test_dangling_link_of_ours_is_removed_others_kept(self):
        os.makedirs(self.skills)
        ours = os.path.join(self.skills, "gone")
        theirs = os.path.join(self.skills, "theirs")
        os.symlink(os.path.join(TOOLS, "skills", "gone"), ours)
        os.symlink(os.path.join(self.home, "nowhere"), theirs)
        self.install()
        self.assertFalse(os.path.lexists(ours))
        self.assertTrue(os.path.islink(theirs))

    def test_relay_checks_strict_through_the_links(self):
        self.install()
        relay = os.path.join(self.skills, "relay", "scripts", "relay.py")
        env = dict(os.environ, HOME=self.home)
        env.pop("RELAY_SKILL_ROOTS", None)
        done = subprocess.run([sys.executable, "-I", relay, "check", "--strict"], env=env,
                              cwd=self.home, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertNotIn("shadowed", done.stdout)


if __name__ == "__main__":
    unittest.main()

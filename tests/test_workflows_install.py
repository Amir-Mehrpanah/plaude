"""install.sh links every workflows/*.js, not only the ones it names today. The two per-script
install tests (test_step_loop, test_round) stay; this one fails when a script is added without an
install.sh line. The second test shows that on a scratch copy of the repo."""
import glob
import os
import shutil
import subprocess
import tempfile
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def install(tools, home):
    """Run tools/install.sh with HOME=home; return its combined output."""
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
    env.update(HOME=home, PLAUDE_TOOLS=tools)
    done = subprocess.run(["bash", os.path.join(tools, "install.sh")], env=env,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, universal_newlines=True)
    return done.stdout


def unlinked(tools, home):
    """Names of tools/workflows/*.js that home's ~/.claude/workflows does not link to them."""
    missing = []
    for script in sorted(glob.glob(os.path.join(tools, "workflows", "*.js"))):
        link = os.path.join(home, ".claude", "workflows", os.path.basename(script))
        if not (os.path.islink(link) and os.path.realpath(link) == os.path.realpath(script)):
            missing.append(os.path.basename(script))
    return missing


class WorkflowsInstall(unittest.TestCase):
    def test_every_workflow_script_is_linked(self):
        self.assertTrue(glob.glob(os.path.join(ROOT, "workflows", "*.js")))
        with tempfile.TemporaryDirectory() as home:
            out = install(ROOT, home)
            self.assertEqual(unlinked(ROOT, home), [], out)

    def test_an_unlisted_script_is_caught(self):
        with tempfile.TemporaryDirectory() as scratch, tempfile.TemporaryDirectory() as home:
            tools = os.path.join(scratch, "tools")
            shutil.copytree(ROOT, tools, ignore=shutil.ignore_patterns(".git", ".claude"))
            with open(os.path.join(tools, "workflows", "x.js"), "w") as handle:
                handle.write("// scratch\n")
            install(tools, home)
            self.assertEqual(unlinked(tools, home), ["x.js"])


if __name__ == "__main__":
    unittest.main()

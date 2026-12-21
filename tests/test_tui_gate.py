"""tests/run.sh runs every tui test or fails: the Agent SDK is linked from the installed
copy, never downloaded, and plaude-land refuses when it cannot be had."""
import json
import os
import shutil
import subprocess
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)
from test_land import LAND, LandCase, run

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = "node_modules/@anthropic-ai/claude-agent-sdk"


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


@unittest.skipUnless(shutil.which("node"), "no node on PATH")
class Gate(LandCase):
    """A small repo with this checkout's run.sh and sdk.sh, one Python test and one tui
    test that imports the SDK; a fake HOME holds the installed copy."""

    def setUp(self):
        super(Gate, self).setUp()
        for name in ("tests/run.sh", "tui/test/sdk.sh", "tui/.gitignore"):
            os.makedirs(os.path.dirname(os.path.join(self.wt1, name)), exist_ok=True)
            shutil.copy(os.path.join(TOOLS, name), os.path.join(self.wt1, name))
        self.tui = os.path.join(self.wt1, "tui")
        put(self.wt1 + "/.gitignore", "__pycache__/\n")
        put(self.wt1 + "/tests/test_one.py", "import unittest\nclass T(unittest.TestCase):\n    def test(self): pass\n")
        put(self.tui + "/package.json", '{"type": "module"}')
        put(self.tui + "/package-lock.json", json.dumps({"packages": {SDK: {"version": "1.2.3"}}}))
        put(self.tui + "/src/app.js", "export { ok } from '@anthropic-ai/claude-agent-sdk';\n")
        put(self.tui + "/test/app.test.js", "import test from 'node:test';\nimport { ok } from '../src/app.js';\n"
                                            "test('needs the sdk', () => { if (!ok) throw Error(); });\n")
        self.git(self.wt1, "add", ".")
        self.commit(self.wt1, "the gate")
        self.git(self.main, "config", "plaude.land.test", "sh tests/run.sh")
        self.home = os.path.join(self.tmp, "home")
        self.installed = self.home + "/.claude/tools/tui/node_modules"
        # npm that only logs: whatever it is asked must be --offline.
        self.npm_log = os.path.join(self.tmp, "npm.log")
        self.bin = os.path.join(self.tmp, "bin")
        put(self.bin + "/npm", '#!/bin/sh\necho "$*" >> "{}"\necho "npm error code ENOTCACHED"\nexit 1\n'.format(self.npm_log))
        os.chmod(self.bin + "/npm", 0o755)
        self.env = {"HOME": self.home, "PLAUDE_TOOLS": "", "PATH": self.bin + os.pathsep + os.environ["PATH"]}

    def install(self, version="1.2.3"):
        base = os.path.join(os.path.dirname(self.installed), SDK)
        put(base + "/package.json", json.dumps(
            {"name": "@anthropic-ai/claude-agent-sdk", "version": version, "type": "module", "main": "sdk.js"}))
        put(base + "/sdk.js", "export const ok = true;\n")

    def suite(self, **env):
        return run(["sh", "tests/run.sh"], self.wt1, dict(self.env, **env))

    def test_missing_sdk_is_linked_and_nothing_is_skipped(self):
        self.install()
        r = self.suite()
        self.assertEqual(r.returncode, 0, r.out + r.err)
        self.assertRegex(r.out, r"(?m)^\S+ pass 1$")
        self.assertRegex(r.out, r"(?m)^\S+ skipped 0$")
        self.assertEqual(self.git(self.wt1, "status", "--porcelain"), "")
        self.assertFalse(os.path.exists(self.npm_log))
        # an npm ci here empties node_modules: that must not be the installed copy
        self.assertFalse(os.path.islink(self.tui + "/node_modules"))

    def test_hand_made_link_is_ignored_by_git_and_used(self):
        self.install()
        os.symlink(self.installed, self.tui + "/node_modules")
        self.assertEqual(self.git(self.wt1, "status", "--porcelain"), "")
        self.assertEqual(self.suite().returncode, 0)
        self.assertTrue(os.path.islink(self.tui + "/node_modules"))

    def test_a_dangling_link_is_replaced(self):
        self.install()
        os.symlink(self.tmp + "/gone", self.tui + "/node_modules")
        r = self.suite()
        self.assertEqual(r.returncode, 0, r.out + r.err)

    def refused(self, reason):
        r = self.suite()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(reason, r.err)
        r = run([LAND], self.wt1, self.env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("LAND-FAIL tests failed", r.out)
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), self.git(self.main, "rev-parse", "main"))
        with open(self.npm_log) as handle:
            for call in handle.read().splitlines():
                self.assertIn("ci --offline", call)

    def test_unobtainable_sdk_fails_the_run_and_the_landing(self):
        self.refused("node_modules has none; npm ci --offline failed: npm error code ENOTCACHED")

    def test_another_version_is_not_used_or_changed(self):
        self.install("1.0.0")
        os.symlink(self.installed, self.tui + "/node_modules")
        self.refused("needs 1.2.3")
        self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(self.installed), SDK, "sdk.js")))

    def test_a_real_node_modules_of_another_version_is_kept(self):
        # npm ci empties node_modules before it fails, as this stub does
        put(self.bin + "/npm", '#!/bin/sh\necho "$*" >> "{}"\nrm -rf node_modules/* node_modules/.[!.]*\nexit 1\n'.format(self.npm_log))
        self.install("1.0.0")
        shutil.copytree(self.installed, self.tui + "/node_modules")
        self.install()
        r = self.suite()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("tui/node_modules is in the way: a real directory with 1.0.0", r.err)
        self.assertTrue(os.path.isfile(os.path.join(self.tui, SDK, "sdk.js")))
        self.assertFalse(os.path.exists(self.npm_log))

    def test_lands_when_linked(self):
        self.install()
        r = run([LAND], self.wt1, self.env)
        self.assertIn("LANDED", r.out, r.err)

    def test_no_node_fails(self):
        for name in ("sh", "dirname"):
            os.symlink(shutil.which(name), os.path.join(self.bin, name))
        r = self.suite(PATH=self.bin)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no node on PATH", r.err)


class NoSkips(unittest.TestCase):
    def test_no_tui_test_skips_itself_for_a_missing_sdk(self):
        r = subprocess.run(["grep", "-rlE", "not importable|not installed in this checkout", os.path.join(TOOLS, "tui", "test"),
                            "--include=*.test.js"], stdout=subprocess.PIPE)
        self.assertEqual(r.stdout.decode(), "", "import app.js plainly: tests/run.sh provides the SDK")


if __name__ == "__main__":
    unittest.main()

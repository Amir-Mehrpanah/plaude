"""hermetic.copy_checkout: a copy of the checkout, also where a sandbox masks paths in it."""
import os
import subprocess
import tempfile
import unittest
import hermetic
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)


class CopyCheckout(unittest.TestCase):
    def setUp(self):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.checkout, self.to = (os.path.join(base.name, name) for name in ("checkout", "to"))
        os.mkdir(self.checkout)
        for name, text in (("bin/run", "old"), ("gone", "x"), ("new.py", "new"), (".zshrc", ""),
                           (".bashrc", ""), ("__pycache__/a.pyc", "x")):
            path = os.path.join(self.checkout, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as handle:
                handle.write(text)
        os.chmod(os.path.join(self.checkout, "bin/run"), 0o755)
        os.symlink("bin/run", os.path.join(self.checkout, "link"))
        os.chmod(os.path.join(self.checkout, ".bashrc"), 0)
        os.mkfifo(os.path.join(self.checkout, ".gitconfig"))  # for a device, which only root can make

    def copied(self):
        hermetic.copy_checkout(self.to, self.checkout)
        self.assertEqual(os.readlink(os.path.join(self.to, "link")), "bin/run")
        self.assertTrue(os.access(os.path.join(self.to, "bin/run"), os.X_OK))
        with open(os.path.join(self.to, "bin/run")) as handle:
            text = handle.read()
        return text, {os.path.relpath(os.path.join(folder, name), self.to)
                      for folder, _, names in os.walk(self.to) for name in names}

    @unittest.skipIf(os.geteuid() == 0, "root reads every file")
    def test_with_git(self):
        def git(*args):
            subprocess.run(["git", "-C", self.checkout, *args], check=True)
        git("init", "-q")
        with open(os.path.join(self.checkout, ".gitignore"), "w") as handle:
            handle.write("__pycache__/\n")
        git("add", "bin", "gone", "link", ".gitignore")
        os.remove(os.path.join(self.checkout, "gone"))
        with open(os.path.join(self.checkout, "bin/run"), "w") as handle:
            handle.write("edited")
        self.assertEqual(self.copied(), ("edited", {"bin/run", "link", "new.py", ".zshrc", ".gitignore"}))

    @unittest.skipIf(os.geteuid() == 0, "root reads every file")
    def test_without_git(self):
        self.assertEqual(self.copied(), ("old", {"bin/run", "gone", "link", "new.py", ".zshrc"}))


if __name__ == "__main__":
    unittest.main()

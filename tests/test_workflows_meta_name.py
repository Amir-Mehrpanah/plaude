"""Every workflows/*.js declares meta.name equal to its file stem, so the name a saved workflow is
invoked by is the same whether Claude Code resolves it from the file or from meta. Text only."""
import glob
import os
import re
import unittest
import notifyguard  # noqa: F401  (stub notifier and sound player for every test)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
META = re.compile(r"export\s+const\s+meta\s*=\s*\{")
NAME = re.compile(r"""\bname\s*:\s*(['"`])([^'"`]*)\1""")


def meta_name(text):
    """The first name: value after `export const meta = {`, or None."""
    opened = META.search(text)
    found = NAME.search(text, opened.end()) if opened else None
    return found.group(2) if found else None


class WorkflowMetaName(unittest.TestCase):
    def test_meta_name_is_file_stem(self):
        scripts = sorted(glob.glob(os.path.join(ROOT, "workflows", "*.js")))
        self.assertTrue(scripts)
        for script in scripts:
            with open(script, encoding="utf-8") as f:
                name = meta_name(f.read())
            stem = os.path.splitext(os.path.basename(script))[0]
            self.assertEqual(name, stem, "%s: meta.name is %r, file stem is %r" % (script, name, stem))

    def test_reads_the_first_name(self):
        self.assertEqual(meta_name("export const meta = {\n  name: 'a',\n  x: { name: 'b' } }"), "a")
        self.assertIsNone(meta_name("const x = { name: 'a' }"))


if __name__ == "__main__":
    unittest.main()

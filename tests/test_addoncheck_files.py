"""The file checks of the add-on checker (kdk-only)."""

import os
import unittest

from addons import AddonCase, clean_files


class TestUnwanted(AddonCase):
    """Git, development and documentation files."""

    def test_git_files(self):
        """The .github/ folder and .gitignore are git files, one row each."""
        files = {**clean_files(), ".github/workflows/ci.yml": "on: push\n", ".gitignore": "*.pyc\n"}
        self.assertEqual(sorted(r["subject"] for r in self.rows(files, "files.git")), [".github/", ".gitignore"])

    def test_dev_folder_once(self):
        """A tests/ folder is one row, and its files get no whitelist row."""
        files = {**clean_files(), "tests/test_x.py": "", "tests/data.bin": ""}
        self.assertEqual(self.rules(files, "files."), ["files.dev"])

    def test_dev_files(self):
        """pyproject.toml and a .pyc are development files."""
        files = {**clean_files(), "pyproject.toml": "", "resources/lib/x.pyc": b"\x00"}
        self.assertEqual(sorted(r["subject"] for r in self.rows(files, "files.dev")),
                         ["pyproject.toml", "resources/lib/x.pyc"])

    def test_setup_py_below_the_root(self):
        """A setup.py below the root counts only when it imports a packaging tool."""
        files = {**clean_files(), "setup.py": "x = 1\n", "resources/lib/dialogs/setup.py": "import xbmcgui\n",
                 "resources/lib/zone/setup.py": "from setuptools import setup\nsetup()\n",
                 "resources/lib/enum/setup.py": "import distutils.core\n", "resources/lib/old/setup.py": "print 'x'\n",
                 "resources/lib/zone/setup.cfg": ""}
        self.assertEqual(sorted(r["subject"] for r in self.rows(files, "files.dev")),
                         ["resources/lib/enum/setup.py", "resources/lib/zone/setup.cfg", "resources/lib/zone/setup.py",
                          "setup.py"])

    def test_dev_files_reviewers_ask_about(self):
        """Lock, coverage, IDE, art source, checklist, agent and to-do files are flagged."""
        files = {**clean_files(), "poetry.lock": "", "codecov.yml": "", ".project": "", "art.xcf": b"\x00",
                 "PUBLICATION_CHECKLIST.md": "", "Makefile": "", "AGENTS.md": "", "CLAUDE.md": "",
                 "CONTRIBUTING.md": "", "TODO.md": ""}
        self.assertEqual(sorted(r["subject"] for r in self.rows(files, "files.")),
                         [".project", "AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "Makefile",
                          "PUBLICATION_CHECKLIST.md", "TODO.md", "art.xcf", "codecov.yml", "poetry.lock"])

    def test_empty_init(self):
        """An __init__.py with only comments is a hint; one with code or a docstring is not."""
        files = {**clean_files(), "resources/__init__.py": "# package\n", "resources/lib/__init__.py": "",
                 "resources/lib/sub/__init__.py": '"""Helpers."""\n', "resources/lib/pkg/__init__.py": "X = 1\n"}
        self.assertEqual(sorted(r["subject"] for r in self.rows(files, "files.empty-init")),
                         ["resources/__init__.py", "resources/lib/__init__.py"])

    def test_bundled_code_keeps_its_packaging(self):
        """A bundled package's setup.py is left alone; its __pycache__ is not."""
        files = {**clean_files(), "resources/lib/requests/__init__.py": "", "resources/lib/requests/setup.py": "",
                 "resources/lib/requests/__pycache__/x.pyc": b"\x00"}
        self.assertEqual([r["subject"] for r in self.rows(files, "files.dev")],
                         ["resources/lib/requests/__pycache__/"])

    def test_docs_and_examples(self):
        """A docs/ folder and an example script warn."""
        files = {**clean_files(), "docs/readme.md": "", "example_use.py": ""}
        self.assertEqual(self.rules(files, "files.dev-docs"), ["files.dev-docs", "files.dev-docs"])

    def test_unreached(self):
        """Unreached own Python warns; package markers, bundled code and dev files pass."""
        files = {**clean_files(), "resources/lib/tool.py": "x = 1\n", "resources/lib/old/__init__.py": "def f():\n    pass\n",
                 "resources/lib/pkg/__init__.py": '"""Pkg."""\n__all__ = ["a"]\n', "setup.py": "",
                 "example_use.py": "", "docs/conf.py": "", "resources/lib/requests/__init__.py": "",
                 "resources/lib/requests/help.py": ""}
        self.assertEqual(sorted(r["subject"] for r in self.rows(files, "files.unreached")),
                         ["resources/lib/old/__init__.py", "resources/lib/tool.py"])

    def test_tests_config(self):
        """A shipped .tests-config.json is an error."""
        self.assertEqual(self.rules({**clean_files(), ".tests-config.json": "{}"}, "files.tests"),
                         ["files.tests-config"])


class TestEndingsAndModes(AddonCase):
    """Whitelisted endings, executables and binaries."""

    def test_whitelist(self):
        """A .bin file warns; a module skips the whitelist."""
        self.assertEqual(self.rules({**clean_files(), "resources/data.bin": ""}, "files.white"), ["files.whitelist"])
        files = {**clean_files("script.module.x"), "resources/data.bin": ""}
        self.assertEqual(self.rules(files, "files.white", folder="script.module.x"), [])

    def test_executable_from_the_tree(self):
        """A 100755 blob in --tree output is executable, with the add-on folder prefix stripped."""
        tree = os.path.join(self.tmp, "tree.txt")
        with open(tree, "w", encoding="utf-8") as f:
            f.write("100644 blob aaa\tscript.test/addon.xml\n100755 blob bbb\tscript.test/default.py\n")
        rows = self.rows(clean_files(), "files.executable", tree=tree)
        self.assertEqual([r["subject"] for r in rows], ["default.py"])

    def test_every_file_executable_is_a_drive_without_modes(self):
        """When every file reads executable the check is skipped with a notice."""
        path = self.make(clean_files())
        for root, _, names in os.walk(path):
            for name in names:
                os.chmod(os.path.join(root, name), 0o755)
        result = self.run_check({})
        self.assertFalse([r for rows in result["issues"].values() for r in rows if r["rule"] == "files.executable"])
        self.assertTrue(any("executable" in n for n in result["notices"]))

    def test_binary_by_magic(self):
        """A file starting with the ELF magic is a binary whatever its name."""
        files = {**clean_files(), "resources/lib/helper": b"\x7fELF\x02\x01"}
        self.assertEqual(self.rules(files, "files.binary"), ["files.binary"])


class TestNamesAndParsing(AddonCase):
    """Case clashes, non-ASCII names, XML, JSON and nested add-ons."""

    def test_case_clash(self):
        """Two files that differ only by case."""
        files = {**clean_files(), "resources/Data.txt": "", "resources/data.txt": ""}
        self.assertEqual(self.rules(files, "files.case"), ["files.case-clash"])

    def test_non_ascii_name(self):
        """A file name with non-ASCII characters is a hint."""
        self.assertEqual(self.rules({**clean_files(), "resources/caf" + chr(0xE9) + ".txt": ""}, "files.non"),
                         ["files.non-ascii-name"])

    def test_bad_xml_and_json(self):
        """Malformed XML and JSON each give a row at their line."""
        files = {**clean_files(), "resources/bad.xml": '<?xml version="1.0"?>\n<a>\n<b></a>',
                 "resources/bad.json": '{\n"a": }'}
        rows = self.rows(files, "files.")
        self.assertEqual(sorted((r["rule"], r["line"]) for r in rows), [("files.json-invalid", 2),
                                                                        ("files.xml-invalid", 3)])

    def test_text_format(self):
        """XML without declaration or with CRLF warns; BOM or CRLF elsewhere hints, .po skipped."""
        files = {**clean_files(), "resources/a.xml": "<a/>\n", "resources/b.xml": '<?xml version="1.0"?>\r\n<b/>\r\n',
                 "resources/c.json": b'\xef\xbb\xbf{"a": 1}\r\n', "resources/d.xml": '<?xml version="1.0"?>\n<d/>\n',
                 "resources/language/resource.language.en_gb/strings.po": "msgid \"\"\r\nmsgstr \"\"\r\n"}
        rows = self.rows(files, "files.text")
        self.assertEqual([(r["subject"], r["severity"]) for r in rows],
                         [("resources/a.xml", "warning"), ("resources/b.xml", "warning"),
                          ("resources/c.json", "hint")])

    def test_lowercase_names(self):
        """Upper-case names give one row; README, NOTICE, LICENSE and skin windows pass."""
        files = {**clean_files(), "README.md": "", "NOTICE.txt": "",
                 "resources/skins/Default/720p/script-test-DialogInfo.xml": '<?xml version="1.0"?>\n<x/>\n',
                 "resources/lib/Api.py": "", "resources/lib/Models/item.py": "", "resources/media/Logo.png": b"\x00",
                 "resources/media/Back.png": b"\x00"}
        rows = self.rows(files, "files.lowercase")
        self.assertEqual(len(rows), 1)
        self.assertIn("Upper-case letters in resources/lib/Api.py, resources/lib/Models/, resources/media/Back.png "
                      "and 1 more", rows[0]["message"])

    def test_nested_addon(self):
        """A folder holding its own addon.xml."""
        files = {**clean_files(), "extra/addon.xml": "<addon/>"}
        self.assertEqual(self.rules(files, "files.nested"), ["files.nested-addon"])


if __name__ == "__main__":
    unittest.main()

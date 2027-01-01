"""The <import> checks of the add-on checker (kdk-only)."""

import unittest

from addons import IMPORTS, AddonCase, addon_xml, clean_files, index_entry


def with_import(line: str, base: str = IMPORTS) -> dict:
    """Clean files whose addon.xml adds the import line."""
    return clean_files(imports=base + "\n    " + line)


class TestCore(AddonCase):
    """Core imports against the branch's floor, ceiling and advised version."""

    def test_python_2(self):
        """xbmc.python below 3.0.0, which is also below omega's floor."""
        files = clean_files(imports='    <import addon="xbmc.python" version="2.25.0"/>')
        self.assertEqual(self.rules(files, "deps."), ["deps.abi-below-min", "deps.python-below-3"])

    def test_gui_below_the_floor(self):
        """xbmc.gui 5.14.0 on omega, whose floor is 5.17.0."""
        self.assertEqual(self.rules(with_import('<import addon="xbmc.gui" version="5.14.0"/>'), "deps.abi"),
                         ["deps.abi-below-min"])

    def test_gui_above_the_first_release(self):
        """xbmc.gui 5.18.0 on omega, which shipped 5.17.0; a lower minversion makes it fine."""
        self.assertEqual(self.rules(with_import('<import addon="xbmc.gui" version="5.18.0"/>'), "deps.abi"),
                         ["deps.abi-above-branch"])
        line = '<import addon="xbmc.gui" version="5.18.0" minversion="5.17.0"/>'
        self.assertEqual(self.rules(with_import(line), "deps.abi"), [])

    def test_not_advised(self):
        """xbmc.python 3.0.0 on omega is a hint; on matrix it is the advised one."""
        self.assertEqual(self.rules(clean_files(), "deps.not-advised"), ["deps.not-advised"])
        self.assertEqual(self.rules(clean_files(), "deps.not-advised", release="matrix"), [])

    def test_advice_above_the_ceiling_is_dropped(self):
        """Matrix advises xbmc.json 12.4.0 while its first release shipped 12.2.1."""
        files = with_import('<import addon="xbmc.json" version="6.0.0"/>')
        self.assertEqual(self.rules(files, "deps.not-advised", release="matrix"), [])

    def test_q_takes_its_own_core_versions(self):
        """Q takes xbmc.gui 5.19.0 and advises xbmc.python 3.1.3; Piers stops at 5.18.0."""
        files = with_import('<import addon="xbmc.gui" version="5.19.0"/>')
        self.assertEqual(self.rules(files, "deps.abi", release="q"), [])
        self.assertEqual(self.rules(files, "deps.abi", release="piers"), ["deps.abi-above-branch"])
        self.assertEqual(self.rules(clean_files(), "deps.not-advised", release="q"), ["deps.not-advised"])

    def test_piers_advises_its_branch_versions(self):
        """Piers advises xbmc.python 3.1.1: 3.0.2 gets advice, 3.1.1 none."""
        older = clean_files(imports='    <import addon="xbmc.python" version="3.0.2"/>')
        advised = clean_files(imports='    <import addon="xbmc.python" version="3.1.1"/>')
        self.assertEqual(self.rules(older, "deps.not-advised", release="piers"), ["deps.not-advised"])
        self.assertEqual(self.rules(advised, "deps.not-advised", release="piers"), [])

    def test_q_named_in_messages(self):
        """A message names Q by its number as well as its letter."""
        files = with_import('<import addon="xbmc.gui" version="5.20.0"/>')
        message = self.rows(files, "deps.abi", release="q")[0]["message"]
        self.assertIn("which the first release of Kodi 23 (Q) ships", message)

    def test_core_without_version(self):
        """A core import without a version is an error."""
        files = clean_files(imports='    <import addon="xbmc.python"/>')
        rows = self.rows(files, "deps.no-version")
        self.assertEqual([r["severity"] for r in rows], ["error"])


class TestModules(AddonCase):
    """Other imports against the branch's list."""

    def test_unavailable_and_optional(self):
        """A module the branch lacks is an error unless optional."""
        self.write_index("omega")
        self.assertEqual(self.rules(with_import('<import addon="script.module.nope" version="1.0.0"/>'),
                                    "deps.unavail"), ["deps.unavailable"])
        line = '<import addon="script.module.nope" version="1.0.0" optional="true"/>'
        self.assertEqual(self.rules(with_import(line), "deps.unavail"), [])

    def test_version_above_what_the_branch_holds(self):
        """A module needed at 2.0.0 while the branch holds 1.5.0."""
        self.write_index("omega", index_entry("script.module.foo", "1.5.0"))
        self.assertEqual(self.rules(with_import('<import addon="script.module.foo" version="2.0.0"/>'), "deps.v"),
                         ["deps.version-unavailable"])

    def test_module_without_version(self):
        """A module import without a version is a warning."""
        self.write_index("omega", index_entry("script.module.foo", "1.5.0"))
        rows = self.rows(with_import('<import addon="script.module.foo"/>'), "deps.no-version")
        self.assertEqual([r["severity"] for r in rows], ["warning"])

    def test_simplejson(self):
        """script.module.simplejson warns."""
        self.write_index("omega", index_entry("script.module.simplejson", "3.0.0"))
        self.assertEqual(self.rules(with_import('<import addon="script.module.simplejson" version="3.0.0"/>'),
                                    "deps.simple"), ["deps.simplejson"])


class TestExtensions(AddonCase):
    """Imports an extension point needs, and imports nothing needs."""

    def test_script_without_python(self):
        """xbmc.python.script needs xbmc.python."""
        files = clean_files(imports='    <import addon="script.module.foo" version="1.0.0"/>')
        self.assertEqual(self.rules(files, "deps.extension"), ["deps.extension-import"])

    def test_unneeded_core(self):
        """xbmc.addon, and xbmc.gui without window XML, are hints."""
        files = with_import('<import addon="xbmc.addon" version="21.0.0"/>')
        self.assertEqual(self.rules(files, "deps.unneeded"), ["deps.unneeded-core"])
        files = with_import('<import addon="xbmc.gui" version="5.17.0"/>')
        self.assertEqual(self.rules(files, "deps.unneeded"), ["deps.unneeded-core"])
        files["resources/skins/Default/1080i/main.xml"] = "<window/>"
        self.assertEqual(self.rules(files, "deps.unneeded"), [])


class TestResources(AddonCase):
    """Add-ons that resource:// paths load from and addon.xml does not import."""

    WINDOW = "resources/skins/Default/1080i/main.xml"
    ICONS = "resource://resource.images.icons/moon/"

    def resource_rows(self, files: dict) -> list[tuple]:
        """File name, line, subject and severity of each row of the rule."""
        return [(r["file"].rsplit("/", 1)[-1], r["line"], r["subject"], r["severity"])
                for r in self.rows({**clean_files(), **files}, "deps.undeclared-resource")]

    def test_window_and_code(self):
        """Paths in window XML and Python share one row per add-on, at the first, with a count."""
        window = (f'<window>\n<texture fallback="{self.ICONS}a.png">{self.ICONS}$INFO[Window.Property(Icon)].png'
                  f'</texture>\n<texture>$INFO[ListItem.Studio,{self.ICONS},.png]</texture>\n</window>')
        code = f"import os\nICON = '{self.ICONS}' + os.sep\nFONT = f'resource://resource.font.x/{{ICON}}'\n"
        files = {self.WINDOW: window, "resources/lib/main.py": code}
        self.assertEqual(self.resource_rows(files), [("main.py", 2, "resource.images.icons", "warning"),
                                                     ("main.py", 3, "resource.font.x", "warning")])
        messages = [r["message"] for r in self.rows({**clean_files(), **files}, "deps.undeclared-resource")]
        self.assertIn("used 3 times", messages[0])
        self.assertNotIn("times", messages[1])

    def test_checked_first(self):
        """An add-on tested for with HasAddon or AddonIsEnabled is a hint."""
        for test in ("System.HasAddon(resource.images.icons)", "system.addonisenabled(resource.images.icons)"):
            with self.subTest(test):
                window = f"<window>\n<visible>{test}</visible>\n<texture>{self.ICONS}a.png</texture>\n</window>"
                self.assertEqual(self.resource_rows({self.WINDOW: window}),
                                 [("main.xml", 3, "resource.images.icons", "hint")])

    def test_imported(self):
        """An import covers the paths, an optional one too."""
        window = f"<window><texture>{self.ICONS}a.png</texture></window>"
        for optional in ("", ' optional="true"'):
            with self.subTest(optional):
                files = with_import(f'<import addon="resource.images.icons" version="1.0.0"{optional}/>')
                self.assertEqual(self.resource_rows({**files, self.WINDOW: window}), [])

    def test_xml_kodi_reads(self):
        """Paths in window XML and settings.xml count, those in a data file do not."""
        text = f'<settings>\n<setting id="Icons.path" type="string">{self.ICONS}</setting>\n</settings>'
        for rel, rows in (("resources/settings.xml", 1), (self.WINDOW, 1), ("resources/lib/template.xml", 0)):
            with self.subTest(rel):
                self.assertEqual(len(self.resource_rows({"resources/settings.xml": "<settings/>",
                                                         self.WINDOW: "<window/>", rel: text})), rows)

    def test_left_out(self):
        """Runtime ids, comments, docstrings, test files, its own id and Kodi's add-ons pass."""
        window = ("<window><!-- resource://resource.images.a/b.png --><texture>resource://$INFO[Skin.String(x)]/b.png"
                  "</texture><texture>resource://resource.images.$VAR[y]/b.png</texture>"
                  "<texture>resource://script.test/b.png</texture></window>")
        code = ("'''Reads resource://resource.images.b/x.png.'''\n# resource://resource.images.c/x.png\n"
                "def icon(pack):\n    '''Icon from resource://resource.images.d/x.png.'''\n"
                "    return ['resource://%s/x.png' % pack, f'resource://{pack}/x.png', 'resource://' + pack + '/x.png',\n"
                "            'resource://resource.images.' + pack + '/x.png',\n"
                "            'resource://resource.images.weathericons.default/32.png']\n")
        files = {self.WINDOW: window, "resources/lib/main.py": code,
                 "tests/test_icons.py": "A = 'resource://resource.images.e/x.png'\n"}
        self.assertEqual(self.resource_rows(files), [])


class TestConsumers(AddonCase):
    """A module nothing in the repo imports."""

    def module(self) -> dict:
        """Files of a module add-on."""
        xml = addon_xml("script.module.foo").replace(
            '<extension point="xbmc.python.script" library="default.py"/>',
            '<extension point="xbmc.python.module" library="lib"/>')
        return {**clean_files("script.module.foo"), "addon.xml": xml, "lib/foo/__init__.py": ""}

    def test_module_without_consumer(self):
        """No add-on on any branch imports it."""
        self.write_all_indexes()
        self.assertEqual(self.rules(self.module(), "deps.module", folder="script.module.foo"),
                         ["deps.module-no-consumer"])

    def test_consumer_on_an_older_branch(self):
        """An add-on on matrix imports it; one on leia, a Python 2 branch, does not count."""
        user = index_entry("plugin.x", "1.0.0", imports=["script.module.foo"])
        self.write_all_indexes(("matrix", user))
        self.assertEqual(self.rules(self.module(), "deps.module", folder="script.module.foo"), [])
        self.write_all_indexes(("leia", user))
        self.assertEqual(self.rules(self.module(), "deps.module", folder="script.module.foo"),
                         ["deps.module-no-consumer"])

    def test_missing_branch_list_skips(self):
        """With a branch list missing the rule cannot decide, and one notice says so."""
        self.write_index("omega")
        self.assertEqual(self.rules(self.module(), "deps.module", folder="script.module.foo"), [])
        notices = self.run_check(self.module(), folder="script.module.foo")["notices"]
        self.assertEqual([n for n in notices if "matrix.xml.gz" in n], [])
        self.assertEqual(len([n for n in notices if "deps.module-no-consumer was not checked" in n]), 1)


if __name__ == "__main__":
    unittest.main()

"""The string id and untranslated text checks of the add-on checker (kdk-only)."""

import unittest

from addons import PO_HEADER, AddonCase, addon_xml, clean_files

EN_GB = "resources/language/resource.language.en_gb/strings.po"
SKIN_XML = "resources/skins/Default/1080i/script-test-main.xml"


def defined(*ids: int) -> str:
    """An en_gb strings.po defining the ids."""
    return PO_HEADER + "".join(f'msgctxt "#{i}"\nmsgid "Text {i}"\nmsgstr ""\n\n' for i in ids)


def code(body: str) -> dict:
    """Clean files with resources/lib/main.py holding the body and en_gb defining 32000."""
    return {**clean_files(), "resources/lib/main.py": "import xbmc\nimport xbmcaddon\nimport xbmcgui\n" + body}


class TestMissing(AddonCase):
    """Ids read from the add-on's own strings that en_gb lacks."""

    def test_direct_alias_and_wrapper(self):
        """Direct, aliased and wrapped lookups of undefined ids are all errors."""
        body = ("ADDON = xbmcaddon.Addon()\nLANGUAGE = ADDON.getLocalizedString\n"
                "def localize(i):\n    return ADDON.getLocalizedString(i)\n"
                "a = xbmcaddon.Addon().getLocalizedString(32005)\nb = LANGUAGE(32006)\nc = localize(32007)\n")
        rows = self.rows(code(body), "strings.missing")
        self.assertEqual(sorted(r["subject"] for r in rows), ["32005", "32006", "32007"])

    def test_wrapper_handing_ids_to_a_dependency(self):
        """Missing ids a wrapper passes on are a notice; Kodi and Python calls don't count."""
        package = "resources/lib/sync_test/"
        files = {**code("from sync_test.localization import get_localized, logged\n"
                        "a = get_localized(32044)\nb = get_localized(172)\nc = logged(32007)\n"
                        "d = get_localized(32000)\n"),
                 package + "__init__.py": "",
                 package + "localization.py": (
                     "import logging\nimport xbmc\nimport xbmcaddon\n"
                     "from tmdbhelper.lib.addon.plugin import get_localized as get_core_localized\n"
                     "ADDON = xbmcaddon.Addon()\nLOCALIZED_IDS = (32000,)\n"
                     "def get_localized(localize_int=0):\n    if localize_int in LOCALIZED_IDS:\n"
                     "        return ADDON.getLocalizedString(localize_int)\n"
                     "    return get_core_localized(localize_int)\n"
                     "def logged(i):\n    xbmc.log(i)\n    logging.debug(i)\n    return ADDON.getLocalizedString(i)\n")}
        self.assertEqual([r["subject"] for r in self.rows(files, "strings.missing")], ["32007"])
        notices = [n for n in self.run_check(files)["notices"] if n.startswith("Strings ")]
        self.assertEqual(notices, ["Strings 172, 32044 are not in en_gb's strings.po and get_localized also looks "
                                   "outside the add-on, so they were not checked"])

    def test_another_addons_strings(self):
        """Ids read from another add-on's strings are left alone, however its Addon() is reached."""
        body = ("OTHER = 'script.strings'\n"
                "def text(i):\n    return xbmcaddon.Addon('script.strings').getLocalizedString(i)\n"
                "class Labels:\n    def __init__(self):\n        self.addon = xbmcaddon.Addon(id=OTHER)\n"
                "    def title(self):\n        return self.addon.getLocalizedString(32005)\n"
                "def alias():\n    s = xbmcaddon.Addon(OTHER).getLocalizedString\n    return s(32006)\n"
                "def named():\n    addon = xbmcaddon.Addon(OTHER)\n    return addon.getLocalizedString(32007)\n"
                "a = text(32008)\n")
        self.assertEqual(self.rows(code(body), "strings.missing"), [])

    def test_own_strings_by_id_or_beside_another_addon(self):
        """The add-on's own id, an untraced one and a name another function reuses still count."""
        body = ("ID = 'script.test'\nimport settings\n"
                "a = xbmcaddon.Addon('script.test').getLocalizedString(32005)\n"
                "b = xbmcaddon.Addon(id=ID).getLocalizedString(32006)\n"
                "c = xbmcaddon.Addon(settings.ID).getLocalizedString(32007)\n"
                "def other():\n    addon = xbmcaddon.Addon('script.strings')\n    return addon.getLocalizedString(1)\n"
                "def own():\n    addon = xbmcaddon.Addon()\n    return addon.getLocalizedString(32008)\n")
        self.assertEqual(sorted(r["subject"] for r in self.rows(code(body), "strings.missing")),
                         ["32005", "32006", "32007", "32008"])

    def test_wrapper_of_own_and_another_addons_strings(self):
        """Missing ids a wrapper looks up in its own and another add-on's strings are a notice."""
        files = code("def text(i):\n    return xbmcaddon.Addon().getLocalizedString(i) or "
                     "xbmcaddon.Addon('script.strings').getLocalizedString(i)\na = text(32005)\nb = text(32000)\n")
        self.assertEqual(self.rows(files, "strings.missing"), [])
        self.assertIn("Strings 32005 are not in en_gb's strings.po and text also looks outside the add-on, so they "
                      "were not checked", self.run_check(files)["notices"])

    def test_settings_fall_back_to_kodi(self):
        """A settings id Kodi defines is fine; one nobody defines is an error."""
        files = clean_files()
        files["resources/settings.xml"] = ('<settings version="1"><section id="script.test">'
                                           '<category id="general" label="32000"><group id="1">'
                                           '<setting id="a" type="boolean" label="186" help="39999"/>'
                                           '</group></category></section></settings>')
        self.assertEqual([r["subject"] for r in self.rows(files, "strings.missing")], ["39999"])

    def test_addon_macro_and_context_label(self):
        """Context menu labels and $ADDON[] naming this add-on read its strings; others' do not."""
        files = {**clean_files(), SKIN_XML: "<window><controls><control type=\"label\">"
                                            "<label>$ADDON[script.test 32008]</label>"
                                            "<label2>$ADDON[script.other 32009]</label2>"
                                            "</control></controls></window>"}
        files["addon.xml"] = addon_xml().replace(
            '<extension point="xbmc.addon.metadata">',
            '<extension point="kodi.context.item"><menu id="kodi.core.main"><item library="default.py">'
            '<label>32010</label><visible>true</visible></item></menu></extension>\n'
            '  <extension point="xbmc.addon.metadata">')
        self.assertEqual(sorted(r["subject"] for r in self.rows(files, "strings.missing")), ["32008", "32010"])


class TestLookups(AddonCase):
    """Own ids read as Kodi's, id ranges, unused ids and a missing strings.po."""

    def test_core_lookup(self):
        """xbmc.getLocalizedString and a bare skin label of an own id warn; a Kodi id does not."""
        files = {**code("x = xbmc.getLocalizedString(32000)\n"),
                 SKIN_XML: "<window><controls><control type=\"label\"><label>32000</label></control>"
                           "<control type=\"label\"><label>186</label></control></controls></window>"}
        rows = self.rows(files, "strings.core")
        self.assertEqual(sorted(r["file"].rsplit("/", 1)[-1] for r in rows), ["main.py", "script-test-main.xml"])

    def test_wrapper_of_both_lookups_is_no_core_lookup(self):
        """A wrapper that calls either lookup also reads the add-on's strings and is not flagged."""
        body = ("def text(i):\n    if i < 32000:\n        return xbmc.getLocalizedString(i)\n"
                "    return xbmcaddon.Addon().getLocalizedString(i)\nx = text(32000)\n")
        self.assertEqual(self.rules(code(body), "strings.core"), [])

    def test_ranges(self):
        """Ids outside the add-on ranges, and own skin-range ids in its windows, are hints."""
        files = {**clean_files(), EN_GB: defined(32000, 33000, 31001),
                 SKIN_XML: "<window><label>$ADDON[script.test 31001]</label><label>$ADDON[script.test 33000]"
                           "</label></window>"}
        self.assertEqual(sorted(r["subject"] for r in self.rows(files, "strings.range")),
                         ["31001", "31001", "33000"])

    def test_unused_unless_ids_are_computed(self):
        """An id nothing reads is a hint, unless the code looks up computed ids."""
        files = {**clean_files(), EN_GB: defined(32000, 32001)}
        self.assertEqual([r["subject"] for r in self.rows(files, "strings.unused")], ["32001"])
        files = {**files, "resources/lib/main.py": "import xbmcaddon\nn = 1\nxbmcaddon.Addon().getLocalizedString(n)\n"}
        self.assertEqual(self.rules(files, "strings.unused"), [])

    def test_unused_beside_computed_ids_of_another_addon(self):
        """Computed ids read from another add-on's strings do not hide the add-on's unused ones."""
        files = {**clean_files(), EN_GB: defined(32000, 32001),
                 "resources/lib/main.py": "import xbmcaddon\nn = 1\n"
                                          "xbmcaddon.Addon('script.strings').getLocalizedString(n)\n"}
        self.assertEqual([r["subject"] for r in self.rows(files, "strings.unused")], ["32001"])

    def test_unused_in_an_addon_that_only_holds_strings(self):
        """A module that reads none of its strings gets one notice; a script gets the hints."""
        files = {**clean_files(), EN_GB: defined(32000, 32001)}
        del files["resources/settings.xml"]
        self.assertEqual(len(self.rows(files, "strings.unused")), 2)
        module = "script.module.test"
        files["addon.xml"] = addon_xml(module).replace('"xbmc.python.script" library="default.py"',
                                                       '"xbmc.python.module" library="lib"')
        files["lib/__init__.py"] = files.pop("default.py")
        self.assertEqual(self.rows(files, "strings.unused", folder=module), [])
        notices = self.run_check(files, folder=module)["notices"]
        self.assertEqual(len([n for n in notices if "reads none of its own strings" in n]), 1)
        files[EN_GB] = PO_HEADER
        notices = self.run_check(files, folder=module)["notices"]
        self.assertEqual([n for n in notices if "reads none of its own strings" in n], [])

    def test_ids_in_a_table(self):
        """An id held in a dict counts as used without a missing row; another id stays unused."""
        files = {**clean_files(), EN_GB: defined(32000, 32001, 32002),
                 "resources/lib/main.py": "STRINGS = {'play': 32001, 'stop': 32005}\nTIMEOUT = 30000\n"}
        self.assertEqual([r["subject"] for r in self.rows(files, "strings.")], ["32002"])

    def test_no_po_with_ids_and_no_settings(self):
        """Reading string ids with no strings.po at all is a hint even without settings."""
        files = code("x = xbmcaddon.Addon().getLocalizedString(32000)\n")
        del files[EN_GB], files["resources/settings.xml"]
        self.assertEqual(self.rules(files, "lang.no-po"), ["lang.no-po"])

    def test_no_po_with_only_kodi_or_other_addons_ids(self):
        """Reading Kodi's strings or another add-on's needs no strings.po."""
        files = code("def text(i):\n    if i < 30000:\n        return xbmc.getLocalizedString(i)\n"
                     "    return xbmcaddon.Addon().getLocalizedString(i)\n"
                     "a = xbmc.getLocalizedString(5)\nb = text(222)\n"
                     "c = xbmcaddon.Addon('script.strings').getLocalizedString(32000)\n")
        del files[EN_GB], files["resources/settings.xml"]
        self.assertEqual(self.rules(files, "lang.no-po"), [])


class TestHardcoded(AddonCase):
    """Text shown to users written in code or settings.xml."""

    def test_dialog_and_list_item_text(self):
        """Literal dialog text and list item labels warn, through an instance too."""
        body = ('xbmcgui.Dialog().ok("Error", "Something failed")\n'
                'dialog = xbmcgui.Dialog()\ndialog.notification("Test", "Done")\n'
                'item = xbmcgui.ListItem(label="Play now")\n')
        self.assertEqual(sorted(r["subject"] for r in self.rows(code(body), "strings.hardcoded")),
                         ["Done", "Error", "Play now", "Something failed"])

    def test_dialog_through_a_relative_star_import(self):
        """A dialog made from xbmcgui brought in by a relative star import warns."""
        files = {**clean_files(), "resources/lib/common.py": "import xbmcgui\n_private = 1\n",
                 "resources/lib/main.py": "from .common import *\ndialog = xbmcgui.Dialog()\n"
                                          "ok = dialog.ok('Error Fetching Stream', 'x')\n"}
        self.assertEqual([r["subject"] for r in self.rows(files, "strings.hardcoded")], ["Error Fetching Stream"])

    def test_fstring_fields_shown(self):
        """An f-string's fields show as {...} in the row."""
        body = 'key = "a"\nn = 2\nxbmcgui.ListItem(f"{key.capitalize()} ({n} found)")\n'
        self.assertEqual([r["subject"] for r in self.rows(code(body), "strings.hardcoded")],
                         ["{...} ({...} found)"])

    def test_product_names(self):
        """The provider and a whole word of the add-on name pass as headings; other text warns."""
        body = 'xbmcgui.Dialog().yesno("WeTrakr", "Mark as unwatched?")\nxbmcgui.Dialog().ok("Someone", "Done")\n'
        files = {**code(body), "addon.xml": addon_xml(name="WeTrakr Scrobbler")}
        self.assertEqual(sorted(r["subject"] for r in self.rows(files, "strings.hardcoded")),
                         ["Done", "Mark as unwatched?"])

    def test_not_ui_text(self):
        """The add-on name, placeholders, markup, URLs, capitals, one letter and logging pass."""
        body = ('xbmcgui.Dialog().ok("Test", "%s [CR]")\n'
                'xbmcgui.Dialog().ok("https://example.org", "{} - {}")\nxbmc.log("Starting up")\n'
                'xbmcgui.Dialog().textviewer(f"JSON-RPC: {method}", "X")\n')
        self.assertEqual(self.rules(code(body), "strings.hardcoded"), [])

    def test_settings_text(self):
        """A settings label written as text warns; one on an option or hidden setting does not."""
        files = clean_files()
        files["resources/settings.xml"] = ('<settings version="1"><section id="script.test">'
                                           '<category id="general" label="Volume"><group id="1">'
                                           '<setting id="lang" type="string" label="32000"><constraints><options>'
                                           '<option label="Deutsch">de</option></options></constraints></setting>'
                                           '<setting id="token" type="string" label="Token"><visible>false'
                                           '</visible></setting><setting id="state" type="string" label="State">'
                                           '<level>4</level></setting></group></category></section></settings>')
        self.assertEqual([r["subject"] for r in self.rows(files, "strings.hardcoded")], ["Volume"])
        files["resources/settings.xml"] = ('<settings><category label="32000"><setting id="token" type="text" '
                                           'label="API Token" visible="false"/><setting id="user" type="text" '
                                           'label="User"/></category></settings>')
        self.assertEqual([r["subject"] for r in self.rows(files, "strings.hardcoded")], ["User"])


if __name__ == "__main__":
    unittest.main()

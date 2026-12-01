"""The plugin checks of the add-on checker (kdk-only)."""

from __future__ import annotations

import unittest

from addons import METADATA, AddonCase, addon_xml, clean_files

PLUGIN = "plugin.video.test"
HEADER = "import xbmc\nimport xbmcgui\n"


def plugin_files(body: str = "", metadata: str = METADATA) -> dict:
    """Clean files of a video plugin whose resources/lib/main.py holds Kodi imports and code."""
    xml = addon_xml(PLUGIN, metadata=metadata).replace(
        '<extension point="xbmc.python.script" library="default.py"/>',
        '<extension point="xbmc.python.pluginsource" library="default.py"><provides>video</provides></extension>')
    return {**clean_files(PLUGIN), "addon.xml": xml, "resources/lib/main.py": HEADER + body}


class TestPluginCode(AddonCase):
    """View modes, direct playback and list items in a plugin's code."""

    def rules_of(self, files: dict, prefix: str = "plugin.") -> list[str]:
        """Rule ids given under the test plugin's folder name."""
        return self.rules(files, prefix, folder=PLUGIN)

    def test_view_mode(self):
        """Container.SetViewMode is an error in a plugin, written plainly or in an f-string."""
        self.assertEqual(self.rules_of(plugin_files('xbmc.executebuiltin("Container.SetViewMode(500)")\n')),
                         ["plugin.view-mode"])
        self.assertEqual(self.rules_of(plugin_files('m = 55\nxbmc.executebuiltin(f"Container.SetViewMode({m})")\n')),
                         ["plugin.view-mode"])

    def test_sort_method(self):
        """Container.SetSortMethod gets the view-mode error, named in the row; addSortMethod not."""
        body = 'xbmc.executebuiltin("Container.SetSortMethod(1)")\nxbmcplugin.addSortMethod(1, 1)\n'
        rows = self.rows(plugin_files("import xbmcplugin\n" + body), "plugin.", folder=PLUGIN)
        self.assertEqual([(r["rule"], r["subject"]) for r in rows], [("plugin.view-mode", "Container.SetSortMethod")])

    def test_script_is_left_alone(self):
        """A script add-on may force a view or play directly."""
        files = {**clean_files(), "resources/lib/main.py": HEADER + 'xbmc.executebuiltin("Container.SetViewMode(5)")'
                                                                    '\nxbmc.Player().play("x")\n'}
        self.assertEqual(self.rules(files, "plugin."), [])

    def test_player_play(self):
        """xbmc.Player().play() is a warning in a plugin."""
        rows = self.rows(plugin_files('xbmc.Player().play("http://x/v.mp4")\n'), "plugin.", folder=PLUGIN)
        self.assertEqual([(r["rule"], r["severity"]) for r in rows], [("plugin.player-play", "warning")])

    def test_listitems_one_row_with_count(self):
        """ListItems lacking offscreen give one counted hint at the first; True or a name pass."""
        body = ('a = xbmcgui.ListItem("a")\nb = xbmcgui.ListItem("b", offscreen=False)\n'
                'c = xbmcgui.ListItem("c", offscreen=True)\nd = xbmcgui.ListItem("d", "", "", True)\n'
                'flag = True\ne = xbmcgui.ListItem("e", offscreen=flag)\n')
        rows = self.rows(plugin_files(body), "plugin.", folder=PLUGIN)
        self.assertEqual([(r["rule"], r["line"]) for r in rows], [("plugin.listitem-offscreen", 3)])
        self.assertIn("2 ListItem calls lack it", rows[0]["message"])


class TestReuseInvoker(AddonCase):
    """The reuselanguageinvoker value in a plugin's metadata."""

    def severities(self, value: str) -> list[tuple[str, str]]:
        """Rule and severity per plugin.reuse row for a given reuselanguageinvoker text."""
        metadata = METADATA + f"\n    <reuselanguageinvoker>{value}</reuselanguageinvoker>"
        return [(r["rule"], r["severity"]) for r in self.rows(plugin_files(metadata=metadata), "plugin.reuse",
                                                                folder=PLUGIN)]

    def test_false_is_a_hint(self):
        """False is a hint, and true passes."""
        self.assertEqual(self.severities("false"), [("plugin.reuse-invoker-off", "hint")])
        self.assertEqual(self.severities("true"), [])

    def test_other_spelling_of_true_is_a_warning(self):
        """True and 1 read as off, a warning."""
        self.assertEqual(self.severities("True"), [("plugin.reuse-invoker-off", "warning")])
        self.assertEqual(self.severities("1"), [("plugin.reuse-invoker-off", "warning")])

    def test_absent_passes(self):
        """A plugin without the element gets no row."""
        self.assertEqual(self.rules(plugin_files(), "plugin.reuse", folder=PLUGIN), [])


if __name__ == "__main__":
    unittest.main()

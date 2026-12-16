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

    def test_view_mode_in_script_code(self):
        """A view only the script entry forces passes; one the plugin entry imports is an error."""
        files = plugin_files()
        files["addon.xml"] = files["addon.xml"].replace(
            '<extension point="xbmc.addon.metadata">',
            '<extension point="xbmc.python.script" library="script.py"/>\n<extension point="xbmc.addon.metadata">')
        files["script.py"] = "from resources.lib import sync, shared\n"
        files["resources/lib/sync.py"] = HEADER + 'xbmc.executebuiltin("Container.SetViewMode(5)")\n'
        files["resources/lib/shared.py"] = files["resources/lib/sync.py"]
        files["default.py"] = "from resources.lib import shared\n"
        rows = self.rows(files, "plugin.", folder=PLUGIN)
        self.assertEqual([(r["rule"], r["file"].rsplit("/", 1)[-1]) for r in rows],
                         [("plugin.view-mode", "shared.py")])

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
        body = ('import xbmcplugin\na = xbmcgui.ListItem("a")\nb = xbmcgui.ListItem("b", offscreen=False)\n'
                'c = xbmcgui.ListItem("c", offscreen=True)\nd = xbmcgui.ListItem("d", "", "", True)\n'
                'flag = True\ne = xbmcgui.ListItem("e", offscreen=flag)\n'
                'for x in (a, b, c, d, e):\n    pass\na.setLabel2("1")\nb.setLabel2("1")\nc.setLabel2("1")\n'
                'd.setLabel2("1")\ne.setLabel2("1")\nxbmcplugin.addDirectoryItems(1, [("u", i, False) for i in '
                '(a, b, c, d, e)])\n')
        rows = self.rows(plugin_files(body), "plugin.", folder=PLUGIN)
        self.assertEqual([(r["rule"], r["line"]) for r in rows], [("plugin.listitem-offscreen", 4)])
        self.assertIn("2 ListItem calls lack it", rows[0]["message"])

    def test_listitems_set_on_and_listed(self):
        """Only an item with a setter that reaches a listing counts, a helper's returned one too."""
        bare = 'import xbmcplugin\nxbmcplugin.setResolvedUrl(1, False, xbmcgui.ListItem())\n'
        control = 'li = xbmcgui.ListItem("x")\nli.setLabel2("y")\ncontrol = None\ncontrol.addItem(li)\n'
        self.assertEqual(self.rules_of(plugin_files(bare + control)), [])
        helper = ('import xbmcplugin\ndef make(label):\n    li = xbmcgui.ListItem(label)\n    tag = li.getVideoInfoTag()\n'
                  '    tag.setTitle(label)\n    return li\nxbmcplugin.addDirectoryItem(1, "u", make("a"))\n')
        rows = self.rows(plugin_files(helper), "plugin.", folder=PLUGIN)
        self.assertEqual([(r["rule"], r["line"]) for r in rows], [("plugin.listitem-offscreen", 5)])

    def test_listitems_through_closures_and_tuples(self):
        """Items listed by a nested function or a wrapper method, or returned in a tuple, count."""
        closure = ('import xbmcplugin\ndef root():\n    items = []\n    def add():\n        li = xbmcgui.ListItem("a")\n'
                   '        li.setIsFolder(True)\n        items.append(("u", li, True))\n    add()\n'
                   '    xbmcplugin.addDirectoryItems(1, items)\n')
        self.assertEqual([r["line"] for r in self.rows(plugin_files(closure), "plugin.", folder=PLUGIN)], [7])
        helper = ('import xbmcplugin\ndef make(x):\n    li = xbmcgui.ListItem(x)\n    li.setArt({})\n'
                  '    return "u", li, False\nurl, item, folder = make("a")\n'
                  'xbmcplugin.addDirectoryItem(1, url, item, folder)\n')
        self.assertEqual([r["line"] for r in self.rows(plugin_files(helper), "plugin.", folder=PLUGIN)], [5])
        wrapper = ('import xbmcplugin\nclass Plugin:\n    def add_item(self, url, listitem):\n'
                   '        xbmcplugin.addDirectoryItem(1, url, listitem)\n    def show(self):\n'
                   '        li = xbmcgui.ListItem("a")\n        li.setArt({})\n        self.add_item(url="u", listitem=li)\n')
        self.assertEqual([r["line"] for r in self.rows(plugin_files(wrapper), "plugin.", folder=PLUGIN)], [8])

    def test_listitems_yielded_or_resolved_elsewhere(self):
        """A yielded (url, item, folder) tuple counts, and so does an item another file resolves."""
        menu = 'def menu():\n    li = xbmcgui.ListItem("a")\n    li.setArt({})\n    yield "u", li, True\n'
        self.assertEqual([r["line"] for r in self.rows(plugin_files(menu), "plugin.", folder=PLUGIN)], [4])
        files = plugin_files("import xbmcplugin\nfrom resources.lib import build\n"
                             "xbmcplugin.setResolvedUrl(1, True, build.item('u'))\n")
        files["resources/lib/build.py"] = ("import xbmcgui\ndef item(path):\n    li = xbmcgui.ListItem(path=path)\n"
                                           "    li.setMimeType('x')\n    return li\n")
        rows = self.rows(files, "plugin.", folder=PLUGIN)
        self.assertEqual([(r["file"].rsplit("/", 1)[-1], r["line"]) for r in rows], [("build.py", 3)])

    def test_listitems_in_a_window_class(self):
        """An item built in a WindowXMLDialog subclass, even through a base class, never counts."""
        body = ('class Base(xbmcgui.WindowXMLDialog):\n    pass\nclass Picker(Base):\n    def onInit(self):\n'
                '        li = xbmcgui.ListItem("x")\n        li.setLabel2("y")\n'
                '        xbmcgui.Dialog().select("t", [li])\n')
        self.assertEqual(self.rules_of(plugin_files(body)), [])

    def test_player_play_without_a_handle(self):
        """Player().play() in the branch a handle test sends away from setResolvedUrl passes."""
        body = ('import sys\nimport xbmcplugin\nhandle = int(sys.argv[1])\nitem = xbmcgui.ListItem(path="u")\n'
                'if handle >= 0:\n    xbmcplugin.setResolvedUrl(handle, True, item)\n'
                'else:\n    xbmc.Player().play("u", item)\n')
        self.assertEqual(self.rules_of(plugin_files(body)), [])

    def test_player_play_in_service_code(self):
        """A play only the service entry reaches passes; one the plugin entry imports warns."""
        files = plugin_files()
        files["addon.xml"] = files["addon.xml"].replace(
            '<extension point="xbmc.addon.metadata">',
            '<extension point="xbmc.service" library="service.py"/>\n<extension point="xbmc.addon.metadata">')
        files["service.py"] = "from resources.lib import remote\n"
        files["resources/lib/remote.py"] = HEADER + 'xbmc.Player().play("u")\n'
        files["resources/lib/shared.py"] = HEADER + 'xbmc.Player().play("u")\n'
        files["default.py"] = "from resources.lib import shared\n"
        rows = self.rows(files, "plugin.", folder=PLUGIN)
        self.assertEqual([(r["rule"], r["file"].rsplit("/", 1)[-1]) for r in rows],
                         [("plugin.player-play", "shared.py")])

    def test_player_play_on_an_action_route(self):
        """A play reached only on an own RunPlugin URL's route passes, unless reached otherwise."""
        keymap = ('<keymap><global><keyboard><left>RunPlugin(plugin://plugin.video.test/?mode=skip&amp;'
                  'delta=-15)</left></keyboard></global></keymap>')
        body = ('import sys\nfrom urllib.parse import parse_qs\nmode = parse_qs(sys.argv[2][1:]).get("mode")\n'
                'def skip():\n    xbmc.Player().play("u")\n'
                'if mode == "stream":\n    pass\nelif mode == "skip":\n    skip()\n')
        self.assertEqual(self.rules_of(plugin_files(body)), ["plugin.player-play"])
        files = {**plugin_files(body), "resources/keymaps/test.xml": keymap}
        self.assertEqual(self.rules_of(files), [])
        inline = body.replace('def skip():\n    xbmc.Player().play("u")\n', "").replace(
            "    skip()\n", '    xbmc.Player().play("v")\n')
        self.assertEqual(self.rules_of({**plugin_files(inline), "resources/keymaps/test.xml": keymap}), [])
        for reuse in ('li = xbmcgui.ListItem(path="plugin://plugin.video.test/?mode=skip")\n',
                      'url = build({"mode": "skip"})\n', "skip()\n"):
            files = {**plugin_files(body + reuse), "resources/keymaps/test.xml": keymap}
            self.assertEqual(self.rules_of(files), ["plugin.player-play"], reuse)

    def test_player_play_on_a_script_item(self):
        """A play on a not-playable file item's route passes; a playable or folder one warns."""
        body = ('import sys\nimport xbmcplugin\nfrom urllib.parse import parse_qs\n'
                'action = parse_qs(sys.argv[2][1:]).get("action")\n'
                'def listing():\n    li = xbmcgui.ListItem("a", offscreen=True)\n'
                '    li.setProperty("IsPlayable", "false")\n'
                '    xbmcplugin.addDirectoryItem(1, build_url(action="play_book", item_id=1), li, isFolder=False)\n'
                'if action == "play_book":\n    xbmc.Player().play("u")\n')
        self.assertEqual(self.rules_of(plugin_files(body)), [])
        for change in (('"false")', '"true")'), ('"false")', '"False")'), ("isFolder=False", "isFolder=True")):
            self.assertEqual(self.rules_of(plugin_files(body.replace(*change))), ["plugin.player-play"], change)
        named = body.replace("    xbmcplugin.addDirectoryItem(1, build_url(",
                             "    url = build_url(action=\"play_book\")\n    xbmcplugin.addDirectoryItem(1, url, ").replace(
            'url, action="play_book", item_id=1), li', "url, li")
        self.assertEqual(self.rules_of(plugin_files(named)), [])
        chain = body.replace('    xbmc.Player().play("u")\n', "    first()\n") + (
            'def second():\n    xbmc.Player().play("u")\ndef first():\n    second()\n')
        self.assertEqual(self.rules_of(plugin_files(chain)), [])
        self.assertEqual(self.rules_of(plugin_files(chain + "second()\n")), ["plugin.player-play"])

    def test_player_play_on_a_context_menu_route(self):
        """A route built into an f-string RunPlugin call counts as an action route."""
        body = ('import sys\nfrom urllib.parse import parse_qs\naction = parse_qs(sys.argv[2][1:]).get("action")\n'
                'def menu(li):\n    li.addContextMenuItems([("Skip", f"RunPlugin({build_url(action=\'skip_it\')})")])\n'
                'if action == "skip_it":\n    xbmc.Player().play("v")\n')
        self.assertEqual(self.rules_of(plugin_files(body)), [])
        self.assertEqual(self.rules_of(plugin_files(body.replace("RunPlugin(", "Container.Update("))),
                         ["plugin.player-play"])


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

"""The Kodi Python API checks of the add-on checker (kdk-only)."""

import unittest

from addons import AddonCase, addon_xml, clean_files

HEADER = "import json\nimport xbmc\nimport xbmcaddon\nimport xbmcgui\nimport xbmcvfs\n"


def code(body: str) -> dict:
    """Clean files with resources/lib/main.py holding the Kodi imports and the body."""
    return {**clean_files(), "resources/lib/main.py": HEADER + body}


class TestTranslatePath(AddonCase):
    """The xbmc.translatePath rule per branch, and its fallbacks."""

    def test_error_from_nexus_warning_on_matrix(self):
        """An error on omega, a warning on matrix, through an import too."""
        files = code("a = xbmc.translatePath('special://home')\n")
        self.assertEqual([r["severity"] for r in self.rows(files, "py.translatepath")], ["error"])
        self.assertEqual([r["severity"] for r in self.rows(files, "py.translatepath", release="matrix")],
                         ["warning"])
        files = code("from xbmc import translatePath\nb = translatePath('special://home')\n")
        self.assertEqual(self.rules(files, "py.translatepath"), ["py.translatepath"])

    def test_fallbacks(self):
        """In an or after xbmcvfs, or an AttributeError or catch-all handler, it is left alone."""
        body = ("tp = getattr(xbmcvfs, 'translatePath', None) or xbmc.translatePath\n"
                "try:\n    t = xbmcvfs.translatePath\nexcept AttributeError:\n    t = xbmc.translatePath\n"
                "try: u = xbmcvfs.translatePath\nexcept: u = xbmc.translatePath\n"
                "try:\n    v = xbmcvfs.translatePath\nexcept Exception:\n    v = xbmc.translatePath\n"
                "try:\n    w = xbmcvfs.translatePath\nexcept (ValueError, BaseException):\n    w = xbmc.translatePath\n")
        self.assertEqual(self.rules(code(body), "py.translatepath"), [])

    def _uses(self, *blocks):
        """Lines reported in each block, counted from its own first line."""
        found = []
        for block in blocks:
            rows = self.rows(code("import sys\n" + block), "py.translatepath")
            found.append(sorted(r["line"] - HEADER.count("\n") - 1 for r in rows))
        return found

    def test_new_call_returns_first(self):
        """The old call after a try or version test that returns the new one is left alone."""
        new_first = "def f(p):\n    try:\n        return xbmcvfs.translatePath(p)\n    except AttributeError:\n        pass\n"
        self.assertEqual(self._uses(
            new_first + "    try:\n        return xbmc.translatePath(p)\n    except AttributeError:\n        pass\n",
            new_first + "    return xbmc.translatePath(p)\n",
            "def f(p):\n    if hasattr(xbmcvfs, 'translatePath'):\n        return xbmcvfs.translatePath(p)\n"
            "    return xbmc.translatePath(p)\n",
            "def f(p):\n    if KODI_VERSION_MAJOR > 18:\n        path = xbmcvfs.translatePath(p)\n        return path\n"
            "    return xbmc.translatePath(p)\n"), [[], [], [], []])

    def test_new_call_in_the_handler(self):
        """The old call in a try is left alone when its AttributeError leads to the new one."""
        self.assertEqual(self._uses(
            "def f(p):\n    try:\n        return xbmc.translatePath(p)\n    except AttributeError:\n"
            "        return xbmcvfs.translatePath(p)\n",
            "try:\n    p = xbmc.translatePath('a')\nexcept Exception as err:\n    p = xbmcvfs.translatePath('a')\n",
            "try:\n    p = xbmc.translatePath('a')\nexcept ValueError:\n    p = xbmcvfs.translatePath('a')\n",
            "try:\n    def f(p):\n        return xbmc.translatePath(p)\nexcept AttributeError:\n"
            "    f = xbmcvfs.translatePath\n"), [[], [], [2], [3]])

    def test_new_call_on_the_other_side(self):
        """The other side from the new call is left alone only under a hasattr or version test."""
        sides = "if {}:\n    p = xbmcvfs.translatePath('a')\nelse:\n    p = xbmc.translatePath('a')\n"
        tests = ("hasattr(xbmcvfs, 'translatePath')", "KODI_VERSION_MAJOR > 18", "sys.version_info[0] > 2", "PY3", "p")
        self.assertEqual(self._uses(*(sides.format(test) for test in tests)), [[], [], [], [], [4]])
        self.assertEqual(self._uses(
            "f = xbmcvfs.translatePath if six.PY3 else xbmc.translatePath\n",
            "if sys.version_info[0] >= 3:\n    p = xbmc.translatePath('a')\nelse:\n"
            "    p = xbmc.translatePath('a').decode('utf-8')\n"), [[], [2, 4]])

    def test_new_name_imported_or_set(self):
        """A failed import of the new name, or either name set to the other, is a fallback."""
        self.assertEqual(self._uses(
            "def f(p):\n    try:\n        from xbmcvfs import translatePath\n    except ImportError:\n"
            "        return xbmc.translatePath(p)\n    return translatePath(p)\n",
            "try:\n    xbmc.translatePath = xbmcvfs.translatePath\nexcept AttributeError:\n    pass\n"
            "p = xbmc.translatePath('a')\n",
            "if sys.version_info[0] < 3:\n    xbmcvfs.translatePath = xbmc.translatePath\n"), [[], [], []])

    def test_name_bound_to_a_fallback(self):
        """Calls through a name follow what it was bound to."""
        self.assertEqual(self._uses(
            "try:\n    tp = xbmc.translatePath\nexcept AttributeError:\n    tp = xbmcvfs.translatePath\np = tp('a')\n",
            "tp = xbmc.translatePath\np = tp('a')\n"), [[], [1, 2]])

    def test_new_call_that_does_not_replace_it(self):
        """A swallowed error, an assigned new call or another function's return clears nothing."""
        self.assertEqual(self._uses(
            "def f(p):\n    try:\n        return xbmc.translatePath(p)\n    except AttributeError:\n        pass\n",
            "def f(p):\n    try:\n        a = xbmcvfs.translatePath(p)\n    except AttributeError:\n        pass\n"
            "    return xbmc.translatePath(p)\n",
            "def g(p):\n    return xbmcvfs.translatePath(p)\ndef f(p):\n    return xbmc.translatePath(p)\n"),
            [[3], [6], [4]])

    def test_catch_all_over_other_code(self):
        """A catch-all counts only over a translatePath lookup, ImportError only over its import."""
        body = ("try:\n    json.loads('x')\nexcept:\n    a = xbmc.translatePath('special://home')\n"
                "try:\n    b = xbmcvfs.translatePath\nexcept ImportError:\n    b = xbmc.translatePath\n")
        self.assertEqual(sorted(r["line"] for r in self.rows(code(body), "py.translatepath")), [9, 13])

    def test_kodi_six_and_star_import(self):
        """The xbmc module from kodi_six or a star import of the add-on's own module is traced."""
        files = {**clean_files(),
                 "resources/lib/globals.py": "from kodi_six import xbmc\nP = xbmc.translatePath('special://home')\n",
                 "resources/lib/main.py": "from resources.lib.globals import *\nQ = xbmc.translatePath('a')\n"}
        self.assertEqual(sorted(r["file"].rsplit("/", 1)[-1] for r in self.rows(files, "py.translatepath")),
                         ["globals.py", "main.py"])

    def test_star_import_cycle(self):
        """Files that all star-import each other each see a name the first one binds."""
        files = clean_files()
        for i in range(12):
            others = "".join(f"from resources.lib.m{j} import *\n" for j in range(12) if j != i)
            first = "from kodi_six import xbmc\n" if i == 0 else ""
            files[f"resources/lib/m{i}.py"] = first + others + "P = xbmc.translatePath('a')\n"
        self.assertEqual(len(self.rows(files, "py.translatepath")), 12)


class TestRemoved(AddonCase):
    """Names and arguments that raise at run time."""

    def test_removed_names(self):
        """LOGNOTICE, abortRequested and setIconImage raise; Monitor().abortRequested() is fine."""
        body = ("xbmc.log('x', xbmc.LOGNOTICE)\nif xbmc.abortRequested:\n    pass\n"
                "li = xbmcgui.ListItem('a')\nli.setIconImage('i.png')\nok = xbmc.Monitor().abortRequested()\n")
        self.assertEqual(sorted(r["subject"] for r in self.rows(code(body), "py.removed")),
                         ["xbmc.LOGNOTICE", "xbmc.abortRequested", "xbmcgui.ListItem.setIconImage"])

    def test_removed_arguments(self):
        """Removed keywords, a non-bool fourth argument and extra dialog arguments all fail."""
        body = ("a = xbmcgui.ListItem('a', iconImage='i.png')\nb = xbmcgui.ListItem('a', 'b', 'p', 'x')\n"
                "c = xbmcgui.ListItem('a', 'b', 'p', True)\nxbmcgui.Dialog().yesno('h', line1='x')\n"
                "xbmcgui.Dialog().ok('h', 'a', 'b')\nd = xbmcgui.DialogProgress()\nd.create('h', 'l1', 'l2')\n")
        self.assertEqual(len(self.rows(code(body), "py.removed")), 5)

    def test_removed_for_older_kodi_only(self):
        """An old call no Kodi from 19 on reaches is fine; one newer Kodi may reach fails."""
        old = "xbmcgui.Dialog().ok('h', line1='x')"
        for guard in ("if kodi_version_major() < 19:\n    {0}\n", "if KODI_MAJOR >= KODI_MATRIX:\n    pass\nelse:\n    {0}\n",
                      "if kodi_major() < '19':\n    {0}\n", "a = 1 if six.PY3 else {0}\n", "if not PY3:\n    {0}\n",
                      "if sys.version_info < (3, 0):\n    {0}\n", "if PY2 or kodi_version <= 18:\n    {0}\n",
                      "def a():\n    if KODI_VERSION_MAJOR > 13:\n        return 1\n    {0}\n"):
            with self.subTest(guard):
                self.assertEqual(self.rows(code(guard.format(old)), "py.removed"), [])
                self.assertEqual(self.rows(code(guard.format("xbmc.LOGNOTICE")), "py.removed"), [])
        for guard in ("if kodi_version_major() >= 19:\n    {0}\n", "if kodi_version < 20:\n    {0}\n",
                      "a = {0} if PY3 else 1\n", "if sys.version_info < (3, 12):\n    {0}\n", "if count < 19:\n    {0}\n",
                      "if sys.version_info.minor < 3:\n    {0}\n", "if PY2 or debug:\n    {0}\n",
                      "def a():\n    if KODI_VERSION_MAJOR < 19:\n        return 1\n    {0}\n"):
            with self.subTest(guard):
                self.assertEqual(len(self.rows(code(guard.format(old)), "py.removed", release="matrix")), 1)

    def test_offscreen_by_name(self):
        """A ListItem's fourth argument called offscreen is today's signature."""
        body = "def item(label, offscreen=False):\n    return xbmcgui.ListItem(label, '', 'p', offscreen)\n"
        self.assertEqual(self.rows(code(body), "py.removed"), [])

    def test_start_server_wait(self):
        """The wait argument of startServer is gone from nexus on."""
        files = code("xbmc.startServer(1, True, False)\n")
        self.assertEqual(self.rules(files, "py.removed", release="nexus"), ["py.removed-api"])
        self.assertEqual(self.rules(files, "py.removed", release="matrix"), [])


class TestDeprecated(AddonCase):
    """Names that log a warning, and names deprecated in the docs."""

    def test_logged_from_nexus(self):
        """The setInfo, ResumeTime and getVotes uses warn on omega, not on matrix."""
        body = ("li = xbmcgui.ListItem('a')\nli.setInfo('video', {'title': 'x'})\nli.setProperty('ResumeTime', '10')\n"
                "v = li.getVideoInfoTag().getVotes()\n")
        self.assertEqual(len(self.rows(code(body), "py.deprecated-logged")), 3)
        self.assertEqual(self.rules(code(body), "py.deprecated-logged", release="matrix"), [])

    def test_fallback_behind_replacement(self):
        """Behind its replacement in a try, an AttributeError or catch-all fallback passes."""
        body = ("li = xbmcgui.ListItem('a')\n"
                "try:\n    tag = li.getMusicInfoTag()\n    tag.setTitle('x')\n"
                "except AttributeError:\n    li.setInfo('music', {'title': 'x'})\n"
                "try:\n    v = li.getVideoInfoTag().getVotesAsInt()\nexcept Exception:\n    v = li.getVotes()\n"
                "a = xbmcaddon.Addon()\ntry:\n    b = a.getSettings().getBool('x')\nexcept:\n    b = a.getSettingBool('x')\n"
                "try:\n    json.loads('x')\nexcept AttributeError:\n    li.setInfo('video', {'title': 'x'})\n")
        self.assertEqual([r["line"] for r in self.rows(code(body), "py.deprecated")], [24])

    def test_setinfo_quiet_keys(self):
        """setInfo with only keys its type reads quietly, or an empty dict, is left alone."""
        quiet = ("li.setInfo('music', {'size': 5})\nli.setInfo('Video', {'Count': 1, 'overlay': 2})\n"
                 "li.setInfo(type='pictures', infoLabels={'title': 'a', 'picturepath': 'b'})\n"
                 "li.setInfo('game', {})\nli.setInfo(kind, {})\n")
        self.assertEqual(self.rules(code("li = xbmcgui.ListItem('a')\n" + quiet), "py.deprecated-logged"), [])

    def test_setinfo_warning_keys(self):
        """Other keys, game keys, a variable type with keys, a non-literal dict or no call warns."""
        for call in ("li.setInfo('music', {'size': 5, 'title': 'x'})", "li.setInfo('music', {'overlay': 1})",
                     "li.setInfo('game', {'title': 'x'})", "li.setInfo(kind, {'size': 1})",
                     "li.setInfo('video', labels)", "li.setInfo('video', {**labels})", "f = li.setInfo"):
            rows = self.rows(code(f"li = xbmcgui.ListItem('a')\n{call}\n"), "py.deprecated-logged")
            self.assertEqual(len(rows), 1, call)
            self.assertIn("for any key but count, size and date", rows[0]["message"])

    def test_fanart_from_piers_on(self):
        """ListItem.setAvailableFanart warns on piers and q only."""
        files = code("li = xbmcgui.ListItem('a')\nli.setAvailableFanart([])\n")
        self.assertEqual(self.rules(files, "py.deprecated", release="piers"), ["py.deprecated-logged"])
        self.assertEqual(self.rules(files, "py.deprecated", release="q"), ["py.deprecated-logged"])
        self.assertEqual(self.rules(files, "py.deprecated"), [])

    def test_documented(self):
        """Addon.getSettingBool is a hint."""
        files = code("ADDON = xbmcaddon.Addon()\nx = ADDON.getSettingBool('a')\n")
        self.assertEqual(self.rules(files, "py.deprecated"), ["py.deprecated-doc"])

    def test_documented_setter_kept(self):
        """Addon.setSettingInt stays a hint whose message says to keep it, not to switch."""
        rows = self.rows(code("xbmcaddon.Addon().setSettingInt('a', 1)\n"), "py.deprecated-doc")
        self.assertEqual(len(rows), 1)
        self.assertIn("but keep it: Addon().getSettings().setInt() does not update", rows[0]["message"])
        self.assertNotIn("; use ", rows[0]["message"])

    def test_documented_once_per_name(self):
        """Three uses across two files give one row, at the first use, with the count."""
        files = {**code("ADDON = xbmcaddon.Addon()\nx = ADDON.getSettingBool('a')\ny = ADDON.getSettingBool('b')\n"),
                 "resources/lib/other.py": "import xbmcaddon\nz = xbmcaddon.Addon().getSettingBool('c')\n"}
        rows = self.rows(files, "py.deprecated-doc")
        self.assertEqual([(r["file"].rsplit("/", 1)[-1], r["line"]) for r in rows], [("main.py", 7)])
        self.assertIn("used 3 times", rows[0]["message"])


class TestBuiltinPrefix(AddonCase):
    """Builtins written with the XBMC. prefix, in code and settings.xml actions."""

    def test_in_code(self):
        """An executebuiltin string and a context menu entry are errors; xbmc.python is not."""
        body = ('xbmc.executebuiltin("XBMC.RunPlugin(plugin://x/)")\nmenu = [("Go", "xbmc.Container.Update(u)")]\n'
                'xbmc.executebuiltin("RunPlugin(plugin://x/)")\nneeds = "xbmc.python"\n')
        rows = self.rows(code(body), "api.builtin")
        self.assertEqual([(r["line"], r["subject"]) for r in rows], [(6, "XBMC.RunPlugin"),
                                                                     (7, "xbmc.Container.Update")])

    def test_type_annotations(self):
        """A class named in a string annotation is no builtin."""
        body = ("def play(item: 'xbmc.PlayList' = None) -> 'xbmc.PlayList':\n    return item\n"
                "queue: 'xbmc.PlayList' = play()\n")
        self.assertEqual(self.rows(code(body), "api.builtin"), [])

    def test_install_addon(self):
        """An InstallAddon builtin warns, written plainly or in an f-string."""
        body = ('xbmc.executebuiltin("InstallAddon(script.module.x)")\naddon = "y"\n'
                'xbmc.executebuiltin(f"InstallAddon({addon})")\n')
        self.assertEqual([(r["line"], r["severity"]) for r in self.rows(code(body), "api.install")],
                         [(6, "warning"), (8, "warning")])

    def test_log_info(self):
        """LOGINFO and a wrapper's LOGINFO default give one row per add-on; LOGDEBUG passes."""
        body = ("xbmc.log('a', xbmc.LOGINFO)\nxbmc.log('b', level=xbmc.LOGDEBUG)\nxbmc.log('c', xbmc.LOGERROR)\n"
                "def log(msg, level=xbmc.LOGINFO):\n    xbmc.log(msg, level)\nxbmc.log('d')\n")
        files = {**code(body), "resources/lib/other.py": "import xbmc\nxbmc.log('e', xbmc.LOGINFO)\n"}
        rows = self.rows(files, "api.log")
        self.assertEqual([(r["file"].rsplit("/", 1)[-1], r["line"], r["severity"]) for r in rows],
                         [("main.py", 6, "hint")])
        self.assertIn("3 uses in resources/lib/main.py and resources/lib/other.py", rows[0]["message"])

    def test_log_info_passed_to_an_own_function(self):
        """LOGINFO given to a wrapper counts from any file; a variable of another level passes."""
        wrapper = ("VERBOSE = xbmcaddon.Addon().getSettingBool('debug')\n"
                   "def log(msg, level=xbmc.LOGDEBUG):\n    if level == xbmc.LOGDEBUG and VERBOSE:\n"
                   "        level = xbmc.LOGINFO\n    xbmc.log(msg, level)\n")
        quiet = ("def warn(msg):\n    level = xbmc.LOGWARNING\n    log(msg, level)\n"
                 "def pass_on(msg, level):\n    log(msg, level)\nlog('a')\nlog('b', xbmc.LOGERROR)\n")
        self.assertEqual(self.rules(code(wrapper + quiet), "api.log"), [])
        files = {**code(wrapper + quiet), "resources/lib/other.py": (
            "import xbmc\nfrom xbmc import LOGINFO\nfrom resources.lib.main import log\nlog('a', xbmc.LOGINFO)\n"
            "log('b', level=LOGINFO)\nlog('c', xbmc.LOGDEBUG)\n")}
        rows = self.rows(files, "api.log")
        self.assertEqual([(r["file"].rsplit("/", 1)[-1], r["line"]) for r in rows], [("other.py", 4)])
        self.assertIn("2 uses in resources/lib/other.py;", rows[0]["message"])

    def test_log_info_by_a_debug_setting(self):
        """LOGINFO only with a debug setting on passes; by the level or an argument it does not."""
        wrapper = ("VERBOSE = xbmcaddon.Addon().getSettingBool('debug')\nON = True\n"
                   "def log(msg, level=xbmc.LOGDEBUG, force=False):\n    if ON:\n        {}\n"
                   "        xbmc.log(msg, level)\n")
        for raised in ("if level == xbmc.LOGDEBUG and VERBOSE:\n            level = xbmc.LOGINFO",
                       "if VERBOSE:\n            if level < xbmc.LOGINFO:\n                level = xbmc.LOGINFO"):
            self.assertEqual(self.rules(code(wrapper.format(raised)), "api.log"), [], raised)
        for raised in ("if level == xbmc.LOGDEBUG:\n            level = xbmc.LOGINFO",
                       "if force:\n            level = xbmc.LOGINFO", "level = xbmc.LOGINFO"):
            self.assertEqual(self.rules(code(wrapper.format(raised)), "api.log"), ["api.log-info"], raised)

    def test_log_info_behind_a_debug_switch(self):
        """LOGINFO that needs a debug switch on passes; its else branch or another test does not."""
        start = "ADDON = xbmcaddon.Addon()\nDEBUG = ADDON.getSettingBool('debug')\nlevel = 1\n"
        wrapper = "def log(msg, level=xbmc.LOGDEBUG):\n    xbmc.log(msg, level)\n"
        for quiet in ("if DEBUG:\n    xbmc.log('a', xbmc.LOGINFO)\n",
                      "if level == 2 and ADDON.getSetting('debug') == 'true':\n    xbmc.log('a', xbmc.LOGINFO)\n",
                      "def log(msg):\n    if not DEBUG:\n        return\n    xbmc.log(msg, xbmc.LOGINFO)\n",
                      "def log(msg, level=xbmc.LOGINFO):\n    if DEBUG:\n        xbmc.log(msg, level)\n"
                      "log('a', xbmc.LOGINFO)\n",
                      wrapper + "if DEBUG:\n    log('a', xbmc.LOGINFO)\n"):
            self.assertEqual(self.rules(code(start + quiet), "api.log"), [], quiet)
        for loud in ("if DEBUG:\n    pass\nelse:\n    xbmc.log('a', xbmc.LOGINFO)\n",
                     "if level == 2 or DEBUG:\n    xbmc.log('a', xbmc.LOGINFO)\n",
                     "if not DEBUG:\n    xbmc.log('a', xbmc.LOGINFO)\n",
                     "if level == xbmc.LOGDEBUG:\n    xbmc.log('a', xbmc.LOGINFO)\n",
                     wrapper + "if level:\n    log('a', xbmc.LOGINFO)\n"):
            self.assertEqual(self.rules(code(start + loud), "api.log"), ["api.log-info"], loud)

    def test_log_info_behind_a_log_setting(self):
        """LOGINFO behind a log setting off by default passes; one on or for login does not."""
        text = "def note(msg, {0}):\n    if {0} {1}:\n        xbmc.log(msg, xbmc.LOGINFO)\n"
        settings = ('<?xml version="1.0"?>\n<settings version="1"><section id="script.test"><category id="a" '
                    'label="32000"><group id="1"><setting id="{}" type="string" label="32000"><default>{}</default>'
                    '</setting></group></category></section></settings>\n')
        for name, default, test, expected in (
                ("extralog", "false", "== 'true'", []), ("extralog", "0", ">= 1", []), ("extralog", "0", "!= 0", []),
                ("extralog", "true", "== 'true'", ["api.log-info"]), ("extralog", "0", "== 0", ["api.log-info"]),
                ("autologin", "false", "== 'true'", ["api.log-info"])):
            files = {**code(text.format(name, test)), "resources/settings.xml": settings.format(name, default)}
            self.assertEqual(self.rules(files, "api.log"), expected, (name, default, test))
        read = {**code("MORE = xbmcaddon.Addon().getSettingBool('extralog')\n"
                       "if MORE:\n    xbmc.log('a', xbmc.LOGINFO)\n"),
                "resources/settings.xml": settings.format("extralog", "false")}
        self.assertEqual(self.rules(read, "api.log"), [])

    def test_log_info_behind_a_fixed_switch(self):
        """LOGINFO behind a name only ever False passes, one set again or also imported does not."""
        use = "def log(msg):\n    if EXTRA:\n        xbmc.log(msg, xbmc.LOGINFO)\n"
        self.assertEqual(self.rules(code("EXTRA = False\n" + use), "api.log"), [])
        again = "def start():\n    global EXTRA\n    EXTRA = True\n"
        caught = "try:\n    import xbmc as EXTRA\nexcept ImportError:\n    EXTRA = None\n"
        for loud in ("EXTRA = True\n" + use, "EXTRA = False\n" + again + use, caught + use):
            self.assertEqual(self.rules(code(loud), "api.log"), ["api.log-info"], loud)

    def test_log_info_through_several_functions(self):
        """LOGINFO counts where it is passed in, however many own functions it goes through."""
        logger = ("import xbmc\nclass Logger:\n    def log(self, lines, level=''):\n        if not level:\n"
                  "            level = xbmc.LOGDEBUG\n        for line in lines:\n            self._put(line, level)\n"
                  "    def _put(self, line, level):\n        xbmc.log(line, level)\n")
        main = ("from resources.lib.logger import Logger\nLW = Logger()\nLW.log(['a'], xbmc.LOGINFO)\n"
                "LW.log(['b'])\nLW.log(['c'], xbmc.LOGERROR)\nLW.log(['d'], xbmc.LOGINFO)\n")
        rows = self.rows({**code(main), "resources/lib/logger.py": logger}, "api.log")
        self.assertIn(" 2 uses in resources/lib/main.py;", rows[0]["message"])
        self.assertEqual(self.rules({**code("import xbmc\n"), "resources/lib/logger.py": logger}, "api.log"), [])

    def test_log_info_level_shapes(self):
        """LOGINFO is found in either-or levels, names set by branches and other names of xbmc."""
        for text in ("xbmc.log('a', xbmc.LOGERROR if ADDON else xbmc.LOGINFO)\n",
                     "def log(msg, level=None):\n    xbmc.log(msg, level or xbmc.LOGINFO)\n",
                     "def log(msg, kind):\n    if kind == 1:\n        level = xbmc.LOGERROR\n    else:\n"
                     "        level = xbmc.LOGINFO\n    xbmc.log(msg, level)\n",
                     "class Log:\n    def __init__(self):\n        self._log = xbmc.log\n"
                     "    def info(self, msg):\n        self._log(msg, xbmc.LOGINFO)\n"):
            self.assertEqual(self.rules(code("ADDON = xbmcaddon.Addon()\n" + text), "api.log"), ["api.log-info"], text)
        for quiet in ("xbmc.log('a', xbmc.LOGINFO if DEBUG else xbmc.LOGDEBUG)\n",
                      "def log(msg, level):\n    xbmc.log(msg, level)\n"
                      "def other():\n    level = xbmc.LOGINFO\n    return level\n"):
            self.assertEqual(self.rules(code("DEBUG = xbmcaddon.Addon().getSettingBool('debug')\n" + quiet),
                                        "api.log"), [], quiet)

    def test_log_info_default_nobody_uses(self):
        """A LOGINFO default counts once a call outside a debug switch leaves the level out."""
        wrapper = ("DEBUG = xbmcaddon.Addon().getSettingBool('debug')\n"
                   "def log(msg, level=xbmc.LOGINFO):\n    xbmc.log(msg, level)\nlog('a', xbmc.LOGERROR)\n")
        for quiet in ("", "if DEBUG:\n    log('b')\n"):
            self.assertEqual(self.rules(code(wrapper + quiet), "api.log"), [], quiet)
        self.assertEqual([r["line"] for r in self.rows(code(wrapper + "log('b')\n"), "api.log")], [7])

    def test_log_info_by_a_parameter_never_on(self):
        """LOGINFO a parameter asks for counts once a call turns it on, by a variable too."""
        wrapper = ("def log(msg, level=xbmc.LOGDEBUG, force=False):\n    if force:\n        level = xbmc.LOGINFO\n"
                   "    xbmc.log(msg, level)\n{}log('a')\n")
        for quiet in ("", "log('b', force=False)\n", "def again(force=False):\n    if force:\n        again(force=force)\n"):
            self.assertEqual(self.rules(code(wrapper.format(quiet)), "api.log"), [], quiet)
        for loud in ("log('b', force=True)\n", "def other(force):\n    log('b', force=force)\n"):
            self.assertEqual(self.rules(code(wrapper.format(loud)), "api.log"), ["api.log-info"], loud)

    def test_log_info_by_number_or_own_function(self):
        """A level given as 1 or returned by an own function counts; another number does not."""
        wrapper = "def log(msg, level=0):\n    xbmc.log(msg, level)\n"
        picked = ("def level_for(kind):\n    if kind == 'note':\n        return {}\n    return xbmc.LOGDEBUG\n"
                  "xbmc.log('a', level_for('note'))\n")
        for loud in (wrapper + "log('a', 1)\n", picked.format("xbmc.LOGINFO")):
            self.assertEqual(self.rules(code(loud), "api.log"), ["api.log-info"], loud)
        for quiet in (wrapper + "log('a', 2)\nlog('b', True)\n", picked.format("xbmc.LOGERROR")):
            self.assertEqual(self.rules(code(quiet), "api.log"), [], quiet)

    def test_log_info_by_a_python_logger(self):
        """Calls of logger.info count when an own handler writes those records at LOGINFO."""
        body = ("import logging\nDEBUG = xbmcaddon.Addon().getSettingBool('debug')\n"
                "def get_logger():\n    return logging.getLogger()\n"
                "class Handler(logging.Handler):\n    def emit(self, record):\n        %s\n"
                "logger = %s\nlogger.info('a')\nlogger.debug('b')\nif DEBUG:\n    logger.info('c')\n")
        table = "LEVELS = {logging.ERROR: xbmc.LOGERROR, logging.INFO: xbmc.LOGINFO}\n"
        chain = ("def level_for(number):\n    if number >= logging.INFO:\n        return xbmc.LOGINFO\n"
                 "    return xbmc.LOGDEBUG\n")
        written = "xbmc.log(record.msg, LEVELS[record.levelno])"
        for levels, emit, made, uses in (
                (table, written, "logging.getLogger(__name__)", " 1 use in "), (table, written, "get_logger()", " 1 use in "),
                (chain, "xbmc.log(record.msg, level_for(record.levelno))", "get_logger()", " 2 uses in ")):
            rows = self.rows(code(body % (emit, made) + levels), "api.log")
            self.assertEqual([r["severity"] for r in rows], ["hint"], (emit, made))
            self.assertIn(uses, rows[0]["message"])
        for levels, emit in ((table, "xbmc.log(record.msg, xbmc.LOGDEBUG)"), (table, "if DEBUG:\n            " + written),
                             (table.replace("LOGINFO", "LOGDEBUG"), written)):
            self.assertEqual(self.rules(code(body % (emit, "get_logger()") + levels), "api.log"), [], (levels, emit))

    def test_kodi_modules_from_xbmcswift2(self):
        """A Kodi module imported from xbmcswift2 is checked like a direct import."""
        files = code("")
        files["resources/lib/main.py"] = ("from xbmcswift2 import Plugin, xbmc\nplugin = Plugin()\n"
                                          "xbmc.log('a', xbmc.LOGINFO)\nxbmc.translatePath('special://home')\n")
        self.assertEqual(self.rules(files, "api."), ["api.log-info"])
        self.assertEqual(self.rules(files, "py.translatepath"), ["py.translatepath"])

    def test_in_settings(self):
        """An action attribute and an action setting's data are checked."""
        files = {**clean_files(), "resources/settings.xml": (
            '<?xml version="1.0"?>\n<settings version="1"><section id="script.test"><category id="general" '
            'label="32000"><group id="1"><setting id="go" type="action" label="32000"><data>'
            'XBMC.RunScript(script.test)</data></setting></group></category></section>\n'
            '<setting type="action" label="32000" action="XBMC.RunScript(script.test)"/></settings>\n')}
        self.assertEqual([r["subject"] for r in self.rows(files, "api.builtin")],
                         ["XBMC.RunScript", "XBMC.RunScript"])


class TestCalls(AddonCase):
    """Zero waits, inputstreamaddon, Notification builtins and JSON-RPC payloads."""

    def test_wait_for_abort(self):
        """0, negative and sub-millisecond timeouts wait forever; 1 and no argument do not count."""
        body = ("m = xbmc.Monitor()\nm.waitForAbort(0)\nm.waitForAbort(-1)\nm.waitForAbort(0.0001)\n"
                "m.waitForAbort(1)\nm.waitForAbort()\n")
        self.assertEqual(len(self.rows(code(body), "py.waitforabort")), 3)

    def test_result_discarded(self):
        """A bare call that only returns a value warns; a used value or fixed GUI wait does not."""
        body = ("def visible(cmd):\n    xbmc.getCondVisibility(cmd)\n"
                "def shown(cmd):\n    return xbmc.getCondVisibility(cmd)\n"
                "addon = xbmcaddon.Addon()\naddon.getSetting('a')\nx = addon.getSetting('b')\n"
                "xbmcgui.Window(10000).getProperty('p')\nxbmc.executebuiltin('Action(Back)')\n"
                "xbmc.getCondVisibility('Player.HasMedia')\n")
        rows = self.rows(code(body), "py.result")
        self.assertEqual(sorted((r["line"], r["subject"]) for r in rows),
                         [(7, "xbmc.getCondVisibility"), (11, "xbmcaddon.Addon.getSetting"),
                          (13, "xbmcgui.Window.getProperty")])

    def test_inputstreamaddon_and_notification(self):
        """The old property name warns, a Notification builtin is a hint."""
        body = ("li = xbmcgui.ListItem('a')\nli.setProperty('inputstreamaddon', 'inputstream.adaptive')\n"
                "xbmc.executebuiltin('Notification(Test, Done)')\n")
        self.assertEqual(self.rules(code(body), "api."), ["api.inputstreamaddon", "api.notification-builtin"])

    def test_jsonrpc_schema(self):
        """An unknown property and an unknown method fail; method names match in any case."""
        body = ("xbmc.executeJSONRPC('{\"jsonrpc\": \"2.0\", \"method\": \"VideoLibrary.GetMovies\", "
                "\"params\": {\"properties\": [\"title\", \"nope\"]}, \"id\": 1}')\n"
                "xbmc.executeJSONRPC(json.dumps({'jsonrpc': '2.0', 'method': 'VideoLibrary.GetMoviez', 'id': 1}))\n"
                "xbmc.executeJSONRPC(json.dumps({'jsonrpc': '2.0', 'method': 'videolibrary.getmovies', 'id': 1}))\n")
        self.assertEqual(sorted(r["subject"] for r in self.rows(code(body), "api.jsonrpc")),
                         ["VideoLibrary.GetMovies nope", "VideoLibrary.GetMoviez"])


class TestOtherSettings(AddonCase):
    """The rule for changes to another add-on's settings."""

    def test_every_setter(self):
        """Each setter on another add-on is an error naming it, however the code holds it."""
        body = ("OTHER = 'plugin.video.other'\nother = xbmcaddon.Addon(OTHER)\nother.setSetting('a', '')\n"
                "xbmcaddon.Addon(id='plugin.video.other').setSettingBool('b', True)\n"
                "other.getSettings().setString('c', '')\nstore = other.getSettings()\nstore.setIntList('d', [1])\n"
                "class Keys:\n    def __init__(self):\n        self.old = xbmcaddon.Addon('plugin.video.other')\n"
                "    def clear(self):\n        self.old.setSetting('e', '')\n")
        rows = self.rows(code(body), "py.other-addon-settings")
        self.assertEqual([r["line"] for r in rows], [8, 9, 10, 12, 17])
        self.assertEqual({(r["subject"], r["severity"]) for r in rows}, {("plugin.video.other", "error")})

    def test_required_addon(self):
        """A required add-on's settings are not its dependents' to change either."""
        imports = '    <import addon="xbmc.python" version="3.0.0"/>\n    <import addon="plugin.video.other" version="1.0.0"/>'
        files = {**code("xbmcaddon.Addon('plugin.video.other').setSetting('a', '')\n"), "addon.xml": addon_xml(imports=imports)}
        self.assertEqual([r["line"] for r in self.rows(files, "py.other-addon-settings")], [6])

    def test_own_settings_and_reads(self):
        """The add-on's own settings, an id only known at run time and reads give no row."""
        body = ("import sys\nxbmcaddon.Addon('script.test').setSetting('a', '')\nxbmcaddon.Addon().setSetting('a', '')\n"
                "xbmcaddon.Addon().getSettings().setBool('a', True)\nxbmcaddon.Addon(sys.argv[1]).setSetting('a', '')\n"
                "x = xbmcaddon.Addon('plugin.video.other').getSetting('a')\n"
                "store = xbmcaddon.Addon('plugin.video.other').getSettings()\ny = store.getString('b')\n")
        self.assertEqual(self.rows(code(body), "py.other-addon-settings"), [])


class TestKodiFloor(AddonCase):
    """The rule for API names and arguments newer than the branch."""

    def subjects(self, body: str, release: str = "omega", **more: str) -> list[str]:
        """Subjects of the rule's rows for the code, with any more files by their module name."""
        files = {**code(body), **{f"resources/lib/{name}.py": text for name, text in more.items()}}
        return sorted(r["subject"] for r in self.rows(files, "api.kodi-floor", release=release))

    def test_newer_names_and_arguments(self):
        """A newer name, import or argument fails on older branches only, one row per name."""
        body = ("from xbmc import getDevicePowerStatus\nli = xbmcgui.ListItem('a')\nli.setCount(1)\nli.setCount(2)\n"
                "def fill(item):\n    tag = item.getVideoInfoTag()\n    tag.addSeason(1, 'One', 'Plot')\n"
                "    tag.addSeasons(seasons=[])\n    tag.setTitle('a')\n    tag.addSeason(1, 'One')\n"
                "    return xbmc.VideoStreamDetail(hdrdetail='x')\n")
        self.assertEqual(self.subjects(body), [
            "xbmc.InfoTagVideo.addSeason plot", "xbmc.InfoTagVideo.addSeasons seasons",
            "xbmc.VideoStreamDetail hdrdetail", "xbmc.getDevicePowerStatus", "xbmcgui.ListItem.setCount"])
        rows = self.rows(code(body), "api.kodi-floor")
        self.assertEqual({r["severity"] for r in rows}, {"error"})
        self.assertIn("raises AttributeError", next(r["message"] for r in rows if "setCount" in r["subject"]))
        self.assertIn("used 2 times", next(r["message"] for r in rows if "setCount" in r["subject"]))
        self.assertIn("raises TypeError", next(r["message"] for r in rows if "plot" in r["subject"]))
        self.assertEqual(self.subjects(body, "piers"), [])

    def test_methods_of_one_class_share_a_row(self):
        """New methods of one class give one row at the first; functions of a module don't."""
        body = ("tag = xbmcgui.ListItem('a').getVideoInfoTag()\ntag.setTitle('a')\ntag.setPlot('b')\ntag.setPlot('c')\n"
                "tag.setYear(1)\nxbmc.getDevicePowerStatus()\nxbmc.getDatabaseName('video')\n")
        rows = self.rows(code(body), "api.kodi-floor", release="matrix")
        self.assertEqual(sorted(r["subject"] for r in rows),
                         ["xbmc.InfoTagVideo", "xbmc.getDatabaseName", "xbmc.getDevicePowerStatus"])
        shared = next(r for r in rows if r["subject"] == "xbmc.InfoTagVideo")
        first = next(i for i, line in enumerate(code(body)["resources/lib/main.py"].splitlines(), 1) if "setTitle" in line)
        self.assertEqual(shared["line"], first)
        self.assertIn("xbmc.InfoTagVideo.setTitle and 2 more of the xbmc.InfoTagVideo methods used are new in Kodi 20 "
                      "(Nexus), which raises AttributeError on Kodi 19 (Matrix)", shared["message"])
        self.assertIn("used 4 times", shared["message"])

    def test_newer_constants(self):
        """A newer constant gives a row on older branches only, and none behind a guard."""
        body = "a = xbmc.DEVICE_POWER_ON\nb = xbmcgui.DLG_YESNO_NO_BTN\nc = xbmcgui.ACTION_NAV_BACK\n"
        self.assertEqual(self.subjects(body, "matrix"), ["xbmc.DEVICE_POWER_ON", "xbmcgui.DLG_YESNO_NO_BTN"])
        self.assertEqual(self.subjects(body), ["xbmc.DEVICE_POWER_ON"])
        self.assertEqual(self.subjects(body, "piers"), [])
        row, = self.rows(code(body), "api.kodi-floor")
        self.assertIn("xbmc.DEVICE_POWER_ON is new in Kodi 22 (Piers), which raises AttributeError", row["message"])
        for guarded in ("if KODI_VERSION >= 22:\n    a = xbmc.DEVICE_POWER_ON\n",
                        "if hasattr(xbmc, 'DEVICE_POWER_ON'):\n    a = xbmc.DEVICE_POWER_ON\n",
                        "try:\n    a = xbmc.DEVICE_POWER_ON\nexcept AttributeError:\n    a = 1\n"):
            with self.subTest(guarded):
                self.assertEqual(self.subjects(guarded), [])

    def test_class_of_the_object(self):
        """The class comes from the object's own function; a name holding two there gives no row."""
        body = ("li = xbmcgui.ListItem('a')\ndef video():\n    tag = li.getVideoInfoTag()\n    tag.setRating(5)\n"
                "def game():\n    tag = li.getGameInfoTag()\n    tag.setRating(5)\n"
                "def either(kind):\n    tag = li.getVideoInfoTag()\n    if kind:\n        tag = li.getGameInfoTag()\n"
                "    tag.setPlayers(2)\n")
        self.assertEqual(self.subjects(body), ["xbmc.InfoTagGame.setRating"])

    def test_guarded_uses(self):
        """A version check, presence test or error handler passes, here or in every caller."""
        head = "li = xbmcgui.ListItem('a')\n"
        for body in ("if KODI_VERSION >= 22:\n    li.setCount(1)\n",
                     "if hasattr(li, 'setCount'):\n    li.setCount(1)\n",
                     "if 'setCount' in dir(li):\n    li.setCount(1)\n",
                     "def fill():\n    if 'setCount' not in dir(li):\n        return\n    li.setCount(1)\n",
                     "try:\n    li.setCount(1)\nexcept AttributeError:\n    pass\n",
                     "try:\n    li.setCount(1)\nexcept Exception:\n    pass\n",
                     "def fill():\n    if not utils.is_piers():\n        return\n    li.setCount(1)\n",
                     "new = int(xbmc.getInfoLabel('System.BuildVersion')[:2]) >= 22\nif new:\n    li.setCount(1)\n",
                     "from resources.lib.build import recent\nif recent():\n    li.setCount(1)\n",
                     "def count():\n    li.setCount(1)\nif KODI_VERSION >= 22:\n    count()\n",
                     "x = KODI_VERSION >= 22 and xbmc.getDatabaseName('video')\n",
                     "try:\n    from xbmc import getDatabaseName\nexcept ImportError:\n    pass\n",
                     "tag = li.getVideoInfoTag()\ntry:\n    tag.addSeason(1, 'a', 'b')\nexcept TypeError:\n    pass\n"):
            with self.subTest(body):
                self.assertEqual(self.subjects(head + body, build="import xbmc\nLABEL = xbmc.getInfoLabel('System.Build"
                                                                  "Version')\ndef recent():\n    return LABEL > '22'\n"), [])

    def test_unrelated_conditions(self):
        """Other conditions, handlers and broad handlers around more code leave the row."""
        head = "li = xbmcgui.ListItem('a')\ndata = {}\n"
        for body in ("if data.get('count'):\n    li.setCount(1)\n",
                     "if hasattr(data, 'count'):\n    li.setCount(1)\n",
                     "if 'count' in dir(data):\n    li.setCount(1)\n",
                     "if 'setCount' in data:\n    li.setCount(1)\n",
                     "if data.get('version') != data.get('old_version'):\n    li.setCount(1)\n",
                     "try:\n    li.setCount(1)\nexcept TypeError:\n    pass\n",
                     "try:\n    li.setLabel('a')\n    li.setCount(1)\nexcept Exception:\n    pass\n",
                     "def count():\n    li.setCount(1)\ntry:\n    count()\nexcept Exception:\n    pass\n",
                     "def count():\n    li.setCount(1)\nif KODI_VERSION >= 22:\n    count()\ncount()\n",
                     "if KODI_VERSION >= 22:\n    pass\nli.setCount(1)\n"):
            with self.subTest(body):
                self.assertEqual(self.subjects(head + body), ["xbmcgui.ListItem.setCount"])

    def test_lambda_guarded_where_called(self):
        """A lambda passes only when every use of the name it is given is a guarded call."""
        head = "li = xbmcgui.ListItem('a')\n"
        loop = "for read in (lambda: li.setCount(1), li.getLabel):\n"
        caught = "    try:\n        x = str(read())\n    except Exception:\n        continue\n"
        passing = (loop + caught, "read = lambda: li.setCount(1)\nif KODI_VERSION >= 22:\n    read()\n",
                   "read = lambda: li.setCount(1)\ntry:\n    read()\nexcept AttributeError:\n    pass\n")
        failing = (loop + "    read()\n", loop + caught + "    read()\n", loop + caught + "    print(read)\n",
                   loop + "    try:\n        read()\n    except TypeError:\n        continue\n",
                   "read = lambda: read() or li.setCount(1)\n", "save(lambda: li.setCount(1))\n")
        for bodies, subjects in ((passing, []), (failing, ["xbmcgui.ListItem.setCount"])):
            for body in bodies:
                with self.subTest(body):
                    self.assertEqual(self.subjects(head + body), subjects)

    def test_unread_annotations(self):
        """A newer class in an annotation fails only where Python evaluates it."""
        body = "def make(detail: xbmc.VideoStreamDetail):\n    return detail\n"
        self.assertEqual(self.subjects(body, "matrix"), ["xbmc.VideoStreamDetail"])
        files = {**clean_files(), "resources/lib/main.py": f"from __future__ import annotations\nimport xbmc\n{body}"}
        self.assertEqual(self.rows(files, "api.kodi-floor", release="matrix"), [])


class TestUnknownName(AddonCase):
    """The rule for API names no Kodi has."""

    def subjects(self, body: str, **more: str) -> list[str]:
        """Subjects of the rule's rows for the code, with any more files by their module name."""
        files = {**code(body), **{f"resources/lib/{name}.py": text for name, text in more.items()}}
        return sorted(r["subject"] for r in self.rows(files, "api.unknown-name"))

    def test_module_names(self):
        """An unknown function, constant or import is an error, one row per name."""
        body = ("from xbmc import getInfo\nimport xbmcgui as gui\nxbmc.wait(1)\nxbmc.wait(2)\nx = gui.INPUT_STRING\n"
                "xbmc.sleep(1)\ny = gui.ACTION_NAV_BACK, gui.NOTIFICATION_INFO, gui.KEY_BUTTON_A, xbmcvfs.delete('a')\n")
        self.assertEqual(self.subjects(body), ["xbmc.getInfo", "xbmc.wait", "xbmcgui.INPUT_STRING"])
        rows = {r["subject"]: r for r in self.rows(code(body), "api.unknown-name")}
        self.assertEqual({r["severity"] for r in rows.values()}, {"error"})
        self.assertIn("raises ImportError", rows["xbmc.getInfo"]["message"])
        self.assertEqual(rows["xbmc.wait"]["message"], "Kodi's Python API has no xbmc.wait, so it raises AttributeError; "
                                                       "used 2 times, this is the first")

    def test_methods(self):
        """Unknown methods give a row on a new object, a name, a self attribute and an info tag."""
        body = ("def save(p):\n    with xbmcvfs.File(p, 'w') as out:\n        out.writeBytes(b'x')\n"
                "def load(p):\n    src = xbmcvfs.File(p)\n    src.readlines()\n    src.readBytes()\n    src.close()\n"
                "xbmcaddon.Addon().getId()\n"
                "class Bar:\n    def __init__(self):\n        self.bar = None\n        self.bar = xbmcgui.DialogProgressBG()\n"
                "    def stop(self):\n        return self.bar.iscanceled() or self.bar.isFinished()\n"
                "li = xbmcgui.ListItem('a')\ntag = li.getVideoInfoTag()\ntag.setPlayCount(1)\ntag.setPlaycount(1)\n")
        self.assertEqual(self.subjects(body), [
            "xbmc.InfoTagVideo.setPlayCount", "xbmcaddon.Addon.getId", "xbmcgui.DialogProgressBG.iscanceled",
            "xbmcvfs.File.readlines", "xbmcvfs.File.writeBytes"])

    def test_unsure_objects(self):
        """A name or attribute that may hold anything else gives no row."""
        for body in ("def f(p, item):\n    item.nope()\nitem = xbmcvfs.File('a')\n",
                     "def f(p):\n    f = xbmcvfs.File(p)\n    f = f.read()\n    f.split('a')\n",
                     "for f in xbmcvfs.File('a'), 'b':\n    f.split('a')\n",
                     "f, g = xbmcvfs.File('a'), 'b'\nf.split('a')\n",
                     "class A:\n    def a(self):\n        self.f = xbmcvfs.File('a')\n    def b(self):\n"
                     "        self.f = 'a'\n        self.f.split('a')\n",
                     "class A:\n    def a(self, other):\n        self.f = xbmcvfs.File('a')\n        other.f.split('a')\n",
                     "class Player(xbmc.Player):\n    def stopAll(self):\n        self.stopAll()\nPlayer().stopAll()\n",
                     "gui = xbmcgui\ndef f():\n    gui = object()\n    gui.nope()\n",
                     "f = f.nope()\nx = xbmc.Monitor().__class__\n"):
            with self.subTest(body):
                self.assertEqual(self.subjects(body), [])

    def test_guarded_uses(self):
        """A version check, an error handler, a presence test or setting the name itself passes."""
        for body in ("if KODI_VERSION >= 24:\n    xbmc.nope()\n",
                     "try:\n    xbmc.nope()\nexcept AttributeError:\n    pass\n",
                     "try:\n    from xbmc import nope\nexcept ImportError:\n    pass\n",
                     "if hasattr(xbmc, 'nope'):\n    xbmc.nope()\n",
                     "def f():\n    if 'nope' not in dir(xbmc):\n        return\n    xbmc.nope()\n",
                     "xbmc.nope = print\nxbmc.nope('a')\n", "setattr(xbmc, 'nope', print)\nxbmc.nope('a')\n"):
            with self.subTest(body):
                self.assertEqual(self.subjects(body), [])

    def test_catch_all_handler(self):
        """A catch-all handler passes only the statement its try opens with."""
        self.assertEqual(self.subjects("try:\n    d = xbmcgui.DialogBusy()\n    d.create()\nexcept:\n    d = None\n"), [])
        for body in ("try:\n    xbmc.log('a')\n    xbmc.nope()\nexcept Exception:\n    pass\n",
                     "try:\n    for i in range(5):\n        xbmc.nope()\nexcept Exception:\n    pass\n",
                     "try:\n    xbmc.nope()\n    xbmc.log('a')\nexcept ValueError:\n    pass\n"):
            with self.subTest(body):
                self.assertEqual(self.subjects(body), ["xbmc.nope"])

    def test_unrelated_names(self):
        """A test for another name, or the add-on's own class having the name, leaves the row."""
        for body in ("if hasattr(xbmc, 'other'):\n    xbmc.nope()\n",
                     "class A:\n    def a(self):\n        self.nope = 1\nxbmc.nope()\n"):
            with self.subTest(body):
                self.assertEqual(self.subjects(body), ["xbmc.nope"])

    def test_other_rules_names(self):
        """Names the removed, deprecated and newer name rules report are theirs alone."""
        body = ("a = xbmc.abortRequested\nb = xbmc.LOGNOTICE\nc = xbmc.translatePath('a')\nxbmc.getDevicePowerStatus()\n"
                "li = xbmcgui.ListItem('a')\nli.setIconImage('a')\nli.setInfo('video', {})\nli.setCount(1)\n")
        self.assertEqual(self.subjects(body), [])

    def test_dropped_constants(self):
        """A constant Kodi 21 lacks is a removed name from omega on, unless the use is guarded."""
        body = "from xbmcgui import ICON_TYPE_FILES\na = xbmcgui.ICON_TYPE_NONE\nb = xbmcgui.ICON_TYPE_NONE\n"
        for release, found in (("matrix", []), ("nexus", []), ("omega", ["FILES", "NONE"]), ("piers", ["FILES", "NONE"]),
                               ("q", ["FILES", "NONE"])):
            with self.subTest(release=release):
                rows = self.rows(code(body), "py.removed-api", release=release)
                self.assertEqual(sorted(r["subject"] for r in rows), [f"xbmcgui.ICON_TYPE_{name}" for name in found])
        rows = {r["subject"]: r for r in self.rows(code(body), "py.removed-api")}
        self.assertEqual({r["severity"] for r in rows.values()}, {"error"})
        self.assertEqual(rows["xbmcgui.ICON_TYPE_NONE"]["message"],
                         "xbmcgui.ICON_TYPE_NONE is removed in Kodi 21 (Omega) and newer, where it raises "
                         "AttributeError; used 2 times, this is the first")
        for guarded in ("if KODI_VERSION < 21:\n    a = xbmcgui.ICON_TYPE_NONE\n",
                        "a = xbmcgui.ICON_TYPE_NONE if hasattr(xbmcgui, 'ICON_TYPE_NONE') else 101\n",
                        "try:\n    a = xbmcgui.ICON_TYPE_NONE\nexcept AttributeError:\n    a = 101\n"):
            with self.subTest(guarded):
                self.assertEqual(self.rows(code(guarded), "py.removed-api"), [])
        self.assertEqual(self.subjects(body), [])

    def test_closest_name(self):
        """The message names a real one the branch has, or none when nothing is clearly closest."""
        for release, unknown, closest in (
                ("omega", "xbmcvfs.File('a').writeBytes", "xbmcvfs.File.write"),
                ("omega", "xbmc.executeBuiltin", "xbmc.executebuiltin"),
                ("omega", "xbmc.waitForAbort", "xbmc.Monitor.waitForAbort"),
                ("omega", "xbmcgui.Dialog().close", "xbmcgui.DialogProgress.close"),
                ("omega", "xbmcgui.translatePath", "xbmcvfs.translatePath"),
                ("omega", "xbmc.LOGWARN", "xbmc.LOGWARNING"), ("omega", "xbmcvfs.makedirs", "xbmcvfs.mkdirs"),
                ("omega", "xbmcaddon.Addon().getString", "xbmcaddon.Settings.getString"),
                ("matrix", "xbmcaddon.Addon().getString", "xbmcaddon.Addon.getSetting"),
                ("omega", "xbmcgui.ListItem().setTitle", ""), ("omega", "xbmcvfs.remove", ""),
                ("omega", "xbmcgui.ACTION_PREV_SUBTITLES", ""),
                ("piers", "xbmcgui.ACTION_PREV_SUBTITLES", "xbmcgui.ACTION_PREV_SUBTITLE"),
                ("nexus", "xbmcgui.ICON_TYPE_WEATHERS", "xbmcgui.ICON_TYPE_WEATHER"),
                ("omega", "xbmcgui.ICON_TYPE_WEATHERS", "")):
            with self.subTest(unknown, release=release):
                row, = self.rows(code(f"x = {unknown}\n"), "api.unknown-name", release=release)
                self.assertEqual(row["message"].partition("; the closest real name is ")[2], closest)


if __name__ == "__main__":
    unittest.main()

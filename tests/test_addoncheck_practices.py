"""The Python practice checks of the add-on checker (kdk-only)."""

import unittest

from addons import METADATA, AddonCase, addon_xml, clean_files, index_entry


def code(body: str) -> dict:
    """Clean files with resources/lib/main.py holding the body."""
    return {**clean_files(), "resources/lib/main.py": body}


class TestFloors(AddonCase):
    """Annotations and standard library names newer than Python 3.8."""

    def test_annotations(self):
        """Builtin generics and unions in evaluated annotations fail; local and string ones pass."""
        body = ("def f(a: list[int]) -> dict[str, int]:\n    b: list[int] = []\n    return {}\n"
                "x: int | None = None\ny: 'list[int]' = []\n")
        self.assertEqual(len(self.rows(code(body), "py.annotations")), 3)
        self.assertEqual(self.rules(code("from __future__ import annotations\n" + body), "py.annotations"), [])

    def test_stdlib_names_and_guards(self):
        """The removeprefix, tomllib, functools.cache and zip strict uses warn unless guarded."""
        body = ("import functools\nimport sys\ns = 'ab'.removeprefix('a')\nimport tomllib\n"
                "@functools.cache\ndef f():\n    return 1\nz = zip([1], [2], strict=True)\n"
                "try:\n    t = s.removesuffix('b')\nexcept AttributeError:\n    t = s\n"
                "if sys.version_info >= (3, 11):\n    import tomllib as toml\n")
        self.assertEqual(sorted(r["subject"] for r in self.rows(code(body), "py.stdlib")),
                         [".removeprefix()", "functools.cache", "tomllib", "zip(strict=...)"])

    def test_union_in_isinstance(self):
        """A union in isinstance fails on 3.8 even with the future import; a tuple does not."""
        body = "from __future__ import annotations\nok = isinstance(1, int | str)\nfine = isinstance(1, (int, str))\n"
        rows = self.rows(code(body), "py.annotations")
        self.assertEqual([(r["subject"], r["severity"]) for r in rows], [("int | str", "error")])

    def test_levels_on_piers(self):
        """On piers 3.9 names and generics pass, 3.10 to 3.13 hint, 3.14 fails; omega warns."""
        body = ("import itertools\nimport annotationlib\nfrom warnings import deprecated\n"
                "def f(a: list[int], b: dict[str, int | None]) -> None:\n    return None\n"
                "s = 'ab'.removeprefix('a')\np = itertools.pairwise([1, 2])\n@deprecated('x')\ndef g():\n    pass\n")
        rows = self.rows(code(body), "py.", release="piers")
        self.assertEqual(sorted((r["subject"], r["severity"]) for r in rows),
                         [("annotationlib", "error"), ("dict[str, int | None]", "hint"),
                          ("itertools.pairwise", "hint"), ("warnings.deprecated", "hint")])
        self.assertIn("Debian 12 has 3.11", next(r["message"] for r in rows if r["subject"] == "warnings.deprecated"))
        omega = self.rows(code(body), "py.stdlib")
        self.assertEqual({r["severity"] for r in omega}, {"warning"})
        self.assertEqual(len(omega), 4)


class TestHabits(AddonCase):
    """Sleeps, prints, sys.path, own ids, paths, Kodi files, timeouts and strptime."""

    def test_sleeps(self):
        """A sleep in a loop warns; a long one elsewhere is a hint; a short one is fine."""
        body = ("import time\nimport xbmc\nwhile True:\n    time.sleep(1)\ntime.sleep(5)\ntime.sleep(0.1)\n"
                "xbmc.sleep(500)\nxbmc.sleep(2000)\n")
        self.assertEqual(sorted((r["line"], r["severity"]) for r in self.rows(code(body), "py.sleep")),
                         [(4, "warning"), (5, "hint"), (8, "hint")])

    def test_bounded_loops(self):
        """A range loop warns past 3 s of sleeps, hints from 1 s; a loop over items always warns."""
        body = ("import time\nimport xbmc\nfor i in range(5):\n    xbmc.sleep(30)\nfor i in range(10):\n"
                "    time.sleep(0.5)\nfor item in items:\n    xbmc.sleep(delay)\nfor i in range(30):\n"
                "    time.sleep(0.1)\n")
        rows = self.rows(code(body), "py.sleep")
        self.assertEqual(sorted((r["line"], r["severity"]) for r in rows),
                         [(6, "warning"), (8, "warning"), (10, "hint")])
        self.assertIn("up to 3 s in all", rows[-1]["message"])

    def test_clock_bounded_loops(self):
        """A clock-bounded loop hints up to 3 s, its limit a constant or an unpassed default."""
        body = ("import time\nimport xbmc\nLIMIT = 2.0\nEXTRA = 1.4\nt0 = time.time()\n"
                "while time.time() - t0 < LIMIT:\n    xbmc.sleep(50)\n"
                "while time.time() - t0 < 2.0 + EXTRA:\n    xbmc.sleep(50)\n"
                "def wait(limit=2.0):\n    while time.monotonic() - t0 < limit:\n        xbmc.sleep(20)\n"
                "def hold(limit=2.0):\n    while time.monotonic() - t0 < limit:\n        xbmc.sleep(20)\n"
                "wait()\nhold(9)\n")
        self.assertEqual(sorted((r["line"], r["severity"]) for r in self.rows(code(body), "py.sleep")),
                         [(7, "hint"), (9, "warning"), (12, "hint"), (15, "warning")])

    def test_loops_polling_abort(self):
        """Short sleeps in a loop leaving on an abort check pass, a passed-on callable included."""
        files = {**code("import time\nimport xbmc\nmonitor = xbmc.Monitor()\nwhile not monitor.abortRequested():\n"
                        "    xbmc.sleep(500)\nwhile not monitor.abortRequested():\n    xbmc.sleep(1000)\n"
                        "while True:\n    if done():\n        break\n    xbmc.sleep(100)\n"),
                 "resources/lib/client.py": ("import time\nclass Client:\n    def __init__(self, stopping):\n"
                                             "        self.stopping = stopping\n    def pause(self, n):\n"
                                             "        for _ in range(int(n * 10)):\n            if self.stopping():\n"
                                             "                return\n            time.sleep(0.1)\n"),
                 "resources/lib/run.py": ("import xbmc\nfrom client import Client\n"
                                          "c = Client(stopping=xbmc.Monitor().abortRequested)\n"),
                 "default.py": "from resources.lib import main, run\n"}
        self.assertEqual(sorted((r["file"].rsplit("/", 1)[-1], r["line"]) for r in self.rows(files, "py.sleep")),
                         [("main.py", 7), ("main.py", 11)])

    def test_sleep_after_abort(self):
        """A sleep that runs only once waitForAbort returned True is left alone, even in a loop."""
        body = ("import time\nimport xbmc\nmonitor = xbmc.Monitor()\nwhile True:\n"
                "    if monitor.waitForAbort(0.2):\n        for i in range(4):\n            time.sleep(0.1)\n"
                "        break\n")
        self.assertEqual(self.rules(code(body), "py.sleep"), [])

    def test_abort_ignored(self):
        """A while loop dropping waitForAbort's result warns; checking abort or time passes."""
        body = ("import time\nimport xbmc\nm = xbmc.Monitor()\nwhile not xbmc.Player().isPlayingVideo():\n"
                "    m.waitForAbort(0.25)\nwhile not xbmc.Player().isPlaying() and not m.abortRequested():\n"
                "    m.waitForAbort(0.25)\nt0 = time.time()\nwhile time.time() - t0 < 10:\n    m.waitForAbort(0.5)\n"
                "for i in range(5):\n    m.waitForAbort(1)\nwhile True:\n    if m.waitForAbort(1):\n        break\n")
        self.assertEqual([r["line"] for r in self.rows(code(body), "py.abort")], [5])

    def test_abort_checked_beside_another_test(self):
        """An abort check joined to another test by or still leaves the loop."""
        body = ("import time\nimport xbmc\nm = xbmc.Monitor()\ndef wait(limit, progress):\n    t0 = time.time()\n"
                "    while time.time() - t0 < limit:\n        if progress.iscanceled() or m.abortRequested():\n"
                "            return\n        m.waitForAbort(1)\n")
        self.assertEqual(self.rows(code(body), "py.abort"), [])

    def test_abort_checked_in_own_functions(self):
        """A loop that an own function's abort check ends passes; any other loop warns."""
        body = ("import xbmc\nm = xbmc.Monitor()\ndef stopping():\n    return bool(m.abortRequested() or done())\n"
                "def running():\n    if m.abortRequested():\n        return False\n    return True\n"
                "def fetch():\n    if m.abortRequested():\n        return False\n    return bool(download())\n"
                "def plain(player):\n    while True:\n        m.waitForAbort(1)\n        if stopping():\n            return\n"
                "    while running():\n        m.waitForAbort(1)\n"
                "    while True:\n        if fetch():\n            break\n        m.waitForAbort(2)\n"
                "    while True:\n        m.waitForAbort(3)\n        if player.isPlaying():\n            break\n"
                "class A:\n    def stopped(self):\n        return self.cancelled\n    def run(self):\n"
                "        while True:\n            m.waitForAbort(4)\n            if self.stopped():\n                return\n"
                "class B:\n    def stopped(self):\n        return self.cancelled or m.abortRequested()\n"
                "    def run(self):\n        while True:\n            m.waitForAbort(5)\n"
                "            if self.stopped():\n                return\n")
        lines = body.splitlines()
        self.assertEqual([lines[r["line"] - 1].strip() for r in self.rows(code(body), "py.abort")],
                         ["m.waitForAbort(2)", "m.waitForAbort(3)", "m.waitForAbort(4)"])

    def test_abort_check_kept_in_a_name(self):
        """A name set from the check in the same turn passes; an old or replaced value warns."""
        head = ("import xbmc\nm = xbmc.Monitor()\ndef why():\n    if m.abortRequested():\n        return 'monitor'\n"
                "    return 'user' if done() else ''\ndef held():\n    stop = m.abortRequested()\n    return stop\n")
        leave = "    if reason:\n        break\n    m.waitForAbort(1)\n"
        seen = ["while busy():\n    reason = why()\n    log()\n" + leave, "while busy():\n    reason: str = why()\n" + leave,
                "while busy():\n    reason = held()\n" + leave, "while busy():\n    reason = m.abortRequested()\n" + leave,
                "while busy():\n    if (reason := why()):\n        break\n    m.waitForAbort(1)\n"]
        missed = ["reason = why()\nwhile busy():\n" + leave, "reason = why()\nwhile not reason:\n    m.waitForAbort(1)\n",
                  "while busy():\n    reason = why()\n    reason = other()\n" + leave,
                  "while busy():\n    reason = why()\n    if quiet():\n        reason = ''\n" + leave,
                  "while busy():\n    reason, count = why()\n" + leave, "while busy():\n    reason = other()\n" + leave]
        self.assertEqual([len(self.rows(code(head + loop), "py.abort")) for loop in seen + missed],
                         [0] * len(seen) + [1] * len(missed))

    def test_abort_check_passed_as_an_argument(self):
        """A closure passed under another name passes; another argument or an unfilled one warns."""
        body = ("import xbmc\nm = xbmc.Monitor()\ndef stopper(callback):\n    def stopped():\n"
                "        if m.abortRequested():\n            return True\n        return bool(callback())\n"
                "    return stopped\ndef load(url, ended):\n    while True:\n        m.waitForAbort(1)\n"
                "        if ended():\n            raise OSError(url)\n"
                "def refresh(callback):\n    stop = stopper(callback)\n    load('a', stop)\n    load('b', ended=stop)\n")
        self.assertEqual(self.rows(code(body), "py.abort"), [])
        self.assertEqual([r["line"] for r in self.rows(code(body + "load('c', cancelled)\n"), "py.abort")], [11])
        uncalled = body.split("def refresh")[0] + "def ended():\n    return m.abortRequested()\n"
        self.assertEqual([r["line"] for r in self.rows(code(uncalled), "py.abort")], [11])
        files = {**code("from resources.lib.monitor import ended\n" + body.split("def refresh")[0]),
                 "resources/lib/monitor.py": "import xbmc\ndef ended():\n    return xbmc.Monitor().abortRequested()\n"}
        self.assertEqual([r["line"] for r in self.rows(files, "py.abort")], [12])

    def test_abort_check_an_own_function_may_miss(self):
        """A helper that may miss its abort check or has none warns; one sure of True passes."""
        loop = "import xbmc\nm = xbmc.Monitor()\nwhile True:\n    m.waitForAbort(1)\n    if ended():\n        break\ndef ended():\n"
        check = "    return m.abortRequested()\n"
        missed = ["    if busy():\n        return False\n" + check, "    if busy():\n        return state()\n" + check,
                  "    if debug:\n        if m.abortRequested():\n            return True\n    return False\n",
                  "    for item in items:\n        if item.busy:\n            return False\n" + check,
                  "    if busy():\n" + check.replace("    return", "        return"), "    return True\n"]
        seen = ["    if cancelled():\n        return True\n" + check, "    with lock:\n        return done() or m.abortRequested()\n",
                "    if cancelled():\n        return True\n    else:\n        return m.abortRequested()\n",
                "    if m.abortRequested():\n        log('stopping')\n        return True\n    return False\n"]
        self.assertEqual([len(self.rows(code(loop + body), "py.abort")) for body in missed + seen],
                         [1] * len(missed) + [0] * len(seen))

    def test_sleep_beside_an_own_abort_check(self):
        """A short sleep passes in a loop leaving on an imported function's abort check."""
        files = {**code("import xbmc\nfrom resources.lib.monitor import stopping\nwhile True:\n"
                        "    if stopping():\n        break\n    xbmc.sleep(200)\n"),
                 "resources/lib/monitor.py": "import xbmc\ndef stopping():\n    return xbmc.Monitor().abortRequested()\n"}
        self.assertEqual(self.rows(files, "py.sleep"), [])

    def test_sleep_between_abort_checks(self):
        """A loop checking abort each turn is graded by one turn's sleep; with no check it warns."""
        body = ("import xbmc\nclass S:\n    def run(self):\n        while not self.stop:\n"
                "            if self.stop or self.monitor.abortRequested():\n                return\n"
                "            xbmc.sleep(1000)\n        while not self.monitor.abortRequested():\n"
                "            xbmc.sleep(750)\n        while True:\n            xbmc.sleep(1000)\n")
        self.assertEqual([(r["line"], r["severity"]) for r in self.rows(code(body), "py.sleep")],
                         [(7, "hint"), (11, "warning")])

    def test_unreached_modules(self):
        """Unreached modules pass; a module string, built prefix or RunScript path reaches one."""
        loop = "import time\nwhile True:\n    time.sleep(5)\n"
        files = {**code("import importlib\nROUTES = {'w': 'resources.lib.worker'}\n"
                        "def view(name):\n    return importlib.import_module(f'resources.lib.views.{name}')\n"),
                 "resources/actions.xml": "<actions><action>RunScript(special://home/addons/script.test/"
                                          "resources/lib/tool.py)</action></actions>\n",
                 "resources/lib/worker.py": loop, "resources/lib/views/grid.py": loop,
                 "resources/lib/tool.py": loop, "resources/lib/build.py": loop}

        def found() -> list:
            return sorted(r["file"].split("resources/lib/")[-1] for r in self.rows(files, "py.sleep"))

        self.assertEqual(found(), ["tool.py", "views/grid.py", "worker.py"])
        files["resources/lib/main.py"] = "import importlib\nmod = importlib.import_module(name)\n"
        self.assertEqual(found(), ["build.py", "tool.py", "views/grid.py", "worker.py"])

    def test_print_and_sys_path(self):
        """A print to stdout warns, or hints in a non-entry main block; sys.path changes warn."""
        body = ("import sys\nprint('x')\nprint('y', file=sys.stderr)\nsys.path.insert(0, 'lib')\n"
                "sys.path += ['lib']\nif __name__ == '__main__':\n    print('z')\n")
        self.assertEqual(sorted((r["rule"], r["line"], r["severity"]) for r in self.rows(code(body), "py.")),
                         [("py.print", 2, "warning"), ("py.print", 7, "hint"), ("py.sys-path", 4, "warning"),
                          ("py.sys-path", 5, "warning")])

    def test_print_outside_kodi(self):
        """A print behind a failed Kodi import hints; one in an entry script's main block warns."""
        body = ("try:\n    import xbmc\n    IN_KODI = True\nexcept ImportError:\n    IN_KODI = False\n"
                "if IN_KODI:\n    print('a')\nelse:\n    print('b')\nif not IN_KODI:\n    print('c')\n")
        self.assertEqual(sorted((r["line"], r["severity"]) for r in self.rows(code(body), "py.print")),
                         [(7, "warning"), (9, "hint"), (11, "hint")])
        files = {**code(""), "default.py": "if __name__ == '__main__':\n    print('x')\n"}
        self.assertEqual([r["severity"] for r in self.rows(files, "py.print")], ["warning"])

    def test_own_id_paths_and_kodi_files(self):
        """Own id, home path, other add-ons' writes, databases and special:// paths get rows."""
        body = ("import xbmcaddon\na = xbmcaddon.Addon('script.test')\nb = xbmcaddon.Addon('script.other')\n"
                "p = '/home/me/file.txt'\nok = p.startswith('/storage/')\n"
                "q = 'special://profile/addon_data/script.other/settings.xml'\nopen(q, 'w').write('x')\n"
                "r = 'special://profile/addon_data/script.test/cache'\nopen(r, 'w')\ndb = 'MyVideos131.db'\n")
        self.assertEqual(sorted((r["rule"], r["severity"]) for r in self.rows(code(body), "py.")),
                         [("py.absolute-path", "warning"), ("py.addon-own-id", "hint"),
                          ("py.kodi-files", "error"), ("py.kodi-files", "hint"), ("py.special-path", "warning"),
                          ("py.special-path", "warning")])

    def test_web_routes_are_not_paths(self):
        """Routes joined to an address, with a query or sent to an own method pass."""
        body = ("import requests\nclass Api:\n    def users(self):\n        return self._get_list('/Users/Public')\n"
                "def media(server):\n    a = requests.get(server + '/media/folder')\n"
                "    b = f'{server}/media/x'\n    c = '/media/recentlyadded/50?type='\n"
                "    return open('/media/usb/file.txt')\n")
        self.assertEqual([r["subject"] for r in self.rows(code(body), "py.absolute")], ["/media/usb/file.txt"])

    def test_f_strings_starting_with_a_route(self):
        """An f-string passes where the plain string would: own methods, re patterns, after text."""
        body = ("import re\nimport xbmcvfs\nclass Api:\n    def show(self, server, key):\n"
                "        a = self._get(f'/media/show/{key}', limit=5)\n        b = self._get(path=f'/media/a/{key}')\n"
                "        c = server + f'/media/b/{key}'\n        d = re.search(f'/media/c/{key}', server)\n"
                "        e = xbmcvfs.exists(f'/media/usb/{key}')\n        f = f'/storage/{key}'\n"
                "        return open(f'/mnt/{key}')\n")
        self.assertEqual(sorted(r["subject"] for r in self.rows(code(body), "py.absolute")),
                         ["/media/usb/", "/mnt/", "/storage/"])

    def test_patterns_are_not_paths(self):
        """A pattern given to re passes; the text it searches or puts in does not."""
        body = ("import re\nfrom re import sub\ndef build(text):\n    a = re.search(r'/home/new/(v\\d+)/', text)\n"
                "    b = re.compile(pattern=r'/media/(\\d+)')\n    c = sub('/mnt/', '/storage/', text)\n"
                "    return re.findall('x', '/root/x')\n")
        self.assertEqual([r["subject"] for r in self.rows(code(body), "py.absolute")], ["/storage/", "/root/x"])

    def test_special_paths_untranslated(self):
        """Untranslated special:// paths reaching open or os warn; translatePath or xbmcvfs pass."""
        body = ("import os\nimport xbmcvfs\nBASE = 'special://profile/addon_data/script.test'\n"
                "open(os.path.join(BASE, 'a.json'))\nopen(os.path.join(xbmcvfs.translatePath(BASE), 'b.json'))\n"
                "xbmcvfs.File(BASE + '/c.json')\nos.makedirs('special://temp/x')\n")
        self.assertEqual([(r["line"], r["subject"]) for r in self.rows(code(body), "py.special")],
                         [(3, "special://profile/addon_data/script.test"), (7, "special://temp/x")])

    def test_replaced_text_is_no_path(self):
        """Text a replace looks for reaches no file call; the text searched or put in does."""
        body = ("import os\nfrom pathlib import Path\ndef plain(path):\n    return path.replace('{0}', '')\n"
                "os.makedirs(plain('a'))\nopen('a'.replace('{0}', 'b', 1))\nopen('{0}'.replace('x', 'y'))\n"
                "open('a'.replace('x', '{0}'))\nopen(Path('a').replace('{0}'))\n")
        for rule, path in (("py.special", "special://temp/x"), ("py.kodi-files", "special://profile/keymaps/a.xml")):
            self.assertEqual([r["line"] for r in self.rows(code(body.format(path)), rule)], [7, 8, 9])

    def test_special_path_under_several_imported_names(self):
        """A row for a path several imported names hold always gives the first by alphabet."""
        names = ["THUMBS", "CACHE", "MOVIES", "ART", "LOGS", "SHOWS"]
        files = code(f"from resources.lib.paths import {', '.join(names)}\n" + "".join(f"open({n})\n" for n in names))
        files["resources/lib/paths.py"] = ("import os\nBASE = 'special://profile/addon_data/script.test'\n" +
                                           "".join(f"{n} = os.path.join(BASE, '{n}')\n" for n in names))
        rows = [r for r in self.rows(files, "py.special") if r["file"].endswith("main.py")]
        self.assertEqual(len(rows), 1)
        self.assertIn("which ART holds", rows[0]["message"])

    def test_analytics(self):
        """An analytics endpoint in a string is an error; an ordinary API host is not."""
        body = ("URL = 'https://www.google-analytics.com/collect'\nMP = 'https://api.mixpanel.com/track'\n"
                "API = 'https://api.example.com/collect?id=1'\n")
        self.assertEqual([(r["line"], r["severity"]) for r in self.rows(code(body), "py.analytics")],
                         [(1, "error"), (2, "error")])

    def test_own_id_in_a_module(self):
        """A module add-on naming its own id gets no row, since Addon() there is the importer."""
        xml = addon_xml("script.module.foo").replace(
            '<extension point="xbmc.python.script" library="default.py"/>',
            '<extension point="xbmc.python.module" library="lib"/>')
        files = {**clean_files("script.module.foo"), "addon.xml": xml,
                 "lib/foo/__init__.py": "import xbmcaddon\nv = xbmcaddon.Addon(id='script.module.foo')\n"}
        self.assertEqual(self.rules(files, "py.addon-own-id"), [])

    def test_kodi_files_read_and_written(self):
        """Reading advancedsettings.xml warns and writing a keymap errors; a logged name passes."""
        body = ("import xbmc\nimport xbmcvfs\nfrom xml.etree import ElementTree\n"
                "PATHS = ('special://profile/advancedsettings.xml', 'special://masterprofile/advancedsettings.xml')\n"
                "for name in PATHS:\n    root = ElementTree.parse(xbmcvfs.translatePath(name))\n"
                "xbmc.log('Found and parsed advancedsettings.xml')\n"
                "KEYMAP = 'special://profile/keymaps/mine.xml'\nf = xbmcvfs.File(KEYMAP, 'w')\n")
        rows = self.rows(code(body), "py.kodi-files")
        self.assertEqual([(r["line"], r["subject"], r["severity"]) for r in rows],
                         [(4, "advancedsettings.xml", "warning"), (8, "special://profile/keymaps", "error")])

    def test_kodi_files_parsed_and_other_scopes(self):
        """A parsed tree and another function's same name carry no path; a joined dirname does."""
        body = ("import os\nimport xbmcvfs\nfrom xml.etree import ElementTree\n"
                "AS = xbmcvfs.translatePath('special://profile/advancedsettings.xml')\n"
                "def excludes():\n    tree = ElementTree.parse(AS)\n    root = tree.getroot()\n"
                "    path = AS\n    return root, path\n"
                "def clean(folder):\n    for root, dirs, files in os.walk(folder):\n"
                "        xbmcvfs.delete(os.path.join(root, files[0]))\n    path = folder\n"
                "    xbmcvfs.mkdir(path)\n"
                "def backup():\n    xbmcvfs.copy('a', os.path.join(os.path.dirname(AS), 'old.xml'))\n")
        self.assertEqual([r["line"] for r in self.rows(code(body), "py.kodi-files")], [4])

    def test_kodi_files_through_globals_dicts_classes_and_helpers(self):
        """A path held by a global, dict, class attribute or helper parameter is followed."""
        km = "'special://profile/keymaps'"
        body = ("import os\nimport xbmcvfs\nKM = None\ndef init():\n    global KM\n"
                f"    KM = xbmcvfs.translatePath({km})\n"
                "def save():\n    open(os.path.join(KM, 'a.xml'), 'w')\n"
                f"P = {{'km': {km}}}\nopen(os.path.join(P['km'], 'a.xml'), 'w')\n"
                f"class K:\n    D = {km}\n    def save(self):\n        xbmcvfs.delete(self.D)\n"
                "def write(path):\n    open(path, 'w')\n"
                f"write(os.path.join({km}, 'b.xml'))\nwrite('special://profile/addon_data/script.test/c')\n"
                f"class L:\n    E = {km}\n    def save(self, E='x'):\n        xbmcvfs.delete(E)\n"
                "import shutil\ndef copy(dst, src):\n    open(dst, 'w')\n"
                "shutil.copy('special://profile/advancedsettings.xml', '/x/b.xml')\n")
        self.assertEqual(sorted(r["line"] for r in self.rows(code(body), "py.kodi-files")), [6, 9, 12, 17, 26])

    def test_timeouts_and_strptime(self):
        """Requests without a timeout, also on a session, and strptime are hints."""
        body = ("import requests\nfrom datetime import datetime\nrequests.get('u')\nrequests.get('u', timeout=5)\n"
                "s = requests.Session()\ns.post('u')\nd = datetime.strptime('2020', '%Y')\n")
        self.assertEqual(self.rules(code(body), "py."), ["py.requests-timeout", "py.requests-timeout", "py.strptime"])


KEYMAP = "import xbmcaddon\nimport xbmcgui\nimport xbmcvfs\nKM = 'special://profile/keymaps/mine.xml'\n"
NEW_SETTINGS = ('<settings version="1"><section id="script.test"><category id="a" label="32000"><group id="1">{}'
                '</group></category></section></settings>')
OLD_SETTINGS = '<settings><category label="32000">{}</category></settings>'


class TestKodiFiles(AddonCase):
    """Kodi's databases, Kodi's own files and other add-ons' files the code opens or changes."""

    def kodi_rows(self, files: dict) -> list:
        """File name, line and severity of each py.kodi-files row."""
        return [(r["file"].rsplit("/", 1)[-1], r["line"], r["severity"]) for r in self.rows(files, "py.kodi-files")]

    def test_database_any_access(self):
        """A file in the database folder, read or checked, is an error; a bare mention is a hint."""
        body = ("import os\nimport sqlite3\nimport xbmcvfs\n"
                "DB = xbmcvfs.translatePath('special://masterprofile/Database')\n"
                "con = sqlite3.connect(os.path.join(DB, 'plex.db'))\n"
                "ok = xbmcvfs.exists('special://userdata/Database/MyVideos131.db')\n"
                "NOTE = 'special://database'\n")
        self.assertEqual(self.kodi_rows(code(body)), [("main.py", 7, "hint"), ("main.py", 4, "error"),
                                                      ("main.py", 6, "error")])

    def test_database_through_another_file(self):
        """A folder another file's function returns reaches sqlite3 here; that file's hint goes."""
        paths = "import xbmcvfs\n_DB = 'special://database'\ndef folder():\n    return xbmcvfs.translatePath(_DB)\n"
        maps = ("import os\nimport sqlite3\nfrom resources.lib.paths import folder\ndef read():\n"
                "    return sqlite3.connect(os.path.join(folder(), 'plex.db'))\n")
        files = {**clean_files(), "resources/lib/paths.py": paths, "resources/lib/maps.py": maps}
        self.assertEqual(self.kodi_rows(files), [("maps.py", 5, "error")])
        files["resources/lib/maps.py"] = "from resources.lib.paths import folder\nNAME = folder().lower()\n"
        self.assertEqual(self.kodi_rows(files), [("paths.py", 2, "hint")])
        self.assertIn("no call in the add-on was found opening it", self.rows(files, "py.kodi-files")[0]["message"])

    def test_other_addon_database(self):
        """A .db Kodi does not own reads as another add-on's; the open, not the check, is named."""
        body = ("import os\nimport sqlite3\nimport xbmcvfs\n"
                "P = xbmcvfs.translatePath('special://database/plex.db')\n"
                "if os.path.exists(P):\n    con = sqlite3.connect(P)\n"
                "V = xbmcvfs.translatePath('special://database/MyVideos131.db')\nok = os.path.exists(V)\n")
        rows = sorted(self.rows(code(body), "py.kodi-files"), key=lambda r: r["line"])
        self.assertEqual([(r["line"], r["severity"]) for r in rows], [(4, "error"), (7, "error")])
        self.assertIn("holds plex.db, another add-on's database, and sqlite3.connect on line 6", rows[0]["message"])
        self.assertIn("is in Kodi's database folder, and os.path.exists on line 8", rows[1]["message"])

    def test_path_from_a_star_import(self):
        """A keymap path a star import brings in is followed to the call that deletes it."""
        files = {**clean_files(), "resources/lib/consts.py": "KM = 'special://profile/keymaps'\n",
                 "resources/lib/main.py": "from .consts import *\nimport xbmcvfs\nxbmcvfs.delete(KM + '/x.xml')\n"}
        self.assertEqual(self.kodi_rows(files), [("main.py", 3, "error")])

    def test_other_addon_files(self):
        """Changing another add-on's files is an error even when asked; reading them warns."""
        body = ("import xbmcgui\nimport xbmcvfs\nif xbmcgui.Dialog().yesno('a', 'b'):\n"
                "    xbmcvfs.delete('special://profile/addon_data/plugin.video.other/cache.db')\n"
                "ok = xbmcvfs.exists('special://home/addons/plugin.video.other/')\n")
        self.assertEqual(self.kodi_rows(code(body)), [("main.py", 4, "error"), ("main.py", 5, "warning")])

    def test_required_addon_files(self):
        """Reading a required add-on's files gives no row; changing them is still an error."""
        imports = '    <import addon="xbmc.python" version="3.0.0"/>\n    <import addon="resource.images.x" version="1.0.0"/>'
        body = ("import xbmcvfs\nok = xbmcvfs.exists('special://home/addons/resource.images.x/resources/a.png')\n"
                "xbmcvfs.delete('special://profile/addon_data/resource.images.x/cache')\n")
        files = {**code(body), "addon.xml": addon_xml(imports=imports)}
        self.assertEqual(self.kodi_rows(files), [("main.py", 3, "error")])

    def test_yesno_guard(self):
        """A keymap written under a yes/no answer warns; a read under one is a hint."""
        body = KEYMAP + "if xbmcgui.Dialog().yesno('Keymap', 'Write it?'):\n    xbmcvfs.File(KM, 'w')\n"
        self.assertEqual(self.kodi_rows(code(body)), [("main.py", 4, "warning")])
        body = KEYMAP + "answer = xbmcgui.Dialog().yesno('Keymap', 'Read it?')\nif answer:\n    xbmcvfs.File(KM)\n"
        self.assertEqual(self.kodi_rows(code(body)), [("main.py", 4, "hint")])

    def test_setting_guard(self):
        """A write warns under a setting test, or after an early return on a name holding one."""
        settings = {"resources/settings.xml": NEW_SETTINGS.format('<setting id="keymap" type="boolean"/>')}
        body = (KEYMAP + "ADDON = xbmcaddon.Addon()\ndef save():\n    enabled = ADDON.getSettingBool('keymap')\n"
                "    if not enabled:\n        return\n    xbmcvfs.File(KM, 'w')\n")
        self.assertEqual(self.kodi_rows({**code(body), **settings}), [("main.py", 4, "warning")])
        body = KEYMAP + "if xbmcaddon.Addon().getSettings().getBool('keymap'):\n    xbmcvfs.delete(KM)\n"
        self.assertEqual(self.kodi_rows({**code(body), **settings}), [("main.py", 4, "warning")])
        body = KEYMAP + "def save(name):\n    if xbmcaddon.Addon().getSetting(name):\n        xbmcvfs.delete(KM)\n"
        self.assertEqual(self.kodi_rows({**code(body), **settings}), [("main.py", 4, "warning")])

    def test_settings_that_ask(self):
        """A shown on/off setting or option list asks the user; a text or hidden one does not."""
        body = KEYMAP + "if xbmcaddon.Addon().getSetting('keymap'):\n    xbmcvfs.delete(KM)\n"
        options = '<constraints><options><option label="32000">0</option></options></constraints>'
        for layout, setting, severity in (
                (NEW_SETTINGS, '<setting id="keymap" type="boolean"><level>3</level></setting>', "warning"),
                (NEW_SETTINGS, f'<setting id="keymap" type="integer">{options}</setting>', "warning"),
                (OLD_SETTINGS, '<setting id="keymap" type="bool" visible="eq(-1,true)"/>', "warning"),
                (OLD_SETTINGS, '<setting id="keymap" type="labelenum" values="a|b"/>', "warning"),
                (NEW_SETTINGS, '<setting id="keymap" type="string"/>', "error"),
                (NEW_SETTINGS, '<setting id="keymap" type="boolean"><visible>false</visible></setting>', "error"),
                (NEW_SETTINGS, '<setting id="keymap" type="boolean"><level>4</level></setting>', "error"),
                (OLD_SETTINGS, '<setting id="keymap" type="text" option="hidden"/>', "error"),
                (OLD_SETTINGS, '<setting id="other" type="bool"/>', "error")):
            with self.subTest(setting):
                files = {**code(body), "resources/settings.xml": layout.format(setting)}
                self.assertEqual(self.kodi_rows(files), [("main.py", 4, severity)])

    def test_guard_in_the_caller(self):
        """A write in a helper every caller guards warns; one unguarded caller makes it an error."""
        body = (KEYMAP + "def save():\n    xbmcvfs.File(KM, 'w')\n"
                "def run():\n    if xbmcgui.Dialog().yesno('Keymap', 'Write it?'):\n        save()\n")
        self.assertEqual(self.kodi_rows(code(body)), [("main.py", 4, "warning")])
        self.assertEqual(self.kodi_rows(code(body + "save()\n")), [("main.py", 4, "error")])

    def test_and_guard(self):
        """An answer earlier in an `and` counts; one after the call or before an `or` does not."""
        asks = "xbmcgui.Dialog().yesno('Keymap', 'Read it?')"
        for line, severity in ((f"ok = KM and {asks} and xbmcvfs.exists(KM)", "hint"),
                               (f"ok = xbmcvfs.exists(KM) and {asks}", "warning"),
                               (f"ok = {asks} or xbmcvfs.exists(KM)", "warning")):
            with self.subTest(line):
                self.assertEqual(self.kodi_rows(code(f"{KEYMAP}{line}\n")), [("main.py", 4, severity)])

    def test_answer_from_a_function(self):
        """A function asks for its caller only when its yes/no dialog changes what it returns."""
        asks = "xbmcgui.Dialog().yesno('Keymap', 'Write it?')"
        for lines, severity in (
                ((f"return {asks}",), "warning"),
                ((f"answer = {asks}", "return answer"), "warning"),
                ((f"if not {asks}:", "    return", "return True"), "warning"),
                (("try:", f"    if {asks}:", "        return True", "except RuntimeError:", "    pass"), "warning"),
                ((asks, "return True"), "error"),
                ((f"if {asks}:", "    xbmc.log('yes')", "return True"), "error"),
                (("if not KM:", "    return False", f"if {asks}:", "    return True", "return True"), "error"),
                ((f"def inner():\n        return {asks}", "return True"), "error")):
            with self.subTest(lines):
                body = "".join(f"    {line}\n" for line in lines)
                files = code(f"{KEYMAP}def allowed():\n{body}if allowed():\n    xbmcvfs.delete(KM)\n")
                self.assertEqual(self.kodi_rows(files), [("main.py", 4, severity)])

    def test_remembered_answer_before_a_helper(self):
        """A read in a helper is a hint when the answer before it may be a yes given earlier."""
        body = ("import xbmc\nimport xbmcgui\nimport xbmcvfs\n"
                "def allowed():\n    if xbmc.getCondVisibility('Skin.HasSetting(OtherKey)'):\n        return True\n"
                "    if xbmc.getCondVisibility('Skin.HasSetting(OtherKeyAsked)'):\n        return False\n"
                "    if xbmcgui.Dialog().yesno('Key', 'Read it?'):\n"
                "        xbmc.executebuiltin('Skin.SetBool(OtherKey)')\n        return True\n    return False\n"
                "def has_key():\n    path = 'special://profile/addon_data/plugin.video.other/api_keys.json'\n"
                "    with xbmcvfs.File(path) as f:\n        return bool(f.read())\n"
                "def run():\n    ok = (xbmc.getCondVisibility('System.AddonIsEnabled(plugin.video.other)') and allowed()\n"
                "          and has_key())\n    return ok\n")
        self.assertEqual(self.kodi_rows(code(body)), [("main.py", 14, "hint")])
        self.assertEqual(self.kodi_rows(code(body.replace(" and allowed()", ""))), [("main.py", 14, "warning")])

    def test_no_guard(self):
        """A keymap written with no confirmation is an error, and a read warns."""
        self.assertEqual(self.kodi_rows(code(KEYMAP + "xbmcvfs.File(KM, 'w')\n")), [("main.py", 4, "error")])
        self.assertEqual(self.kodi_rows(code(KEYMAP + "xbmcvfs.File(KM)\n")), [("main.py", 4, "warning")])


ADVANCED = ("import xbmcgui\nimport xbmcvfs\nfrom xml.etree import ElementTree\n"
            "AS = xbmcvfs.translatePath('special://profile/advancedsettings.xml')\n")


class TestAdvancedSettings(AddonCase):
    """The grading of advancedsettings.xml reads by the setting each looks up on the branch."""

    def graded(self, body: str, release: str = "omega") -> list:
        """Severity and message of each py.kodi-files row."""
        return [(r["severity"], r["message"]) for r in self.rows(code(ADVANCED + body), "py.kodi-files",
                                                                 release=release)]

    def test_setting_kodi_still_reads(self):
        """A setting only advancedsettings.xml sets is a hint."""
        rows = self.graded("p = ElementTree.parse(AS).find('./video/playcountminimumpercent')\n")
        self.assertEqual([r[0] for r in rows], ["hint"])
        self.assertIn("Kodi has no API for video/playcountminimumpercent", rows[0][1])

    def test_setting_moved_to_the_gui(self):
        """A setting moved to the GUI warns and names the GUI id; where still read, it is a hint."""
        body = "m = ElementTree.parse(AS).find('cache/memorysize')\n"
        rows = self.graded(body)
        self.assertEqual([r[0] for r in rows], ["warning"])
        self.assertIn("ignores cache/memorysize in advancedsettings.xml; cache/memorysize is the setting "
                      "filecache.memorysize", rows[0][1])
        self.assertEqual([r[0] for r in self.graded(body, "nexus")], ["hint"])

    def test_path_a_helper_is_given(self):
        """A helper's find() is graded by the paths its callers pass it."""
        rows = self.graded("def get(path):\n    return ElementTree.parse(AS).find(path)\nlevel = get('loglevel')\n")
        self.assertIn("Kodi has no API for loglevel", rows[0][1])

    def test_untold_and_database_login(self):
        """A whole-file read warns it can't be told; a database section warns of its login."""
        rows = self.graded("text = open(AS).read()\n")
        self.assertEqual([r[0] for r in rows], ["warning"])
        self.assertIn("can't tell which setting", rows[0][1])
        rows = self.graded("db = ElementTree.parse(AS).find('videodatabase')\nhost = db.find('host')\n")
        self.assertIn("database login", rows[0][1])

    def test_confirmed_read(self):
        """A yes/no dialog before the read lowers a warning to a hint."""
        body = "if xbmcgui.Dialog().yesno('a', 'b'):\n    m = ElementTree.parse(AS).find('cache/memorysize')\n"
        self.assertEqual([r[0] for r in self.graded(body)], ["hint"])


class TestRiskyCode(AddonCase):
    """Calls to eval and exec, a set X-Forwarded-For header, and modules some systems lack."""

    def test_eval_and_exec(self):
        """Calls to the builtins get rows; a function of that name defined in the file does not."""
        self.assertEqual(self.rules(code("x = eval('1')\nexec('y = 2')\n"), "py.eval"), ["py.eval", "py.eval"])
        self.assertEqual(self.rules(code("def eval(text):\n    return text\nx = eval('1')\n"), "py.eval"), [])

    def test_eval_graded_by_its_text(self):
        """A plugin URL parameter is an error, own text and settings a hint, anything else warns."""
        body = ("import sys\nfrom urllib.parse import parse_qs\nimport xbmcaddon\n"
                "args = parse_qs(sys.argv[2][1:])\nmode = args.get('mode')\neval(mode[0] + '()')\n"
                "LANG = xbmcaddon.Addon().getSetting('lang')\nTABLE = eval('TABLE_%s' % LANG)\n"
                "def run(text):\n    return eval(text)\n")
        self.assertEqual([(r["line"], r["severity"]) for r in self.rows(code(body), "py.eval")],
                         [(6, "error"), (8, "hint"), (10, "warning")])

    def test_eval_of_parameters_from_another_file(self):
        """URL parameters an add-on helper in another file parses are followed to the exec."""
        files = {**clean_files(),
                 "resources/lib/util.py": "import sys\ndef params():\n"
                                          "    return dict(p.split('=') for p in sys.argv[2][1:].split('&'))\n",
                 "resources/lib/main.py": "from resources.lib.util import params\naction = params().get('action')\n"
                                          "exec(action + '()')\n"}
        self.assertEqual([(r["line"], r["severity"]) for r in self.rows(files, "py.eval")], [(3, "error")])

    def test_eval_of_an_argument(self):
        """A plugin URL parameter a call hands over is an error; own text and a dict get() warn."""
        main = ("import sys\nfrom urllib.parse import parse_qs\nfrom resources.lib import util\n"
                "args = parse_qs(sys.argv[2][1:])\n")
        run = "def run(text):\n    return eval(text + '()')\n"
        for body, call, severity in ((run, "util.run(args['mode'][0])", "error"), (run, "util.run('play')", "warning"),
                                     ("class A:\n  def get(self, key): return eval(key)\n", "args.get('a')", "warning"),
                                     ("class A:\n  def get(self): return eval(self)\n", "args.get()", "warning")):
            files = {**clean_files(), "resources/lib/util.py": body, "default.py": f"{main}{call}\n"}
            self.assertEqual([r["severity"] for r in self.rows(files, "py.eval")], [severity], call)

    def test_eval_in_bundled_code(self):
        """An eval in a library counts only once the add-on hands it a plugin URL parameter."""
        main = "import sys\nfrom urllib.parse import parse_qs\nfrom resources.lib.requests import run\n"
        for call, expected in (("run('1')", []), ("run(parse_qs(sys.argv[2][1:])['mode'][0])", ["error"])):
            files = {**clean_files(), "default.py": f"{main}{call}\n",
                     "resources/lib/requests/__init__.py": "def run(text):\n    return eval(text)\n"}
            self.assertEqual([r["severity"] for r in self.rows(files, "py.eval")], expected, call)

    def test_geo_spoof(self):
        """Setting the header is an error; reading it is not."""
        body = ("headers = {'X-Forwarded-For': '1.2.3.4'}\nheaders['x-forwarded-for'] = '5.6.7.8'\n"
                "def ip(response):\n    return response.headers.get('X-Forwarded-For')\n")
        self.assertEqual([r["line"] for r in self.rows(code(body), "py.geo-spoof")], [1, 2])

    def test_platform_modules(self):
        """Unguarded fcntl warns unless <platform> leaves Windows out; msvcrt warns off Windows."""
        self.assertEqual(self.rules(code("import fcntl\n"), "py.platform"), ["py.platform-module"])
        guarded = ("import sys\nif sys.platform != 'win32':\n    import termios\n"
                   "try:\n    import fcntl\nexcept ImportError:\n    fcntl = None\n")
        self.assertEqual(self.rules(code(guarded), "py.platform"), [])
        linux = {**code("import fcntl\nimport msvcrt\nimport grp\n"),
                 "addon.xml": addon_xml(metadata=METADATA + "\n    <platform>linux android</platform>")}
        self.assertEqual([r["subject"] for r in self.rows(linux, "py.platform")], ["msvcrt", "grp"])

    def test_linux_only_modules(self):
        """Importing grp passes only when <platform> is Linux; winreg passes on Windows alone."""
        files = {**code("import grp\nimport winreg\n"),
                 "addon.xml": addon_xml(metadata=METADATA + "\n    <platform>linux-x86_64</platform>")}
        self.assertEqual([r["subject"] for r in self.rows(files, "py.platform")], ["winreg"])
        files["addon.xml"] = addon_xml(metadata=METADATA + "\n    <platform>windx windows-x86_64</platform>")
        self.assertEqual([r["subject"] for r in self.rows(files, "py.platform")], ["grp"])


class TestCodeScope(AddonCase):
    """Bundled modules, keys, and development folders left out."""

    def test_vendored_module(self):
        """A bundled requests package is a hint, and its own code is not checked."""
        files = {**clean_files(), "resources/lib/requests/__init__.py": "print('x')\n"}
        self.assertEqual(self.rules(files, "py."), ["py.vendored-module"])

    def test_own_package_named_like_a_module(self):
        """A lib/trakt imported through lib is own code; one imported as trakt is a copy."""
        self.write_index("omega", index_entry("script.module.trakt", "1.0.0"))
        files = {**clean_files(), "default.py": "from lib.trakt import client\nclient.run()\n", "lib/__init__.py": "",
                 "lib/trakt/__init__.py": "", "lib/trakt/client.py": "def run():\n    print('x')\n"}
        self.assertEqual(self.rules(files, "py."), ["py.print"])
        files["lib/trakt/client.py"] = "from trakt.core import get\ndef run():\n    print(get())\n"
        self.assertEqual(self.rules(files, "py."), ["py.vendored-module"])

    def test_module_is_not_its_own_copy(self):
        """A module add-on's library is its own code; only another module inside it is a hint."""
        self.write_index("omega", index_entry("script.module.trakt", "1.0.0"))
        xml = addon_xml("script.module.trakt").replace(
            '<extension point="xbmc.python.script" library="default.py"/>',
            '<extension point="xbmc.python.module" library="lib"/>')
        files = {**clean_files("script.module.trakt"), "addon.xml": xml, "lib/trakt/__init__.py": "print('x')\n"}
        self.assertEqual(self.rules(files, "py.", folder="script.module.trakt"), ["py.print"])
        files["lib/vendor/requests/__init__.py"] = "print('x')\n"
        self.assertEqual(self.rules(files, "py.", folder="script.module.trakt"), ["py.print", "py.vendored-module"])

    def test_module_part_named_like_another_module(self):
        """A module's subpackage named like another module is own code unless imported as it."""
        self.write_index("omega", index_entry("script.module.oauth2", "1.0.0"))
        xml = addon_xml("script.module.login").replace(
            '<extension point="xbmc.python.script" library="default.py"/>',
            '<extension point="xbmc.python.module" library="lib"/>')
        files = {**clean_files("script.module.login"), "addon.xml": xml, "lib/login/__init__.py": "",
                 "lib/login/oauth2/__init__.py": "print('x')\n"}
        self.assertEqual(self.rules(files, "py.", folder="script.module.login"), ["py.print"])
        files["lib/login/__init__.py"] = "import oauth2\n"
        self.assertEqual(self.rules(files, "py.", folder="script.module.login"), ["py.vendored-module"])

    def test_rules_in_bundled_code(self):
        """Rules on what code does to a user's Kodi cover a bundled library; style rules do not."""
        body = ("import xbmcaddon\nimport xbmcvfs\nURL = 'https://www.google-analytics.com/collect'\n"
                "xbmcaddon.Addon('plugin.video.other').setSetting('a', '')\n"
                "xbmcvfs.delete('special://profile/keymaps/a.xml')\nprint(eval(input()))\n"
                "HEADERS = {'X-Forwarded-For': '1.2.3.4'}\nINSTALL = 'InstallAddon(plugin.video.other)'\n")
        files = {**clean_files(), "resources/lib/requests/__init__.py": "", "resources/lib/requests/tests/a.py": body}
        self.assertEqual([rule for rule in self.rules(files) if rule.startswith(("py.", "api."))],
                         ["api.install-addon", "py.analytics", "py.geo-spoof", "py.kodi-files",
                          "py.other-addon-settings", "py.vendored-module"])

    def test_plaintext_keys(self):
        """A key-shaped literal warns; placeholders, words, short and decoded values do not."""
        body = ("import base64\nAPI_KEY = 'abcdef0123456789abcd'\nTOKEN = 'YOUR_TOKEN_GOES_HERE_OK'\n"
                "SECRET = base64.b64decode('YWJjZGVmMDEyMzQ1Njc4OQ==')\nheaders = {'password': 'short'}\n")
        self.assertEqual([r["subject"] for r in self.rows(code(body), "py.plaintext")], ["API_KEY"])
        body = ("def enum(**names):\n    return names\nMODES = enum(\n    MAIN='main',\n"
                "    REVOKETOKEN='revoke_private_token',\n    TOKEN='6897bfdca0d64fac8b50ddb117ce7bf6')\n")
        rows = self.rows(code(body), "py.plaintext")
        self.assertEqual([(r["subject"], r["line"]) for r in rows], [("TOKEN", 6)])
        files = clean_files()
        files["resources/settings.xml"] = ('<settings version="1"><section id="script.test"><category id="a" '
                                           'label="32000"><group id="1"><setting id="api_key" type="string" '
                                           'label="32000"><default>abcdef0123456789abcd</default></setting>'
                                           '</group></category></section></settings>')
        rows = self.rows(files, "py.plaintext")
        self.assertEqual([r["subject"] for r in rows if r["file"].endswith("settings.xml")], ["api_key"])

    def test_development_folders_left_out(self):
        """Code under tests/ gets the files.dev row and no Python rows."""
        files = {**clean_files(), "tests/test_main.py": "import sys\nprint('x')\nsys.path.insert(0, 'lib')\n"}
        self.assertEqual(self.rules(files, "py."), [])


if __name__ == "__main__":
    unittest.main()

"""Checks of plugins only: forced views and sorts, direct playback, list items, invoker reuse."""

from __future__ import annotations

import ast
import re

from .names import file_names
from .rules import WARNING, finding
from .submission import Submission

PLUGIN_POINT = "xbmc.python.pluginsource"
VIEW_MODE = re.compile(r"container\.set(viewmode|sortmethod)\b", re.IGNORECASE)
FORCED = {"viewmode": ("Container.SetViewMode", "view", "view ids differ per skin, and "),
          "sortmethod": ("Container.SetSortMethod", "sort order", "")}


def check(sub: Submission) -> list[dict]:
    """Issue rows for an add-on with a pluginsource extension; none for any other add-on."""
    root = sub.root
    if root is None or not any(e.get("point") == PLUGIN_POINT for e in root.findall("extension")):
        return []
    rows = _invoker_rows(sub)
    listitems = []
    for rel, tree in sub.own_code().items():
        names = file_names(sub, rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                forced = VIEW_MODE.search(node.value)
                if forced:
                    builtin, what, reason = FORCED[forced.group(1).lower()]
                    rows.append(finding("plugin.view-mode", sub.abs(rel), node.lineno, builtin,
                                        f"{builtin} overrides the {what} the user picked for this list; {reason}"
                                        f"Kodi already remembers the {what} the user picks for each list, so the "
                                        f"Kodi repo asks plugins to leave it to the user, even behind a setting"))
            elif isinstance(node, ast.Call):
                called = names.call(node)
                if called == "xbmc.Player.play":
                    rows.append(finding("plugin.player-play", sub.abs(rel), node.lineno, called,
                                        "A plugin hands playback to Kodi with xbmcplugin.setResolvedUrl on an "
                                        "IsPlayable item; xbmc.Player().play() fits only a context menu "
                                        "action or another add-on's path"))
                elif called == "xbmcgui.ListItem" and not _offscreen(node):
                    listitems.append((rel, node.lineno))
    if listitems:
        rel, line = min(listitems)
        count = f"; {len(listitems)} ListItem calls lack it, this is the first" if len(listitems) > 1 else ""
        rows.append(finding("plugin.listitem-offscreen", sub.abs(rel), line, "xbmcgui.ListItem",
                            f"A ListItem made without offscreen=True takes Kodi's GUI lock in every setter, which "
                            f"slows the listing while Kodi draws; pass offscreen=True{count}"))
    return rows


def _offscreen(node: ast.Call) -> bool:
    """Whether the call may pass offscreen other than False: keyword, 4th argument or **kwargs."""
    given = next((k.value for k in node.keywords if k.arg == "offscreen"), None)
    if given is None and len(node.args) > 3:
        given = node.args[3]
    if given is None:
        return any(k.arg is None for k in node.keywords)
    return not (isinstance(given, ast.Constant) and not given.value)


def _invoker_rows(sub: Submission) -> list[dict]:
    """Issue row for a reuselanguageinvoker Kodi reads as off; a warning for a spelling of true."""
    meta = sub.metadata
    node = meta.find("reuselanguageinvoker") if meta is not None else None
    if node is None or node.text == "true":
        return []
    value = node.text or ""
    if value.strip().lower() in ("true", "1", "yes"):
        return [finding("plugin.reuse-invoker-off", sub.xml_path, node.sourceline, value,
                        f"Kodi turns reuselanguageinvoker on only for the exact text true, so {value!r} leaves "
                        f"it off and every call starts a new Python interpreter; write true", WARNING)]
    return [finding("plugin.reuse-invoker-off", sub.xml_path, node.sourceline, value,
                    "reuselanguageinvoker is off, so every call into the plugin starts a new Python interpreter; "
                    "true lets Kodi reuse the last one when the plugin runs again")]

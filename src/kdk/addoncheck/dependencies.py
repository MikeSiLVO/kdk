"""Checks of the <import> elements: core versions per branch, availability and required imports."""

from __future__ import annotations

import ast
import re

from . import versions
from .api import _first_uses
from .packaging.version import Version
from .releases import CORE, TARGETS, display
from .rules import HINT, WARNING, finding
from .submission import Submission

RESOURCE_PATH = re.compile(r"resource://([\w-]+(?:\.[\w-]+)+)/")
ADDON_TEST = re.compile(r"System\.(?:HasAddon|AddonIsEnabled)\(\s*([\w.-]+)\s*\)", re.IGNORECASE)
# resource add-ons every Kodi comes with
SHIPPED = {"resource.images.weathericons.default", "resource.language.en_gb", "resource.uisounds.kodi"}

# imports the Kodi repo's checker never looks up in the branch's list
IGNORED = {
    "xbmc.metadata.scraper.albums", "xbmc.metadata.scraper.movies", "xbmc.metadata.scraper.musicvideos",
    "xbmc.metadata.scraper.tvshows", "xbmc.metadata.scraper.library", "xbmc.ui.screensaver", "xbmc.player.musicviz",
    "xbmc.python.pluginsource", "xbmc.python.script", "xbmc.python.weather", "xbmc.python.lyrics",
    "xbmc.python.library", "xbmc.python.module", "xbmc.subtitle.module", "kodi.context.item", "kodi.game.controller",
    "xbmc.gui.skin", "xbmc.webinterface", "xbmc.addon.repository", "xbmc.pvrclient", "kodi.gameclient",
    "kodi.peripheral", "kodi.resource", "xbmc.addon.video", "xbmc.addon.audio", "xbmc.addon.image",
    "xbmc.addon.executable", "kodi.addon.game", "kodi.audioencoder", "kodi.audiodecoder", "xbmc.service",
    "kodi.resource.images", "kodi.resource.language", "kodi.resource.uisounds", "kodi.resource.games",
    "kodi.resource.font", "kodi.inputstream", "kodi.vfs", "kodi.imagedecoder", "xbmc.addon", "xbmc.gui",
    "xbmc.json", "xbmc.metadata", "xbmc.python", "script.module.pil", "kodi.binary.global.main",
    "kodi.binary.global.audioengine", "kodi.binary.global.filesystem", "kodi.binary.global.general",
    "kodi.binary.global.gui", "kodi.binary.global.network", "kodi.binary.global.tools",
    "kodi.binary.instance.audiodecoder", "kodi.binary.instance.audioencoder", "kodi.binary.instance.game",
    "kodi.binary.instance.imagedecoder", "kodi.binary.instance.inputstream", "kodi.binary.instance.peripheral",
    "kodi.binary.instance.pvr", "kodi.binary.instance.screensaver", "kodi.binary.instance.vfs",
    "kodi.binary.instance.videocodec", "kodi.binary.instance.visualization", "script.module.pycryptodome",
}

# the import each extension point needs
EXTENSIONS = {
    "kodi.gameclient": "kodi.binary.instance.game", "xbmc.gui.skin": "xbmc.gui",
    "kodi.vfs": "kodi.binary.instance.vfs", "xbmc.metadata.scraper.albums": "xbmc.metadata",
    "xbmc.metadata.scraper.artists": "xbmc.metadata", "xbmc.metadata.scraper.library": "xbmc.metadata",
    "xbmc.metadata.scraper.movies": "xbmc.metadata", "xbmc.metadata.scraper.musicvideos": "xbmc.metadata",
    "xbmc.metadata.scraper.tvshows": "xbmc.metadata", "xbmc.pvrclient": "kodi.binary.instance.pvr",
    "xbmc.python.library": "xbmc.python", "xbmc.python.lyrics": "xbmc.python", "xbmc.python.module": "xbmc.python",
    "xbmc.python.pluginsource": "xbmc.python", "xbmc.python.script": "xbmc.python",
    "xbmc.python.weather": "xbmc.python", "xbmc.ui.screensaver": "xbmc.python", "xbmc.webinterface": "xbmc.json",
}


def check(sub: Submission) -> list[dict]:
    """Issue rows for imports, present or missing; a broken add-on gets only the Python 3 check."""
    root = sub.root
    if root is None:
        return []
    rows = []
    imports = root.findall("requires/import")
    for node in imports:
        addon, version = node.get("addon") or "", node.get("version")
        parsed = versions.parse(version)
        if addon == "xbmc.python" and parsed is not None and parsed < Version("3.0.0"):
            rows.append(finding("deps.python-below-3", sub.xml_path, node.sourceline, addon,
                                f"xbmc.python {version} is below 3.0.0; add-ons must target Python 3"))
        if sub.broken:
            continue
        if addon in CORE:
            rows += _core_rows(sub, node, addon, version)
        elif node.get("optional") != "true":
            rows += _module_rows(sub, node, addon, version)
        if addon == "script.module.simplejson":
            rows.append(finding("deps.simplejson", sub.xml_path, node.sourceline, addon,
                                "script.module.simplejson is not needed; Python's own json module does the same"))
        if addon == "xbmc.addon":
            rows.append(finding("deps.unneeded-core", sub.xml_path, node.sourceline, addon,
                                "The xbmc.addon import is not needed by Python add-ons; remove it"))
        elif addon == "xbmc.gui" and not any(rel.startswith("resources/skins/") and rel.lower().endswith(".xml")
                                             for rel in sub.files):
            rows.append(finding("deps.unneeded-core", sub.xml_path, node.sourceline, addon,
                                "The xbmc.gui import is needed only for window XML under resources/skins; this "
                                "add-on has none"))
    if sub.broken:
        return rows
    imported = {node.get("addon") for node in imports}
    for ext in root.findall("extension"):
        needed = EXTENSIONS.get(ext.get("point") or "")
        if needed and needed not in imported:
            rows.append(finding("deps.extension-import", sub.xml_path, ext.sourceline, needed,
                                f"{ext.get('point')} needs an import of {needed}"))
    return rows + _resource_rows(sub, imported) + _consumer_rows(sub, root)


def _resource_rows(sub: Submission, imported: set[str | None]) -> list[dict]:
    """One row per add-on resource:// paths load from; imported, Kodi's and own id left out."""
    texts = _own_texts(sub)
    tested = {addon for _, _, text in texts for addon in ADDON_TEST.findall(text)}
    places = {(rel, line, addon) for rel, line, text in texts for addon in RESOURCE_PATH.findall(text)}
    rows = []
    for rel, line, addon in sorted(places):
        if addon in imported or addon in SHIPPED or addon == sub.addon_id:
            continue
        if addon in tested:
            rows.append(finding("deps.undeclared-resource", sub.abs(rel), line, addon,
                                f"addon.xml does not import {addon}; the add-on checks that it is installed, and an "
                                f"optional=\"true\" import would also list it among the add-on's dependencies", HINT))
        else:
            rows.append(finding("deps.undeclared-resource", sub.abs(rel), line, addon,
                                f"addon.xml does not import {addon}, so nothing loads from its resource:// paths "
                                f"where it is not installed; add it to <requires>"))
    return _first_uses(rows)


def _own_texts(sub: Submission) -> list[tuple[str, int, str]]:
    """File, line and text of strings in window XML, settings.xml and own Python, docstrings out."""
    # other XML may be data for the running skin, which then loads the paths itself
    texts = [(rel, line, text) for rel, line, text in sub.xml_texts()
             if rel == "resources/settings.xml" or rel.startswith("resources/skins/")]
    for rel, tree in sub.own_code().items():
        unused = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
        texts += [(rel, node.lineno, node.value) for node in ast.walk(tree) if isinstance(node, ast.Constant)
                  and isinstance(node.value, str) and id(node) not in unused]
    return texts


def _core_rows(sub: Submission, node, addon: str, version: str | None) -> list[dict]:
    """A core import with no version, or against the oldest accepted, first shipped and advised."""
    abi = CORE[addon][sub.release]
    if not version:
        if node.get("optional") == "true":
            return []
        return [finding("deps.no-version", sub.xml_path, node.sourceline, addon,
                        f"The {addon} import has no version, which Kodi reads as too old to install")]
    parsed = versions.parse(version)
    if parsed is None:
        return []
    rows = []
    floor, ceiling, advised = (Version(v) for v in abi)
    needed = versions.parse(node.get("minversion")) or parsed
    if parsed < floor:
        rows.append(finding("deps.abi-below-min", sub.xml_path, node.sourceline, addon,
                            f"{addon} {version} is below {abi.floor}, the oldest {display(sub.release)} accepts, "
                            f"so Kodi refuses to install the add-on"))
    elif needed > ceiling:
        rows.append(finding("deps.abi-above-branch", sub.xml_path, node.sourceline, addon,
                            f"{addon} {node.get('minversion') or version} is above {abi.ceiling}, which "
                            f"the first release of {display(sub.release)} ships, so the add-on cannot install there"))
    elif parsed < advised <= ceiling:
        rows.append(finding("deps.not-advised", sub.xml_path, node.sourceline, addon,
                            f"The Kodi repo advises {addon} {abi.advised} for {display(sub.release)}; {version} "
                            f"installs fine"))
    return rows


def _module_rows(sub: Submission, node, addon: str, version: str | None) -> list[dict]:
    """A non-core import missing from the branch, above what it holds, or without a version."""
    if addon in IGNORED:
        return []
    if sub.index.has(sub.release):
        held = sub.index.highest(sub.release, addon)
        if held is None:
            return [finding("deps.unavailable", sub.xml_path, node.sourceline, addon,
                            f"{addon} is not in the {display(sub.release)} repository, so the add-on cannot "
                            f"install until it is")]
        held_parsed, parsed = versions.parse(held), versions.parse(version)
        if parsed is not None and held_parsed is not None and held_parsed < parsed:
            return [finding("deps.version-unavailable", sub.xml_path, node.sourceline, addon,
                            f"{addon} {version} is needed but the {display(sub.release)} repository holds "
                            f"{held}, so Kodi will not install the add-on")]
    if not version:
        return [finding("deps.no-version", sub.xml_path, node.sourceline, addon,
                        f"The {addon} import has no version; give the oldest version the add-on works with",
                        WARNING)]
    return []


def _consumer_rows(sub: Submission, root) -> list[dict]:
    """A module no add-on from Matrix on imports; a notice instead when the folder lacks a list."""
    addon_id = sub.addon_id
    if not addon_id.startswith("script.module.") or not sub.index.folder:
        return []
    # add-ons on the branches before these run on Python 2 and cannot use the module
    if not all(sub.index.given(b) for b in TARGETS):
        sub.notices.append(f"The index folder does not hold every add-on list from {display(TARGETS[0])} on, so "
                           f"deps.module-no-consumer was not checked")
        return []
    if not all(sub.index.has(b) for b in TARGETS):
        return []
    target = TARGETS.index(sub.release)
    consumers: set[tuple[str, str]] = set()
    for branch in TARGETS[:target]:
        consumers |= sub.index.dependents(branch, addon_id)
    held = None
    # on a newer branch with another version, the users are that version's
    for branch in TARGETS[target:]:
        found = sub.index.highest(branch, addon_id)
        if found and held and found != held:
            break
        held = found
        consumers |= sub.index.dependents(branch, addon_id)
    if consumers:
        return []
    return [finding("deps.module-no-consumer", sub.xml_path, root.sourceline, addon_id,
                    f"No add-on in the Kodi repo for {display(TARGETS[0])} or newer imports {addon_id}; a module is "
                    f"accepted for the add-ons that use it")]

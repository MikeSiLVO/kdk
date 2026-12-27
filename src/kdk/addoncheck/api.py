"""Checks of Kodi's Python API use: removed and deprecated names, waits, builtins and JSON-RPC."""

from __future__ import annotations

import ast
import functools
import json
import os
import re
import xml.etree.ElementTree as StdET

from lxml import etree as ET

from ..libs.addon.addon import Addon
from .access import last_name
from .names import Names, file_names
from .origins import finder
from .releases import display, lower
from .rules import HINT, WARNING, finding
from .submission import PARSER, Submission
from .wrappers import other_addon

PREFIXED = re.compile(r"^\s*xbmc\.([a-z][\w.]*)", re.IGNORECASE)
INSTALL = re.compile(r"^\s*(?:xbmc\.)?installaddon\(", re.IGNORECASE)

# names that raise on every branch the add-on checks cover, with what replaced them
REMOVED = {
    "xbmc.LOGNOTICE": "use xbmc.LOGINFO",
    "xbmc.LOGSEVERE": "use xbmc.LOGFATAL",
    "xbmc.abortRequested": "use xbmc.Monitor().abortRequested()",
    "xbmc.makeLegalFilename": "it moved to xbmcvfs.makeLegalFilename",
    "xbmc.validatePath": "it moved to xbmcvfs.validatePath",
    "xbmcgui.ListItem.setIconImage": "use setArt",
    "xbmcgui.ListItem.setThumbnailImage": "use setArt",
}

# names that still work from nexus on but log a deprecation warning on every call
LOGGED = {
    "xbmcgui.ListItem.setInfo": "the InfoTagVideo, InfoTagMusic, InfoTagPicture or InfoTagGame setters",
    "xbmcgui.ListItem.setUniqueIDs": "InfoTagVideo.setUniqueIDs()",
    "xbmcgui.ListItem.setRating": "InfoTagVideo.setRating()",
    "xbmcgui.ListItem.addSeason": "InfoTagVideo.addSeason()",
    "xbmcgui.ListItem.getUniqueID": "InfoTagVideo.getUniqueID()",
    "xbmcgui.ListItem.getRating": "InfoTagVideo.getRating()",
    "xbmcgui.ListItem.getVotes": "InfoTagVideo.getVotesAsInt()",
    "xbmcgui.ListItem.setCast": "InfoTagVideo.setCast()",
    "xbmcgui.ListItem.addAvailableArtwork": "InfoTagVideo.addAvailableArtwork()",
    "xbmcgui.ListItem.addStreamInfo": "InfoTagVideo.addVideoStream(), addAudioStream() or addSubtitleStream()",
    "xbmc.InfoTagVideo.getVotes": "getVotesAsInt()",
    "xbmc.InfoTagVideo.getLastPlayed": "getLastPlayedAsW3C()",
    "xbmc.InfoTagVideo.getPremiered": "getPremieredAsW3C()",
    "xbmc.InfoTagVideo.getFirstAired": "getFirstAiredAsW3C()",
    "xbmc.InfoTagMusic.getLastPlayed": "getLastPlayedAsW3C()",
}
LOGGED_PIERS = {"xbmcgui.ListItem.setAvailableFanart": "InfoTagVideo.setAvailableFanart()"}
# setInfo keys each type reads without the deprecation warning; game warns on any key
SETINFO_QUIET = {
    "video": {"count", "size", "overlay", "date"},
    "music": {"count", "size", "date"},
    "pictures": {"count", "size", "title", "picturepath", "date"},
    "game": set(),
}
RESUME_KEYS = {"resumetime", "totaltime"}
VALUE_ONLY = {
    *(f"xbmc.{name}" for name in ("getCondVisibility", "getInfoLabel", "getInfoImage", "getRegion", "getSkinDir",
                                  "getLanguage", "getLocalizedString")),
    *(f"xbmcaddon.Addon.{name}" for name in ("getSetting", "getSettingBool", "getSettingInt", "getSettingNumber",
                                             "getSettingString", "getAddonInfo", "getLocalizedString")),
    "xbmcvfs.exists", "xbmcvfs.translatePath", "xbmcgui.Window.getProperty",
}

# names deprecated in Kodi's documentation from nexus on, without a warning at run time
SETTING_KINDS = ("Bool", "Int", "Number", "String")
DOCUMENTED = {
    **{f"xbmcaddon.Addon.getSetting{kind}": f"Addon().getSettings().get{kind}()" for kind in SETTING_KINDS},
    "xbmc.InfoTagVideo.getDirector": "getDirectors()",
    "xbmc.InfoTagVideo.getWritingCredits": "getWriters()",
    "xbmc.InfoTagVideo.getGenre": "getGenres()",
    "xbmc.InfoTagVideo.getCast": "getActors()",
    "xbmc.InfoTagMusic.getGenre": "getGenres()",
}
# documented as deprecated, but the replacement leaves an open settings dialog on the old value
DOCUMENTED_SETTERS = {f"xbmcaddon.Addon.setSetting{kind}": f"Addon().getSettings().set{kind}()"
                      for kind in SETTING_KINDS}
ADDON_SETTERS = {"setSetting", *(f"setSetting{kind}" for kind in SETTING_KINDS)}
SETTINGS_SETTERS = {f"set{kind}{many}" for kind in SETTING_KINDS for many in ("", "List")}
BROAD = {"Exception", "BaseException"}


@functools.lru_cache(maxsize=1)
def _jsonrpc() -> dict:
    """Each branch's JSON-RPC methods by lowercased name, with their name and allowed properties."""
    with open(os.path.join(os.path.dirname(__file__), "data", "jsonrpc.json"), encoding="utf-8") as f:
        return json.load(f)["methods"]


@functools.lru_cache(maxsize=1)
def _builtins() -> frozenset[str]:
    """Lowercased names of the builtins Kodi registers, from the newest release's bundled list."""
    path = os.path.join(os.path.dirname(__file__), "..", "data", Addon.newest_release(), "data.xml")
    root = StdET.parse(path).getroot()
    return frozenset((item.findtext("code") or "").split("(", 1)[0].strip().lower()
                     for item in root.iterfind("builtins/item"))


def _prefix_row(sub: Submission, rel: str, line: int, text: str) -> list[dict]:
    """The row for a builtin string written with the XBMC. prefix; none for any other text."""
    found = PREFIXED.match(text)
    if not found or found.group(1).lower() not in _builtins():
        return []
    written = found.group(0).strip()
    return [finding("api.builtin-prefix", sub.abs(rel), line, written,
                    f"{written} is an unknown builtin from Kodi 19 (Matrix) on, so nothing runs; drop the XBMC. prefix "
                    f"and write {found.group(1)}")]


def _settings_prefix_rows(sub: Submission) -> list[dict]:
    """Builtins in settings.xml actions written with the XBMC. prefix."""
    rel = "resources/settings.xml"
    if rel not in sub.files:
        return []
    try:
        root = ET.parse(sub.abs(rel), PARSER).getroot()
    except (OSError, ET.XMLSyntaxError):
        return []
    rows = []
    for node in root.iter():
        if node.get("action"):
            rows += _prefix_row(sub, rel, node.sourceline or 0, node.get("action") or "")
        if node.tag == "data" and node.getparent() is not None and node.getparent().get("type") == "action":
            rows += _prefix_row(sub, rel, node.sourceline or 0, node.text or "")
    return rows


def _annotation_strings(tree: ast.Module) -> set[int]:
    """Ids of the strings in type annotations, which never run as builtins."""
    found = set()
    for node in ast.walk(tree):
        note = node.annotation if isinstance(node, (ast.arg, ast.AnnAssign)) else \
            node.returns if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else None
        if note is not None:
            found |= {id(n) for n in ast.walk(note) if isinstance(n, ast.Constant)}
    return found


def check(sub: Submission) -> list[dict]:
    """Issue rows for the Kodi API use in the add-on's own Python and its settings actions."""
    rows, logged = _settings_prefix_rows(sub), {}
    for rel, tree in sub.own_code().items():
        names = file_names(sub, rel)
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        reported = set()
        annotations = _annotation_strings(tree)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
                rows += _name_rows(sub, rel, node, names.qualify(node), parents, reported)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                if id(node) not in annotations:
                    rows += _prefix_row(sub, rel, node.lineno, node.value)
                if id(node) not in annotations and INSTALL.match(node.value):
                    rows.append(finding("api.install-addon", sub.abs(rel), node.lineno, "InstallAddon",
                                        "InstallAddon installs another add-on once Kodi has asked the user, and "
                                        "only from an enabled repository; the Kodi repo accepts it only for an "
                                        "add-on in the official repo"))
            elif isinstance(node, ast.Call):
                rows += _call_rows(sub, rel, node, names.call(node), names)
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                called, args = names.call(node.value), node.value.args
                # a bare getCondVisibility on a fixed condition is a wait for the GUI lock
                waits = called == "xbmc.getCondVisibility" and bool(args) and isinstance(args[0], ast.Constant)
                if called in VALUE_ONLY and not waits:
                    rows.append(finding("py.result-discarded", sub.abs(rel), node.lineno, called,
                                        f"{called}() only returns a value, and this line discards it, so the "
                                        f"call has no effect"))
        info = _info_logs(tree, names)
        if info:
            logged[rel] = info
    return [r for r in rows if r["rule"] != "py.deprecated-doc"] + _first_uses(
        [r for r in rows if r["rule"] == "py.deprecated-doc"]) + _info_row(sub, logged)


def _info_row(sub: Submission, logged: dict[str, list[int]]) -> list[dict]:
    """One row for the add-on's LOGINFO logging, at the first file's first use, naming files."""
    if not logged:
        return []
    files = sorted(logged)
    total = sum(len(lines) for lines in logged.values())
    listed = ", ".join(files[:3]) + f" and {len(files) - 3} more" if len(files) > 3 else \
        ", ".join(files[:-1]) + " and " + files[-1] if len(files) > 1 else files[0]
    uses = f"{total} uses" if total > 1 else "1 use"
    return [finding("api.log-info", sub.abs(files[0]), logged[files[0]][0], "xbmc.LOGINFO",
                    f"xbmc.log at LOGINFO writes to every user's log, {uses} in {listed}; the Kodi repo asks "
                    f"add-ons to log at LOGDEBUG, which shows only with debug logging on", HINT)]


def _info_logs(tree: ast.Module, names: Names) -> list[int]:
    """Lines of xbmc.log calls at LOGINFO, and of LOGINFO defaults a function hands to xbmc.log."""
    lines = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and names.call(node) == "xbmc.log":
            level = _log_level(node)
            if level is not None and names.qualify(level) == "xbmc.LOGINFO":
                lines.add(node.lineno)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            params = [a.arg for a in node.args.posonlyargs + node.args.args]
            defaults = dict(zip(params[len(params) - len(node.args.defaults):], node.args.defaults))
            defaults.update({a.arg: d for a, d in zip(node.args.kwonlyargs, node.args.kw_defaults) if d is not None})
            for call in ast.walk(node):
                level = _log_level(call) if isinstance(call, ast.Call) and names.call(call) == "xbmc.log" else None
                if isinstance(level, ast.Name) and level.id in defaults and \
                        names.qualify(defaults[level.id]) == "xbmc.LOGINFO":
                    lines.add(defaults[level.id].lineno)
    return sorted(lines)


def _log_level(node: ast.Call) -> ast.expr | None:
    """The level an xbmc.log call passes, by keyword or second argument; None for the default."""
    return next((k.value for k in node.keywords if k.arg == "level"), node.args[1] if len(node.args) > 1 else None)


def _first_uses(rows: list[dict]) -> list[dict]:
    """One row per name: its first use, with the use count when used more than once."""
    by_name: dict[str, list[dict]] = {}
    for row in rows:
        by_name.setdefault(row["subject"], []).append(row)
    out = []
    for group in by_name.values():
        first = min(group, key=lambda r: (r["file"], r["line"]))
        count = f"; used {len(group)} times, this is the first" if len(group) > 1 else ""
        out.append({**first, "message": first["message"] + count})
    return out


def _name_rows(sub: Submission, rel: str, node, name: str | None, parents: dict, reported: set) -> list[dict]:
    """Rows for a name new to its line, marked seen: translatePath, removed, deprecated names."""
    if not name or (node.lineno, name) in reported:
        return []
    reported.add((node.lineno, name))
    path, line = sub.abs(rel), node.lineno
    if name == "xbmc.translatePath" and not _translatepath_fallback(node, parents):
        severity = WARNING if sub.release == "matrix" else None
        return [finding("py.translatepath", path, line, name,
                        "xbmc.translatePath is removed in Kodi 20 (Nexus) and newer, where it raises "
                        "AttributeError; use xbmcvfs.translatePath" if severity is None else
                        "xbmc.translatePath is deprecated, and removed in Kodi 20 (Nexus) and newer; use "
                        "xbmcvfs.translatePath", severity)]
    if name in REMOVED:
        return [finding("py.removed-api", path, line, name,
                        f"{name} no longer exists and raises at run time; {REMOVED[name]}")]
    if sub.release == "matrix":
        return []
    return _deprecated_rows(sub, rel, node, name, parents)


def _deprecated_rows(sub: Submission, rel: str, node, name: str, parents: dict) -> list[dict]:
    """Rows for a deprecated name, unless it only backs up its replacement in a lookup handler."""
    path, line = sub.abs(rel), node.lineno
    logged = LOGGED.get(name) or (LOGGED_PIERS.get(name) if sub.release not in lower("piers") else None)
    replacement = logged or DOCUMENTED.get(name)
    if replacement and _replaced_fallback(node, parents, replacement):
        return []
    if name == "xbmcgui.ListItem.setInfo":
        if _setinfo_quiet(node, parents):
            return []
        return [finding("py.deprecated-logged", path, line, name,
                        f"{name} logs a deprecation warning for any key but count, size and date, plus "
                        f"overlay for video and title and picturepath for pictures, and for any key at all "
                        f"on game items; use {logged}")]
    if logged:
        return [finding("py.deprecated-logged", path, line, name,
                        f"{name} logs a deprecation warning on every call; use {logged}")]
    if name in DOCUMENTED:
        return [finding("py.deprecated-doc", path, line, name, f"{name} is deprecated; use {DOCUMENTED[name]}")]
    if name in DOCUMENTED_SETTERS:
        return [finding("py.deprecated-doc", path, line, name,
                        f"{name} is deprecated in Kodi's docs, but keep it: {DOCUMENTED_SETTERS[name]} does not "
                        f"update the add-on's settings dialog if it is open, and pressing OK there then saves "
                        f"the dialog's old value over the new one")]
    return []


def _setinfo_quiet(node, parents: dict) -> bool:
    """True when setInfo's literal dict is empty or holds only keys its type reads quietly."""
    call = parents.get(node)
    if not isinstance(call, ast.Call) or call.func is not node:
        return False
    given = {k.arg: k.value for k in call.keywords if k.arg}
    kind = call.args[0] if call.args else given.get("type")
    labels = call.args[1] if len(call.args) > 1 else given.get("infoLabels")
    if not isinstance(labels, ast.Dict):
        return False
    keys = [k.value.lower() for k in labels.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)]
    if len(keys) != len(labels.keys):
        return False
    if not keys:
        return True
    if not (isinstance(kind, ast.Constant) and isinstance(kind.value, str)):
        return False
    quiet = SETINFO_QUIET.get(kind.value.lower())
    return quiet is not None and set(keys) <= quiet


def _translatepath_fallback(node, parents: dict) -> bool:
    """True when xbmc.translatePath backs up xbmcvfs.translatePath or sits in a lookup handler."""
    child, parent = node, parents.get(node)
    while parent is not None:
        if isinstance(parent, ast.BoolOp) and isinstance(parent.op, ast.Or):
            before = parent.values[:parent.values.index(child)] if child in parent.values else []
            if any("translatePath" in ast.dump(value) for value in before):
                return True
        if isinstance(parent, ast.IfExp) and child is not parent.test and "translatePath" in ast.dump(parent.test):
            return True
        if isinstance(parent, ast.ExceptHandler) and _catches_lookup(parent, parents.get(parent)):
            return True
        child, parent = parent, parents.get(parent)
    return False


def _catches_lookup(handler: ast.ExceptHandler, block) -> bool:
    """True when it catches AttributeError, or all errors over a try that looks up translatePath."""
    caught = _caught(handler)
    if "AttributeError" in caught:
        return True
    return bool(caught & BROAD) and any("translatePath" in ast.dump(statement) for statement in getattr(block, "body", ()))


def _caught(handler: ast.ExceptHandler) -> set[str]:
    """Exception names an except clause catches; BaseException for a bare one."""
    if handler.type is None:
        return {"BaseException"}
    return {n.id if isinstance(n, ast.Name) else n.attr
            for n in ast.walk(handler.type) if isinstance(n, (ast.Name, ast.Attribute))}


def _replaced_fallback(node, parents: dict, replacement: str) -> bool:
    """True when inside an AttributeError or catch-all handler whose try uses the newer call."""
    marks = set(re.findall(r"\b[a-z]\w*(?=\()", replacement)) | ({"InfoTag"} if "InfoTag" in replacement else set())
    parent = parents.get(node)
    while parent is not None:
        if isinstance(parent, ast.ExceptHandler) and _caught(parent) & ({"AttributeError"} | BROAD):
            body = getattr(parents.get(parent), "body", ())
            if any(mark in ast.dump(statement) for statement in body for mark in marks):
                return True
        parent = parents.get(parent)
    return False


def _keywords(node: ast.Call) -> set[str]:
    """Names of the keyword arguments a call passes."""
    return {k.arg for k in node.keywords if k.arg}


def _call_rows(sub: Submission, rel: str, node: ast.Call, called: str | None, names: Names) -> list[dict]:
    """Rows for one call: arguments, resume keys, waits, other add-ons, builtins and JSON-RPC."""
    path, line, rows = sub.abs(rel), node.lineno, []
    keywords = _keywords(node)
    removed = None
    if called == "xbmcgui.ListItem" and (keywords & {"iconImage", "thumbnailImage"} or (
            len(node.args) > 3 and not (isinstance(node.args[3], ast.Constant) and isinstance(node.args[3].value, bool)))):
        removed = "xbmcgui.ListItem() takes label, label2, path and offscreen; set icons with setArt"
    elif called in ("xbmcgui.Dialog.yesno", "xbmcgui.Dialog.ok") and (
            keywords & {"line1", "line2", "line3"} or (called.endswith(".ok") and len(node.args) > 2)):
        removed = f"{called.rsplit('.', 1)[1]}() takes a heading and one message; line1 to line3 are gone"
    elif called in ("xbmcgui.DialogProgress.create", "xbmcgui.DialogProgress.update") and (
            keywords & {"line2", "line3"} or len(node.args) > 2):
        removed = f"DialogProgress.{called.rsplit('.', 1)[1]}() takes one message; line2 and line3 are gone"
    elif called == "xbmcgui.ControlEdit" and "isPassword" in keywords:
        removed = "ControlEdit no longer takes isPassword; use setType with xbmcgui.INPUT_TYPE_PASSWORD"
    elif called == "xbmc.startServer" and sub.release != "matrix" and (len(node.args) > 2 or "bWait" in keywords):
        removed = "xbmc.startServer() no longer takes the wait argument"
    if removed:
        rows.append(finding("py.removed-api", path, line, called or "", f"{removed}; the call raises at run time"))
    method = node.func.attr if isinstance(node.func, ast.Attribute) else ""
    if method in ("setProperty", "getProperty") and called and called.startswith("xbmcgui.ListItem.") and \
            sub.release != "matrix" and _literal(node.args[0] if node.args else None).lower() in RESUME_KEYS:
        rows.append(finding("py.deprecated-logged", path, line, _literal(node.args[0]),
                            f"The {_literal(node.args[0])} property logs a deprecation warning; use "
                            f"InfoTagVideo.setResumePoint() and getResumeTime()"))
    if method == "waitForAbort" and node.args and _waits_forever(node.args[0]):
        rows.append(finding("py.waitforabort-zero", path, line, "waitForAbort",
                            "waitForAbort with a timeout of 0 or less waits until Kodi exits; give a positive "
                            "number of seconds"))
    return rows + _other_settings_row(sub, rel, node) + _builtin_rows(sub, rel, node, called, names, method)


def _other_settings_row(sub: Submission, rel: str, node: ast.Call) -> list[dict]:
    """The row for a call that changes a setting of another add-on; none for any other call."""
    changed = _changed_addon(sub, rel, node)
    if not changed:
        return []
    return [finding("py.other-addon-settings", sub.abs(rel), node.lineno, changed,
                    f"{last_name(node)} changes a setting of {changed}; the Kodi repo lets an add-on change only its "
                    f"own settings, even when both add-ons are yours, so leave the change to {changed}")]


def _changed_addon(sub: Submission, rel: str, node: ast.Call) -> str:
    """Id of the other add-on whose setting the call changes, on its Addon or Settings object."""
    if not isinstance(node.func, ast.Attribute):
        return ""
    holder = node.func.value
    if node.func.attr in ADDON_SETTERS:
        return other_addon(sub, rel, holder)
    if node.func.attr not in SETTINGS_SETTERS:
        return ""
    stores = [holder] if isinstance(holder, ast.Call) else finder(sub).bindings(rel, holder)
    owners = [other_addon(sub, rel, store.func.value) if isinstance(store, ast.Call) and
              isinstance(store.func, ast.Attribute) and store.func.attr == "getSettings" else "" for store in stores]
    return owners[0] if owners and all(owners) else ""


def _literal(node) -> str:
    """The text of a string literal, or of the literal parts of an f-string; empty otherwise."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
    return ""


def _waits_forever(node) -> bool:
    """True when a timeout constant is 0, negative or rounds to 0 milliseconds."""
    sign = 1
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        node, sign = node.operand, -1
    if not isinstance(node, ast.Constant) or isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
        return False
    return sign * node.value < 0.0005


def _builtin_rows(sub: Submission, rel: str, node: ast.Call, called: str | None, names: Names,
                  method: str) -> list[dict]:
    """The inputstreamaddon property, Notification builtins and JSON-RPC outside the schema."""
    path, line, rows = sub.abs(rel), node.lineno, []
    first = node.args[0] if node.args else None
    if (method == "setProperty" and _literal(first) == "inputstreamaddon") or \
            "#kodiprop:inputstreamaddon" in _literal(first).lower():
        rows.append(finding("api.inputstreamaddon", path, line, "inputstreamaddon",
                            "inputstreamaddon still works but logs a deprecation on every play; use inputstream"))
    if called == "xbmc.executebuiltin" and _literal(first).lower().startswith("notification("):
        rows.append(finding("api.notification-builtin", path, line, "Notification",
                            "xbmcgui.Dialog().notification() shows the same notification without building a "
                            "builtin string", HINT))
    if called == "xbmc.executeJSONRPC" and first is not None:
        rows += _jsonrpc_rows(sub, rel, line, first, names)
    return rows


def _payload(node, names: Names) -> tuple[str | None, list[str]]:
    """Method and literal properties of a literal JSON-RPC payload; (None, []) otherwise."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            data = json.loads(node.value)
        except ValueError:
            return None, []
        params = data.get("params") if isinstance(data, dict) else None
        props = params.get("properties") if isinstance(params, dict) else None
        method = data.get("method") if isinstance(data, dict) else None
        return (method if isinstance(method, str) else None,
                [p for p in props if isinstance(p, str)] if isinstance(props, list) else [])
    if isinstance(node, ast.Call) and names.call(node) == "json.dumps" and node.args and \
            isinstance(node.args[0], ast.Dict):
        fields = _dict_fields(node.args[0])
        method = fields.get("method")
        params = fields.get("params")
        props = _dict_fields(params).get("properties") if isinstance(params, ast.Dict) else None
        items = [e.value for e in props.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)] \
            if isinstance(props, (ast.List, ast.Tuple)) else []
        return (method.value if isinstance(method, ast.Constant) and isinstance(method.value, str) else None), items
    return None, []


def _dict_fields(node: ast.Dict) -> dict:
    """The values of a dict literal by their string keys."""
    return {k.value: v for k, v in zip(node.keys, node.values) if isinstance(k, ast.Constant)}


def _jsonrpc_rows(sub: Submission, rel: str, line: int, node, names: Names) -> list[dict]:
    """A literal JSON-RPC call to a method the branch lacks, or a property the method refuses."""
    method, props = _payload(node, names)
    if not method:
        return []
    known = _jsonrpc()[sub.release].get(method.lower())
    if known is None:
        return [finding("api.jsonrpc-schema", sub.abs(rel), line, method,
                        f"{method} is not a JSON-RPC method on {display(sub.release)}, so the call fails")]
    name, allowed = known
    bad = [p for p in props if allowed is not None and p not in allowed]
    return [finding("api.jsonrpc-schema", sub.abs(rel), line, f"{name} {p}",
                    f"{name} does not accept the property {p} on {display(sub.release)}, so the call fails")
            for p in bad]

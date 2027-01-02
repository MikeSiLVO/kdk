"""Checks of Kodi's Python API use: removed and deprecated names, waits, builtins and JSON-RPC."""

from __future__ import annotations

import ast
import functools
import json
import os
import re
import xml.etree.ElementTree as StdET
from typing import cast

from lxml import etree as ET

from ..libs.addon.addon import Addon
from .access import last_name
from .fallbacks import _before, never_runs, replaced_fallback, translatepath_fallback
from .names import Names, file_names
from .origins import _bindings, finder, own_nodes
from .plugin import _parents_of
from .practices import _function_of
from .releases import display, lower
from .rules import HINT, WARNING, finding
from .submission import PARSER, Submission
from .wrappers import other_addon

PREFIXED = re.compile(r"^\s*xbmc\.([a-z][\w.]*)", re.IGNORECASE)
INSTALL = re.compile(r"^\s*(?:xbmc\.)?installaddon\(", re.IGNORECASE)
DEBUG_SWITCH = re.compile(r"debug|verbose", re.IGNORECASE)
# not a login, logo, logout, dialog, catalog or blog
LOG_SETTING = re.compile(r"(?<!dia)(?<!cata)(?<!b)log(?!in|o|ic)", re.IGNORECASE)
OFF = {"", "0", "false", "off"}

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
    rows = _settings_prefix_rows(sub)
    for rel, tree in sub.own_code().items():
        names = file_names(sub, rel)
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        reported = set()
        annotations = _annotation_strings(tree)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
                rows += _name_rows(sub, rel, node, names, parents, reported)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                if id(node) not in annotations:
                    rows += _prefix_row(sub, rel, node.lineno, node.value)
                if id(node) not in annotations and INSTALL.match(node.value):
                    rows.append(finding("api.install-addon", sub.abs(rel), node.lineno, "InstallAddon",
                                        "InstallAddon installs another add-on once Kodi has asked the user, and "
                                        "only from an enabled repository; the Kodi repo accepts it only for an "
                                        "add-on in the official repo"))
            elif isinstance(node, ast.Call):
                rows += _call_rows(sub, rel, node, names, parents)
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                called, args = names.call(node.value), node.value.args
                # a bare getCondVisibility on a fixed condition is a wait for the GUI lock
                waits = called == "xbmc.getCondVisibility" and bool(args) and isinstance(args[0], ast.Constant)
                if called in VALUE_ONLY and not waits:
                    rows.append(finding("py.result-discarded", sub.abs(rel), node.lineno, called,
                                        f"{called}() only returns a value, and this line discards it, so the "
                                        f"call has no effect"))
    return [r for r in rows if r["rule"] != "py.deprecated-doc"] + _first_uses(
        [r for r in rows if r["rule"] == "py.deprecated-doc"]) + _info_row(sub)


def _info_row(sub: Submission) -> list[dict]:
    """One row for the add-on's LOGINFO logging, at the first file's first use, naming files."""
    used = _info_uses(sub)
    if not used:
        return []
    files = sorted({rel for rel, _ in used})
    listed = ", ".join(files[:3]) + f" and {len(files) - 3} more" if len(files) > 3 else \
        ", ".join(files[:-1]) + " and " + files[-1] if len(files) > 1 else files[0]
    uses = f"{len(used)} uses" if len(used) > 1 else "1 use"
    rel, line = min(used)
    return [finding("api.log-info", sub.abs(rel), line, "xbmc.LOGINFO",
                    f"xbmc.log at LOGINFO writes to every user's log, even with debug logging off, {uses} in {listed}; "
                    f"keep it for what a user needs to know, and log the rest at LOGDEBUG", HINT)]


def _info_uses(sub: Submission) -> set[tuple[str, int]]:
    """File and line of each use that logs at LOGINFO without a debug switch on."""
    queue = [(rel, level, node.lineno) for rel, tree in sub.own_code().items()
             for node in _log_calls(tree, file_names(sub, rel)) if (level := _log_level(node)) is not None]
    used, seen = _logger_uses(sub), {id(level) for _, level, _ in queue}
    for rel, level, line in queue:
        for source in _level_sources(sub, rel, level, set()):
            if _parameter_of(sub, rel, source) is None:
                used |= {(rel, line)} if _is_info(sub, rel, source) else set()
                continue
            given = [(file, value, value.lineno) for file, value in _given(sub, rel, source) if id(value) not in seen]
            queue += given
            seen |= {id(value) for _, value, _ in given}
    return used


def _logger_uses(sub: Submission) -> set[tuple[str, int]]:
    """File and line of each info call on a Python logger that logs at LOGINFO with debug off."""
    code = [(rel, node) for rel, tree in sub.own_code().items() for node in ast.walk(tree)]
    if not any(_writes_records(sub, rel, node) for rel, node in code) or \
            not any(_maps_info(sub, rel, node) for rel, node in code):
        return set()
    return {(rel, node.lineno) for rel, node in code if isinstance(node, ast.Call) and
            isinstance(node.func, ast.Attribute) and node.func.attr == "info" and
            any(last_name(made).lower() in ("logging", "getlogger", "get_logger")
                for made in (node.func.value, *finder(sub).bindings(rel, node.func.value))) and
            not _debug_only(sub, rel, node)}


def _writes_records(sub: Submission, rel: str, node: ast.AST) -> bool:
    """True for a logging handler that picks xbmc.log's level itself, with no debug switch on."""
    if not isinstance(node, ast.ClassDef) or not any("Handler" in ast.unparse(base) for base in node.bases):
        return False
    names = file_names(sub, rel)
    levels = [(call, _log_level(call)) for call in _log_calls(node, names)]
    return any(level is not None and not (names.qualify(level) or "").startswith("xbmc.") and
               not _debug_only(sub, rel, call) for call, level in levels)


def _maps_info(sub: Submission, rel: str, node: ast.AST) -> bool:
    """True for a dict or an if that gives Python's INFO level LOGINFO."""
    pairs: list[tuple[ast.expr, ast.expr]] = []
    if isinstance(node, ast.Dict):
        pairs = [(key, value) for key, value in zip(node.keys, node.values) if key is not None]
    elif isinstance(node, ast.If):
        pairs = [(node.test, n.value) for n in node.body if isinstance(n, (ast.Assign, ast.Return)) and n.value]
    names = file_names(sub, rel)
    return any(_is_info(sub, rel, source) for test, value in pairs
               if any(names.qualify(n) == "logging.INFO" for n in ast.walk(test) if isinstance(n, (ast.Name, ast.Attribute)))
               for source in _level_sources(sub, rel, value, set()))


def _log_calls(tree: ast.AST, names: Names) -> list[ast.Call]:
    """Calls of xbmc.log in a file or class, also by an attribute holding it."""
    nodes = list(ast.walk(tree))
    holding = {ast.unparse(target) for n in nodes if isinstance(n, ast.Assign) and names.qualify(n.value) == "xbmc.log"
               for target in n.targets if isinstance(target, ast.Attribute)}
    return [n for n in nodes if isinstance(n, ast.Call) and
            (names.call(n) == "xbmc.log" or holding and ast.unparse(n.func) in holding)]


def _is_info(sub: Submission, rel: str, level: ast.expr) -> bool:
    """True for xbmc.LOGINFO, by any name the file imports it under, or its number."""
    number = isinstance(level, ast.Constant) and type(level.value) is int and level.value == 1
    return number or file_names(sub, rel).qualify(level) == "xbmc.LOGINFO"


def _level_sources(sub: Submission, rel: str, level: ast.expr, seen: set[int]) -> list[ast.expr]:
    """What a level may come from with debug off, by names, either-or values and own returns."""
    if id(level) in seen or _debug_only(sub, rel, level):
        return []
    seen.add(id(level))
    function = _parameter_of(sub, rel, level)
    made = finder(sub).function(rel, level.func) if isinstance(level, ast.Call) else None
    if isinstance(level, ast.IfExp):
        parts = [level.body, level.orelse]
    elif isinstance(level, ast.BoolOp):
        parts = level.values
    elif function is not None:
        parts = [n.value for n in own_nodes(function) if isinstance(n, ast.Assign) and isinstance(level, ast.Name)
                 and any(isinstance(t, ast.Name) and t.id == level.id for t in n.targets)]
    elif made is not None and made[0] == rel:
        parts = [n.value for n in own_nodes(made[1]) if isinstance(n, ast.Return) and n.value]
    else:
        parts = finder(sub).bindings(rel, level)
    found = [source for part in parts for source in _level_sources(sub, rel, part, seen)]
    return [*found, level] if function is not None or not parts else found


def _parameter_of(sub: Submission, rel: str, node: ast.expr) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    """The function around a name that takes it as a parameter, else None."""
    if not isinstance(node, ast.Name):
        return None
    function = _function_of(node, _parents_of(sub, rel))
    return function if function is not None and _bindings(function, node.id) is None else None


def _given(sub: Submission, rel: str, name: ast.expr) -> list[tuple[str, ast.expr]]:
    """File and value calls give a parameter, and default if uncalled or skipped with debug off."""
    function = _parameter_of(sub, rel, name)
    if function is None or not isinstance(name, ast.Name):
        return []
    args = function.args
    params = [a.arg for a in args.posonlyargs + args.args]
    defaults = dict(zip(params[len(params) - len(args.defaults):], args.defaults))
    defaults.update({a.arg: d for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is not None})
    calls, passed = finder(sub).calls(rel, function), finder(sub).passed(rel, name)
    left_out = not calls or any(arg is None and not _debug_only(sub, file, call)
                                for (file, call), (_, arg) in zip(calls, passed))
    default = defaults.get(name.id) if left_out else None
    return ([(rel, default)] if default is not None else []) + [(file, arg) for file, arg in passed if arg is not None]


def _debug_only(sub: Submission, rel: str, node: ast.AST) -> bool:
    """True when the node runs only with a debug switch on, by an if around or a return before."""
    parents = _parents_of(sub, rel)
    while node in parents and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        parent = parents[node]
        inside = isinstance(parent, ast.If) and node in parent.body or \
            isinstance(parent, ast.IfExp) and node is parent.body
        left = [s.test.operand for s in _before(node, parent) if isinstance(s, ast.If) and
                isinstance(s.body[-1], ast.Return) and isinstance(s.test, ast.UnaryOp) and
                isinstance(s.test.op, ast.Not)]
        if any(_needs_debug(sub, rel, test) for test in ([parent.test] if inside else []) + left):
            return True
        node = parent
    return False


def _needs_debug(sub: Submission, rel: str, test: ast.expr) -> bool:
    """True when the condition holds only with a debug switch on."""
    if isinstance(test, ast.BoolOp):
        needs = [_needs_debug(sub, rel, value) for value in test.values]
        return any(needs) if isinstance(test.op, ast.And) else all(needs)
    if not isinstance(test, ast.Compare):
        return _debug_switch(sub, rel, test)
    against = test.comparators[0]
    if len(test.ops) > 1 or not isinstance(against, ast.Constant) or against.value is None:
        return False
    on = (ast.NotEq, ast.IsNot, ast.Gt) if str(against.value).lower() in OFF else (ast.Eq, ast.Is, ast.Gt, ast.GtE)
    return isinstance(test.ops[0], on) and _debug_switch(sub, rel, test.left)


def _debug_switch(sub: Submission, rel: str, expr: ast.expr) -> bool:
    """True for a switch named for debug output, an off-by-default log setting, or one never on."""
    if not isinstance(expr, (ast.Name, ast.Attribute, ast.Call)):
        return False
    values = finder(sub).bindings(rel, expr)
    texts = {n.value for e in (expr, *values) if isinstance(e, ast.Call) for n in ast.walk(e)
             if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    if DEBUG_SWITCH.search(ast.unparse(expr)) or (texts | {last_name(expr)}) & _log_settings(sub):
        return True
    return isinstance(expr, ast.Name) and _never_on(sub, rel, expr, values)


def _never_on(sub: Submission, rel: str, name: ast.Name, values: list[ast.expr]) -> bool:
    """True for a name only ever set to False or the like, a parameter by every own call."""
    known = cast("dict[int, bool]", sub.shared.setdefault("never_on", {}))
    if id(name) in known:
        return known[id(name)]
    # a function that calls itself asks again
    known[id(name)] = False
    # a global statement may set the name in another function
    sets = [n for n in ast.walk(sub.trees()[rel]) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
            and n.id == name.id]
    if len(sets) != len(values) or file_names(sub, rel).qualify(name) is not None:
        return False
    if finder(sub).passed(rel, name):
        values = [value for _, value in _given(sub, rel, name)]
    known[id(name)] = bool(values) and all(isinstance(v, ast.Constant) and not v.value for v in values)
    return known[id(name)]


def _log_settings(sub: Submission) -> frozenset[str]:
    """Ids of the add-on's settings named for logging that are off by default, read once per run."""
    if "log_settings" not in sub.shared:
        rel, found = "resources/settings.xml", []
        try:
            found = list(ET.parse(sub.abs(rel), PARSER).getroot().iter("setting")) if rel in sub.files else []
        except (OSError, ET.XMLSyntaxError):
            pass
        sub.shared["log_settings"] = frozenset(
            node.get("id") or "" for node in found if LOG_SETTING.search(node.get("id") or "") and
            (node.get("default") or node.findtext("default") or "").strip().lower() in OFF)
    return cast("frozenset[str]", sub.shared["log_settings"])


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


def _name_rows(sub: Submission, rel: str, node, names: Names, parents: dict, reported: set) -> list[dict]:
    """Rows for a name new to its line, marked seen: translatePath, removed, deprecated names."""
    name = names.qualify(node)
    if not name or (node.lineno, name) in reported:
        return []
    reported.add((node.lineno, name))
    path, line = sub.abs(rel), node.lineno
    if name == "xbmc.translatePath" and not translatepath_fallback(node, parents, names):
        severity = WARNING if sub.release == "matrix" else None
        return [finding("py.translatepath", path, line, name,
                        "xbmc.translatePath is removed in Kodi 20 (Nexus) and newer, where it raises "
                        "AttributeError; use xbmcvfs.translatePath" if severity is None else
                        "xbmc.translatePath is deprecated, and removed in Kodi 20 (Nexus) and newer; use "
                        "xbmcvfs.translatePath", severity)]
    if name in REMOVED and never_runs(node, parents, sub.release):
        return []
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
    if replacement and replaced_fallback(node, parents, replacement):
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


def _keywords(node: ast.Call) -> set[str]:
    """Names of the keyword arguments a call passes."""
    return {k.arg for k in node.keywords if k.arg}


def _fits_offscreen(arg: ast.expr) -> bool:
    """True for what a ListItem's offscreen argument takes: True, False or a name spelled so."""
    return isinstance(arg, ast.Constant) and isinstance(arg.value, bool) or last_name(arg) == "offscreen"


def _removed_argument(sub: Submission, node: ast.Call, called: str | None) -> str:
    """Message for a call that passes an argument the branch's Kodi does not take, else empty."""
    keywords, given = _keywords(node), len(node.args)
    if called == "xbmcgui.ListItem" and (keywords & {"iconImage", "thumbnailImage"} or
                                         any(not _fits_offscreen(arg) for arg in node.args[3:])):
        return "xbmcgui.ListItem() takes label, label2, path and offscreen; set icons with setArt"
    if called in ("xbmcgui.Dialog.yesno", "xbmcgui.Dialog.ok") and (
            keywords & {"line1", "line2", "line3"} or (called.endswith(".ok") and given > 2)):
        return f"{called.rsplit('.', 1)[1]}() takes a heading and one message; line1 to line3 are gone"
    if called in ("xbmcgui.DialogProgress.create", "xbmcgui.DialogProgress.update") and (
            keywords & {"line2", "line3"} or given > 2):
        return f"DialogProgress.{called.rsplit('.', 1)[1]}() takes one message; line2 and line3 are gone"
    if called == "xbmcgui.ControlEdit" and "isPassword" in keywords:
        return "ControlEdit no longer takes isPassword; use setType with xbmcgui.INPUT_TYPE_PASSWORD"
    if called == "xbmc.startServer" and sub.release != "matrix" and (given > 2 or "bWait" in keywords):
        return "xbmc.startServer() no longer takes the wait argument"
    return ""


def _call_rows(sub: Submission, rel: str, node: ast.Call, names: Names, parents: dict) -> list[dict]:
    """Rows for one call: arguments, resume keys, waits, other add-ons, builtins and JSON-RPC."""
    path, line, called = sub.abs(rel), node.lineno, names.call(node)
    rows, removed = [], _removed_argument(sub, node, called)
    if removed and not never_runs(node, parents, sub.release):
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

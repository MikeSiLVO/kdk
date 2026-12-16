"""Checks of plugins only: forced views and sorts, direct playback, list items, invoker reuse."""

from __future__ import annotations

import ast
import re
from typing import cast
from urllib.parse import parse_qsl

from lxml import etree as ET

from .names import Names, file_names, module_file
from .rules import WARNING, finding
from .submission import PARSER, Submission

PLUGIN_POINT = "xbmc.python.pluginsource"
VIEW_MODE = re.compile(r"container\.set(viewmode|sortmethod)\b", re.IGNORECASE)
FORCED = {"viewmode": ("Container.SetViewMode", "view", "view ids differ per skin, and "),
          "sortmethod": ("Container.SetSortMethod", "sort order", "")}
LISTINGS = {"xbmcplugin.addDirectoryItem", "xbmcplugin.addDirectoryItems", "xbmcplugin.setResolvedUrl",
            "xbmcgui.Dialog.select", "xbmcgui.Dialog.multiselect"}
WINDOWS = {"xbmcgui.WindowXML", "xbmcgui.WindowXMLDialog"}
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
PLUGIN_URL = re.compile(r"plugin://([^/?\s\"')]+)/?([^\s\"')]*)", re.IGNORECASE)
RUN_PLUGIN = re.compile(r"runplugin\(\s*[\"']?(?=plugin://)", re.IGNORECASE)
RUN_PLUGIN_OPEN = re.compile(r"runplugin\(\s*[\"']?$", re.IGNORECASE)
NOT_PLAYABLE = {"", "0", "false"}
CALLER_DEPTH = 4
ROUTE_NAME = re.compile(r"[A-Za-z_][\w.-]*")


def check(sub: Submission) -> list[dict]:
    """Issue rows for an add-on with a pluginsource extension; none for any other add-on."""
    root = sub.root
    if root is None or not any(e.get("point") == PLUGIN_POINT for e in root.findall("extension")):
        return []
    rows = _invoker_rows(sub)
    listitems = []
    for rel, tree in sub.own_code().items():
        rows += _forced_rows(sub, rel, tree)
        names = file_names(sub, rel)
        parents = _parents_of(sub, rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                called = names.call(node)
                if called == "xbmc.Player.play" and not _without_handle(node, parents) and \
                        rel not in _other_entries_only(sub) and not _action_only(sub, node, parents):
                    rows.append(finding("plugin.player-play", sub.abs(rel), node.lineno, called,
                                        "A plugin hands playback to Kodi with xbmcplugin.setResolvedUrl on an "
                                        "IsPlayable item; xbmc.Player().play() fits only a context menu "
                                        "action or another add-on's path"))
                elif called == "xbmcgui.ListItem" and not _offscreen(node) and \
                        _listed(sub, rel, node, names, parents):
                    listitems.append((rel, node.lineno))
    if listitems:
        rel, line = min(listitems)
        count = f"; {len(listitems)} ListItem calls lack it, this is the first" if len(listitems) > 1 else ""
        rows.append(finding("plugin.listitem-offscreen", sub.abs(rel), line, "xbmcgui.ListItem",
                            f"A ListItem made without offscreen=True takes Kodi's GUI lock in every setter, which "
                            f"slows the listing while Kodi draws; pass offscreen=True{count}"))
    return rows


def _forced_rows(sub: Submission, rel: str, tree: ast.Module) -> list[dict]:
    """Rows for the views and sorts a file forces; none for a file only other entries reach."""
    if rel in _other_entries_only(sub):
        return []
    rows = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        forced = VIEW_MODE.search(node.value)
        if forced:
            builtin, what, reason = FORCED[forced.group(1).lower()]
            rows.append(finding("plugin.view-mode", sub.abs(rel), node.lineno, builtin,
                                f"{builtin} overrides the {what} the user picked for this list; {reason}"
                                f"Kodi already remembers the {what} the user picks for each list, so the "
                                f"Kodi repo asks plugins to leave it to the user, even behind a setting"))
    return rows


def _without_handle(node: ast.Call, parents: dict) -> bool:
    """True for a call in one branch of a handle test whose other branch calls setResolvedUrl."""
    child = node
    while child in parents:
        parent = parents[child]
        if isinstance(parent, ast.If):
            other = parent.orelse if child in parent.body else parent.body
            if any("handle" in _name_of(n).lower() for n in ast.walk(parent.test)) and \
                    any(isinstance(n, ast.Call) and _name_of(n.func) == "setResolvedUrl"
                        for statement in other for n in ast.walk(statement)):
                return True
        child = parent
    return False


def _action_only(sub: Submission, node: ast.Call, parents: dict, depth: int = 0) -> bool:
    """True for a call reached only on an action route, directly or a few callers up."""
    routes = _action_routes(sub)
    if not routes:
        return False
    if _in_route_branch(node, parents, routes):
        return True
    scope = _scope(node, parents)
    if depth >= CALLER_DEPTH or not isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    calls = _calls_by_name(sub).get(scope.name, [])
    return bool(calls) and all(_action_only(sub, call, call_parents, depth + 1) for call, call_parents in calls)


def _calls_by_name(sub: Submission) -> dict[str, list[tuple[ast.Call, dict]]]:
    """Own-code calls by called name, each with its file's parents; built once per run."""
    if "calls_by_name" not in sub.shared:
        found: dict[str, list[tuple[ast.Call, dict]]] = {}
        for rel, tree in sub.own_code().items():
            parents = _parents_of(sub, rel)
            for call in ast.walk(tree):
                if isinstance(call, ast.Call) and _name_of(call.func):
                    found.setdefault(_name_of(call.func), []).append((call, parents))
        sub.shared["calls_by_name"] = found
    return cast("dict[str, list[tuple[ast.Call, dict]]]", sub.shared["calls_by_name"])


def _action_routes(sub: Submission) -> set[str]:
    """Route names in own RunPlugin URLs and script items that no other URL or code value reuses."""
    if "action_routes" not in sub.shared:
        constants = [(n, rel) for rel, tree in sub.own_code().items() for n in ast.walk(tree)
                     if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        handleless = _handleless_constants(sub)
        routes, listed = set(), set()
        for text, node in [(t, None) for t in _xml_texts(sub)] + [(str(n.value), n) for n, _ in constants]:
            actions = {m.end() for m in RUN_PLUGIN.finditer(text)}
            for url in PLUGIN_URL.finditer(text):
                if url.group(1) == sub.addon_id:
                    (routes if url.start() in actions or node in handleless else listed).update(
                        _url_values(url.group(2)))
        routes |= {value for n in handleless if "://" not in str(n.value) for value in _url_values(str(n.value))}
        listed |= {n.value for n, rel in constants if n not in handleless and not _compared(n, _parents_of(sub, rel))}
        sub.shared["action_routes"] = routes - listed
    return cast("set[str]", sub.shared["action_routes"])


def _xml_texts(sub: Submission) -> list[str]:
    """Element text and attribute values of every XML file in the add-on that parses."""
    texts = []
    for rel in sorted(sub.files):
        if not rel.lower().endswith(".xml"):
            continue
        try:
            root = ET.parse(sub.abs(rel), PARSER).getroot()
        except (OSError, ET.XMLSyntaxError):
            continue
        texts += [v for n in root.iter() if isinstance(n.tag, str) for v in [n.text or "", *n.attrib.values()]]
    return texts


def _handleless_constants(sub: Submission) -> set[ast.Constant]:
    """Strings, dict keys aside, in the URLs Kodi runs without a handle."""
    found: set[ast.Constant] = set()
    for rel, tree in sub.own_code().items():
        names, parents = file_names(sub, rel), _parents_of(sub, rel)
        for node in ast.walk(tree):
            for url in _handleless_urls(node, names, parents):
                found |= {c for c in ast.walk(url) if isinstance(c, ast.Constant) and isinstance(c.value, str)
                          and not (isinstance(parents.get(c), ast.Dict) and c in parents[c].keys)}
    return found


def _handleless_urls(node: ast.AST, names: Names, parents: dict) -> list[ast.expr]:
    """URLs at the node Kodi runs as a script: a RunPlugin f-string's or a script item's."""
    if isinstance(node, ast.JoinedStr):
        return [value.value for before, value in zip(node.values, node.values[1:])
                if isinstance(value, ast.FormattedValue) and isinstance(before, ast.Constant)
                and RUN_PLUGIN_OPEN.search(str(before.value))]
    if isinstance(node, ast.Call) and names.call(node) == "xbmcplugin.addDirectoryItem" and _script_item(node, parents):
        return _assigned(_argument(node, 1, "url"), parents)
    return []


def _script_item(call: ast.Call, parents: dict) -> bool:
    """True for a file item whose list item the function marks not playable, run as a script."""
    folder, item = _argument(call, 3, "isFolder"), _argument(call, 2, "listitem")
    if not isinstance(item, ast.Name) or (folder is not None and not (isinstance(folder, ast.Constant) and
                                                                       not folder.value)):
        return False
    values = [c.args[1] for c in _own_nodes(_scope(call, parents)) if isinstance(c, ast.Call)
              and _name_of(c.func) == "setProperty" and _root(c.func) == item.id and len(c.args) == 2
              and isinstance(c.args[0], ast.Constant) and str(c.args[0].value).lower() == "isplayable"]
    return bool(values) and all(isinstance(v, ast.Constant) and v.value in NOT_PLAYABLE for v in values)


def _argument(call: ast.Call, index: int, keyword: str) -> ast.expr | None:
    """The call's argument by position or name; None when it is not given."""
    if len(call.args) > index:
        return call.args[index]
    return next((k.value for k in call.keywords if k.arg == keyword), None)


def _assigned(expr: ast.expr | None, parents: dict) -> list[ast.expr]:
    """The expression, or for a name the values its scope assigns it; empty for no expression."""
    if not isinstance(expr, ast.Name):
        return [] if expr is None else [expr]
    return [n.value for n in _own_nodes(_scope(expr, parents)) if isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == expr.id for t in n.targets)]


def _url_values(tail: str) -> set[str]:
    """Path parts and query values of a plugin URL past its add-on id that read as a route name."""
    path, _, query = tail.partition("?")
    values = {part for part in path.split("/")} | {value for _, value in parse_qsl(query)}
    return {v for v in values if ROUTE_NAME.fullmatch(v) and v.lower() not in ("true", "false", "none")}


def _compared(node: ast.AST, parents: dict) -> bool:
    """True for a constant a comparison reads, on its own or in a tuple, list or set."""
    parent = parents.get(node)
    if isinstance(parent, (ast.Tuple, ast.List, ast.Set)):
        parent = parents.get(parent)
    return isinstance(parent, ast.Compare)


def _in_route_branch(node: ast.AST, parents: dict, routes: set[str]) -> bool:
    """True for a node in the body of an if, inside its function, whose test requires a route."""
    child = node
    while child in parents:
        parent = parents[child]
        if isinstance(parent, ast.If) and child in parent.body and _tests_route(parent.test, routes):
            return True
        if isinstance(parent, DEFS):
            return False
        child = parent
    return False


def _tests_route(test: ast.expr, routes: set[str]) -> bool:
    """True when the test, or a part it joins with and, is an == or in check on routes alone."""
    parts = test.values if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And) else [test]
    for part in parts:
        if not (isinstance(part, ast.Compare) and len(part.ops) == 1 and isinstance(part.ops[0], (ast.Eq, ast.In))):
            continue
        sides = [part.left, *part.comparators]
        values = [e for s in sides for e in (s.elts if isinstance(s, (ast.Tuple, ast.List, ast.Set)) else [s])]
        strings = [v.value for v in values if isinstance(v, ast.Constant) and isinstance(v.value, str)]
        if strings and all(s in routes for s in strings):
            return True
    return False


def _other_entries_only(sub: Submission) -> set[str]:
    """Files another entry reaches and the plugin entry never does."""
    if "other_entries" not in sub.shared:
        plugin, other = [], []
        for extension in sub.root.findall("extension") if sub.root is not None else []:
            for library in [extension.get("library")] + [i.get("library") for i in extension.iter("item")]:
                if library:
                    (plugin if extension.get("point") == PLUGIN_POINT else other).append(library.replace("\\", "/"))
        sub.shared["other_entries"] = _reach(sub, other) - _reach(sub, plugin)
    return cast("set[str]", sub.shared["other_entries"])


def _reach(sub: Submission, entries: list[str]) -> set[str]:
    """Files the entries reach by import, own ones included, with the packages along the way."""
    trees = sub.trees()
    found: set[str] = set()
    stack = [entry for entry in entries if entry in trees]
    while stack:
        rel = stack.pop()
        if rel in found:
            continue
        found.add(rel)
        for node in ast.walk(trees[rel]):
            if isinstance(node, ast.ImportFrom):
                modules = [node.module or ""] + [".".join(p for p in (node.module, a.name) if p) for a in node.names]
            elif isinstance(node, ast.Import):
                modules = [a.name for a in node.names]
            else:
                continue
            level = node.level if isinstance(node, ast.ImportFrom) else 0
            for module in modules:
                parts = module.split(".")
                stack += [f for f in (module_file(trees, rel, ".".join(parts[:i]), level)
                                      for i in range(1, len(parts) + 1)) if f and f not in found]
    return found


def _listed(sub: Submission, rel: str, node: ast.Call, names: Names, parents: dict) -> bool:
    """True for a ListItem with a setter, outside windows, listed or in a (url, item) tuple."""
    if _in_window(sub, rel, node, parents):
        return False
    tree = sub.trees()[rel]
    scope, holder = _scope(node, parents), _holder(node, parents)
    if holder is None or not _set_on(scope, holder):
        return False
    carriers = _carriers(scope, {holder})
    if _reaches_listing(tree, scope, carriers, names):
        return True
    handed = [n.value for n in _own_nodes(scope) if isinstance(n, (ast.Return, ast.Yield)) and n.value is not None]
    # a (url, item[, folder]) tuple is the item addDirectoryItems takes, handed on to a router
    if any(isinstance(v, ast.Tuple) and len(v.elts) in (2, 3) and _mentions(v.elts[1], carriers) for v in handed):
        return True
    if not isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)) or \
            not any(_mentions(v, carriers) for v in handed):
        return False
    for other, other_tree in sub.own_code().items():
        other_parents, other_names = _parents_of(sub, other), file_names(sub, other)
        for call in ast.walk(other_tree):
            if isinstance(call, ast.Call) and _name_of(call.func) == scope.name:
                outer = _scope(call, other_parents)
                if _inside_listing(call, other_parents, other_names) or _reaches_listing(
                        other_tree, outer, _carriers(outer, _first_carriers(call, other_parents)), other_names):
                    return True
    return False


def _parents_of(sub: Submission, rel: str) -> dict:
    """Each node's parent in the file, built once per run."""
    built = cast("dict[str, dict]", sub.shared.setdefault("parents", {}))
    if rel not in built:
        built[rel] = {child: node for node in ast.walk(sub.trees()[rel]) for child in ast.iter_child_nodes(node)}
    return built[rel]


def _in_window(sub: Submission, rel: str, node: ast.AST, parents: dict) -> bool:
    """True for a node inside a class deriving from WindowXML or WindowXMLDialog."""
    while node in parents:
        node = parents[node]
        if isinstance(node, ast.ClassDef) and _window_class(sub, rel, node, 0):
            return True
    return False


def _window_class(sub: Submission, rel: str, cls: ast.ClassDef, depth: int) -> bool:
    """True for a class deriving from WindowXML or WindowXMLDialog, own base classes followed."""
    trees, names = sub.trees(), file_names(sub, rel)
    for base in cls.bases:
        if names.qualify(base) in WINDOWS:
            return True
        local = _name_of(base)
        if depth > 4 or not local:
            continue
        found = [(rel, c) for c in ast.walk(trees[rel]) if isinstance(c, ast.ClassDef) and c.name == local and
                 c is not cls]
        for imported in ast.walk(trees[rel]):
            if isinstance(imported, ast.ImportFrom):
                target = module_file(trees, rel, imported.module or "", imported.level)
                found += [(target, c) for a in imported.names if target and (a.asname or a.name) == local
                          for c in trees[target].body if isinstance(c, ast.ClassDef) and c.name == a.name]
        if any(_window_class(sub, file, c, depth + 1) for file, c in found):
            return True
    return False


def _holder(node: ast.AST, parents: dict) -> str | None:
    """Name a value is assigned to, or None when it is used in place."""
    parent = parents.get(node)
    if isinstance(parent, ast.Assign) and len(parent.targets) == 1 and isinstance(parent.targets[0], ast.Name):
        return parent.targets[0].id
    if isinstance(parent, (ast.AnnAssign, ast.NamedExpr)) and isinstance(parent.target, ast.Name):
        return parent.target.id
    return None


def _set_on(scope: ast.AST, holder: str) -> bool:
    """True when the scope calls a setter on the item, or on an info tag taken from it."""
    nodes = _own_nodes(scope)
    aliases = {holder} | {t.id for n in nodes if isinstance(n, ast.Assign) and _root(n.value) == holder
                          for t in n.targets if isinstance(t, ast.Name)}
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and _root(n.func.value) in aliases and
               (n.func.attr.startswith("set") or n.func.attr in ("addContextMenuItems", "addStreamInfo", "select"))
               for n in nodes)


def _first_carriers(node: ast.AST, parents: dict) -> set[str]:
    """Names a value goes into first: assigned, unpacked, or appended inside a tuple or list."""
    while node in parents:
        parent = parents[node]
        if isinstance(parent, (ast.Tuple, ast.List, ast.Set, ast.Dict, ast.Starred)):
            node = parent
        elif isinstance(parent, (ast.Assign, ast.AnnAssign)):
            targets = parent.targets if isinstance(parent, ast.Assign) else [parent.target]
            return {n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)}
        elif isinstance(parent, ast.Call) and isinstance(parent.func, ast.Attribute) and node in parent.args and \
                parent.func.attr in ("append", "extend", "insert", "add") and isinstance(parent.func.value, ast.Name):
            return {parent.func.value.id}
        else:
            break
    return set()


def _carriers(scope: ast.AST, start: set[str]) -> set[str]:
    """The names and every name or list the scope puts them in, followed a few steps."""
    nodes, carriers = _own_nodes(scope), set(start)
    for _ in range(3):
        for n in nodes:
            if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and n.value is not None and \
                    _mentions(n.value, carriers):
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                carriers |= {t.id for t in targets if isinstance(t, ast.Name)}
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and \
                    n.func.attr in ("append", "extend", "insert", "add") and isinstance(n.func.value, ast.Name) and \
                    any(_mentions(a, carriers) for a in n.args):
                carriers.add(n.func.value.id)
    return carriers


def _reaches_listing(tree: ast.Module, scope: ast.AST, carriers: set[str], names: Names, depth: int = 0) -> bool:
    """True when a carrier reaches a listing, resolve or select, also via the file's functions."""
    nodes = _own_nodes(scope)
    bound = {n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    outside = carriers - bound if scope is not tree else set()
    if any(isinstance(n, ast.Call) and _listing(n, names) and
           any(_mentions(a, carriers) for a in n.args + [k.value for k in n.keywords]) for n in nodes) or \
            bool(outside) and any(isinstance(n, ast.Call) and _listing(n, names) and
                                  any(_mentions(a, outside) for a in n.args + [k.value for k in n.keywords])
                                  for n in ast.walk(tree)):
        return True
    if depth > 1:
        return False
    defined = {f.name: f for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for call in (n for n in nodes if isinstance(n, ast.Call) and _name_of(n.func) in defined):
        function = defined[_name_of(call.func)]
        params = [a.arg for a in function.args.posonlyargs + function.args.args]
        if params and params[0] in ("self", "cls"):
            params = params[1:]
        given = {params[i] for i, a in enumerate(call.args) if i < len(params) and _mentions(a, carriers)} | \
            {k.arg for k in call.keywords if k.arg and _mentions(k.value, carriers)}
        if given and _reaches_listing(tree, function, _carriers(function, given), names, depth + 1):
            return True
    return False


def _inside_listing(node: ast.AST, parents: dict, names: Names) -> bool:
    """True when the expression sits in the arguments of a listing, resolve or select call."""
    while node in parents and not isinstance(parents[node], ast.stmt):
        node = parents[node]
        if isinstance(node, ast.Call) and _listing(node, names):
            return True
    return False


def _listing(node: ast.Call, names: Names) -> bool:
    """True for addDirectoryItem(s), setResolvedUrl or a Dialog select or multiselect."""
    return names.call(node) in LISTINGS or \
        _name_of(node.func) in ("addDirectoryItem", "addDirectoryItems", "setResolvedUrl")


def _scope(node: ast.AST, parents: dict) -> ast.AST:
    """The function around the node, else the module."""
    while node in parents:
        node = parents[node]
        if isinstance(node, DEFS):
            return node
    return node


def _own_nodes(scope: ast.AST) -> list[ast.AST]:
    """Nodes in the function or module, nested functions and classes left out."""
    found: list[ast.AST] = []
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        found.append(node)
        if not isinstance(node, (*DEFS, ast.ClassDef)):
            stack.extend(ast.iter_child_nodes(node))
    return found


def _mentions(expr: ast.AST, names: set[str]) -> bool:
    """True when the expression uses one of the names."""
    return any(isinstance(n, ast.Name) and n.id in names for n in ast.walk(expr))


def _root(expr: ast.AST) -> str:
    """Name an attribute, call or subscript chain starts from; empty when it starts elsewhere."""
    while isinstance(expr, (ast.Attribute, ast.Call, ast.Subscript)):
        expr = expr.func if isinstance(expr, ast.Call) else expr.value
    return expr.id if isinstance(expr, ast.Name) else ""


def _name_of(node: ast.AST) -> str:
    """A name's id or an attribute's name; empty for anything else."""
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""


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

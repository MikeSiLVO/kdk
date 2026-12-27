"""Kodi's databases, Kodi's own files and other add-ons' files an add-on's code opens or changes."""

from __future__ import annotations

import ast
import re
from typing import Callable, NamedTuple, cast

from lxml import etree as ET

from . import advanced
from .names import Names, file_names, module_file
from .rules import ERROR, HINT, WARNING, finding
from .submission import PARSER, Submission, never_shown

KODI_FILES = re.compile(r"special://(?:(?:home/)?userdata|(?:master)?profile)/keymaps|advancedsettings\.xml|"
                        r"guisettings\.xml|(?<![\w.])sources\.xml", re.IGNORECASE)
OTHER_ADDON = re.compile(r"special://(?:profile|userdata)/addon_data/([\w.\-]+)|special://home/addons/([\w.\-]+)")
KODI_DATABASE = re.compile(r"(?:MyVideos|MyMusic|Addons|Textures|ViewModes|Epg|TV)\d+\.db", re.IGNORECASE)
DATABASES = re.compile(r"special://(?:(?:profile|masterprofile|userdata)/)?database|" + KODI_DATABASE.pattern,
                       re.IGNORECASE)
DATABASE_FILE = re.compile(r"[\w.\-]+\.db\b", re.IGNORECASE)
PATH_CALLS = {"join", "translatePath", "translate", "makeLegalFilename", "validatePath", "abspath", "normpath",
              "normcase", "realpath", "expanduser", "expandvars", "dirname", "fspath", "fsencode", "fsdecode",
              "Path", "joinpath", "with_name", "with_suffix", "resolve", "absolute", "str", "format", "replace",
              "strip", "rstrip", "lstrip", "lower", "encode", "decode", "quote"}
TRANSLATES = {"translatePath", "translate"}
SPECIAL = re.compile(r"special://[\w.\-/]*")

OPENS = {"io.open", "xbmcvfs.File"}
COPIES = {"xbmcvfs.copy", "shutil.copy", "shutil.copy2", "shutil.copyfile", "shutil.copytree"}
MOVES = {"xbmcvfs.rename", "os.rename", "os.replace", "shutil.move"}
CHANGES = {"xbmcvfs.delete", "xbmcvfs.rmdir", "xbmcvfs.mkdir", "xbmcvfs.mkdirs", "os.remove", "os.unlink", "os.mkdir",
           "os.makedirs", "os.rmdir", "shutil.rmtree"}
READS = {"sqlite3.connect", "xbmcvfs.exists", "xbmcvfs.Stat", "xbmcvfs.listdir", "os.stat", "os.listdir",
         "os.scandir", "os.walk", "os.path.exists", "os.path.isfile", "os.path.isdir", "os.path.getmtime",
         "os.path.getsize", "xml.etree.ElementTree.parse", "xml.dom.minidom.parse"}
PATH_READS = {"open", "read_text", "read_bytes", "stat", "exists", "is_file", "is_dir", "iterdir"}
PATH_WRITES = {"write_text", "write_bytes", "unlink", "touch", "mkdir", "rmdir", "rename"}
CHECKS = {"exists", "isfile", "isdir", "getmtime", "getsize", "stat", "Stat", "is_file", "is_dir"}

SETTING_READ = re.compile(r"get(?:setting)?(?:as)?(?:bool(?:ean)?|int(?:eger)?|number|float|str(?:ing)?)?(?:list)?")
# setting types that are a switch or a list to pick from without an <options> element
PICKED_TYPES = {"boolean", "bool", "enum", "labelenum", "select", "fileenum", "rangeofnum"}

DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)
EXITS = (ast.Return, ast.Raise, ast.Continue, ast.Break)
RANK = {HINT: 0, WARNING: 1, ERROR: 2}
OWNERS = {"database": "is in Kodi's database folder", "kodi": "belongs to Kodi", "addon": "belongs to another add-on",
          "required": "belongs to another add-on"}


class Source(NamedTuple):
    """A Kodi or other add-on path: a string in the file, or imported names holding one."""

    node: ast.Constant | None
    kind: str
    text: str
    literals: frozenset[int]
    via: str = ""
    names: frozenset[str] = frozenset()
    calls: frozenset[str] = frozenset()


class Flow(NamedTuple):
    """Where a source goes in its file: a test for what holds it, and module names giving it out."""

    holds: Callable[[ast.AST], bool]
    values: set[str]
    functions: set[str]


class FileContext(NamedTuple):
    """What the flow and the confirmation check read from one file."""

    tree: ast.Module
    names: Names
    keys: dict[ast.Name, tuple]
    calls: dict[ast.Call, list]
    parents: dict[ast.AST, ast.AST]
    returns: dict[ast.AST, list[ast.expr]]
    sinks: list[tuple[ast.Call, ast.expr, bool]]
    asking: Callable[[ast.Call], bool]


class Trace(NamedTuple):
    """Each file's sources with the file calls each one reaches, and the files' contexts."""

    reached: dict[str, list[tuple[Source, list[tuple[ast.Call, bool]]]]]
    contexts: dict[str, FileContext]


def rows(sub: Submission, rel: str) -> list[dict]:
    """Rows of one file of the add-on's own code, for py.kodi-files."""
    return _analysis(sub)[0].get(rel, [])


def traced(sub: Submission) -> set[int]:
    """Ids of the path strings that reach a file call, in their own file or through an import."""
    return _analysis(sub)[1]


def special_rows(sub: Submission, rel: str) -> list[dict]:
    """Rows of one file for py.special-path: special:// paths given to Python's own file calls."""
    if "special-rows" not in sub.shared:
        sub.shared["special-rows"] = _special_rows(sub)
    return cast("dict[str, list[dict]]", sub.shared["special-rows"]).get(rel, [])


def _analysis(sub: Submission) -> tuple[dict[str, list[dict]], set[int]]:
    """Rows by file and the traced strings, worked out once per run across the add-on's files."""
    if "access" not in sub.shared:
        sub.shared["access"] = _analyze(sub)
    return cast("tuple[dict[str, list[dict]], set[int]]", sub.shared["access"])


def _analyze(sub: Submission) -> tuple[dict[str, list[dict]], set[int]]:
    """Analyze where Kodi's and other add-ons' paths reach file calls, graded per source."""
    trace = _trace(sub, "kodi", _kodi_target, PATH_CALLS)
    by_file: dict[str, list[dict]] = {}
    seen: set[int] = set()
    for rel, found in trace.reached.items():
        worst: dict[int, dict] = {}
        for source, reached in found:
            # a required add-on's files are there for its dependents to read
            reached = [(call, writes) for call, writes in reached if writes or source.kind != "required"]
            if not reached:
                continue
            seen |= source.literals
            row = _row(sub, rel, trace.contexts[rel], source, reached)
            if row["line"] not in worst or RANK[row["severity"]] > RANK[worst[row["line"]]["severity"]]:
                worst[row["line"]] = row
        if worst:
            by_file[rel] = [worst[line] for line in sorted(worst)]
    return by_file, seen


def _special_rows(sub: Submission) -> dict[str, list[dict]]:
    """Rows by file for special:// paths reaching a file call that is not xbmcvfs, untranslated."""
    trace = _trace(sub, "special", _special_target, PATH_CALLS - TRANSLATES)
    by_file: dict[str, list[dict]] = {}
    for rel, found in trace.reached.items():
        names, lines = trace.contexts[rel].names, {}
        for source, reached in found:
            python = sorted((call for call, _ in reached if not (names.call(call) or "").startswith("xbmcvfs.")),
                            key=lambda call: call.lineno)
            if not python:
                continue
            call = python[0]
            line = source.node.lineno if source.node else call.lineno
            label = names.call(call) or _spelled(call.func) or "a call"
            origin = f"{source.text}, which {source.via}," if source.via else source.text
            lines.setdefault(line, finding(
                "py.special-path", sub.abs(rel), line, source.text,
                f"{origin} reaches {label} on line {call.lineno} untranslated; Python's own file calls cannot "
                f"open a special:// path, so the call fails; pass it through xbmcvfs.translatePath first or use "
                f"the xbmcvfs call"))
        if lines:
            by_file[rel] = [lines[line] for line in sorted(lines)]
    return by_file


def _trace(sub: Submission, kind: str, target: Callable[[Submission, str], tuple[str, str] | None],
           calls: set[str]) -> Trace:
    """Follow the strings the target finds to the file calls they reach, once per run and kind."""
    key = "trace-" + kind
    if key not in sub.shared:
        sub.shared[key] = _follow(sub, target, calls)
    return cast("Trace", sub.shared[key])


def _follow(sub: Submission, target: Callable[[Submission, str], tuple[str, str] | None],
            calls: set[str]) -> Trace:
    """Follow each source in rounds that carry names across imports, then match the file calls."""
    code = sub.own_code()
    strings = {rel: _string_sources(tree, lambda text: target(sub, text)) for rel, tree in code.items()}
    if not any(strings.values()):
        return Trace({}, {})
    imports = {rel: _imports(sub, rel, tree) for rel, tree in code.items()}
    used = {rel: {_spelled(n) for n in ast.walk(tree) if isinstance(n, (ast.Name, ast.Attribute))}
            for rel, tree in code.items() if imports[rel]}
    contexts = cast("dict[str, FileContext]", sub.shared.setdefault("contexts", {}))
    flows: dict[tuple[str, Source], Flow] = {}
    exports: dict[tuple[str, str], tuple[Source, bool]] = {}
    sources: dict[str, list[Source]] = {}
    for _ in range(4):
        before = len(exports)
        for rel, tree in code.items():
            sources[rel] = strings[rel] + _imported_sources(rel, imports[rel], exports, used.get(rel, set()))
            if not sources[rel]:
                continue
            if rel not in contexts:
                contexts[rel] = _context(sub, rel, tree)
            for source in sources[rel]:
                if (rel, source) not in flows:
                    flows[(rel, source)] = _flow(contexts[rel], source, calls)
                flow = flows[(rel, source)]
                for name in sorted(flow.values | flow.functions):
                    exports.setdefault((rel, name), (source, name in flow.functions))
        if len(exports) == before:
            break
    reached: dict[str, list[tuple[Source, list[tuple[ast.Call, bool]]]]] = {}
    for rel, found in sources.items():
        for source in found:
            holds = flows[(rel, source)].holds
            hits = [(call, writes) for call, path, writes in contexts[rel].sinks if holds(path)]
            if hits:
                reached.setdefault(rel, []).append((source, hits))
    return Trace(reached, contexts)


def _string_sources(tree: ast.Module, target: Callable[[str], tuple[str, str] | None]) -> list[Source]:
    """Strings in the file the target names a kind and text for."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            named = target(node.value)
            if named:
                found.append(Source(node, named[0], named[1], frozenset({id(node)})))
    return found


def _special_target(sub: Submission, text: str) -> tuple[str, str] | None:
    """Kind and text of the special:// path in a string, or None."""
    found = SPECIAL.search(text)
    return ("special", found.group(0)[:60]) if found else None


def _kodi_target(sub: Submission, text: str) -> tuple[str, str] | None:
    """Kind and text of the Kodi database, Kodi file or other add-on path in a string, or None."""
    for kind, pattern in (("database", DATABASES), ("kodi", KODI_FILES)):
        found = pattern.search(text)
        if found:
            return kind, found.group(0)
    other = next((m for m in OTHER_ADDON.finditer(text) if (m.group(1) or m.group(2)) != sub.addon_id), None)
    if other is None:
        return None
    required = {i.get("addon") for i in sub.root.findall("requires/import")} if sub.root is not None else set()
    return ("required" if (other.group(1) or other.group(2)) in required else "addon"), other.group(0)


def _imports(sub: Submission, rel: str, tree: ast.Module) -> list[tuple[str, str, str]]:
    """Local name, file and name per import of the add-on's files; "" for a module, "*" a star."""
    trees, found = sub.trees(), []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            source = module_file(trees, rel, node.module or "", node.level)
            for alias in node.names:
                whole = module_file(trees, rel, ".".join(p for p in (node.module, alias.name) if p), node.level)
                if whole and alias.name != "*":
                    found.append((alias.asname or alias.name, whole, ""))
                elif source:
                    found.append((alias.asname or alias.name, source, alias.name))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                whole = module_file(trees, rel, alias.name, 0)
                if whole and alias.asname:
                    found.append((alias.asname, whole, ""))
    return found


def _imported_sources(rel: str, imports: list[tuple[str, str, str]],
                      exports: dict[tuple[str, str], tuple[Source, bool]], used: set[str]) -> list[Source]:
    """Imported sources the file uses, one per path string, with names holding or returning it."""
    held: dict[frozenset[int], tuple[Source, set[str], set[str], list[str]]] = {}
    for (origin, name), (source, function) in exports.items():
        for local, file, imported in imports:
            if file != origin or origin == rel:
                continue
            if imported == name or (imported == "*" and not name.startswith("_")):
                spelled = name if imported == "*" else local
            elif not imported:
                spelled = f"{local}.{name}"
            else:
                continue
            if spelled not in used:
                continue
            _, values, functions, via = held.setdefault(source.literals, (source, set(), set(), []))
            (functions if function else values).add(spelled)
            via.append(f"{spelled}() returns" if function else f"{spelled} holds")
    return [Source(None, s.kind, s.text, s.literals, via[0], frozenset(values), frozenset(functions))
            for s, values, functions, via in held.values()]


def _context(sub: Submission, rel: str, tree: ast.Module) -> FileContext:
    """The file's names, bindings, own calls, parents, returns, file calls and test for asking."""
    names = file_names(sub, rel)
    own_open = "open" in names.bound or any(
        (isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id == "open") or
        (isinstance(n, (*DEFS, ast.ClassDef)) and n.name == "open") for n in ast.walk(tree))
    sinks = [(call, path, writes) for call in ast.walk(tree) if isinstance(call, ast.Call)
             for path, writes in _accesses(call, names, own_open)]
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    calls, returns = _local_calls(tree, names), _returns(tree)
    return FileContext(tree, names, _binding_keys(tree), calls, parents, returns, sinks,
                       _asking(_choices(sub), calls, returns))


def _accesses(node: ast.Call, names: Names, own_open: bool) -> list[tuple[ast.expr, bool]]:
    """Each path a file call opens, checks or changes, and whether it changes it; else empty."""
    called = names.call(node) or ""
    args = node.args
    if (isinstance(node.func, ast.Name) and node.func.id == "open" and not own_open) or called in OPENS:
        return [(path, _writes(node, 1)) for path in args[:1]]
    if called in COPIES:
        return [(path, i == 1) for i, path in enumerate(args[:2])]
    if called in MOVES:
        return [(path, True) for path in args[:2]]
    if called in CHANGES:
        return [(path, True) for path in args[:1]]
    if called in READS:
        return [(path, False) for path in args[:1]]
    func = node.func
    if isinstance(func, ast.Attribute) and func.attr in PATH_READS | PATH_WRITES and \
            (not called or called.startswith("pathlib.")):
        return [(func.value, func.attr in PATH_WRITES or (func.attr == "open" and _writes(node, 0)))]
    return []


def _writes(node: ast.Call, index: int) -> bool:
    """True when the call's mode, by keyword or at the position, opens for writing."""
    args = node.args
    mode = next((k.value for k in node.keywords if k.arg == "mode"), args[index] if len(args) > index else None)
    return isinstance(mode, ast.Constant) and isinstance(mode.value, str) and bool(set(mode.value) & set("wax+"))


def _returns(tree: ast.Module) -> dict[ast.AST, list[ast.expr]]:
    """Return values by the function they leave, those of nested functions apart."""
    found: dict[ast.AST, list[ast.expr]] = {}
    stack: list[tuple[ast.AST, ast.AST | None]] = [(tree, None)]
    while stack:
        node, owner = stack.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, DEFS):
                stack.append((child, child))
                continue
            if isinstance(child, ast.Return) and child.value is not None and owner is not None:
                found.setdefault(owner, []).append(child.value)
            stack.append((child, None if isinstance(child, ast.Lambda) else owner))
    return found


def _binding_keys(tree: ast.Module) -> dict[ast.Name, tuple]:
    """Each name's key: the function, class or module binding it, paired with the name."""
    owner: dict[ast.Name, ast.AST] = {}
    outer: dict[ast.AST, ast.AST] = {}
    local: dict[ast.AST, set[str]] = {tree: set()}
    shared: dict[ast.AST, dict[str, bool]] = {}
    stack: list[tuple[ast.AST, ast.AST]] = [(tree, tree)]
    while stack:
        node, scope = stack.pop()
        for child in ast.iter_child_nodes(node):
            inner = scope
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                inner, outer[child] = child, scope
                local[child] = set() if isinstance(child, ast.ClassDef) else \
                    {a.arg for a in ast.walk(child.args) if isinstance(a, ast.arg)}
            elif isinstance(child, ast.Name):
                owner[child] = scope
                if isinstance(child.ctx, ast.Store):
                    local[scope].add(child.id)
            elif isinstance(child, (ast.Global, ast.Nonlocal)):
                shared.setdefault(scope, {}).update(dict.fromkeys(child.names, isinstance(child, ast.Global)))
            stack.append((child, inner))
    keys = {}
    for name, scope in owner.items():
        start = scope
        while scope is not tree:
            declared = shared.get(scope, {}).get(name.id)
            if declared:
                scope = tree
                break
            # a function body never sees the names of a class around it
            if declared is None and name.id in local[scope] and (scope is start or
                                                                 not isinstance(scope, ast.ClassDef)):
                break
            scope = outer[scope]
        keys[name] = (scope, name.id)
    return keys


def _local_calls(tree: ast.Module, names: Names) -> dict[ast.Call, list]:
    """Calls of the file's own functions by name, a class giving __init__; imported callees out."""
    defined: dict[str, list] = {}
    for node in ast.walk(tree):
        if isinstance(node, DEFS):
            defined.setdefault(node.name, []).append(node)
        elif isinstance(node, ast.ClassDef):
            defined.setdefault(node.name, []).extend(
                n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == "__init__")
    calls = {}
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call) or names.qualify(call.func) is not None:
            continue
        func = call.func
        name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
        if defined.get(name):
            calls[call] = defined[name]
    return calls


def _flow(context: FileContext, source: Source, steps: set[str]) -> Flow:
    """Follow the source through the path calls given, names, own calls and returned values."""
    tree, keys, calls = context.tree, context.keys, context.calls
    tainted: set[tuple] = {(tree, name) for name in source.names if "." not in name}
    returning: set[ast.AST] = set()

    def holds(expr) -> bool:
        """True when it may hold the source's path."""
        if expr is source.node:
            return True
        if isinstance(expr, ast.Name):
            return keys.get(expr) in tainted
        if isinstance(expr, ast.Attribute):
            if expr.attr in ("parent", "parents"):
                return holds(expr.value)
            if isinstance(expr.value, ast.Name) and f"{expr.value.id}.{expr.attr}" in source.names:
                return True
            return isinstance(expr.value, ast.Name) and expr.value.id in ("self", "cls") and \
                ("self", expr.attr) in tainted
        if isinstance(expr, ast.Call):
            if any(function in returning for function in calls.get(expr, ())) or _spelled(expr.func) in source.calls:
                return True
            func = expr.func
            name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
            return name in steps and (any(holds(a) for a in _carried(expr, name)) or
                                      (isinstance(func, ast.Attribute) and holds(func.value)))
        if isinstance(expr, ast.BinOp):
            return holds(expr.left) or holds(expr.right)
        if isinstance(expr, ast.IfExp):
            return holds(expr.body) or holds(expr.orelse)
        if isinstance(expr, (ast.Starred, ast.Subscript, ast.FormattedValue, ast.NamedExpr)):
            return holds(expr.value)
        parts = expr.elts if isinstance(expr, (ast.Tuple, ast.List, ast.Set)) else \
            expr.values if isinstance(expr, (ast.JoinedStr, ast.BoolOp, ast.Dict)) else []
        return any(part is not None and holds(part) for part in parts)

    def taint(target) -> None:
        for n in ast.walk(target):
            if isinstance(n, ast.Name) and n in keys:
                tainted.add(keys[n])
                if isinstance(keys[n][0], ast.ClassDef):
                    tainted.add(("self", n.id))
            elif isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in ("self", "cls"):
                tainted.add(("self", n.attr))

    for _ in range(10):
        before = len(tainted) + len(returning)
        for node in ast.walk(tree):
            pairs = []
            if isinstance(node, ast.Assign):
                pairs = [(t, node.value) for t in node.targets]
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and node.value is not None:
                pairs = [(node.target, node.value)]
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                pairs = [(node.target, node.iter)]
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                pairs = [(node.optional_vars, node.context_expr)]
            elif isinstance(node, ast.Call) and node in calls:
                _taint_parameters(node, calls[node], holds, tainted)
            for target, value in pairs:
                if holds(value):
                    taint(target)
        returning |= {function for function, values in context.returns.items() if any(holds(v) for v in values)}
        if len(tainted) + len(returning) == before:
            break
    values = {name for scope, name in tainted if scope is tree}
    functions = {f.name for f in tree.body if isinstance(f, DEFS) and f in returning}
    return Flow(holds, values, functions)


def _carried(call: ast.Call, name: str) -> list[ast.expr]:
    """Arguments a path call's result may hold; a string replace drops the text it looks for."""
    return call.args[1:2] if name == "replace" and len(call.args) > 1 else call.args


def _spelled(node: ast.AST) -> str:
    """A name or a name.attribute as written; empty for anything else."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return f"{node.value.id}.{node.attr}"
    return ""


def _taint_parameters(call: ast.Call, functions: list, holds, tainted: set) -> None:
    """Taint the parameters of the file's own functions that the call fills with a held path."""
    for function in functions:
        params = function.args.posonlyargs + function.args.args
        skip = 1 if params and params[0].arg in ("self", "cls") else 0
        for i, arg in enumerate(call.args):
            if isinstance(arg, ast.Starred):
                break
            if i + skip < len(params) and holds(arg):
                tainted.add((function, params[i + skip].arg))
        named = {a.arg for a in params + function.args.kwonlyargs}
        for keyword in call.keywords:
            if keyword.arg in named and holds(keyword.value):
                tainted.add((function, keyword.arg))


def _row(sub: Submission, rel: str, context: FileContext, source: Source, reached: list) -> dict:
    """Row for a source's file calls, by worst call or setting read; at its string, else call."""
    graded = [(_severity(source.kind, writes, call, context), call, writes) for call, writes in reached]
    severity, call, writes = min(graded, key=lambda g: (-RANK[g[0]], _checks_only(g[1]), g[1].lineno))
    label = context.names.call(call) or _spelled(call.func) or "a call"
    origin = f"{source.text}, which {source.via}," if source.via else source.text
    other = _addon_database(source, call)
    owner =f"holds {other}, another add-on's database" if other else OWNERS[source.kind]
    lead = f"{origin} {owner}, and {label} on line {call.lineno} {'changes' if writes else 'reads'} it"
    if source.kind == "kodi" and source.text.lower() == "advancedsettings.xml" and not any(w for _, w in reached):
        severity, tail = advanced.grade(sub, rel)
        if _confirmed(call, context):
            severity = HINT
    elif other:
        tail = "the Kodi repo does not allow opening any file in Kodi's database folder, and that add-on can " \
               "change its database with any update"
    elif source.kind == "database":
        tail = "the Kodi repo does not allow opening Kodi's databases, which breaks with MySQL and schema changes; " \
               "use JSON-RPC"
    elif source.kind in ("addon", "required") and writes:
        tail = "the Kodi repo lets an add-on change only its own addon_data"
    elif _confirmed(call, context):
        tail = "a yes/no dialog or a setting decides whether it runs, as the Kodi repo asks"
    else:
        tail = "nothing seen asks the user first, with a yes/no dialog or an on/off setting, as the Kodi repo requires"
    line = source.node.lineno if source.node else call.lineno
    return finding("py.kodi-files", sub.abs(rel), line, source.text, f"{lead}; {tail}", severity)


def _checks_only(call: ast.Call) -> bool:
    """True for a call that only tests a path, such as exists or stat, rather than opening it."""
    func = call.func
    return (func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")) in CHECKS


def _addon_database(source: Source, call: ast.Call) -> str | None:
    """Non-Kodi .db a database-folder source or its call names; None if any name is Kodi's."""
    if source.kind != "database":
        return None
    texts =[source.node.value] if source.node is not None and isinstance(source.node.value, str) else []
    texts += [n.value for n in ast.walk(call) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    names = [m.group(0) for text in texts for m in DATABASE_FILE.finditer(text)]
    return None if any(KODI_DATABASE.fullmatch(name) for name in names) else next(iter(names), None)


def _severity(kind: str, writes: bool, call: ast.Call, context: FileContext) -> str:
    """Database access and other add-ons' changes are errors; the rest drops a step if confirmed."""
    if kind == "database" or (kind in ("addon", "required") and writes):
        return ERROR
    if writes:
        return WARNING if _confirmed(call, context) else ERROR
    return HINT if _confirmed(call, context) else WARNING


def _confirmed(call: ast.Call, context: FileContext, depth: int = 0) -> bool:
    """True when a yes/no dialog or picked setting decides the call or its every caller."""
    parents = context.parents
    node, scope = call, None
    while node in parents and scope is None:
        node = parents[node]
        if isinstance(node, (*DEFS, ast.Lambda)):
            scope = node
    top = [s for s in context.tree.body if not isinstance(s, (*DEFS, ast.ClassDef))]
    body = [scope] if scope is not None else top
    asked = _asked_names([*body, *top], context.asking)
    node = call
    while node in parents and node is not scope:
        child, node = node, parents[node]
        if any(_asks(guard, asked, context.asking) for guard in _guards(child, node)):
            return True
    if any(isinstance(n, ast.If) and n.lineno < call.lineno and _asks(n.test, asked, context.asking) and
           any(isinstance(s, EXITS) for s in n.body) for statement in body for n in ast.walk(statement)):
        return True
    callers = [c for c, functions in context.calls.items() if scope in functions]
    return depth < 2 and bool(callers) and all(_confirmed(c, context, depth + 1) for c in callers)


def _guards(child: ast.AST, parent: ast.AST) -> list[ast.expr]:
    """Guards on whether a node runs: the test of its if or while, or earlier parts of its `and`."""
    if isinstance(parent, (ast.If, ast.While, ast.IfExp)):
        return [parent.test]
    # an `or` goes on to its next part on a no or an empty setting
    if isinstance(parent, ast.BoolOp) and isinstance(parent.op, ast.And):
        return parent.values[:parent.values.index(cast("ast.expr", child))]
    return []


def _asked_names(statements: list, asking: Callable[[ast.Call], bool]) -> set[str]:
    """Names and ".attr" self attributes the statements set by a call that asks the user."""
    asked: set[str] = set()
    for _ in range(2):
        for node in (n for s in statements for n in ast.walk(s)):
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None and \
                    _asks(node.value, asked, asking):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    asked |= {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}
                    if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and \
                            target.value.id in ("self", "cls"):
                        asked.add("." + target.attr)
    return asked


def _asks(expr: ast.AST, asked: set[str], asking: Callable[[ast.Call], bool]) -> bool:
    """True when it uses a call that asks the user, itself or by an asked name."""
    for node in ast.walk(expr):
        if isinstance(node, ast.Call):
            if asking(node):
                return True
        elif isinstance(node, ast.Name) and node.id in asked:
            return True
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and \
                node.value.id in ("self", "cls") and "." + node.attr in asked:
            return True
    return False


def _asking(choices: frozenset[str], calls: dict[ast.Call, list],
            returns: dict[ast.AST, list[ast.expr]]) -> Callable[[ast.Call], bool]:
    """Test for calls asking the user: yes/no dialogs, picked settings, functions that answer."""
    answering = {function for functions in calls.values() for function in functions
                 if _answers(function, returns.get(function, []))}
    return lambda call: _yesno(call) or _picked(call, choices) or (
        call in calls and answering.issuperset(calls[call]))


def _yesno(node: ast.Call) -> bool:
    """True for a call that shows a yes/no dialog, by its name."""
    return "yesno" in last_name(node).lower()


def _answers(function: ast.FunctionDef | ast.AsyncFunctionDef, values: list[ast.expr]) -> bool:
    """True when what the function returns depends on a yes/no dialog it shows itself."""
    asked = _asked_names([function], _yesno)
    return any(_asks(value, asked, _yesno) for value in values) or \
        _decides(function.body, [ast.Return(value=None)], asked)


def _decides(block: list[ast.stmt], after: list[ast.stmt], asked: set[str]) -> bool:
    """True when an if in the block that tests an answer decides what the function returns."""
    for i, node in enumerate(block):
        rest = block[i + 1:] + after
        if isinstance(node, ast.If) and _asks(node.test, asked, _yesno) and \
                _returned(node.body + rest) != _returned(node.orelse + rest):
            return True
        if any(_decides(inner, rest, asked) for inner in _blocks(node)):
            return True
    return False


def _returned(block: list[ast.stmt]) -> set[bool | str | None]:
    """Values the block may return, constants by their truth, and None if it may run to its end."""
    found: set[bool | str | None] = set()
    for node in block:
        if isinstance(node, ast.Raise):
            return found
        if isinstance(node, ast.Return):
            value = node.value
            if value is None or isinstance(value, ast.Constant):
                return found | {bool(value and value.value)}
            return found | {ast.dump(value)}
        inner = [_returned(statements) for statements in _blocks(node)]
        found |= {value for values in inner for value in values if value is not None}
        if inner and not any(None in values for values in inner):
            return found
    return found | {None}


def _blocks(node: ast.stmt) -> list[list[ast.stmt]]:
    """Blocks of statements in an if, loop, with or try; empty for the rest."""
    if isinstance(node, (*DEFS, ast.ClassDef)):
        return []
    return [getattr(node, name) for name in ("body", "orelse", "finalbody") if hasattr(node, name)] + \
        [handler.body for handler in getattr(node, "handlers", [])]


def _picked(node: ast.Call, choices: frozenset[str]) -> bool:
    """True for a read of a setting the user picks, or of one whose id is not written out."""
    setting = argument(node, 0, "id")
    return setting_read(node) and (not isinstance(setting, ast.Constant) or setting.value in choices)


def _choices(sub: Submission) -> frozenset[str]:
    """Ids of the settings shown to the user as on/off or as a list of options."""
    rel = "resources/settings.xml"
    if rel not in sub.files:
        return frozenset()
    try:
        root = ET.parse(sub.abs(rel), PARSER).getroot()
    except (OSError, ET.XMLSyntaxError):
        return frozenset()
    return frozenset(node.get("id") or "" for node in root.iter("setting") if not never_shown(node) and
                     (node.get("type") in PICKED_TYPES or node.find("constraints/options") is not None))


def setting_read(node: ast.Call) -> bool:
    """True for an add-on setting read: getSetting and kin, or a get on a settings object."""
    name = last_name(node).lower().replace("_", "")
    owner = last_name(node.func.value).lower() if isinstance(node.func, ast.Attribute) else ""
    return bool(SETTING_READ.fullmatch(name)) and (name.startswith("getsetting") or "setting" in owner)


def argument(call: ast.Call, index: int, keyword: str) -> ast.expr | None:
    """The call's argument by position or name; None when it is not given."""
    if len(call.args) > index:
        return call.args[index]
    return next((k.value for k in call.keywords if k.arg == keyword), None)


def last_name(node: ast.AST) -> str:
    """Last name in an expression: a name, an attribute or what a call runs; else empty."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Call):
        return last_name(node.func)
    return ""

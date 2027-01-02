"""Where text the add-on evaluates comes from: a plugin URL, the add-on's own text, or untraced."""

from __future__ import annotations

import ast
from typing import cast

from .access import _imports, argument, last_name, setting_read
from .names import file_names
from .submission import Submission

URL = "url"
OWN = "own"
UNKNOWN = "unknown"

URL_PARSERS = {"parse_qs", "parse_qsl"}
NUMBERS = {"int", "float", "len", "round", "abs", "bool", "ord"}
TEXT_CALLS = {"str", "repr", "format", "min", "max", "sorted", "tuple", "list", "dict", "set"}
TEXT_METHODS = {"format", "join", "replace", "lower", "upper", "strip", "lstrip", "rstrip", "capitalize", "title",
                "split", "get", "keys", "values", "items", "copy"}
JOINED = (ast.BinOp, ast.BoolOp, ast.JoinedStr, ast.FormattedValue, ast.Tuple, ast.List, ast.Set, ast.Starred,
          ast.NamedExpr)
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
DEPTH = 12


def origin(sub: Submission, rel: str, expr: ast.AST) -> str:
    """URL when a plugin URL parameter reaches it, OWN for only own text, else UNKNOWN."""
    return finder(sub).of(rel, expr, 0, set())


def finder(sub: Submission) -> Origins:
    """The run's one origin finder, made on first use."""
    if "origins" not in sub.shared:
        sub.shared["origins"] = Origins(sub)
    return cast("Origins", sub.shared["origins"])


def _combined(kinds: list[str]) -> str:
    """URL when any part has it, OWN when every part is the add-on's own, else UNKNOWN."""
    if URL in kinds:
        return URL
    return OWN if all(kind == OWN for kind in kinds) else UNKNOWN


class Origins:
    """Origin finder for one run; parents, imports, calls, parameters and returns are found once."""

    def __init__(self, sub: Submission):
        self.sub = sub
        self.parents: dict[str, dict[ast.AST, ast.AST]] = {}
        self.imports: dict[str, list[tuple[str, str, str]]] = {}
        self.returned: dict[int, str] = {}
        self.handed: dict[tuple[str, int, str], str] = {}
        self.aliases: dict[str, set[str]] = {}
        self.called: dict[str, list[tuple[str, ast.Call]]] = {}

    def of(self, rel: str, expr: ast.AST, depth: int, seen: set) -> str:
        """Origin of an expression in the file; UNKNOWN past the cap on name and attribute hops."""
        if isinstance(expr, ast.Constant) or isinstance(expr, (ast.Compare, ast.UnaryOp)):
            return OWN
        if isinstance(expr, (ast.Name, ast.Attribute)) and depth >= DEPTH:
            return UNKNOWN
        if isinstance(expr, ast.Name):
            return self._name(rel, expr, depth + 1, seen)
        if isinstance(expr, ast.Attribute):
            return self._attribute(rel, expr, depth + 1, seen)
        if isinstance(expr, ast.Subscript):
            return OWN if "setting" in last_name(expr.value).lower() else self.of(rel, expr.value, depth, seen)
        if isinstance(expr, ast.Call):
            return self._call(rel, expr, depth, seen)
        if isinstance(expr, ast.IfExp):
            parts = [expr.body, expr.orelse]
        elif isinstance(expr, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            parts = [expr.elt]
        elif isinstance(expr, ast.DictComp):
            parts = [expr.key, expr.value]
        elif isinstance(expr, ast.Dict):
            parts = [k for k in expr.keys if k is not None] + expr.values
        elif isinstance(expr, JOINED):
            parts = [c for c in ast.iter_child_nodes(expr) if isinstance(c, ast.expr)]
        else:
            return UNKNOWN
        return _combined([self.of(rel, part, depth, seen) for part in parts])

    def _name(self, rel: str, node: ast.Name, depth: int, seen: set) -> str:
        """Origin of a name: sys.argv, every value bound to it, or what calls pass a parameter."""
        if file_names(self.sub, rel).qualify(node) == "sys.argv":
            return URL
        values = self.bindings(rel, node)
        key = (rel, id(self._scope(rel, node)), node.id)
        if key in seen:
            return OWN
        if not values:
            if key not in self.handed:
                self.handed[key] = OWN
                passed = [self.of(file, arg, depth, seen | {key}) for file, arg in self.passed(rel, node, True) if arg]
                # the calls found may not be all of them
                self.handed[key] = URL if URL in passed else UNKNOWN
            return self.handed[key]
        return _combined([self.of(rel, value, depth, seen | {key}) for value in values])

    def _attribute(self, rel: str, node: ast.Attribute, depth: int, seen: set) -> str:
        """Origin of sys.argv or a self attribute, from every value the file sets it to."""
        if file_names(self.sub, rel).qualify(node) == "sys.argv":
            return URL
        if not (isinstance(node.value, ast.Name) and node.value.id in ("self", "cls")):
            return UNKNOWN
        key = (rel, "self", node.attr)
        if key in seen:
            return OWN
        values = self.bindings(rel, node)
        return _combined([self.of(rel, v, depth, seen | {key}) for v in values]) if values else UNKNOWN

    def bindings(self, rel: str, node: ast.AST) -> list[ast.expr]:
        """Values a name is bound to in its function, else the module, or a self attribute's."""
        tree = self.sub.trees()[rel]
        if isinstance(node, ast.Name):
            found = _bindings(self._scope(rel, node), node.id)
            return (_bindings(tree, node.id) if found == [] else found) or []
        if not (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and
                node.value.id in ("self", "cls")):
            return []
        return [n.value for n in ast.walk(tree)
                if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and n.value is not None and
                any(isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id in ("self", "cls")
                    and t.attr == node.attr for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))]

    def _call(self, rel: str, node: ast.Call, depth: int, seen: set) -> str:
        """Origin of a call: parsed URL, number, setting, text call or what the function returns."""
        func, name, names = node.func, last_name(node.func), file_names(self.sub, rel)
        called = names.call(node) or ""
        if name in URL_PARSERS:
            return URL
        if (isinstance(func, ast.Name) and name in NUMBERS) or called.startswith("random.") or setting_read(node):
            return OWN
        parts = list(node.args) + [k.value for k in node.keywords]
        receiver = names.qualify(func.value) if isinstance(func, ast.Attribute) else ""
        if isinstance(func, ast.Attribute) and (receiver is None or receiver.endswith("()")):
            parts.append(func.value)
        kinds = [self.of(rel, part, depth, seen) for part in parts]
        if URL in kinds:
            return URL
        if (isinstance(func, ast.Name) and name in TEXT_CALLS) or (isinstance(func, ast.Attribute) and
                                                                  name in TEXT_METHODS):
            return _combined(kinds)
        target = self.function(rel, func)
        return self._returns(*target, depth, seen) if target else UNKNOWN

    def passed(self, rel: str, node: ast.AST, sure: bool = False) -> list[tuple[str, ast.expr | None]]:
        """File and argument, if given, of calls that may, or only that do, fill a parameter."""
        function = self._scope(rel, node)
        if not isinstance(node, ast.Name) or not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return []
        params = [a.arg for a in function.args.posonlyargs + function.args.args]
        if node.id in ("self", "cls") or node.id not in params + [a.arg for a in function.args.kwonlyargs]:
            return []
        index = params.index(node.id) - (params[0] in ("self", "cls")) if node.id in params else len(params)
        return [(file, argument(call, index, node.id)) for file, call in self.calls(rel, function, sure)]

    def calls(self, rel: str, function: ast.FunctionDef | ast.AsyncFunctionDef,
              sure: bool = False) -> list[tuple[str, ast.Call]]:
        """File and node of calls that may, or only that do, run the function, Kodi's own out."""
        if not self.called:
            for file, tree in self.sub.calling_code().items():
                for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
                    self.called.setdefault(last_name(call.func), []).append((file, call))
        return [(file, call) for file, call in self.called.get(function.name, ()) if
                self.function(file, call.func) in ([(rel, function)] if sure else [(rel, function), None]) and
                not (file_names(self.sub, file).call(call) or "").startswith("xbmc")]

    def function(self, rel: str, func: ast.AST) -> tuple[str, ast.AST] | None:
        """File and definition of the own function an expression names, else None."""
        trees = self.sub.trees()
        if rel not in self.imports:
            self.imports[rel] = _imports(self.sub, rel, trees[rel])
        if isinstance(func, ast.Name):
            if any(_bindings(scope, func.id) is None for scope in self._around(rel, func)):
                return None
            found = [_defined(trees, file, name) for local, file, name in self.imports[rel] if local == func.id]
            if found:
                return found[0]
            if rel not in self.aliases:
                self.aliases[rel] = {n.asname or n.name for n in ast.walk(trees[rel]) if isinstance(n, ast.alias)}
            # an import that can't be followed hides a function of the same name
            return None if func.id in self.aliases[rel] else self._local(rel, func)
        if not (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)):
            return None
        owner = func.value.id
        if owner in ("self", "cls"):
            return self._method(rel, func)
        return next((_defined(trees, file, func.attr) for local, file, name in self.imports[rel]
                     if local == owner and not name), None)

    def _method(self, rel: str, func: ast.Attribute) -> tuple[str, ast.AST] | None:
        """Method named, from the class around it, else from the first in the file to have one."""
        classes = sorted((c for c in self.sub.trees()[rel].body if isinstance(c, ast.ClassDef)),
                         key=lambda c: not c.lineno <= func.lineno <= (c.end_lineno or 0))
        found = [n for c in classes for n in c.body if isinstance(n, DEFS[:2]) and n.name == func.attr]
        return (rel, found[0]) if found else None

    def _local(self, rel: str, name: ast.Name) -> tuple[str, ast.AST] | None:
        """Function the name runs, nested in one around it, else top-level in the file."""
        nested = [n for scope in self._around(rel, name) for n in own_nodes(scope)
                  if isinstance(n, DEFS[:2]) and n.name == name.id]
        return (rel, nested[0]) if nested else _defined(self.sub.trees(), rel, name.id)

    def _around(self, rel: str, node: ast.AST) -> list[ast.AST]:
        """Functions around the node, innermost first."""
        found, scope = [], self._scope(rel, node)
        while isinstance(scope, DEFS):
            found.append(scope)
            scope = self._scope(rel, scope)
        return found

    def _returns(self, rel: str, function: ast.AST, depth: int, seen: set) -> str:
        """Origin of what the function returns, once per run; OWN while in progress."""
        key = id(function)
        if key not in self.returned:
            self.returned[key] = OWN
            values = [n.value for n in own_nodes(function) if isinstance(n, ast.Return) and n.value is not None]
            self.returned[key] = _combined([self.of(rel, v, depth, seen) for v in values]) if values else UNKNOWN
        return self.returned[key]

    def _scope(self, rel: str, node: ast.AST) -> ast.AST:
        """The function around the node, else the module."""
        if rel not in self.parents:
            tree = self.sub.trees()[rel]
            self.parents[rel] = {child: n for n in ast.walk(tree) for child in ast.iter_child_nodes(n)}
        parents = self.parents[rel]
        while node in parents:
            node = parents[node]
            if isinstance(node, DEFS):
                return node
        return node


def _defined(trees: dict[str, ast.Module], rel: str | None, name: str) -> tuple[str, ast.AST] | None:
    """The file's top-level function of that name, with the file; None when there is none."""
    if rel is None:
        return None
    found = [n for n in trees[rel].body if isinstance(n, DEFS[:2]) and n.name == name]
    return (rel, found[0]) if found else None


def own_nodes(scope: ast.AST) -> list[ast.AST]:
    """Nodes in the function or module, without the insides of nested functions and classes."""
    found: list[ast.AST] = []
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        found.append(node)
        if not isinstance(node, (*DEFS, ast.ClassDef)):
            stack.extend(ast.iter_child_nodes(node))
    return found


def _bindings(scope: ast.AST, name: str) -> list[ast.expr] | None:
    """Values the scope binds the name to; None for a parameter, which callers fill."""
    if isinstance(scope, DEFS) and name in {a.arg for a in ast.walk(scope.args) if isinstance(a, ast.arg)}:
        return None
    found = []
    for node in own_nodes(scope):
        if isinstance(node, ast.Assign) and any(isinstance(n, ast.Name) and n.id == name
                                                for t in node.targets for n in ast.walk(t)):
            found.append(node.value)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and node.value is not None and \
                isinstance(node.target, ast.Name) and node.target.id == name:
            found.append(node.value)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and \
                any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(node.target)):
            found.append(node.iter)
        elif isinstance(node, ast.withitem) and isinstance(node.optional_vars, ast.Name) and \
                node.optional_vars.id == name:
            found.append(node.context_expr)
    return found

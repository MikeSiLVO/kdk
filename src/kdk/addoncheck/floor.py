"""Check for Kodi Python names and arguments newer than the branch the add-on is submitted to."""

from __future__ import annotations

import ast
import functools
import json
import os
import re
from typing import NamedTuple, cast

from .access import _binding_keys, last_name
from .api import BROAD, _caught, _keywords
from .names import RETURNS, Names, _key, file_names
from .origins import finder, own_nodes
from .plugin import CALLER_DEPTH, _calls_by_name, _parents_of
from .releases import display, higher
from .rules import finding
from .submission import Submission

# a condition on Kodi's version, by name or number, or TYPE_CHECKING, false when Kodi runs it
KODI_TEST = re.compile(r"(?:kodi|xbmc|build)\w*(?:ver|major|\d\d)|matrix|nexus|omega|piers|TYPE_CHECKING|"
                       r"(?:version|\bver\b|major|kodi)[^,]{0,12}?\b(?:1[89]|2[0-3])\b", re.IGNORECASE)
# the class each info tag getter returns, whatever object it is called on
TAGS = {name.rsplit(".", 1)[1]: kind for name, kind in RETURNS.items()}
CONVERSIONS = {"int", "float", "bool", "str", "tuple"}
TRACE_DEPTH = 6


class Use(NamedTuple):
    """One newer name or argument in the code, and the error an older Kodi raises for it."""

    subject: str
    branch: str
    error: str


@functools.lru_cache(maxsize=1)
def _python_api() -> dict[str, dict]:
    """The branch each newer name is from, and the branch and position of each newer argument."""
    with open(os.path.join(os.path.dirname(__file__), "data", "pythonapi.json"), encoding="utf-8") as f:
        return json.load(f)


@functools.lru_cache(maxsize=2)
def _last_names(kind: str) -> frozenset[str]:
    """Last part of every newer name, or of every name with a newer argument."""
    return frozenset(name.rsplit(".", 1)[1] for name in _python_api()[kind])


@functools.lru_cache(maxsize=1)
def _presence_test() -> re.Pattern[str]:
    """Pattern of a hasattr, getattr or `in dir()` that asks for a newer name."""
    name = rf"['\"](?:{'|'.join(sorted(_last_names('names')))})['\"]"
    return re.compile(rf"(?:hasattr|getattr)\(.*?{name}|{name} (?:not )?in dir\(")


def check(sub: Submission) -> list[dict]:
    """Issue rows for unguarded uses of newer names and arguments; a class's methods share one."""
    found: dict[tuple[str, str], list[tuple[str, int, Use]]] = {}
    newer = higher(sub.release)
    for rel, tree in sub.own_code().items():
        unread = _unread_annotations(tree)
        for node in ast.walk(tree):
            for use in _uses(sub, rel, node):
                if use.branch in newer and id(node) not in unread and not _guarded(sub, rel, use, node):
                    place = (sub.abs(rel), getattr(node, "lineno", 0), use)
                    found.setdefault((_shared(use.subject), use.branch), []).append(place)
    return [_row(sub, shared, uses) for (shared, _), uses in found.items()]


def _shared(subject: str) -> str:
    """The class of a method, which its other methods share a row with; else the subject."""
    owner = subject.rpartition(".")[0]
    return owner if "." in owner and " " not in subject else subject


def _unread_annotations(tree: ast.Module) -> set[int]:
    """Ids of the nodes in annotations Python never evaluates, under the __future__ import."""
    if not any(isinstance(n, ast.ImportFrom) and n.module == "__future__" and
               any(a.name == "annotations" for a in n.names) for n in tree.body):
        return set()
    return {id(n) for node in ast.walk(tree) for note in (getattr(node, "annotation", None), getattr(node, "returns", None))
            if note is not None for n in ast.walk(note)}


def _row(sub: Submission, shared: str, uses: list[tuple[str, int, Use]]) -> dict:
    """Row at the first of the uses, saying where they fail and what to do instead."""
    file, line, use = min(uses)
    others = len({other.subject for _, _, other in uses}) - 1
    name, _, argument = use.subject.partition(" ")
    if argument:
        what = f"{name}() takes {argument} only from {display(use.branch)} on"
    elif others:
        what = f"{name} and {others} more of the {shared} methods used are new in {display(use.branch)}"
    else:
        what = f"{name} is new in {display(use.branch)}"
    guard = "a Kodi version check" if argument else "a Kodi version check or hasattr"
    count = f"; used {len(uses)} times, this is the first" if len(uses) > 1 else ""
    return finding("api.kodi-floor", file, line, shared if others else use.subject,
                   f"{what}, which raises {use.error} on {display(sub.release)}; keep that code behind {guard}, or "
                   f"submit the add-on to the {use.branch} branch{count}")


def _uses(sub: Submission, rel: str, node: ast.AST) -> list[Use]:
    """Newer names and arguments at the node: an import, an attribute or a call's arguments."""
    known, arguments = _python_api()["names"], _python_api()["arguments"]
    if isinstance(node, ast.ImportFrom):
        return [Use(name, known[name], "ImportError") for name in (f"{node.module}.{a.name}" for a in node.names)
                if name in known]
    if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and node.attr in _last_names("names"):
        name = _qualified(sub, rel, node)
        return [Use(name, known[name], "AttributeError")] if name in known else []
    if not isinstance(node, ast.Call) or last_name(node.func) not in _last_names("arguments"):
        return []
    called = _qualified(sub, rel, node.func)
    given = 0 if any(isinstance(arg, ast.Starred) for arg in node.args) else len(node.args)
    return [Use(f"{called} {argument}", branch, "TypeError")
            for argument, (branch, place) in arguments.get(called, {}).items()
            if argument in _keywords(node) or (place is not None and given > place)]


def _qualified(sub: Submission, rel: str, node: ast.AST) -> str:
    """Dotted name by the class the function, else the file, gives the object; empty in doubt."""
    names = file_names(sub, rel)
    if not isinstance(node, ast.Attribute):
        return names.qualify(node) or ""
    holder, key = names.qualify(node.value), _key(node.value)
    if holder and not holder.endswith("()"):
        return f"{holder}.{node.attr}"
    held = _classes(names, [node.value] if key is None else finder(sub).bindings(rel, node.value))
    if not held and key:
        held = _classes(names, [n.value for n in ast.walk(sub.trees()[rel]) if isinstance(n, ast.Assign)
                                and any(_key(target) == key for target in n.targets)])
    return f"{held.pop()}.{node.attr}" if len(held) == 1 else ""


def _classes(names: Names, values: list[ast.expr]) -> set[str]:
    """Kodi classes the values are objects of."""
    found = set()
    for value in values:
        name = names.qualify(value) or ""
        if name.endswith("()"):
            found.add(name[:-2])
        elif isinstance(value, ast.Call) and last_name(value.func) in TAGS:
            found.add(TAGS[last_name(value.func)])
    return found


def _guarded(sub: Submission, rel: str, use: Use, node: ast.AST, depth: int = 0, near: bool = True) -> bool:
    """True when older Kodi skips the node or its error is caught, here or in every caller."""
    parents = _parents_of(sub, rel)
    child, parent = node, parents.get(node)
    while parent is not None:
        if _catches(child, parent, use.error, near) or any(
                _asks_kodi(sub, rel, test) for test in _tests_before(child, parent)):
            return True
        if isinstance(parent, ast.Lambda) and _all_guarded(sub, _lambda_calls(sub, rel, parent), use, depth, near):
            return True
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return _all_guarded(sub, _calls(sub, parent.name), use, depth, False)
        child, parent = parent, parents.get(parent)
    return False


def _all_guarded(sub: Submission, calls: list[tuple[str, ast.Call]], use: Use, depth: int, near: bool) -> bool:
    """True when there are calls and all are guarded; False once the caller depth is reached."""
    return bool(calls) and depth < CALLER_DEPTH and all(
        _guarded(sub, rel, use, call, depth + 1, near) for rel, call in calls)


def _lambda_calls(sub: Submission, rel: str, node: ast.Lambda) -> list[tuple[str, ast.Call]]:
    """File and calls of the name an assignment or loop gives a lambda; empty with other uses."""
    parents = _parents_of(sub, rel)
    value = parents[node] if isinstance(parents[node], (ast.Tuple, ast.List, ast.Set)) else node
    holder = parents[value]
    targets = holder.targets if isinstance(holder, ast.Assign) else \
        [holder.target] if isinstance(holder, (ast.For, ast.AsyncFor, ast.comprehension)) else []
    bound = [target for target in targets if isinstance(target, ast.Name)]
    if len(bound) < len(targets):
        return []
    keys = _binding_keys(sub.trees()[rel])
    held = {keys[target] for target in bound}
    uses = [name for name, key in keys.items() if key in held and isinstance(name.ctx, ast.Load)]
    calls = [(rel, parents[name]) for name in uses if getattr(parents[name], "func", None) is name]
    return calls if len(calls) == len(uses) else []


def _calls(sub: Submission, name: str) -> list[tuple[str, ast.Call]]:
    """File and node of each own call by the name."""
    files = {id(_parents_of(sub, rel)): rel for rel in sub.own_code()}
    return [(files[id(parents)], call) for call, parents in _calls_by_name(sub).get(name, [])]


def _catches(child: ast.AST, parent: ast.AST, error: str, near: bool) -> bool:
    """True in a try for the error; in its own function also its handler or a one-line catch-all."""
    if isinstance(parent, ast.ExceptHandler):
        return near and error in _caught(parent)
    if not isinstance(parent, ast.Try) or child not in parent.body:
        return False
    caught = set().union(*(_caught(handler) for handler in parent.handlers))
    return error in caught or (near and bool(caught & BROAD) and len(parent.body) == 1 and
                               not hasattr(parent.body[0], "body"))


def _tests_before(child: ast.AST, parent: ast.AST) -> list[ast.expr]:
    """Conditions deciding whether a node runs: its if or while, earlier and/or parts and exits."""
    if isinstance(parent, ast.BoolOp):
        return parent.values[:parent.values.index(cast("ast.expr", child))]
    tests = [parent.test] if isinstance(parent, (ast.If, ast.IfExp, ast.While)) and child is not parent.test else []
    for name in ("body", "orelse", "finalbody"):
        block = getattr(parent, name, None)
        if isinstance(block, list) and child in block:
            tests += [s.test for s in block[:block.index(child)] if isinstance(s, ast.If)
                      and isinstance(s.body[-1], (ast.Return, ast.Raise, ast.Continue, ast.Break))]
    return tests


def _asks_kodi(sub: Submission, rel: str, expr: ast.expr, depth: int = 0) -> bool:
    """True when it or a value behind it tests Kodi's version, a new name or TYPE_CHECKING."""
    text = ast.unparse(expr)
    if KODI_TEST.search(text) or _presence_test().search(text):
        return True
    return depth < TRACE_DEPTH and any(_asks_kodi(sub, file, part, depth + 1) for file, part in _parts(sub, rel, expr))


def _parts(sub: Submission, rel: str, expr: ast.expr) -> list[tuple[str, ast.expr]]:
    """File and node of what decides it: its parts, a call's returns, a name's values."""
    if isinstance(expr, ast.Compare):
        return [(rel, part) for part in (expr.left, *expr.comparators)]
    if isinstance(expr, ast.BoolOp):
        return [(rel, part) for part in expr.values]
    if isinstance(expr, ast.UnaryOp):
        return [(rel, expr.operand)]
    if isinstance(expr, ast.Subscript):
        return [(rel, expr.value)]
    if not isinstance(expr, ast.Call):
        return [(rel, value) for value in finder(sub).bindings(rel, expr)]
    if isinstance(expr.func, ast.Name) and expr.func.id in CONVERSIONS:
        return [(rel, arg) for arg in expr.args[:1]]
    found = finder(sub).function(rel, expr.func)
    if found:
        return [(found[0], n.value) for n in own_nodes(found[1]) if isinstance(n, ast.Return) and n.value]
    return [(rel, expr.func.value)] if isinstance(expr.func, ast.Attribute) else []

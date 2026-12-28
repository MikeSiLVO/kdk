"""Check for names Kodi's Python API does not have or has dropped, such as a misspelled method."""

from __future__ import annotations

import ast
import functools
from difflib import SequenceMatcher

from .access import _binding_keys, last_name
from .api import REMOVED, _first_uses
from .fallbacks import BROAD, OLD_PATH, _caught
from .floor import Use, _guarded, _python_api, _unread_annotations
from .names import RETURNS, Names, file_names
from .origins import DEFS
from .plugin import _parents_of
from .releases import display, higher
from .rules import finding
from .submission import Submission

ASKS = {"hasattr", "getattr", "setattr"}


class Holders:
    """Kodi module or class one file's names and attributes hold, where all their values agree."""

    def __init__(self, names: Names, tree: ast.Module, parents: dict):
        self.bound = names.bound
        self.keys = _binding_keys(tree)
        self.known = _python_api()["known"]
        self.values: dict[object, list[ast.expr | None]] = {}
        self.held: dict[object, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Store):
                key = self.keys[node] if isinstance(node, ast.Name) else node.attr
                self.values.setdefault(key, []).append(_stored_value(node, parents[node]))

    def of(self, node: ast.expr | None) -> str:
        """Dotted Kodi name the expression is, or the class it is an object of; empty in doubt."""
        if isinstance(node, ast.Call):
            called = self.of(node.func)
            return RETURNS.get(called, called if called in self.known else "")
        if isinstance(node, ast.Name):
            scope = self.keys[node][0]
            if isinstance(scope, DEFS) and any(isinstance(a, ast.arg) and a.arg == node.id for a in ast.walk(scope.args)):
                return ""
            return self._agreed(self.keys[node], self.bound.get(node.id, ""))
        if not isinstance(node, ast.Attribute):
            return ""
        owner = self.of(node.value)
        if owner:
            return f"{owner}.{node.attr}"
        return self._agreed(node.attr, "") if _on_self(node) else ""

    def _agreed(self, key: object, imported: str) -> str:
        """What the import and every value but None hold, when they are all the same; else empty."""
        if key not in self.held:
            # a value naming itself reads this while it is worked out
            self.held[key] = ""
            found = {self.of(value) for value in self.values.get(key, [])
                     if not (isinstance(value, ast.Constant) and value.value is None)}
            if imported and not imported.endswith("()"):
                found.add(imported)
            self.held[key] = found.pop() if len(found) == 1 else ""
        return self.held[key]


def _stored_value(target: ast.AST, parent: ast.AST) -> ast.expr | None:
    """Value an assignment or with statement stores in it; None for any other store."""
    if isinstance(parent, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and parent.value is not target:
        return parent.value
    return parent.context_expr if isinstance(parent, ast.withitem) else None


def _on_self(node: ast.Attribute) -> bool:
    """True for an attribute of self or cls."""
    return isinstance(node.value, ast.Name) and node.value.id in ("self", "cls")


def check(sub: Submission) -> list[dict]:
    """Issue rows for unguarded uses of names no Kodi has or the branch dropped, one per name."""
    rows, expected, dropped = [], _expected(sub), _dropped(sub.release)
    for rel, tree in sub.own_code().items():
        parents = _parents_of(sub, rel)
        holders, unread = Holders(file_names(sub, rel), tree, parents), _unread_annotations(tree)
        for node in ast.walk(tree):
            for use in _uses(holders, dropped, node):
                if use.subject.rpartition(".")[2] not in expected and id(node) not in unread and \
                        not _tried(node, parents) and not _guarded(sub, rel, use, node):
                    rows.append(_row(sub, sub.abs(rel), getattr(node, "lineno", 0), use))
    return _first_uses(rows)


def _tried(node: ast.AST, parents: dict) -> bool:
    """True in the plain statement a try with a catch-all handler opens with."""
    while not isinstance(node, (ast.stmt, ast.Module)):
        node = parents[node]
    block = parents.get(node)
    return isinstance(block, ast.Try) and node is block.body[0] and not hasattr(node, "body") and \
        any(_caught(handler) & BROAD for handler in block.handlers)


@functools.lru_cache(maxsize=1)
def _dropped(release: str) -> dict[str, str]:
    """Names missing on the branch that an older one has, each with the first branch without it."""
    # xbmc.translatePath has a rule of its own
    return {name: branch for name, branch in _python_api()["removed"].items()
            if branch not in higher(release) and name != OLD_PATH}


def _uses(holders: Holders, dropped: dict[str, str], node: ast.AST) -> list[Use]:
    """Names at an import or attribute that the Kodi module or class it is read from lacks."""
    if isinstance(node, ast.ImportFrom) and not node.level:
        owner, names, error = node.module or "", [a.name for a in node.names if a.name != "*"], "ImportError"
    elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
        owner, names, error = holders.of(node.value), [node.attr], "AttributeError"
    else:
        return []
    known = holders.known.get(owner)
    lacking = [f"{owner}.{name}" for name in names if known and not name.startswith("__") and
               (name not in known or f"{owner}.{name}" in dropped)]
    return [Use(name, dropped.get(name, ""), error) for name in lacking if name not in REMOVED]


def _expected(sub: Submission) -> set[str]:
    """Names the add-on asks for with hasattr, getattr or dir(), or sets on an object itself."""
    found = set()
    for tree in sub.own_code().values():
        for node in ast.walk(tree):
            asked = None
            if isinstance(node, ast.Call) and last_name(node.func) in ASKS and len(node.args) > 1:
                asked = node.args[1]
            elif isinstance(node, ast.Compare) and any(
                    isinstance(c, ast.Call) and last_name(c.func) == "dir" for c in node.comparators):
                asked = node.left
            elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and not _on_self(node):
                found.add(node.attr)
            if isinstance(asked, ast.Constant):
                found.add(asked.value)
    return found


def _row(sub: Submission, file: str, line: int, use: Use) -> dict:
    """Row for a name the branch dropped, or for one no Kodi has and the closest real one if any."""
    if use.branch:
        return finding("py.removed-api", file, line, use.subject,
                       f"{use.subject} is removed in {display(use.branch)} and newer, where it raises {use.error}")
    closest = _closest(sub, *use.subject.rsplit(".", 1))
    return finding("api.unknown-name", file, line, use.subject,
                   f"Kodi's Python API has no {use.subject}, so it raises {use.error}" +
                   (f"; the closest real name is {closest}" if closest else ""))


def _closest(sub: Submission, owner: str, name: str) -> str:
    """Real name closest to an unknown one: in other case, on a related owner, or spelled alike."""
    held = _held(sub.release)
    own = held.get(owner, [])
    same = [n for n in own if n.lower() == name.lower()]
    if same:
        return f"{owner}.{same[0]}"
    elsewhere = [place for place, names in held.items() if name in names]
    if elsewhere:
        near = [p for p in elsewhere if p.split(".")[0] == owner.split(".")[0] or "." not in p + owner]
        place = near[0] if len(near) == 1 else _likest(owner, [p for p in near if _extends(p, owner)], 0)
        return f"{place}.{name}" if place else ""
    alike = [n for n in own if n.isupper() == name.isupper()]
    found = _likest(name, [n for n in alike if _extends(n, name)], 0) or _likest(name, alike, 0.84)
    return f"{owner}.{found}" if found else ""


@functools.lru_cache(maxsize=1)
def _held(release: str) -> dict[str, list[str]]:
    """Names each Kodi module and class has on the branch, without the removed ones."""
    api, newer = _python_api(), higher(release)
    gone = {*REMOVED, OLD_PATH, *_dropped(release)}
    return {place: [n for n in names if f"{place}.{n}" not in gone and api["names"].get(f"{place}.{n}") not in newer]
            for place, names in api["known"].items() if api["names"].get(place) not in newer}


def _extends(one: str, other: str) -> bool:
    """True when either starts or ends with the other, letter case aside."""
    short, long = sorted((one.lower(), other.lower()), key=len)
    return long.startswith(short) or long.endswith(short)


def _likest(word: str, words: list[str], least: float) -> str:
    """The word most like it, by share of matching letters; empty when none is close or two tie."""
    scored = sorted(((SequenceMatcher(None, word.lower(), w.lower()).ratio(), w) for w in words), reverse=True)
    if not scored or scored[0][0] < least or (len(scored) > 1 and scored[0][0] == scored[1][0]):
        return ""
    return scored[0][1]

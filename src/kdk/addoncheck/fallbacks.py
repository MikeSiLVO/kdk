"""Fallback tests for old Kodi names: whether newer Kodi runs the replacement instead."""

from __future__ import annotations

import ast
import re

from .names import Names, _key

BROAD = {"Exception", "BaseException"}
OLD_PATH, NEW_PATH = "xbmc.translatePath", "xbmcvfs.translatePath"
# a condition on Kodi's version, by name or number, or TYPE_CHECKING, false when Kodi runs it
KODI_TEST = re.compile(r"(?:kodi|xbmc|build)\w*(?:ver|major|\d\d)|matrix|nexus|omega|piers|TYPE_CHECKING|"
                       r"(?:version|\bver\b|major|kodi)[^,]{0,12}?\b(?:1[89]|2[0-3])\b", re.IGNORECASE)
# Python 3 stands for Kodi 19 and newer
PYTHON_TEST = re.compile(r"version_info|py(?:thon)?_?[23]\b", re.IGNORECASE)


def _caught(handler: ast.ExceptHandler) -> set[str]:
    """Exception names an except clause catches; BaseException for a bare one."""
    if handler.type is None:
        return {"BaseException"}
    return {n.id if isinstance(n, ast.Name) else n.attr
            for n in ast.walk(handler.type) if isinstance(n, (ast.Name, ast.Attribute))}


def replaced_fallback(node, parents: dict, replacement: str) -> bool:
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


def translatepath_fallback(node, parents: dict, names: Names) -> bool:
    """True when newer Kodi runs xbmcvfs.translatePath instead, or a lookup handler holds it."""
    child, parent, near = node, parents.get(node), True
    while parent is not None:
        if _skipped(child, parent, parents, names) or (near and _new_handles(child, parent, names)):
            return True
        # a function defined in a try runs after it
        near = near and not isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
        child, parent = parent, parents.get(parent)
    return _patched(child, names) or _bound_as_fallback(node, parents, names)


def _skipped(child, parent, parents: dict, names: Names) -> bool:
    """True when newer Kodi takes the new name here and skips the old one."""
    if isinstance(parent, ast.BoolOp) and isinstance(parent.op, ast.Or):
        return any("translatePath" in ast.dump(value) for value in parent.values[:parent.values.index(child)])
    if isinstance(parent, ast.ExceptHandler) and _catches_lookup(parent, parents[parent]):
        return True
    if isinstance(parent, (ast.If, ast.IfExp)) and _asks_version(parent.test) and \
            _uses_new(_other_side(child, parent), names):
        return True
    if isinstance(parent, ast.Assign):
        # only a Kodi without xbmcvfs.translatePath needs it set
        return _sets(parent, NEW_PATH, names)
    return any(_returns_new([statement], names) for statement in _before(child, parent))


def _other_side(child, parent: ast.If | ast.IfExp) -> list:
    """Statements or value on the if's other side; empty for a part of the test."""
    body, orelse = (side if isinstance(side, list) else [side] for side in (parent.body, parent.orelse))
    return orelse if child in body else body if child in orelse else []


def _before(child, parent) -> list[ast.stmt]:
    """Statements before it in the same block; empty for anything but a statement."""
    blocks = [getattr(parent, name, None) for name in ("body", "orelse", "finalbody")]
    return next((block[:block.index(child)] for block in blocks if isinstance(block, list) and child in block), [])


def _new_handles(child, parent, names: Names) -> bool:
    """True in a try whose handler for the missing old name uses the new one."""
    return isinstance(parent, ast.Try) and child in parent.body and any(
        _caught(handler) & ({"AttributeError"} | BROAD) and _uses_new(handler.body, names)
        for handler in parent.handlers)


def _catches_lookup(handler: ast.ExceptHandler, block: ast.Try) -> bool:
    """True when it catches AttributeError, a failed new import, or everything over a lookup."""
    errors = _caught(handler)
    if "AttributeError" in errors:
        return True
    if "ImportError" in errors and any(_imports_new(n) for statement in block.body for n in ast.walk(statement)):
        return True
    return bool(errors & BROAD) and any("translatePath" in ast.dump(statement) for statement in block.body)


def _asks_version(test: ast.expr) -> bool:
    """True when it tests Kodi's or Python's version, TYPE_CHECKING or translatePath's presence."""
    text = ast.unparse(test)
    return "translatePath" in text or bool(KODI_TEST.search(text) or PYTHON_TEST.search(text))


def _imports_new(node: ast.AST) -> bool:
    """True for a from-import of xbmcvfs.translatePath, through kodi_six too."""
    return isinstance(node, ast.ImportFrom) and (node.module or "").rpartition(".")[2] == "xbmcvfs" and \
        any(alias.name == "translatePath" for alias in node.names)


def _uses_new(nodes: list, names: Names) -> bool:
    """True when xbmcvfs.translatePath is read or imported anywhere inside."""
    return any(_imports_new(n) or (isinstance(getattr(n, "ctx", None), ast.Load) and names.qualify(n) == NEW_PATH)
               for node in nodes for n in ast.walk(node))


def _returns_new(block: list[ast.stmt], names: Names) -> bool:
    """True when it uses the new name and then returns, in a try or version test included."""
    if not block:
        return False
    last = block[-1]
    if isinstance(last, ast.Try):
        return _returns_new(last.body, names)
    if isinstance(last, ast.If) and _asks_version(last.test):
        return _returns_new(last.body, names) or _returns_new(last.orelse, names)
    return isinstance(last, ast.Return) and _uses_new(block, names)


def _sets(node: ast.Assign, path: str, names: Names) -> bool:
    """True when it sets the module's own attribute, not a name for it."""
    return any(isinstance(target, ast.Attribute) and names.qualify(target) == path for target in node.targets)


def _patched(tree: ast.AST, names: Names) -> bool:
    """True when the file sets xbmc.translatePath to xbmcvfs.translatePath."""
    return any(isinstance(n, ast.Assign) and names.qualify(n.value) == NEW_PATH and _sets(n, OLD_PATH, names)
               for n in ast.walk(tree))


def _bound_as_fallback(node, parents: dict, names: Names) -> bool:
    """True when it is a name of the file's own, bound to the old call only as a fallback."""
    key = _key(node)
    values = [n.value for n in parents if key and isinstance(n, ast.Assign) and _key(n.value) is None and
              names.qualify(n.value) == OLD_PATH and any(_key(target) == key for target in n.targets)]
    return bool(values) and all(translatepath_fallback(value, parents, names) for value in values)

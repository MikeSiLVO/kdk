"""Reads of advancedsettings.xml graded by the settings they look up, per Kodi branch."""

from __future__ import annotations

import ast
import functools
import json
import os
import re

from .releases import display
from .rules import HINT, WARNING
from .submission import Submission

MOVED = {"cache/memorysize": "filecache.memorysize", "cache/buffermode": "filecache.buffermode",
         "cache/readfactor": "filecache.readfactor", "cache/chunksize": "filecache.chunksize"}
DATABASES = ("videodatabase", "musicdatabase", "tvdatabase", "epgdatabase")
LOGIN = ("host", "user", "pass")
FINDS = {"find", "findtext", "findall", "iterfind"}
SETTING = re.compile(r"(?:\./)?([a-z][\w-]*(?:/[a-zA-Z][\w-]*)*)")


@functools.cache
def _lists() -> dict:
    """Kodi's advanced setting paths and GUI setting ids per branch, from settings.json."""
    with open(os.path.join(os.path.dirname(__file__), "data", "settings.json"), encoding="utf-8") as f:
        return json.load(f)


def grade(sub: Submission, rel: str) -> tuple[str, str]:
    """Severity and reason for a read of advancedsettings.xml, by the settings the file looks up."""
    paths = _looked_up(sub, rel)
    branch = f"on {display(sub.release)}"
    if any(p.split("/")[0] in DATABASES and (p.count("/") == 0 or p.split("/")[1] in LOGIN) for p in paths):
        return WARNING, "it reads the database login from advancedsettings.xml"
    if not paths:
        return WARNING, "kdk can't tell which setting this reads; reading advancedsettings.xml is fine only for a " \
                        "setting no API offers, and the GUI settings are readable with JSON-RPC " \
                        "Settings.GetSettingValue"
    advanced = set(_lists()["advanced"].get(sub.release, ()))
    ignored = [p for p in paths if p not in advanced]
    if ignored:
        gui = set(_lists()["gui"].get(sub.release, ()))
        moved = [f"{p} is the setting {MOVED[p]}" for p in ignored if MOVED.get(p) in gui]
        where = f"; {', '.join(moved)}, read with JSON-RPC Settings.GetSettingValue" if moved else ""
        return WARNING, f"{branch}, Kodi ignores {', '.join(ignored)} in advancedsettings.xml{where}"
    return HINT, f"{branch}, Kodi has no API for {', '.join(paths)}, so reading advancedsettings.xml is the only " \
                 f"way to get it"


def _looked_up(sub: Submission, rel: str) -> list[str]:
    """Setting paths the file looks up with find(), or that a helper's callers pass it, in order."""
    tree = sub.trees()[rel]
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found: list[str] = []
    for call in ast.walk(tree):
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in FINDS
                and call.args):
            continue
        base = _section(call.func.value, _function(call, parents) or tree)
        arg = call.args[0]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            texts = [arg.value]
        else:
            function = _function(call, parents)
            texts = _passed(sub, function.name) if function is not None else []
        for text in texts:
            matched = SETTING.fullmatch(text.strip())
            path = "/".join(p for p in (base, matched.group(1) if matched else "") if p)
            if matched and path not in found:
                found.append(path)
    return found


def _section(receiver: ast.AST, scope: ast.AST) -> str:
    """Section a find() starts from: the one a find() in the scope assigned its receiver."""
    if not isinstance(receiver, ast.Name):
        return ""
    for node in ast.walk(scope):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == receiver.id for t in node.targets) \
                and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute) and \
                node.value.func.attr in FINDS and node.value.args and isinstance(node.value.args[0], ast.Constant):
            matched = SETTING.fullmatch(str(node.value.args[0].value).strip())
            if matched:
                return matched.group(1)
    return ""


def _function(node: ast.AST, parents: dict) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    """The function around the node, or None at module level."""
    while node in parents:
        node = parents[node]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return node
    return None


def _passed(sub: Submission, name: str) -> list[str]:
    """Strings the add-on's own code passes to calls of a function with that name."""
    return [arg.value for tree in sub.own_code().values() for call in ast.walk(tree)
            if isinstance(call, ast.Call) and _called_name(call) == name
            for arg in call.args + [k.value for k in call.keywords]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]


def _called_name(call: ast.Call) -> str:
    """The name a call runs by: a bare name or an attribute."""
    func = call.func
    return func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""

"""Imported names in add-on Python: what a name, attribute chain or call refers to."""

from __future__ import annotations

import ast
from typing import cast

from .submission import Submission

# modules that re-export Kodi's own under the same names
SHIMS = {"kodi_six"}

# Kodi methods whose result is an instance of another Kodi class
RETURNS = {
    "xbmcgui.ListItem.getVideoInfoTag": "xbmc.InfoTagVideo",
    "xbmcgui.ListItem.getMusicInfoTag": "xbmc.InfoTagMusic",
    "xbmcgui.ListItem.getPictureInfoTag": "xbmc.InfoTagPicture",
    "xbmcgui.ListItem.getGameInfoTag": "xbmc.InfoTagGame",
    "xbmc.Player.getVideoInfoTag": "xbmc.InfoTagVideo",
    "xbmc.Player.getMusicInfoTag": "xbmc.InfoTagMusic",
    "xbmcaddon.Addon.getSettings": "xbmcaddon.Settings",
}


class Names:
    """Names one file binds: imported modules, classes and functions, and instances of classes."""

    def __init__(self, tree: ast.AST, star: dict[str, str] | None = None):
        # local name, or ".attr" for self.attr, to a dotted name; an instance ends in "()"
        self.bound: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.bound.setdefault(alias.asname or alias.name.split(".")[0],
                                          alias.name if alias.asname else alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                for alias in node.names:
                    if alias.name != "*":
                        self.bound.setdefault(alias.asname or alias.name, alias.name if node.module in SHIMS
                                              else f"{node.module}.{alias.name}")
        for name, value in (star or {}).items():
            self.bound.setdefault(name, value)
        # aliases of aliases settle over a few rounds
        for _ in range(3):
            for node in ast.walk(tree):
                if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                    name = self.qualify(node.value)
                    if not name:
                        continue
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for target in targets:
                        key = _key(target)
                        if key:
                            self.bound.setdefault(key, name)

    def qualify(self, node: ast.AST | None) -> str | None:
        """Dotted name of the expression, ending "()" for an instance; None when untraced."""
        if isinstance(node, ast.Name):
            return self.bound.get(node.id)
        if isinstance(node, ast.Attribute):
            key = _key(node)
            if key and key in self.bound:
                return self.bound[key]
            base = self.qualify(node.value)
            if base is None:
                return None
            return f"{base[:-2] if base.endswith('()') else base}.{node.attr}"
        if isinstance(node, ast.Call):
            called = self.qualify(node.func)
            if called in RETURNS:
                return RETURNS[called] + "()"
            return f"{called}()" if called and not called.endswith("()") else None
        return None

    def call(self, node: ast.Call) -> str | None:
        """Dotted name of what a call runs, such as xbmcgui.Dialog.ok; None when untraced."""
        return self.qualify(node.func)


def _key(target: ast.AST) -> str | None:
    """Binding key of a target: the name, or ".attr" for self.attr or cls.attr; None otherwise."""
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id in ("self", "cls"):
        return "." + target.attr
    return None


def file_names(sub: Submission, rel: str) -> Names:
    """Names one add-on file binds, star imports of its other files included; cached per run."""
    cache = cast("dict[str, Names]", sub.shared.setdefault("names", {}))
    if rel not in cache:
        cache[rel] = Names(sub.trees()[rel], _star_bound(sub, rel))
    return cache[rel]


def _star_bound(sub: Submission, rel: str) -> dict[str, str]:
    """Public names of every add-on file the star imports reach, directly or through others."""
    bound: dict[str, str] = {}
    seen, queue = {rel}, list(_star_targets(sub, rel))
    while queue:
        target = queue.pop(0)
        if target not in seen:
            seen.add(target)
            for name, value in _own_public(sub, target).items():
                bound.setdefault(name, value)
            queue += _star_targets(sub, target)
    return bound


def _star_targets(sub: Submission, rel: str) -> list[str]:
    """Add-on files the file star-imports, cached per run."""
    done = cast("dict[str, list[str]]", sub.shared.setdefault("stars", {}))
    if rel not in done:
        trees = sub.trees()
        done[rel] = [target for node in ast.walk(trees[rel]) if isinstance(node, ast.ImportFrom) and
                     any(alias.name == "*" for alias in node.names)
                     for target in [module_file(trees, rel, node.module or "", node.level)] if target]
    return done[rel]


def _own_public(sub: Submission, rel: str) -> dict[str, str]:
    """Public names the file binds itself, star imports aside, cached per run."""
    done = cast("dict[str, dict[str, str]]", sub.shared.setdefault("public", {}))
    if rel not in done:
        done[rel] = {k: v for k, v in Names(sub.trees()[rel]).bound.items() if not k.startswith(("_", "."))}
    return done[rel]


def module_file(trees: dict[str, ast.Module], rel: str, module: str, level: int) -> str | None:
    """File an import reads: by level, else the importer's folder, root, resources/lib or lib."""
    parts = rel.split("/")[:-1]
    if level:
        bases = ["/".join(parts[:len(parts) - level + 1])] if level - 1 <= len(parts) else []
    else:
        bases = ["/".join(parts), "", "resources/lib", "lib"]
    stem = module.replace(".", "/")
    for base in bases:
        path = "/".join(p for p in (base, stem) if p)
        for candidate in (f"{path}.py", f"{path}/__init__.py" if path else "__init__.py"):
            if candidate in trees:
                return candidate
    return None

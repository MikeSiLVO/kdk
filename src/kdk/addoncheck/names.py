"""Imported names in add-on Python: what a name, attribute chain or call refers to."""

from __future__ import annotations

import ast
import re
from typing import cast

from .submission import Submission

# modules that re-export Kodi's own under the same names
SHIMS = {"kodi_six", "xbmcswift2"}
PATH_RUN = re.compile(r"[\w.:/\\-]+")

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


def reached(sub: Submission) -> set[str]:
    """Files Kodi may run by entry, library, import or string; all if unsure; cached per run."""
    if "reached" not in sub.shared:
        trees = sub.trees()
        names = _Layout(trees)
        libraries = tuple(_module_libraries(sub))
        stack = [rel for rel in trees if rel in sub.entry_files or rel.startswith(libraries)]
        found: set[str] = set() if stack else set(trees)
        stack += [f for text in _data_texts(sub) for f in names.named(text)]
        while stack:
            rel = stack.pop()
            if rel in found:
                continue
            found.add(rel)
            loaded = _loads(sub, rel, names)
            if loaded is None:
                found = set(trees)
                break
            stack += loaded - found
        sub.shared["reached"] = found
    return cast("set[str]", sub.shared["reached"])


class _Layout:
    """Add-on Python files by each trailing part of module name and each run of folders."""

    def __init__(self, trees: dict[str, ast.Module]):
        self.tails: dict[str, set[str]] = {}
        self.packages: dict[str, set[str]] = {}
        for rel in trees:
            parts = rel[:-3].split("/")
            parts = parts[:-1] if parts[-1] == "__init__" else parts
            for i in range(len(parts)):
                self.tails.setdefault(".".join(parts[i:]), set()).add(rel)
            folders = rel.split("/")[:-1]
            for end in range(1, len(folders) + 1):
                for start in range(end):
                    self.packages.setdefault(".".join(folders[start:end]), set()).add(rel)

    def imported(self, module: str) -> set[str]:
        """Files an absolute import of the module may run, each package along the way included."""
        parts = module.split(".")
        return {f for i in range(len(parts)) for f in self.tails.get(".".join(parts[:i + 1]), ())}

    def named(self, text: str) -> set[str]:
        """Files the text may name as a module or a path; two parts at least, unless a .py."""
        found: set[str] = set()
        for run in PATH_RUN.findall(text):
            if not any(c in run for c in "./\\"):
                continue
            parts = re.sub(r"\.py$", "", run).replace("\\", "/").replace("/", ".").strip(".").split(".")
            shortest = 1 if run.endswith(".py") else 2
            found.update(f for i in range(len(parts) - shortest + 1) for f in self.tails.get(".".join(parts[i:]), ()))
        return found

    def under(self, node: ast.AST, shortest: int) -> set[str] | None:
        """Files under the package a built string starts with, as f"pkg.{name}"; None if none."""
        head = re.split(r"[%{]", _fixed_head(node))[0]
        if not re.fullmatch(r"[\w.:/\\-]*[./\\]", head):
            return None
        package = head.replace("\\", "/").replace("/", ".").strip(".")
        return self.packages.get(package, set()) if package.count(".") + 1 >= shortest else set()


def _module_libraries(sub: Submission) -> list[str]:
    """Folder prefixes of the add-on's module libraries, which other add-ons import from."""
    found = []
    for extension in sub.root.findall("extension") if sub.root is not None else []:
        if extension.get("point") == "xbmc.python.module":
            library = (extension.get("library") or "").replace("\\", "/").strip("/")
            found.append("" if library in ("", ".") else library + "/")
    return found


def _data_texts(sub: Submission) -> list[str]:
    """Text of the add-on's XML and JSON files, where a RunScript or a route may name a file."""
    texts = []
    for rel in sorted(sub.files):
        if rel.lower().endswith((".xml", ".json")):
            try:
                with open(sub.abs(rel), encoding="utf-8", errors="replace") as handle:
                    texts.append(handle.read())
            except OSError:
                continue
    return texts


def _fixed_head(node: ast.AST) -> str:
    """Literal text a string expression starts with, through f-strings, + and %, and .format()."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr) and node.values:
        return _fixed_head(node.values[0])
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        return _fixed_head(node.left)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        return _fixed_head(node.func.value)
    return ""


def _loads(sub: Submission, rel: str, names: _Layout) -> set[str] | None:
    """Files the file may load by import or string; None on dynamic import with no package part."""
    trees, bound = sub.trees(), file_names(sub, rel)
    loaded: set[str] = set()
    for node in ast.walk(trees[rel]):
        if isinstance(node, ast.ImportFrom) and node.level:
            modules = [node.module or ""] + [".".join(p for p in (node.module, a.name) if p) for a in node.names]
            loaded.update(f for m in modules for f in [module_file(trees, rel, m, node.level)] if f)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            modules = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [cast("str", node.module)] + [f"{node.module}.{a.name}" for a in node.names]
            loaded.update(f for m in modules for f in names.imported(m))
        elif isinstance(node, ast.Call) and (bound.call(node) == "importlib.import_module" or
                                             isinstance(node.func, ast.Name) and node.func.id == "__import__"):
            first = node.args[0] if node.args else None
            below = None if first is None else names.under(first, 1)
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                loaded |= names.imported(first.value)
            elif below is None:
                return None
            else:
                loaded |= below
        elif isinstance(node, (ast.JoinedStr, ast.BinOp)) or isinstance(node, ast.Call) and \
                isinstance(node.func, ast.Attribute) and node.func.attr == "format":
            loaded |= names.under(node, 2) or set()
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            loaded |= names.named(node.value)
    return loaded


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

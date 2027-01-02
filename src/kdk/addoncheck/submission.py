"""One add-on folder as the checks see it: its addon.xml, its files and the branch it targets."""

from __future__ import annotations

import ast
import os
import re
import sys
import xml.etree.ElementTree as StdET

from lxml import etree as ET

from .index import Index

METADATA_POINTS = ("xbmc.addon.metadata", "kodi.addon.metadata")

# import names of modules the Kodi repo ships, beyond those an id spells out
MODULE_NAMES = {"requests", "urllib3", "chardet", "idna", "certifi", "six", "bs4", "soupsieve", "dateutil",
                "simplejson", "yaml", "html5lib", "websocket", "routing"}

# names of folders that hold several libraries, without underscores around them
COLLECTORS = {"vendor", "vendored", "third_party", "thirdparty", "external", "externals", "extern"}

DEV_FOLDERS = {"tests", "test", "__pycache__", ".idea", ".vscode", ".claude", ".ruff_cache", ".mypy_cache",
               ".pytest_cache", ".tox", "typings"}

# LICENSE-<other project>.txt covers code copied into the add-on's own files, not the folder
_LICENSE_FILE = re.compile(r"(?i)^(licen[cs]es?|copying)([._-]?(mit|bsd|apache|[al]?gpl|mpl|psf|isc|lesser|v?\d))*"
                           r"(\.(txt|md|rst|html))?$")
_GIT_QUOTED = re.compile(r'^"(.*)"$')

PARSER = ET.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, remove_comments=True)


class Submission:
    """An add-on folder with its parsed addon.xml, file list, target branch and branch lists."""

    def __init__(self, path: str, release: str, index: Index, tree: str | None = None, compare_version: bool = True):
        self.path = os.path.abspath(path)
        self.folder = os.path.basename(os.path.normpath(self.path))
        self.release = release
        self.index = index
        self.compare_version = compare_version
        self.notices: list[str] = []
        self.xml_path = os.path.join(self.path, "addon.xml")
        self.missing = not os.path.isfile(self.xml_path)
        # (line, message) when addon.xml is not well-formed
        self.parse_error: tuple[int, str] | None = None
        self.root = None if self.missing else self._parse()
        self.metadata = self._metadata()
        self.files, self.dirs = self._tree(tree) if tree else self._walk()
        self.from_tree = bool(tree)
        self.exec_known = self.from_tree or sys.platform != "win32"
        self._bundled_roots: tuple[str, ...] | None = None
        self._trees: dict[str, ast.Module] | None = None
        # results one check works out and another reuses, by the computing check's name
        self.shared: dict[str, object] = {}

    @property
    def addon_id(self) -> str:
        """The id addon.xml gives, empty when it gives none."""
        return (self.root.get("id") if self.root is not None else "") or ""

    @property
    def version(self) -> str:
        """The version addon.xml gives, empty when it gives none."""
        return (self.root.get("version") if self.root is not None else "") or ""

    @property
    def broken(self) -> bool:
        """True when addon.xml marks the add-on broken, which leaves most checks out."""
        if self.root is None:
            return False
        if self.root.findall("*//broken"):
            return True
        state = self.root.find("*//lifecyclestate")
        return state is not None and state.get("type") == "broken"

    @property
    def module(self) -> bool:
        """True when addon.xml declares an xbmc.python.module extension."""
        return self.root is not None and any(e.get("point") == "xbmc.python.module"
                                             for e in self.root.findall("extension"))

    @property
    def entry_files(self) -> set[str]:
        """Paths in addon.xml's library attributes; Kodi runs a script among them as __main__."""
        if self.root is None:
            return set()
        return {os.path.normpath(str(path).replace("\\", "/")).replace(os.sep, "/")
                for path in self.root.xpath("//@library")}

    def _parse(self):
        """Parse addon.xml with line numbers; records the fault and returns None when malformed."""
        try:
            StdET.parse(self.xml_path)
        except StdET.ParseError as e:
            self.parse_error = (e.position[0], _plain_parse_error(str(e)))
            return None
        try:
            return ET.parse(self.xml_path, PARSER).getroot()
        except ET.XMLSyntaxError as e:
            self.parse_error = (e.lineno or 0, _plain_parse_error(e.msg))
            return None

    def _metadata(self):
        """The first metadata extension, or None."""
        if self.root is None:
            return None
        return next((e for e in self.root.findall("extension") if e.get("point") in METADATA_POINTS), None)

    def _walk(self) -> tuple[dict[str, bool], set[str]]:
        """File paths with their executable bit, and folders, from the disk."""
        files, dirs = {}, set()
        for root, folders, names in os.walk(self.path):
            rel_root = os.path.relpath(root, self.path).replace(os.sep, "/")
            prefix = "" if rel_root == "." else rel_root + "/"
            folders.sort()
            for folder in folders:
                dirs.add(prefix + folder)
            # git's own store is reported once as a folder, never listed file by file
            folders[:] = [f for f in folders if f != ".git"]
            for name in sorted(names):
                full = os.path.join(root, name)
                try:
                    executable = bool(os.stat(full).st_mode & 0o111) and not os.path.islink(full)
                except OSError:
                    executable = False
                files[prefix + name] = executable
        return files, dirs

    def _tree(self, tree: str) -> tuple[dict[str, bool], set[str]]:
        """File paths with their executable bit, and folders, from `git ls-tree -r` output."""
        with open(tree, encoding="utf-8", errors="surrogateescape") as f:
            text = f.read()
        files, dirs = {}, set()
        for line in text.split("\0") if "\0" in text else text.splitlines():
            meta, _, rel = line.partition("\t")
            parts = meta.split()
            if len(parts) < 3 or parts[1] != "blob":
                continue
            quoted = _GIT_QUOTED.match(rel)
            if quoted:
                rel = quoted.group(1).encode("latin-1", "backslashreplace").decode("unicode_escape")
                rel = rel.encode("latin-1", "replace").decode("utf-8", "replace")
            if rel.startswith(self.folder + "/"):
                rel = rel[len(self.folder) + 1:]
            files[rel] = parts[0] == "100755"
            segments = rel.split("/")[:-1]
            dirs.update("/".join(segments[:i]) for i in range(1, len(segments) + 1))
        return files, dirs

    def bundled(self, rel: str) -> bool:
        """True when the path lies inside third-party code bundled with the add-on."""
        return any(rel.startswith(root + "/") for root in self.bundled_roots())

    def bundled_roots(self) -> tuple[str, ...]:
        """Outermost folders of bundled third-party code, found on first use."""
        if self._bundled_roots is None:
            self._bundled_roots = self._find_bundled()
        return self._bundled_roots

    def bundled_libraries(self) -> list[dict]:
        """Each bundled folder with its file count and the names of the libraries in it."""
        return [{"folder": root + "/", "files": sum(rel.startswith(root + "/") for rel in self.files),
                 "names": self._library_names(root)}
                for root in sorted(self.bundled_roots())]

    def _library_names(self, root: str) -> list[str]:
        """Names of the packages and modules in a folder that collects libraries, else its own."""
        name = root.rsplit("/", 1)[-1]
        collects = name.strip("_").lower().replace("-", "_") in COLLECTORS
        return sorted(self._python_names(root + "/") if collects else ()) or [name]

    def _python_names(self, prefix: str) -> set[str]:
        """Names of the packages and modules right under a folder prefix."""
        found = {rel[len(prefix):].split("/")[0] for rel in self.files if rel.startswith(prefix) and rel.endswith(".py")}
        return {part.removesuffix(".py") for part in found} - {"__init__"}

    def module_libraries(self) -> list[str]:
        """Folder prefixes of the add-on's module libraries, which other add-ons import from."""
        found = []
        for extension in self.root.findall("extension") if self.root is not None else []:
            if extension.get("point") == "xbmc.python.module":
                library = (extension.get("library") or "").replace("\\", "/").strip("/")
                found.append("" if library in ("", ".") else library + "/")
        return found

    def own_library(self, package: str) -> bool:
        """True for a module's library folder, and its package alone or named like the add-on."""
        name = package.rsplit("/", 1)[-1]
        prefix, libraries = package.removesuffix(name), self.module_libraries()
        if any(library.startswith(package + "/") for library in libraries):
            return True
        title = self.addon_id.lower().removeprefix("script.module.").replace("-", "_")
        if name.lower() in (title.replace(".", "_"), title.rsplit(".", 1)[-1]):
            return package.startswith(tuple(libraries))
        return prefix in libraries and self._python_names(prefix) == {name}

    def repo_module(self, name: str) -> bool:
        """True when the Kodi repo ships a module add-on with that import name."""
        return name.lower() in MODULE_NAMES or name.lower() in {
            i[len("script.module."):].lower().replace("-", "_")
            for i in self.index.ids(self.release) if i.startswith("script.module.")}

    def _bundles_module(self, name: str) -> bool:
        """True for a repo module's name, if well known or imported as such."""
        if name.lower() in MODULE_NAMES or not self.repo_module(name):
            return name.lower() in MODULE_NAMES
        imports = [n for tree in self.trees().values() for n in ast.walk(tree)
                   if isinstance(n, ast.Import) or isinstance(n, ast.ImportFrom) and not n.level]
        modules = [m for n in imports for m in ([n.module or ""] if isinstance(n, ast.ImportFrom)
                                                else [alias.name for alias in n.names])]
        return any(m.split(".")[0] == name for m in modules)

    def _find_bundled(self) -> tuple[str, ...]:
        """Find packages with a license, metadata or a module's name, the add-on's own left out."""
        packages = {rel.rsplit("/", 1)[0] for rel in self.files if rel.endswith("/__init__.py")}
        roots = []
        for package in sorted(p for p in packages if not self.own_library(p)):
            parent, _, name = package.rpartition("/")
            prefix = parent + "/" if parent else ""
            inside = [rel[len(package) + 1:] for rel in self.files if rel.startswith(package + "/")]
            beside = [d[len(prefix):] for d in self.dirs if d.startswith(prefix) and "/" not in d[len(prefix):]]
            meta = name.lower().replace("-", "_")
            if (any("/" not in f and _LICENSE_FILE.match(f) for f in inside) or self._bundles_module(name)
                    or any(d.lower().replace("-", "_").startswith(meta) and d.endswith((".dist-info", ".egg-info"))
                           for d in beside)):
                roots.append(package)
        return tuple(r for r in roots if not any(r.startswith(o + "/") for o in roots))

    def trees(self) -> dict[str, ast.Module]:
        """Parsed syntax tree of every Python file that decodes and parses, by relative path."""
        if self._trees is None:
            self._trees = {}
            for rel in sorted(self.files):
                if not rel.endswith(".py"):
                    continue
                try:
                    with open(self.abs(rel), "rb") as f:
                        self._trees[rel] = ast.parse(f.read().decode("utf-8-sig"))
                except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
                    continue
        return self._trees

    def own_code(self) -> dict[str, ast.Module]:
        """Syntax trees of the add-on's own Python, bundled code and development folders out."""
        return {rel: tree for rel, tree in self.trees().items() if not self.bundled(rel)
                and not any(part.lower() in DEV_FOLDERS or part.lower().endswith(".egg-info")
                            for part in rel.split("/")[:-1])}

    def calling_code(self) -> dict[str, ast.Module]:
        """Syntax trees searched for the calls that hand a function its arguments."""
        return self.own_code()

    def xml_texts(self) -> list[tuple[str, int, str]]:
        """File, line and value of all element text and attributes in the XML files that parse."""
        texts = []
        for rel in sorted(self.files):
            if not rel.lower().endswith(".xml"):
                continue
            try:
                root = ET.parse(self.abs(rel), PARSER).getroot()
            except (OSError, ET.XMLSyntaxError):
                continue
            texts += [(rel, n.sourceline or 0, str(value)) for n in root.iter() if isinstance(n.tag, str)
                      for value in [n.text or "", *n.attrib.values()]]
        return texts

    def abs(self, rel: str) -> str:
        """Absolute path of a path relative to the add-on folder."""
        return os.path.join(self.path, *rel.split("/")) if rel else self.path


class BundledCode(Submission):
    """An add-on with its bundled code in place of its own, for rules that hold whoever wrote it."""

    def __init__(self, sub: Submission):
        sub.trees()
        sub.bundled_roots()
        self.__dict__.update(vars(sub))
        self.notices: list[str] = []
        self.shared: dict[str, object] = {}

    def own_code(self) -> dict[str, ast.Module]:
        """Syntax trees of the bundled Python, tests in it included."""
        return {rel: tree for rel, tree in self.trees().items() if self.bundled(rel)}

    def calling_code(self) -> dict[str, ast.Module]:
        """Syntax trees of the bundled Python and the add-on's own, which passes text into it."""
        return {**super().own_code(), **self.own_code()}


def never_shown(setting) -> bool:
    """True for a settings.xml setting no user sees, with visible set to false or at level 4."""
    visible = (setting.get("visible") or "", setting.findtext("visible") or "")
    return "false" in (v.strip().lower() for v in visible) or (setting.findtext("level") or "").strip() == "4"


_PARSE_WORDS = (
    (re.compile(r"not well-formed \(invalid token\)|xmlParseEntityRef|EntityRef: expecting ';'|"
                r"StartTag: invalid element name"),
     "a character XML does not allow here, usually a bare & or < that should be written &amp; or &lt;"),
    (re.compile(r"mismatched tag|Opening and ending tag mismatch"), "a closing tag that does not match its opening tag"),
    (re.compile(r"no element found|Premature end of data|EndTag: '</' not found"),
     "the file ends before every tag is closed"),
    (re.compile(r"junk after document element|Extra content at the end of the document"),
     "content after the closing </addon>"),
    (re.compile(r"unclosed token|Couldn't find end of Start Tag"), "a tag that is never closed"),
    (re.compile(r"duplicate attribute|Attribute \S+ redefined"), "the same attribute twice on one element"),
)


def _plain_parse_error(message: str) -> str:
    """The parse error in plain words where its form is known, else as the parser words it."""
    for pattern, plain in _PARSE_WORDS:
        if pattern.search(message):
            return plain
    return re.sub(r":?\s*line \d+, column \d+$", "", message)

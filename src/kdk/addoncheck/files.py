"""Checks of the add-on's files: what must not ship, endings, modes, names, XML and JSON."""

from __future__ import annotations

import ast
import codecs
import fnmatch
import json
import xml.etree.ElementTree as StdET
from collections import defaultdict

from ..libs.validation.repo import WHITELIST
from .names import file_names, reached
from .rules import HINT, WARNING, finding
from .submission import DEV_FOLDERS, Submission

GIT_NAMES = {".git", ".github", ".gitignore", ".gitattributes", ".gitmodules", ".gitkeep", ".gitlab-ci.yml"}
DEV_FILES = ("*.pyc", "*.pyo", ".travis.yml", "setup.py", "setup.cfg", "manifest.in", "requirements*.txt", "tox.ini",
             "makefile", "pyproject.toml", ".editorconfig", ".pre-commit-config.yaml", "ruff.toml", ".ruff.toml",
             "pyrightconfig.json", ".pylintrc", ".flake8", ".ds_store", "thumbs.db", "desktop.ini", "*.orig", "*.bak",
             "*.swp", "*~", "* - copy.*", "*.rej", "poetry.lock", "codecov.yml", ".codecov.yml", ".project", "*.xcf",
             "publication_checklist.md", "contributing.md", "claude.md", "agents.md", "todo.md", "todo.txt")
# inside bundled third-party code only these count; its own packaging files are its business
BUNDLED_DEV = {"__pycache__", "*.pyc"}
PACKAGERS = {"setuptools", "distutils"}
DOC_FOLDERS = {"docs", "doc", "examples"}
BINARY_ENDINGS = (".so", ".dll", ".dylib", ".exe", ".pyd", ".mo", ".jar", ".apk")
BINARY_MAGIC = (b"\x7fELF", b"MZ", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe",
                b"\xca\xfe\xba\xbe")


def check(sub: Submission) -> list[dict]:
    """Issue rows for the add-on's files; adds a notice when file modes cannot be checked."""
    rows, reported = _unwanted_rows(sub)
    if ".tests-config.json" in sub.files:
        rows.append(finding("files.tests-config", sub.abs(".tests-config.json"), 0, ".tests-config.json",
                            "The Kodi repo's checker reads .tests-config.json as its own settings, so a shipped "
                            "one changes what the repo's CI checks"))
    if ".module." not in sub.folder:
        for rel in sub.files:
            name = rel.rsplit("/", 1)[-1]
            if rel in reported or "." not in name:
                continue
            if not WHITELIST.match("." + name.rsplit(".", 1)[1]):
                rows.append(finding("files.whitelist", sub.abs(rel), 0, rel,
                                    f"{rel} has a file ending the Kodi repo's checker does not whitelist"))
    if not sub.exec_known:
        sub.notices.append("File modes cannot be read on Windows, so executable files were not checked")
    elif sub.files and all(sub.files.values()) and not sub.from_tree:
        sub.notices.append("Every file reads as executable, which a drive without file modes reports, so "
                           "executable files were not checked; pass --tree to check them")
    else:
        rows += [finding("files.executable", sub.abs(rel), 0, rel,
                         f"{rel} is marked executable; Kodi add-ons ship no executables, clear the bit")
                 for rel, executable in sub.files.items() if executable]
    return rows + _binary_rows(sub) + _name_rows(sub) + _parse_rows(sub) + _nested_rows(sub) + _init_rows(sub) + \
        _text_rows(sub, reported) + _case_rows(sub, reported) + _unreached_rows(sub, reported)


def _unreached_rows(sub: Submission, reported: set[str]) -> list[dict]:
    """Own Python files nothing reaches, skipping package markers and files other rows cover."""
    rows, runs = [], reached(sub)
    for rel, tree in sub.own_code().items():
        parts = rel.split("/")
        marker = parts[-1] == "__init__.py" and not any(
            isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) for n in ast.walk(tree))
        if rel in runs or rel in reported or marker or any(p.lower() in DOC_FOLDERS for p in parts[:-1]) or \
                fnmatch.fnmatchcase(parts[-1].lower(), "example*.py"):
            continue
        rows.append(finding("files.unreached", sub.abs(rel), 0, rel,
                            f"Nothing in the add-on reaches {rel} by entry point, import or file name; unless another "
                            f"add-on loads it, it ships to users unused and can go"))
    return rows


def _text_rows(sub: Submission, reported: set[str]) -> list[dict]:
    """Text files, .po aside, with a BOM or CRLF, and XML without a declaration; a row per file."""
    rows = []
    for rel in sorted(sub.files):
        lower = rel.lower()
        if rel in reported or sub.bundled(rel) or lower.endswith(".po"):
            continue
        try:
            with open(sub.abs(rel), "rb") as f:
                data = f.read()
            data.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if b"\x00" in data:
            continue
        faults, must = [], False
        if data.startswith(codecs.BOM_UTF8):
            faults.append("starts with a byte order mark")
        if b"\r\n" in data:
            faults.append("uses Windows line endings")
            must = lower.endswith((".xml", ".txt"))
        if lower.endswith(".xml") and not data.removeprefix(codecs.BOM_UTF8).startswith(b"<?xml"):
            faults.append("does not open with an XML declaration")
            must = True
        if faults:
            listed = ", ".join(faults[:-1]) + " and " + faults[-1] if len(faults) > 1 else faults[0]
            rows.append(finding("files.text-format", sub.abs(rel), 0, rel,
                                f"{rel} {listed}; the Kodi repo asks for text files without a byte order mark and "
                                f"with Unix line endings, and XML files that open with <?xml ...?>",
                                WARNING if must else HINT))
    return rows


def _case_exempt(parts: list[str]) -> bool:
    """True when README, NOTICE or a license, or in skins, a language, git or dev folder."""
    # a skin overrides a window by its file name, case included
    return parts[-1].upper().startswith(("README", "COPYING", "NOTICE")) or parts[:2] == ["resources", "skins"] or \
        any(p.upper().startswith(("LICENSE", "LICENCE")) for p in parts) or parts[0] == "language" or \
        parts[:2] == ["resources", "language"] or any(p in GIT_NAMES or p.lower() in DEV_FOLDERS for p in parts)


def _case_rows(sub: Submission, reported: set[str]) -> list[dict]:
    """One row naming files and folders with upper-case letters, the first few listed."""
    found = []
    for rel in sorted(set(sub.files) | sub.dirs):
        parts = rel.split("/")
        folder = rel in sub.dirs
        if parts[-1] == parts[-1].lower() or rel in reported or sub.bundled(rel + "/" if folder else rel) or \
                _case_exempt(parts):
            continue
        found.append(rel + "/" if folder else rel)
    if not found:
        return []
    listed = ", ".join(found[:3]) + f" and {len(found) - 3} more" if len(found) > 3 else \
        ", ".join(found[:-1]) + " and " + found[-1] if len(found) > 1 else found[0]
    return [finding("files.lowercase", sub.abs(found[0]), 0, found[0],
                    f"Upper-case letters in {listed}; the Kodi repo asks for lower-case file and folder names, as "
                    f"a path written in another case fails on systems that tell case apart", HINT)]


def _init_rows(sub: Submission) -> list[dict]:
    """An __init__.py of the add-on's own code holding nothing but comments."""
    return [finding("files.empty-init", sub.abs(rel), 0, rel,
                    f"{rel} holds no code, and Python 3 imports the folder without it; it can go")
            for rel, tree in sub.own_code().items() if rel.rsplit("/", 1)[-1] == "__init__.py" and not tree.body]


def _dev_file(sub: Submission, rel: str) -> bool:
    """True when a file is a development file, cache or leftover that must not ship."""
    name = rel.rsplit("/", 1)[-1].lower()
    # below the root setup.py is also a normal module name
    if name == "setup.py" and "/" in rel and not _builds_package(sub, rel):
        return False
    patterns = BUNDLED_DEV if sub.bundled(rel) else DEV_FILES
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


def _builds_package(sub: Submission, rel: str) -> bool:
    """True when a Python file imports setuptools or distutils."""
    return rel in sub.trees() and any(name.split(".")[0] in PACKAGERS for name in file_names(sub, rel).bound.values())


def _unwanted_rows(sub: Submission) -> tuple[list[dict], set[str]]:
    """Git, development and documentation rows, with the files the first two kinds cover."""
    rows, reported, flagged = [], set(), []
    for rel in sorted(sub.dirs):
        if any(rel.startswith(f + "/") for f in flagged):
            continue
        name = rel.rsplit("/", 1)[-1]
        bundled = sub.bundled(rel + "/")
        if name in GIT_NAMES:
            rows.append(finding("files.git", sub.abs(rel), 0, rel + "/",
                                f"{rel}/ is a git folder; it does not belong in the add-on"))
        elif (name.lower() in DEV_FOLDERS or name.lower().endswith(".egg-info")) and \
                (not bundled or name == "__pycache__"):
            rows.append(finding("files.dev", sub.abs(rel), 0, rel + "/",
                                f"{rel}/ is a development folder; it does not belong in the add-on"))
        else:
            if name.lower() in DOC_FOLDERS and not bundled:
                rows.append(finding("files.dev-docs", sub.abs(rel), 0, rel + "/",
                                    f"{rel}/ holds documentation or examples, which users of the add-on never see"))
            continue
        flagged.append(rel)
        reported.update(f for f in sub.files if f.startswith(rel + "/"))
    for rel in sub.files:
        if rel in reported:
            continue
        name = rel.rsplit("/", 1)[-1]
        if name in GIT_NAMES:
            rows.append(finding("files.git", sub.abs(rel), 0, rel, f"{rel} is a git file; it does not belong in "
                                                                   f"the add-on"))
        elif _dev_file(sub, rel):
            rows.append(finding("files.dev", sub.abs(rel), 0, rel,
                                f"{rel} is a development file, cache or leftover; it does not belong in the add-on"))
        else:
            if fnmatch.fnmatchcase(name.lower(), "example*.py") and not sub.bundled(rel):
                rows.append(finding("files.dev-docs", sub.abs(rel), 0, rel,
                                    f"{rel} is an example script, which users of the add-on never run"))
            continue
        reported.add(rel)
    return rows, reported


def _binary_rows(sub: Submission) -> list[dict]:
    """Compiled binaries and libraries, by ending or by their first bytes."""
    rows = []
    for rel in sub.files:
        binary = rel.lower().endswith(BINARY_ENDINGS)
        if not binary:
            try:
                with open(sub.abs(rel), "rb") as f:
                    binary = f.read(4).startswith(BINARY_MAGIC)
            except OSError:
                continue
        if binary:
            rows.append(finding("files.binary", sub.abs(rel), 0, rel,
                                f"{rel} is a compiled binary; the Kodi repo takes source only"))
    return rows


def _name_rows(sub: Submission) -> list[dict]:
    """Paths that differ only by case, and names with non-ASCII characters."""
    rows = []
    groups = defaultdict(list)
    for rel in sorted(set(sub.files) | sub.dirs):
        groups[rel.casefold()].append(rel)
        name = rel.rsplit("/", 1)[-1]
        if not name.isascii():
            rows.append(finding("files.non-ascii-name", sub.abs(rel), 0, rel,
                                f"{rel} has non-ASCII characters in its name, which some systems and zip tools "
                                f"mangle"))
    for key, paths in groups.items():
        if len(paths) > 1:
            rows.append(finding("files.case-clash", sub.abs(paths[1]), 0, key,
                                f"{' and '.join(paths)} differ only by case, so one overwrites the other on "
                                f"Windows and macOS"))
    return rows


def _parse_rows(sub: Submission) -> list[dict]:
    """XML files that are not well-formed and JSON files that do not parse."""
    rows = []
    for rel in sub.files:
        lower = rel.lower()
        if lower.endswith(".xml") and rel != "addon.xml":
            try:
                StdET.parse(sub.abs(rel))
            except StdET.ParseError as e:
                rows.append(finding("files.xml-invalid", sub.abs(rel), e.position[0], rel,
                                    f"{rel} is not well-formed XML: {str(e).split(':')[0]}"))
            except OSError:
                continue
        elif lower.endswith(".json"):
            try:
                with open(sub.abs(rel), encoding="utf8") as f:
                    json.load(f)
            except json.JSONDecodeError as e:
                rows.append(finding("files.json-invalid", sub.abs(rel), e.lineno, rel,
                                    f"{rel} is not valid JSON: {e.msg}"))
            except UnicodeDecodeError:
                rows.append(finding("files.json-invalid", sub.abs(rel), 0, rel, f"{rel} is not saved as UTF-8"))
            except OSError:
                continue
    return rows


def _nested_rows(sub: Submission) -> list[dict]:
    """Folders inside the add-on that hold an addon.xml of their own."""
    folders = sorted(rel[:-len("/addon.xml")] for rel in sub.files if rel.endswith("/addon.xml"))
    outer = [f for f in folders if not any(f.startswith(o + "/") for o in folders)]
    return [finding("files.nested-addon", sub.abs(f), 0, f + "/",
                    f"{f}/ holds its own addon.xml, so it is a separate add-on; the Kodi repo takes one add-on per "
                    f"submission") for f in outer]

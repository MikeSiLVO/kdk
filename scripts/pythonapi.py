"""Write pythonapi.json: Kodi Python names, newer names and arguments, removed names, by branch."""

from __future__ import annotations

import json
import re
import subprocess
import sys

from settings import OUT, REFS, show

OUT = OUT.with_name("pythonapi.json")
BINDINGS = "xbmc/interfaces/swig"
MODULES = ("xbmc", "xbmcaddon", "xbmcdrm", "xbmcgui", "xbmcplugin", "xbmcvfs")
HEADERS = re.compile(r'%include\s+"(interfaces/legacy/\w+\.h)"')
NUMBER_HEADERS = re.compile(r'%include\s+"(input/[\w/]+\.h)"')
RENAME = re.compile(r'%rename\s*\("(\w+)"\)\s*XBMCAddon::([\w:]+)::(\w+);')
CONSTANT = re.compile(r"SWIG_CONSTANT\w*\(\s*[^,()]+,\s*(\w+)")
NUMBER = re.compile(r"(?:#define\s+|\bconst\s+int\s+)(\w+)\s*=?\s*\S")
DERIVED = re.compile(r"\bclass\s+(?:\w+\s+)*?(\w+)\s*(?:final\s*)?:(?!:)([^{;]+)\{")
BASE = re.compile(r"public\s+(?:\w+::)*(\w+)")
# type helpers the bindings include, with no Python name of their own
HELPERS = {"swighelper.h", "AddonString.h", "Dictionary.h", "Exception.h"}
CLASS = re.compile(r"(class|struct)\s+(?:\w+\s+)*?(\w+)\s*(?:final\s*)?(?::(?!:).*)?$", re.DOTALL)
ACCESS = re.compile(r"\b(public|protected|private)\s*$")
CALL = re.compile(r"(~?\w+)\s*\(")


def visible(text: str) -> str:
    """The header as the bindings read it, without inactive branches, comments and string text."""
    text = re.sub(r"/\*.*?\*/", " ", text.replace("\\\n", " "), flags=re.DOTALL)
    kept: list[str] = []
    active: list[bool] = []
    for line in re.sub(r"//[^\n]*", "", text).splitlines():
        directive = re.match(r"\s*#\s*(\w+)\s*(.*)", line)
        if not directive:
            kept += [line] if all(active) else []
            continue
        kind, test = directive.groups()
        if kind in ("ifdef", "ifndef"):
            active.append((test.strip() == "SWIG") == (kind == "ifdef"))
        elif kind == "if":
            active.append(not re.match(r"0\b", test) and not re.search(r"!\s*defined\W*SWIG\b", test))
        elif kind == "else":
            active[-1] = not active[-1]
        elif kind == "endif":
            active.pop()
    return re.sub(r'"(?:\\.|[^"\\])*"', '""', "\n".join(kept))


def closing(text: str, start: int) -> int:
    """Index of the bracket closing the one at the start."""
    pair = {"{": "}", "(": ")"}[text[start]]
    depth = 0
    for at in range(start, len(text)):
        depth += (text[at] == text[start]) - (text[at] == pair)
        if not depth:
            return at
    raise ValueError(f"unclosed {text[start]}")


def parameters(text: str) -> list[str]:
    """Parameter names of a C++ argument list, which the bindings take as keywords."""
    parts, depth = [""], 0
    for char in text:
        depth += (char in "(<{[") - (char in ")>}]")
        if char == "," and not depth:
            parts.append("")
        else:
            parts[-1] += char
    names = [re.search(r"(\w+)\s*$", part.split("=")[0]) for part in parts]
    return [name.group(1) for name in names if name and name.group(1) != "void"]


def declarations(text: str, owner: str, public: bool, api: dict[str, list[str]]) -> None:
    """Add each public function, class and method in the block to the API, with its parameters."""
    at, head = 0, ""
    while at < len(text):
        char = text[at]
        if char == "(":
            end = closing(text, at)
            head += text[at:end + 1]
            at = end
        elif char == "{":
            end = closing(text, at)
            block(head.strip(), text[at + 1:end], owner, public, api)
            at, head = end, ""
        elif char == ";":
            if public:
                declare(head.strip(), owner, api)
            head = ""
        elif char == ":" and ACCESS.search(head) and text[at + 1:at + 2] != ":" and not CLASS.search(head.strip()):
            public, head = head.split()[-1] == "public", ""
        else:
            head += char
        at += 1


def block(head: str, body: str, owner: str, public: bool, api: dict[str, list[str]]) -> None:
    """Add what a block declares: a namespace's members, a public class with its own, a function."""
    found = CLASS.search(head)
    if head.startswith(("namespace", "extern")):
        declarations(body, owner, public, api)
    elif found and public:
        name = f"{owner}.{found.group(2)}"
        api.setdefault(name, [])
        declarations(body, name, found.group(1) == "struct", api)
    elif public and "(" in head:
        declare(head, owner, api)


def declare(head: str, owner: str, api: dict[str, list[str]]) -> None:
    """Add a function's name and longest parameter list; a constructor counts as its class."""
    found = CALL.search(head)
    if not found or found.group(1).startswith("~") or found.group(1).isupper() or "operator" in head or \
            head.startswith(("SWIG_CONSTANT", "XBMCCOMMONS", "typedef", "using", "friend")):
        return
    name = found.group(1)
    dotted = owner if owner.endswith(f".{name}") else f"{owner}.{name}"
    given = parameters(head[found.end():closing(head, found.end() - 1)])
    api[dotted] = max(api.get(dotted, []), given, key=len)


def python_api(clone: str, ref: str) -> dict[str, list[str]]:
    """Parameters of every function, class and method in the ref's Kodi modules, by dotted name."""
    api: dict[str, list[str]] = {}
    for module in MODULES:
        for header in HEADERS.findall(show(clone, ref, f"{BINDINGS}/AddonModule{module.capitalize()}.i")):
            if header.rsplit("/", 1)[-1] not in HELPERS:
                declarations(visible(show(clone, ref, f"xbmc/{header}")), module, True, api)
    return api


def members(clone: str, ref: str, api: dict[str, list[str]]) -> dict[str, set[str]]:
    """Names in each Kodi module and class of the ref: the API's own, constants and inherited."""
    found: dict[str, set[str]] = {}
    bases: dict[str, list[str]] = {}
    for name in api:
        owner, _, last = name.rpartition(".")
        found.setdefault(owner, set()).add(last)
    for module in MODULES:
        bindings = show(clone, ref, f"{BINDINGS}/AddonModule{module.capitalize()}.i")
        for header in HEADERS.findall(bindings):
            if header.rsplit("/", 1)[-1] not in HELPERS:
                text = visible(show(clone, ref, f"xbmc/{header}"))
                found[module].update(CONSTANT.findall(text))
                bases.update({f"{module}.{name}": [f"{module}.{base}" for base in BASE.findall(given)]
                              for name, given in DERIVED.findall(text)})
        for header in NUMBER_HEADERS.findall(bindings):
            found[module].update(NUMBER.findall(show(clone, ref, f"xbmc/{header}")))
        for new, owner, old in RENAME.findall(bindings):
            found[owner.replace("::", ".")] ^= {new, old}
    return {owner: inherited(owner, bases, found) for owner in found.keys() | bases.keys()}


def inherited(owner: str, bases: dict[str, list[str]], found: dict[str, set[str]]) -> set[str]:
    """Names of a module or class with those of every class it inherits from."""
    return found.get(owner, set()).union(*(inherited(base, bases, found) for base in bases.get(owner, [])))


def newer(older: dict[str, list[str]], api: dict[str, list[str]]) -> tuple[list[str], dict[str, dict]]:
    """Names the older API lacks, and per name both have, its new arguments with their position."""
    names = [name for name in api if name not in older]
    arguments = {}
    for name in api.keys() & older.keys():
        known = older[name]
        # null for a renamed argument, new by keyword only
        added = {arg: place if place >= len(known) else None for place, arg in enumerate(api[name]) if arg not in known}
        if added:
            arguments[name] = added
    # methods of a new class are left out, the call that gives the class is new too
    return sorted(name for name in names if name.rsplit(".", 1)[0] not in names), arguments


def main() -> int:
    """Read each ref of the clone given and write pythonapi.json; 2 on bad arguments."""
    if len(sys.argv) != 2:
        print("usage: pythonapi.py <kodi clone>", file=sys.stderr)
        return 2
    clone = sys.argv[1]
    data: dict[str, dict] = {"source": {}, "names": {}, "arguments": {}, "removed": {}}
    older: dict[str, list[str]] = {}
    before: set[str] = set()
    known: dict[str, set[str]] = {}
    for branch, ref in REFS.items():
        sha = subprocess.run(["git", "-C", clone, "rev-parse", "--short=10", ref], capture_output=True, text=True,
                             check=True).stdout.strip()
        data["source"][branch] = f"{ref} {sha}"
        api = python_api(clone, ref)
        # the oldest branch has nothing to be newer than
        names, arguments = newer(older, api) if older else ([], {})
        held = members(clone, ref, api)
        now = {f"{owner}.{name}" for owner in held for name in held[owner]}
        constants = sorted(name for name in now - before if name.rpartition(".")[2].isupper()) if before else []
        data["names"].update(dict.fromkeys(names + constants, branch))
        data["removed"].update(dict.fromkeys(sorted(before - now), branch))
        for name, added in sorted(arguments.items()):
            data["arguments"].setdefault(name, {}).update({arg: [branch, place] for arg, place in added.items()})
        for owner in held:
            known.setdefault(owner, set()).update(held[owner])
        print(f"{branch}: {len(api)} names, {len(names)} new, {len(arguments)} with new arguments, "
              f"{len(constants)} new constants, {len(before - now)} removed")
        older, before = api, now
    data["known"] = {owner: sorted(names) for owner, names in sorted(known.items()) if names}
    OUT.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Write the add-on checker's settings.json: advanced setting paths and GUI ids per Kodi branch."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REFS = {"matrix": "19.5-Matrix", "nexus": "20.5-Nexus", "omega": "21.3-Omega", "piers": "upstream/Piers",
        "q": "upstream/master"}
OUT = Path(__file__).resolve().parent.parent / "src" / "kdk" / "addoncheck" / "data" / "settings.json"

CHAIN = re.compile(r'(?:(\w+)\s*=\s*)?(\w+)((?:\s*->\s*FirstChild(?:Element)?\(\s*"[\w.-]+"\s*\))+)')
GET = re.compile(r'XMLUtils::Get\w+\(\s*(\w+)\s*,\s*"([\w.-]+)"')
HEADER = re.compile(r"^[\w:<>&*\s]*?\b(\w+)\(\s*(?:const\s+)?TiXmlElement\s*\*\s*(\w+)[^;{]*$", re.MULTILINE)
GUI_ID = re.compile(r'<setting\s+id="([\w.-]+)"')


def show(clone: str, ref: str, path: str) -> str:
    """Show one file's text at the ref."""
    return subprocess.run(["git", "-C", clone, "show", f"{ref}:{path}"], capture_output=True, text=True,
                          check=True).stdout


def advanced_paths(source: str) -> list[str]:
    """Every section/name path AdvancedSettings.cpp reads, helpers' names under their callers."""
    helpers: dict[str, set[str]] = {}
    inside: list[tuple[int, int, str]] = []
    headers = list(HEADER.finditer(source))
    for i, header in enumerate(headers):
        end = headers[i + 1].start() if i + 1 < len(headers) else len(source)
        names = {m.group(2) for m in GET.finditer(source[header.end():end]) if m.group(1) == header.group(2)}
        if names:
            helpers[header.group(1)] = names
            inside.append((header.end(), end, header.group(2)))
    calls = re.compile(r"\b(" + "|".join(helpers) + r")\(\s*(\w+)") if helpers else None
    events = sorted([(m.start(), "chain", m) for m in CHAIN.finditer(source)] +
                    [(m.start(), "get", m) for m in GET.finditer(source)] +
                    ([(m.start(), "call", m) for m in calls.finditer(source)] if calls else []),
                    key=lambda e: e[0])
    known: dict[str, str] = {"pRootElement": ""}
    found: set[str] = set()
    for at, kind, match in events:
        # a helper's own reads land under each caller's section instead
        if kind == "get" and any(start <= at < end and match.group(1) == param for start, end, param in inside):
            continue
        if kind == "chain":
            target, base, chain = match.groups()
            if base not in known:
                continue
            path = known[base]
            for name in re.findall(r'"([\w.-]+)"', chain):
                path = f"{path}/{name}" if path else name
                found.add(path)
            if target:
                known[target] = path
        elif kind == "get" and match.group(1) in known:
            base = known[match.group(1)]
            found.add(f"{base}/{match.group(2)}" if base else match.group(2))
        elif kind == "call" and match.group(2) in known:
            base = known[match.group(2)]
            found |= {f"{base}/{name}" if base else name for name in helpers[match.group(1)]}
    return sorted(found)


def main() -> int:
    """Read each ref of the clone given and write settings.json; 2 on bad arguments."""
    if len(sys.argv) != 2:
        print("usage: settings.py <kodi clone>", file=sys.stderr)
        return 2
    clone = sys.argv[1]
    data: dict[str, dict] = {"source": {}, "advanced": {}, "gui": {}}
    for branch, ref in REFS.items():
        sha = subprocess.run(["git", "-C", clone, "rev-parse", "--short=10", ref], capture_output=True, text=True,
                             check=True).stdout.strip()
        data["source"][branch] = f"{ref} {sha}"
        data["advanced"][branch] = advanced_paths(show(clone, ref, "xbmc/settings/AdvancedSettings.cpp"))
        data["gui"][branch] = sorted(set(GUI_ID.findall(show(clone, ref, "system/settings/settings.xml"))))
        print(f"{branch}: {len(data['advanced'][branch])} advanced paths, {len(data['gui'][branch])} GUI ids")
    OUT.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Checks of each translation against resource.language.en_gb, and of en_gb against addon.xml."""

from __future__ import annotations

import itertools
import re
import string
from collections import Counter
from typing import NamedTuple, cast

from ..libs.polib.polib import pofile
from .rules import HINT, WARNING, finding
from .submission import Submission

BASE = "resources/language"
SOURCE_FOLDER = "resource.language.en_gb"

# en_gb entries Weblate fills from addon.xml, by the metadata element each one mirrors
METADATA_CONTEXTS = {"Addon Summary": "summary", "Addon Description": "description",
                     "Addon Disclaimer": "disclaimer"}

FORMAT_TOKEN = re.compile(r"%(?:\([^)]*\))?[-#0 +]*\d*(?:\.\d+)?[sdifr]|\{[^{}]*\}")
# a % spec as Python's % operator reads it: key, width, precision, conversion ("" when cut off)
PERCENT_SPEC = re.compile(r"%(?:\(((?:[^()]|\([^()]*\))*)\))?[-#0 +]*(\*|\d+)?(?:\.(\*|\d*))?[hlL]?(.?)",
                          re.DOTALL)
PERCENT_CONVERSIONS = frozenset("diouxXeEfFgGcrsa%")
MARKUP_KINDS = ("B", "I", "UPPERCASE", "LOWERCASE", "CAPITALIZE", "LIGHT", "COLOR")
MARKUP_TOKEN = re.compile(r"\[/?(?:B|I|UPPERCASE|LOWERCASE|CAPITALIZE|LIGHT|COLOR)(?: [^\]]*)?\]|\[CR\]|\n",
                          re.IGNORECASE)


# how code formats a string where it reads it: str.format(), % with a tuple, % with a dict
FORMAT, PERCENT, PERCENT_MAP = "format", "percent", "percent-map"


class Entry(NamedTuple):
    """One strings.po entry with a string id: its msgid, msgstr and line."""

    msgid: str
    msgstr: str
    line: int


class Formatting(NamedTuple):
    """Formatting code applies where it reads a string: kind, positional count, named values."""

    kind: str
    count: int
    names: frozenset[str]


class Read(NamedTuple):
    """One place Python code reads a string: file, line, and how it formats the text there."""

    rel: str
    line: int
    formatting: Formatting | None


def read(path: str) -> tuple[dict[str, Entry], dict[str, Entry]] | None:
    """Entries by string id and other msgctxt, the first of each kept; None when it won't parse."""
    try:
        po = pofile(path, encoding="utf-8")
    except Exception:
        return None
    by_id: dict[str, Entry] = {}
    other: dict[str, Entry] = {}
    for entry in po:
        if entry.obsolete or not entry.msgctxt:
            continue
        found = re.fullmatch(r"#(\d+)", entry.msgctxt)
        table, key = (by_id, found.group(1)) if found else (other, entry.msgctxt)
        table.setdefault(key, Entry(entry.msgid, entry.msgstr, entry.linenum))
    return by_id, other


def source_path(sub: Submission) -> str | None:
    """Path of the en_gb strings.po, its folder matched in any case; None when there is none."""
    return next((rel for rel in sorted(sub.files) if rel.rpartition("/")[0].casefold() == f"{BASE}/{SOURCE_FOLDER}"
                 and rel.endswith("/strings.po")), None)


def check(sub: Submission) -> list[dict]:
    """Issue rows for translations against en_gb, its msgstr text, and en_gb against addon.xml."""
    source_rel = source_path(sub)
    source = read(sub.abs(source_rel)) if source_rel else None
    if not source_rel or source is None:
        return []
    by_id, other = source
    rows = _source_rows(sub, source_rel, by_id, other)
    # imported here: strings imports this module
    from .strings import uses

    read_ids, computed = uses(sub)
    reads: dict[str, list[Read]] = {}
    for use in read_ids:
        if use.rel.endswith(".py"):
            reads.setdefault(str(use.string_id), []).append(Read(use.rel, use.line, use.formatting))
    for rel in sorted(sub.files):
        folder = rel.rpartition("/")[0]
        if rel == source_rel or not rel.endswith("/strings.po") or folder.rpartition("/")[0] != BASE \
                or not folder.rpartition("/")[2].startswith("resource.language."):
            continue
        translation = read(sub.abs(rel))
        if translation is not None:
            rows += _translation_rows(sub, rel, translation[0], by_id, reads, computed)
    return rows


def _source_rows(sub: Submission, rel: str, by_id: dict[str, Entry], other: dict[str, Entry]) -> list[dict]:
    """The en_gb msgstr text Kodi never shows, and metadata entries that differ from addon.xml."""
    rows = []
    for string_id, entry in by_id.items():
        if entry.msgstr and entry.msgstr != entry.msgid:
            rows.append(finding("lang.en-gb-msgstr", sub.abs(rel), entry.line, string_id,
                                f"String {string_id} has a msgstr that differs from its msgid; Kodi shows the "
                                f"msgid for English, so the msgstr text never appears"))
    meta = sub.metadata
    for context, tag in METADATA_CONTEXTS.items():
        entry = other.get(context)
        if entry is None or meta is None:
            continue
        texts = [(node.text or "") for node in meta.findall(tag) if node.get("lang") in (None, "en_GB")]
        if texts and " ".join(texts[0].split()) != " ".join(entry.msgid.split()):
            rows.append(finding("lang.metadata-mismatch", sub.abs(rel), entry.line, context,
                                f"\"{context}\" differs from the English <{tag}> in addon.xml, so translators "
                                f"work from other text than users read"))
    return rows


def _translation_rows(sub: Submission, rel: str, entries: dict[str, Entry], source: dict[str, Entry],
                      reads: dict[str, list[Read]], computed: bool) -> list[dict]:
    """Ids en_gb lacks, outdated translations, and placeholders or markup that break or differ."""
    rows = []
    for string_id, entry in entries.items():
        english = source.get(string_id)
        if english is None:
            rows.append(finding("lang.orphan-id", sub.abs(rel), entry.line, string_id,
                                f"String {string_id} is not in en_gb, so Kodi never asks for it"))
            continue
        if not entry.msgstr:
            continue
        if entry.msgid != english.msgid:
            rows.append(finding("lang.outdated", sub.abs(rel), entry.line, string_id,
                                f"String {string_id} translates an older English text; Kodi shows the English "
                                f"string until the translation is updated"))
        else:
            rows += _placeholder_rows(sub, rel, string_id, entry, reads.get(string_id, []), computed)
    return rows


def _format_tokens(text: str) -> list[str]:
    """The % and {} placeholders in the text, in order; %%, doubled braces and "10 %" left out."""
    text = re.sub(r"(?<=\d) ?%(?= )", "", text.replace("%%", "").replace("{{", "").replace("}}", ""))
    return FORMAT_TOKEN.findall(text)


def _markup(text: str) -> Counter:
    """Kodi label tags and line breaks in the text, color values left out."""
    return Counter(re.sub(r"(?i)^\[COLOR .*\]$", "[COLOR]", tag).upper() for tag in MARKUP_TOKEN.findall(text))


def _unbalanced(tags: Counter) -> bool:
    """True when a label tag opens more or fewer times than it closes."""
    return any(tags[f"[{kind}]"] != tags[f"[/{kind}]"] for kind in MARKUP_KINDS)


def _breaks(tags: Counter) -> int:
    """How many line breaks the tags hold."""
    return tags["[CR]"] + tags["\n"]


def _placeholder_rows(sub: Submission, rel: str, string_id: str, entry: Entry, known: list[Read],
                      computed: bool) -> list[dict]:
    """Placeholders a formatting call trips on or unlike the msgid's, and markup that differs."""
    rows = []
    if known and all(r.formatting for r in known):
        rows += _call_rows(sub, rel, string_id, entry, known)
    elif known or computed:
        rows += _unlike_rows(sub, rel, string_id, entry)
    english_tags, tags = _markup(entry.msgid), _markup(entry.msgstr)
    if "\\n" in entry.msgstr and "\\n" not in entry.msgid:
        rows.append(finding("lang.placeholders", sub.abs(rel), entry.line, string_id,
                            f"String {string_id} writes \\n as text where the English has a line break, so users "
                            f"see the backslash", WARNING))
    elif _unbalanced(tags) and not _unbalanced(english_tags):
        rows.append(finding("lang.placeholders", sub.abs(rel), entry.line, string_id,
                            f"String {string_id} leaves a label tag open or closes one it never opened, so "
                            f"formatting runs into the rest of the label", WARNING))
    elif _breaks(tags) > _breaks(english_tags):
        rows.append(finding("lang.placeholders", sub.abs(rel), entry.line, string_id,
                            f"String {string_id} adds line breaks the English does not have, which can push the "
                            f"label past its space", WARNING))
    elif tags != english_tags:
        rows.append(finding("lang.placeholders", sub.abs(rel), entry.line, string_id,
                            f"String {string_id} has other label tags or line breaks than the English", HINT))
    return rows


def _unlike_rows(sub: Submission, rel: str, string_id: str, entry: Entry) -> list[dict]:
    """A row for placeholders unlike the msgid's, for a string formatted out of sight."""
    source, target = _format_tokens(entry.msgid), _format_tokens(entry.msgstr)
    positional = [t for t in source if t.startswith("%") and not t.startswith("%(")]
    translated = [t for t in target if t.startswith("%") and not t.startswith("%(")]
    if Counter(source) == Counter(target) and positional == translated:
        return []
    has = f"placeholders {' '.join(target)}" if target else "no placeholders"
    english = " ".join(source) if source else "none"
    return [finding("lang.placeholders", sub.abs(rel), entry.line, string_id,
                    f"String {string_id} has {has} where the English has {english}, so the add-on's "
                    f"formatting call fails")]


def _call_rows(sub: Submission, rel: str, string_id: str, entry: Entry, known: list[Read]) -> list[dict]:
    """A row for the first formatting call the translation makes raise, else for values it drops."""
    for read_at in known:
        fault = _call_fault(entry.msgstr, read_at)
        if fault:
            return [finding("lang.placeholders", sub.abs(rel), entry.line, string_id,
                            f"String {string_id} {fault}, so that call raises an error for users of this "
                            f"language")]
    if any(cast("Formatting", r.formatting).kind == FORMAT for r in known):
        dropped = sorted(_format_fields(entry.msgid) - _format_fields(entry.msgstr))
        if dropped:
            return [finding("lang.placeholders", sub.abs(rel), entry.line, string_id,
                            f"String {string_id} leaves out the English's {' '.join(dropped)}, so users of "
                            f"this language do not see that value", WARNING)]
    return []


def _format_roots(text: str) -> list[str] | None:
    """Field names str.format() reads in the text, cut at . or [; None when it rejects the text."""
    try:
        return [re.split(r"[.\[]", field, maxsplit=1)[0] for _, field, _, _ in string.Formatter().parse(text)
                if field is not None]
    except ValueError:
        return None


def _format_fields(text: str) -> set[str]:
    """The str.format() fields in the text, {} numbered by place, as {0}, {1} or {name}."""
    auto = itertools.count()
    return {"{%s}" % (root or next(auto)) for root in _format_roots(text) or []}


def _call_fault(text: str, read_at: Read) -> str | None:
    """What makes formatting the text raise at that read, worded to follow the id; else None."""
    formatting = cast("Formatting", read_at.formatting)
    where = f"in {read_at.rel} line {read_at.line}"
    if formatting.kind == FORMAT:
        return _format_fault(text, formatting, f"the .format() call {where}")
    return _percent_fault(text, formatting, f"the % formatting {where}")


def _percent_fault(text: str, formatting: Formatting, call: str) -> str | None:
    """What makes % formatting raise on the text with that tuple or dict; None when it formats."""
    unnamed, named, late = 0, set(), False
    for spec in PERCENT_SPEC.finditer(text):
        key, width, precision, conversion = spec.groups()
        if conversion not in PERCENT_CONVERSIONS:
            return f"has a % sign not written as %%, which {call} rejects"
        if conversion == "%":
            continue
        if key is None:
            unnamed += 1 + (width == "*") + (precision == "*")
            late = late or bool(named)
        else:
            named.add(key)
    if formatting.kind == PERCENT_MAP:
        missing = sorted(named - formatting.names)
        if missing:
            return f"uses %({missing[0]})s, which {call} does not pass"
        return f"has % placeholders without a name, which {call} cannot fill" if late or unnamed > 1 else None
    if named:
        return f"has named % placeholders where {call} passes a tuple"
    if unnamed != formatting.count:
        return f"has {unnamed} % placeholders where {call} passes {formatting.count} values"
    return None


def _format_fault(text: str, formatting: Formatting, call: str) -> str | None:
    """What makes str.format() raise on the text with those values; None when it formats."""
    roots = _format_roots(text)
    if roots is None:
        return f"has a lone {{ or }}, which {call} rejects"
    auto, numbered = [r for r in roots if not r], [int(r) for r in roots if r.isdigit()]
    if auto and numbered:
        return f"mixes {{}} with numbered placeholders, which {call} rejects"
    needed = len(auto) if auto else max(numbered, default=-1) + 1
    if needed > formatting.count:
        return f"needs {needed} values where {call} passes {formatting.count}"
    missing = sorted({r for r in roots if r and not r.isdigit()} - formatting.names)
    return f"uses {{{missing[0]}}}, which {call} does not pass" if missing else None

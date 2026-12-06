"""Checks of each translation against resource.language.en_gb, and of en_gb against addon.xml."""

from __future__ import annotations

import itertools
import re
import string
from collections import Counter
from typing import NamedTuple, cast

from ..libs.polib.polib import pofile
from .rules import ERROR, HINT, WARNING, finding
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
# conversions that take every value the English's conversion may get: any, int or char, int, float
PERCENT_TAKES = {**dict.fromkeys("sra", frozenset("sra")), "c": frozenset("srac"),
                 **dict.fromkeys("diuoxX*", frozenset("diouxXeEfFgGcrsa*")),
                 **dict.fromkeys("eEfFgG", frozenset("sradiueEfFgG"))}
RAISES = "so that call raises an error for users of this language"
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
            rows += _markup_rows(sub, rel, string_id, entry)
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
    """A row for placeholders a formatting call trips on, or for a value the translation drops."""
    found = None
    if known and all(r.formatting for r in known):
        found = _call_fault(entry, known)
    elif known or computed:
        found = _unlike_fault(entry.msgid, entry.msgstr)
    if found is None:
        return []
    message, severity = found
    return [finding("lang.placeholders", sub.abs(rel), entry.line, string_id, f"String {string_id} {message}",
                    severity)]


def _markup_rows(sub: Submission, rel: str, string_id: str, entry: Entry) -> list[dict]:
    """A row for label tags or line breaks that differ from the msgid's."""
    english_tags, tags = _markup(entry.msgid), _markup(entry.msgstr)
    if "\\n" in entry.msgstr and "\\n" not in entry.msgid:
        message, severity = "writes \\n as text where the English has a line break, so users see the backslash", \
            WARNING
    elif _unbalanced(tags) and not _unbalanced(english_tags):
        message, severity = "leaves a label tag open or closes one it never opened, so formatting runs into " \
                            "the rest of the label", WARNING
    elif _breaks(tags) > _breaks(english_tags):
        message, severity = "adds line breaks the English does not have, which can push the label past its " \
                            "space", WARNING
    elif tags != english_tags:
        message, severity = "has other label tags or line breaks than the English", HINT
    else:
        return []
    return [finding("lang.placeholders", sub.abs(rel), entry.line, string_id, f"String {string_id} {message}",
                    severity)]


def _call_fault(entry: Entry, known: list[Read]) -> tuple[str, str] | None:
    """What makes a call raise, first found, else a value the text drops, each with its severity."""
    for read_at in known:
        formatting = cast("Formatting", read_at.formatting)
        where = f"in {read_at.rel} line {read_at.line}"
        if formatting.kind == FORMAT:
            fault = _format_fault(entry.msgstr, formatting, f"the .format() call {where}")
        else:
            fault = _percent_fault(_percent_specs(entry.msgstr), formatting, f"the % formatting {where}")
        if fault:
            return f"{fault}, {RAISES}", ERROR
    if any(cast("Formatting", r.formatting).kind == FORMAT for r in known):
        return _dropped(entry.msgid, entry.msgstr)
    return None


def _unlike_fault(english: str, text: str) -> tuple[str, str] | None:
    """What makes a call fitting the English raise, else a value the text drops, with severity."""
    call = "a call fitting the English"
    english_specs, english_roots = _percent_specs(_idiom_free(english)), _format_roots(english)
    if not english_specs and not english_roots:
        tokens = _format_tokens(text)
        return (f"has placeholders {' '.join(tokens)} where the English has none, so the add-on's formatting "
                f"call fails", ERROR) if tokens else None
    if english_specs:
        specs = _percent_specs(_idiom_free(text))
        keys = frozenset(k for k, _ in english_specs if k is not None)
        fits = Formatting(PERCENT_MAP, 0, keys) if keys else Formatting(PERCENT, len(english_specs), frozenset())
        fault = _percent_fault(specs, fits, call) or _conversion_fault(english_specs, specs or [])
        if fault:
            return f"{fault}, {RAISES}", ERROR
    demand = _format_demand(english_roots) if english_roots else None
    if demand:
        fault = _format_fault(text, Formatting(FORMAT, demand[0], frozenset(demand[1])), call)
        return (f"{fault}, {RAISES}", ERROR) if fault else _dropped(english, text)
    return None


def _dropped(english: str, text: str) -> tuple[str, str] | None:
    """A warning for str.format() fields of the English the text leaves out, or None."""
    dropped = sorted(_format_fields(english) - _format_fields(text))
    if not dropped:
        return None
    return f"leaves out the English's {' '.join(dropped)}, so users of this language do not see that value", WARNING


def _idiom_free(text: str) -> str:
    """The text without a % right after a number and before a space, as in "10 % davon"."""
    return re.sub(r"(?<=\d) ?%(?= )", "", text)


def _plural(count: int, noun: str) -> str:
    """The count with the noun, given an s unless the count is one."""
    return f"{count} {noun}{'' if count == 1 else 's'}"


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


def _percent_specs(text: str) -> list[tuple[str | None, str]] | None:
    """Key and conversion per value Python's % takes, * as "*"; None if it rejects the text."""
    specs: list[tuple[str | None, str]] = []
    for spec in PERCENT_SPEC.finditer(text):
        key, width, precision, conversion = spec.groups()
        if conversion not in PERCENT_CONVERSIONS:
            return None
        if conversion != "%":
            specs += [(None, "*")] * ((width == "*") + (precision == "*")) + [(key, conversion)]
    return specs


def _percent_fault(specs: list[tuple[str | None, str]] | None, formatting: Formatting, call: str) -> str | None:
    """What makes % formatting raise on these placeholders with that tuple or dict; else None."""
    if specs is None:
        return f"has a % sign not written as %%, which {call} rejects"
    unnamed = sum(1 for key, _ in specs if key is None)
    named = {key for key, _ in specs if key is not None}
    if formatting.kind == PERCENT_MAP:
        missing = sorted(named - formatting.names)
        if missing:
            return f"uses %({missing[0]})s, which {call} does not pass"
        first = next((i for i, (key, _) in enumerate(specs) if key is not None), len(specs))
        late = any(key is None for key, _ in specs[first:])
        return f"has % placeholders without a name, which {call} cannot fill" if late or unnamed > 1 else None
    if named:
        return f"has named % placeholders where {call} passes a tuple"
    if unnamed != formatting.count:
        return f"has {_plural(unnamed, '% placeholder')} where {call} passes {_plural(formatting.count, 'value')}"
    return None


def _conversion_fault(english: list[tuple[str | None, str]], specs: list[tuple[str | None, str]]) -> str | None:
    """A conversion that rejects a value the English's conversion there may get; else None."""
    pairs = list(zip([c for key, c in english if key is None], [c for key, c in specs if key is None]))
    pairs += [(e, t) for e_key, e in english if e_key is not None for t_key, t in specs if t_key == e_key]
    for english_conversion, conversion in pairs:
        if conversion not in PERCENT_TAKES[english_conversion]:
            return f"formats the value the English writes as %{english_conversion} with %{conversion}, which " \
                   f"rejects it"
    return None


def _format_demand(roots: list[str]) -> tuple[int, set[str]] | None:
    """Positional values and names str.format() needs; None when {} mixes with numbers."""
    auto, numbered = [r for r in roots if not r], [int(r) for r in roots if r.isdigit()]
    if auto and numbered:
        return None
    return len(auto) if auto else max(numbered, default=-1) + 1, {r for r in roots if r and not r.isdigit()}


def _format_fault(text: str, formatting: Formatting, call: str) -> str | None:
    """What makes str.format() raise on the text with those values; None when it formats."""
    roots = _format_roots(text)
    if roots is None:
        return f"has a lone {{ or }}, which {call} rejects"
    demand = _format_demand(roots)
    if demand is None:
        return f"mixes {{}} with numbered placeholders, which {call} rejects"
    needed, names = demand
    if needed > formatting.count:
        return f"needs {_plural(needed, 'value')} where {call} passes {formatting.count}"
    missing = sorted(names - formatting.names)
    return f"uses {{{missing[0]}}}, which {call} does not pass" if missing else None

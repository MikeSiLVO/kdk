"""The checks of translations against en_gb in the add-on checker (kdk-only)."""

import unittest

from addons import PO_HEADER, AddonCase, clean_files

EN_GB = "resources/language/resource.language.en_gb/strings.po"
DE_DE = "resources/language/resource.language.de_de/strings.po"


def entry(string_id: int, msgid: str, msgstr: str = "") -> str:
    """One strings.po entry."""
    return f'msgctxt "#{string_id}"\nmsgid "{msgid}"\nmsgstr "{msgstr}"\n\n'


class TestTranslations(AddonCase):
    """A translation against en_gb."""

    def rules_for(self, english: str, german: str, prefix: str = "lang.") -> list[str]:
        """Rule ids for an add-on with the en_gb and de_de entries given."""
        files = {**clean_files(), EN_GB: PO_HEADER + english, DE_DE: PO_HEADER + german}
        return self.rules(files, prefix)

    def test_orphan_id(self):
        """A translated id en_gb lacks is a hint."""
        self.assertEqual(self.rules_for(entry(32000, "Hello"), entry(32000, "Hello", "Hallo") +
                                        entry(32001, "Bye", "Tschuess")), ["lang.orphan-id"])

    def test_outdated_skips_the_placeholder_check(self):
        """A translation of an older English text warns once, without placeholder rows."""
        self.assertEqual(self.rules_for(entry(32000, "Hello %s"), entry(32000, "Hello", "Hallo")),
                         ["lang.outdated"])

    def test_format_placeholders(self):
        """In a string code reads, a missing %s, swapped tokens and a broken brace are errors."""
        reader = {"resources/lib/main.py": "import xbmcaddon\nx = xbmcaddon.Addon().getLocalizedString(32000)\n"}
        for english, german in (("Play %s", "Abspielen"), ("%s of %d", "%d von %s"), ("Testing {0}", "Test {0")):
            rows = self.rows({**clean_files(), **reader, EN_GB: PO_HEADER + entry(32000, english),
                              DE_DE: PO_HEADER + entry(32000, english, german)}, "lang.placeholders")
            self.assertEqual([r["severity"] for r in rows], ["error"], english)

    def test_formatting_calls(self):
        """Where every read formats the string, only a translation that makes a call raise errs."""
        def rows(code: str, english: str, german: str) -> list:
            reader = {"resources/lib/main.py": "import xbmcaddon\n_ = xbmcaddon.Addon().getLocalizedString\n" + code}
            return [(r["severity"], r["message"]) for r in self.rows(
                {**clean_files(), **reader, EN_GB: PO_HEADER + entry(32000, english),
                 DE_DE: PO_HEADER + entry(32000, english, german)}, "lang.placeholders")]

        fine = (("x = _(32000).format(a, b)\n", "pvr updated", "{} Sender, {} Sendungen"),
                ("x = _(32000).format(a, b)\n", "{} of {}", "{1} von {0}"),
                ("x = _(32000).format(n=1)\n", "{n} left", "noch {n}"),
                ("x = _(32000) % (a, b)\n", "%s of %d", "%s von %d"),
                ("x = _(32000) % (a, b)\n", "%x of %s", "%x von %s"),
                ("x = _(32000) % (a, b)\n", "%.*f", "%.*f"),
                ("x = _(32000) % {'n': 1}\n", "%(n)s left", "noch %(n)s, 10 %% davon"))
        for code, english, german in fine:
            self.assertEqual(rows(code, english, german), [], german)
        raising = (("x = _(32000).format(a)\n", "{}", "{} {}", "needs 2 values where the .format() call in "
                    "resources/lib/main.py line 3 passes 1"),
                   ("x = _(32000).format(a)\n", "{}", "{0} {}", "mixes {} with numbered placeholders"),
                   ("x = _(32000).format(a)\n", "{}", "{x}", "uses {x}, which the .format() call"),
                   ("x = _(32000).format(a)\n", "{}", "{0", "has a lone { or }"),
                   ("x = _(32000) % (a,)\n", "%s", "%s %s", "has 2 % placeholders where the % formatting"),
                   ("x = _(32000) % (a, b)\n", "%x %s", "%x", "has 1 % placeholder where the % formatting"),
                   ("x = _(32000) % (a,)\n", "%s", "%s, 10 % davon", "has 2 % placeholders"),
                   ("x = _(32000) % (a,)\n", "%s", "%s, 100%", "has a % sign not written as %%"),
                   ("x = _(32000) % (a,)\n", "%s", "%(a)s", "has named % placeholders"),
                   ("x = _(32000) % {'n': 1}\n", "%(n)s", "%(n)s %s", "has % placeholders without a name"),
                   ("x = _(32000) % {'n': 1}\n", "%(n)s", "%(m)s", "uses %(m)s, which the % formatting"))
        for code, english, german, fault in raising:
            found = rows(code, english, german)
            self.assertEqual([s for s, _ in found], ["error"], german)
            self.assertIn(fault, found[0][1])
            self.assertIn("raises an error for users of this language", found[0][1])
        dropped = rows("x = _(32000).format(a)\n", "{} minutes", "Minuten")
        self.assertEqual([s for s, _ in dropped], ["warning"])
        self.assertIn("leaves out the English's {0}", dropped[0][1])

    def test_unseen_formatting_keeps_the_comparison(self):
        """A read formatted out of sight, beside a counted one, still compares with the English."""
        reader = {"resources/lib/main.py": "import xbmcaddon\n_ = xbmcaddon.Addon().getLocalizedString\n"
                                           "x = _(32000).format(a)\ny = _(32000)\n"}
        rows = self.rows({**clean_files(), **reader, EN_GB: PO_HEADER + entry(32000, "{} left"),
                          DE_DE: PO_HEADER + entry(32000, "{} left", "noch {} von {}")}, "lang.placeholders")
        self.assertEqual([r["severity"] for r in rows], ["error"])

    def test_unseen_formatting_compares_what_raises(self):
        """Out of sight, a translation errs only where a call fitting the English would raise."""
        reader = {"resources/lib/main.py": "import xbmcaddon\nx = xbmcaddon.Addon().getLocalizedString(32000)\n"}

        def found(english: str, german: str) -> list:
            return [(r["severity"], r["message"]) for r in self.rows(
                {**clean_files(), **reader, EN_GB: PO_HEADER + entry(32000, english),
                 DE_DE: PO_HEADER + entry(32000, english, german)}, "lang.placeholders")]

        for english, german in (("Retrying in %d seconds", "Reintentando en %s segundos"),
                                ("Retrying in %d seconds", "Retrying in % d seconds"),
                                ("%f MB", "%d MB"), ("%c", "%s"), ("%x", "%e"), ("%(n)d", "%(n)s"),
                                ("{0} of {1}", "{1} von {0}")):
            self.assertEqual(found(english, german), [], german)
        for english, german, fault in (("%f MB", "%x MB", "formats the value the English writes as %f with %x"),
                                       ("%s", "%d", "formats the value the English writes as %s with %d"),
                                       ("%c", "%d", "as %c with %d"), ("%(n)s", "%(n)d", "as %s with %d"),
                                       ("%s", "%s %s", "has 2 % placeholders where a call fitting the English "
                                                       "passes 1 value"),
                                       ("%(n)s", "%(m)s", "uses %(m)s"), ("{}", "{} {}", "needs 2 values"),
                                       ("{n}", "{m}", "uses {m}"), ("Done", "Fertig: %s", "where the English has none")):
            rows = found(english, german)
            self.assertEqual([s for s, _ in rows], ["error"], german)
            self.assertIn(fault, rows[0][1])
        self.assertEqual([s for s, _ in found("{0} of {1}", "{0}")], ["warning"])

    def test_computed_ids_leave_counted_reads_alone(self):
        """A computed id still compares unread strings, but not one whose reads all format."""
        reader = {"resources/lib/main.py": "import xbmcaddon\n_ = xbmcaddon.Addon().getLocalizedString\n"
                                           "x = _(32000).format(a, b)\ny = _(n)\n"}
        english = entry(32000, "pvr updated") + entry(32001, "Play %s")
        german = entry(32000, "pvr updated", "{} Sender, {} Sendungen") + entry(32001, "Play %s", "Abspielen")
        rows = self.rows({**clean_files(), **reader, EN_GB: PO_HEADER + english, DE_DE: PO_HEADER + german},
                         "lang.placeholders")
        self.assertEqual([r["subject"] for r in rows], ["32001"])

    def test_settings_text_is_never_formatted(self):
        """A string only settings.xml reads is not compared, and "10 % davon" is no placeholder."""
        rows = self.rows({**clean_files(), EN_GB: PO_HEADER + entry(32000, "Play %s"),
                          DE_DE: PO_HEADER + entry(32000, "Play %s", "Abspielen")}, "lang.placeholders")
        self.assertEqual(rows, [])
        reader = {"resources/lib/main.py": "import xbmcaddon\nx = xbmcaddon.Addon().getLocalizedString(32000)\n"}
        rows = self.rows({**clean_files(), **reader, EN_GB: PO_HEADER + entry(32000, "at least 10% of it"),
                          DE_DE: PO_HEADER + entry(32000, "at least 10% of it", "mindestens 10 % davon")},
                         "lang.placeholders")
        self.assertEqual(rows, [])

    def test_markup(self):
        """An unclosed tag or a literal \\n warns; a dropped balanced pair hints; %% is ignored."""
        cases = (("[B]Hi[/B]", "[B]Hallo", "warning"), ("[B]Hi[/B]", "Hallo", "hint"),
                 ("A\\nB", "A\\\\nB", "warning"))
        for english, german, severity in cases:
            rows = self.rows({**clean_files(), EN_GB: PO_HEADER + entry(32000, english),
                              DE_DE: PO_HEADER + entry(32000, english, german)}, "lang.")
            self.assertEqual([(r["rule"], r["severity"]) for r in rows], [("lang.placeholders", severity)], german)
        self.assertEqual(self.rules_for(entry(32000, "100%% done") + entry(32001, "Hi"),
                                        entry(32000, "100%% done", "100%% fertig") + entry(32001, "Hi")), [])


class TestSource(AddonCase):
    """The en_gb file on its own and against addon.xml."""

    def test_en_gb_msgstr(self):
        """An en_gb msgstr unlike its msgid is an error."""
        files = {**clean_files(), EN_GB: PO_HEADER + entry(32000, "Hello", "Hi there")}
        self.assertEqual([(r["rule"], r["severity"]) for r in self.rows(files, "lang.en-gb")],
                         [("lang.en-gb-msgstr", "error")])

    def test_metadata_mismatch(self):
        """An Addon Summary entry unlike addon.xml's summary is a hint; the same text is not."""
        old = 'msgctxt "Addon Summary"\nmsgid "Shows another thing"\nmsgstr ""\n\n'
        files = {**clean_files(), EN_GB: PO_HEADER + old + entry(32000, "Hello")}
        self.assertEqual(self.rules(files, "lang.metadata"), ["lang.metadata-mismatch"])
        same = 'msgctxt "Addon Summary"\nmsgid "Shows  a thing"\nmsgstr ""\n\n'
        files = {**clean_files(), EN_GB: PO_HEADER + same + entry(32000, "Hello")}
        self.assertEqual(self.rules(files, "lang.metadata"), [])


if __name__ == "__main__":
    unittest.main()

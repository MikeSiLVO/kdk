"""Rule ids of the add-on checks, each with its severity and what it reports; ids never change."""

from __future__ import annotations

ERROR = "error"
WARNING = "warning"
HINT = "hint"

# the part of an id before the dot, and the report category its rows appear in
PREFIXES = {
    "addon": "addon.xml",
    "deps": "Dependencies",
    "files": "Files",
    "lang": "Languages",
    "strings": "Strings",
    "license": "License",
    "art": "Artwork",
    "py": "Python",
    "api": "Kodi API",
    "plugin": "Plugin",
    "kdk": "kdk",
}

# severity a row takes unless its rule splits by case, then what the rule reports
RULES = {
    "addon.missing": (ERROR, "No addon.xml at the root of the add-on folder."),
    "addon.parse": (ERROR, "An addon.xml that is not well-formed XML."),
    "addon.version-format": (ERROR, "A version missing or in a form the Kodi repo refuses."),
    "addon.version-style": (WARNING, "A version that is not major.minor.revision, with an optional + or ~ suffix."),
    "addon.version-not-higher": (ERROR, "A version not above the one this branch or an older branch already holds."),
    "addon.version-above-newer": (ERROR, "A version at or above the one a newer branch holds; a warning when no core "
                                         "import changed its oldest accepted version between them."),
    "addon.id-folder": (ERROR, "An add-on id that differs from its folder name."),
    "addon.id-format": (WARNING, "A new add-on id with uppercase or unusual characters, or without the prefix "
                                 "its extension point uses."),
    "addon.schema": (ERROR, "addon.xml content the Kodi repo's schemas refuse."),
    "addon.extension-point": (ERROR, "An extension point the Kodi repo does not know."),
    "addon.no-metadata": (ERROR, "No xbmc.addon.metadata extension."),
    "addon.entrypoint-missing": (ERROR, "An extension or context menu item whose library file does not exist."),
    "addon.service-start": (ERROR, "A start attribute on xbmc.service, which the Kodi repo's schema refuses."),
    "addon.lang-en-gb": (ERROR, "Translated metadata with no en_GB variant; a warning for a single variant in "
                                "another language."),
    "addon.lang-format": (WARNING, "A metadata lang value with no country code, such as de, where Kodi's has one."),
    "addon.language-code": (WARNING, "A <language> code with a country, such as en_GB, where the language alone "
                                     "covers every country."),
    "addon.news-missing": (WARNING, "No <news>, so users browsing the repo see no changes."),
    "addon.news-multiple": (WARNING, "Several <news> for one language, of which Kodi shows only the first."),
    "addon.changelog-file": (HINT, "A changelog.txt beside <news>, which Kodi never shows."),
    "addon.empty-element": (WARNING, "An empty <email>, <forum> or <language>."),
    "addon.forum-url": (WARNING, "A forum.kodi.tv link that is not a thread."),
    "addon.placeholder": (ERROR, "Placeholder text left in a link or address; a warning in other text."),
    "addon.name-kodi": (HINT, "An add-on name with Kodi or XBMC in it."),
    "deps.python-below-3": (ERROR, "An xbmc.python import below 3.0.0."),
    "deps.abi-below-min": (ERROR, "A core import below the oldest version the branch accepts."),
    "deps.abi-above-branch": (ERROR, "A core import above what the branch's first release ships."),
    "deps.not-advised": (HINT, "A core import below the version the Kodi repo advises for the branch."),
    "deps.no-version": (ERROR, "A core import without a version; a warning for other imports."),
    "deps.unavailable": (ERROR, "An import the branch's repository does not hold."),
    "deps.version-unavailable": (ERROR, "An import above every version the branch's repository holds."),
    "deps.extension-import": (ERROR, "An extension point without the import it requires."),
    "deps.undeclared-resource": (WARNING, "A resource:// path to an add-on that addon.xml does not import; a hint "
                                          "where the add-on checks for it."),
    "deps.unneeded-core": (HINT, "An xbmc.addon import, or xbmc.gui without any window XML."),
    "deps.simplejson": (WARNING, "A script.module.simplejson import, where the json module does the job."),
    "deps.module-no-consumer": (WARNING, "A module no add-on in the Kodi repo imports."),
    "files.git": (ERROR, "Git files or folders in the add-on."),
    "files.dev": (ERROR, "Development files, caches or leftovers in the add-on."),
    "files.dev-docs": (WARNING, "A documentation or examples folder, or example scripts."),
    "files.tests-config": (ERROR, "A .tests-config.json, which reconfigures the Kodi repo's checker run."),
    "files.whitelist": (WARNING, "A file ending the Kodi repo's checker does not whitelist."),
    "files.executable": (ERROR, "A file marked executable."),
    "files.binary": (WARNING, "A compiled binary or library."),
    "files.case-clash": (ERROR, "Two paths that differ only by case."),
    "files.non-ascii-name": (HINT, "A file or folder name with non-ASCII characters."),
    "files.xml-invalid": (ERROR, "An XML file that is not well-formed."),
    "files.json-invalid": (ERROR, "A JSON file that does not parse."),
    "files.nested-addon": (ERROR, "A folder inside the add-on holding its own addon.xml."),
    "files.empty-init": (HINT, "An __init__.py of the add-on's own that holds no code."),
    "files.unreached": (WARNING, "A Python file of the add-on's own that no entry point, import or file name reaches."),
    "files.text-format": (WARNING, "An XML file without a declaration, or XML or .txt with Windows line endings; a "
                                   "hint for a byte order mark or Windows line endings in other text files."),
    "files.lowercase": (HINT, "File or folder names with upper-case letters; one row names the first few."),
    "lang.layout": (ERROR, "A language folder without resource.language. in its name."),
    "lang.base-folder": (ERROR, "Language files outside resources/language, where Kodi never reads them."),
    "lang.strings-xml": (ERROR, "A strings.xml, which Kodi no longer reads."),
    "lang.code-invalid": (ERROR, "A language folder whose code is not a language code."),
    "lang.code-unknown": (ERROR, "A language folder no Kodi language add-on is named after."),
    "lang.folder-case": (ERROR, "A language folder name with uppercase letters."),
    "lang.no-en-gb": (ERROR, "Translations without a resource.language.en_gb folder."),
    "lang.no-po": (HINT, "Settings or string ids without any strings.po."),
    "lang.po-encoding": (ERROR, "A strings.po not saved as UTF-8."),
    "lang.po-header": (ERROR, "A strings.po that is empty or lacks the msgid \"\" / msgstr \"\" header."),
    "lang.po-bom": (ERROR, "A strings.po starting with a byte order mark."),
    "lang.po-parse": (ERROR, "A strings.po the Kodi repo's checker cannot parse."),
    "lang.po-crlf": (HINT, "A strings.po with Windows line endings."),
    "lang.po-broken-string": (ERROR, "A string that never closes, has text after its quote, or that Kodi misreads."),
    "lang.msgctxt": (ERROR, "An entry Kodi skips: a msgctxt not of the form #<number>, or two in one entry."),
    "lang.duplicate-id": (WARNING, "A string id defined twice in one strings.po."),
    "lang.orphan-id": (HINT, "A translated string id en_gb does not define."),
    "lang.outdated": (WARNING, "A translation of an older English text, which Kodi replaces with the English."),
    "lang.placeholders": (ERROR, "A translation whose placeholders make the add-on's formatting call raise, or "
                                 "leave out a .format() value the English shows."),
    "lang.markup": (WARNING, "A translation whose label tags or line breaks differ from the English's, such as a "
                             "tag left open or \\n written as text."),
    "lang.en-gb-msgstr": (ERROR, "An en_gb msgstr that differs from its msgid, which Kodi never shows."),
    "lang.metadata-mismatch": (HINT, "An en_gb Addon Summary, Description or Disclaimer unlike addon.xml's text."),
    "strings.missing-id": (ERROR, "A string id the add-on reads that its en_gb strings.po does not define."),
    "strings.core-lookup": (WARNING, "An own string id read where Kodi looks only in its own and the skin's "
                                     "strings."),
    "strings.range": (HINT, "A string id outside the add-on ranges, or a skin-range id in the add-on's windows."),
    "strings.unused": (HINT, "An en_gb string id the add-on never reads."),
    "strings.hardcoded-ui": (WARNING, "Text shown to users written in code or settings.xml instead of strings.po."),
    "license.file-missing": (ERROR, "No license file in the add-on's root."),
    "license.tag-missing": (WARNING, "No <license> in addon.xml."),
    "license.spdx": (ERROR, "A <license> that is not a valid SPDX expression."),
    "license.spdx-deprecated": (WARNING, "A deprecated SPDX license id."),
    "license.mismatch": (ERROR, "A root license file whose license <license> does not name; a warning for one in "
                                "a subfolder."),
    "license.placeholder": (ERROR, "The GNU notice's placeholders left unfilled."),
    "art.unreadable": (ERROR, "An image that cannot be read."),
    "art.undeclared": (ERROR, "An icon.png or fanart.jpg not declared in <assets>."),
    "art.missing": (ERROR, "An <assets> image that does not exist."),
    "art.empty-tag": (WARNING, "An empty image tag in <assets>."),
    "art.type": (ERROR, "An <assets> image in a format its type does not allow."),
    "art.transparency": (ERROR, "An icon, screenshot or banner with transparency, or a clearlogo without."),
    "art.size": (ERROR, "An <assets> image whose dimensions its type does not allow."),
    "art.file-size": (ERROR, "A fanart or screenshot over its file size limit."),
    "art.no-icon": (WARNING, "No icon; a hint on a module add-on."),
    "art.no-fanart": (WARNING, "No fanart."),
    "art.screenshot-unlisted": (HINT, "A screenshot image <assets> does not list."),
    "py.syntax": (ERROR, "A Python file that is not UTF-8 or does not parse on the branch's oldest Python; on "
                         "Kodi 22 (Piers) and Kodi 23 (Q), a hint for 3.10 to 3.13 syntax."),
    "py.entrypoint-complex": (WARNING, "An entry point with 15 or more logical lines."),
    "py.annotations-floor": (ERROR, "An annotation evaluated at import using list[...] or X | Y, or a union in "
                                    "isinstance; on Kodi 22 (Piers) and Kodi 23 (Q), list[...] passes and X | Y "
                                    "is a hint."),
    "py.stdlib-floor": (WARNING, "A standard library name newer than Python 3.8, unguarded; on Kodi 22 "
                                 "(Piers) and Kodi 23 (Q), 3.9 names pass, 3.10 to 3.13 hint, newer ones are errors."),
    "py.translatepath": (ERROR, "xbmc.translatePath, removed in Kodi 20 (Nexus) and newer; a warning on "
                                "Kodi 19 (Matrix), where it is deprecated."),
    "py.removed-api": (ERROR, "A Kodi Python name or argument removed, which raises at run time."),
    "py.deprecated-logged": (WARNING, "A Kodi Python name that logs a deprecation warning on every call."),
    "py.deprecated-doc": (HINT, "A Kodi Python name deprecated in Kodi's documentation."),
    "py.waitforabort-zero": (ERROR, "waitForAbort with a timeout of 0 or less, which waits until Kodi exits."),
    "py.result-discarded": (WARNING, "A bare Kodi call whose value is unused; getCondVisibility only when its "
                                     "condition is not fixed text."),
    "py.sleep-loop": (WARNING, "Sleeps in a loop that block past 3 s without seeing Kodi's abort; a hint for a "
                               "shorter loop or one long sleep."),
    "py.abort-ignored": (WARNING, "A waitForAbort result an unbounded while loop drops without checking abort."),
    "py.print": (WARNING, "A print() call; a hint where it runs only outside Kodi."),
    "py.sys-path": (WARNING, "A change to sys.path."),
    "py.addon-own-id": (HINT, "xbmcaddon.Addon() given the add-on's own id."),
    "py.absolute-path": (WARNING, "A path written for one machine."),
    "py.kodi-files": (ERROR, "Kodi's databases opened, or Kodi's or another add-on's files changed; reads outside "
                             "addon_data warn, and an advancedsettings.xml read of a setting no API offers is a "
                             "hint. A yes/no dialog or setting deciding the call lowers Kodi's files and reads a "
                             "step; an untraced database name is a hint."),
    "py.other-addon-settings": (ERROR, "A setting of another add-on changed."),
    "py.requests-timeout": (HINT, "A web request without a timeout."),
    "py.strptime": (HINT, "datetime.strptime, which can raise TypeError after its first use in Kodi."),
    "py.vendored-module": (HINT, "Bundled code the Kodi repo ships as a module add-on."),
    "py.plaintext-key": (WARNING, "A key, secret, token or password written in plain text."),
    "py.geo-spoof": (ERROR, "An X-Forwarded-For header the add-on sets."),
    "py.analytics": (ERROR, "An analytics endpoint in the add-on's code or a library it bundles."),
    "py.special-path": (WARNING, "A special:// path given to one of Python's own file calls without translatePath."),
    "py.eval": (WARNING, "A call to eval() or exec(); an error when a plugin URL parameter reaches it, a hint when "
                         "only the add-on's own text does."),
    "py.platform-module": (WARNING, "An unguarded import of a module some systems lack, such as fcntl, grp or "
                                    "msvcrt, when <platform> includes them."),
    "api.inputstreamaddon": (WARNING, "The inputstreamaddon property, which logs a deprecation on every play."),
    "api.notification-builtin": (HINT, "A Notification builtin where Dialog().notification() does the job."),
    "api.jsonrpc-schema": (ERROR, "A literal JSON-RPC call to a method or property the branch does not have."),
    "api.kodi-floor": (ERROR, "A Kodi Python name or argument newer than the branch, used without a version check."),
    "api.unknown-name": (ERROR, "A Kodi Python name no version since Kodi 19 (Matrix) has, used without a version "
                                "check."),
    "api.builtin-prefix": (ERROR, "A builtin written with an XBMC. prefix, which Kodi 19 (Matrix) and later do not "
                                  "run."),
    "api.install-addon": (WARNING, "An InstallAddon builtin, which installs another add-on."),
    "api.log-info": (HINT, "xbmc.log at LOGINFO where the Kodi repo asks for LOGDEBUG; one row per add-on."),
    "plugin.view-mode": (ERROR, "Container.SetViewMode or SetSortMethod in a plugin, even behind a setting."),
    "plugin.player-play": (WARNING, "xbmc.Player().play() in a plugin."),
    "plugin.listitem-offscreen": (HINT, "A ListItem a plugin builds without offscreen=True; one row for all of "
                                        "them."),
    "plugin.reuse-invoker-off": (HINT, "A plugin's reuselanguageinvoker set to false; a warning for a spelling of "
                                       "true Kodi reads as off."),
    "kdk.check-failed": (ERROR, "A check that crashed, so its results are missing."),
}

# the level kodi-addon-checker reports a rule at as the repo's CI runs it; a problem fails the PR
ADDON_CHECKER = {
    "addon.missing": "problem",
    "addon.parse": "problem",
    "addon.version-format": "problem",
    "addon.version-not-higher": "problem",
    "addon.version-above-newer": "problem",
    "addon.id-folder": "problem",
    "addon.schema": "problem",
    "addon.extension-point": "problem",
    "addon.no-metadata": "problem",
    "addon.entrypoint-missing": "problem",
    "addon.service-start": "problem",
    "deps.python-below-3": "problem",
    "deps.abi-below-min": "problem",
    "deps.not-advised": "warning",
    "deps.no-version": "warning",
    "deps.unavailable": "problem",
    "deps.version-unavailable": "problem",
    "deps.extension-import": "problem",
    "deps.module-no-consumer": "warning",
    "files.git": "warning",
    "files.dev": "warning",
    "files.whitelist": "warning",
    "files.executable": "problem",
    "files.binary": "warning",
    "files.xml-invalid": "problem",
    "files.json-invalid": "problem",
    "lang.layout": "problem",
    "lang.strings-xml": "problem",
    "lang.code-invalid": "problem",
    "lang.no-en-gb": "problem",
    "lang.no-po": "warning",
    "lang.po-encoding": "problem",
    "lang.po-header": "problem",
    "lang.po-bom": "problem",
    "lang.po-parse": "problem",
    "lang.po-crlf": "warning",
    "license.file-missing": "problem",
    "art.unreadable": "problem",
    "art.undeclared": "problem",
    "art.missing": "problem",
    "art.empty-tag": "warning",
    "art.type": "problem",
    "art.transparency": "problem",
    "art.size": "problem",
    "art.file-size": "problem",
    "py.syntax": "problem",
    "py.entrypoint-complex": "warning",
}


def finding(rule, file, line, subject, message, severity=None):
    """Issue row for the rule at the file and line, in the rule's severity unless one is given."""
    return {"message": message, "file": file, "line": line or 0, "severity": severity or RULES[rule][0],
            "rule": rule, "subject": subject or ""}

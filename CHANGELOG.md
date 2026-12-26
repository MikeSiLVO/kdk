# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [3.6.0] - 2026-12-26

### Added

- `repo.import-missing` and `repo.import-too-new` (warnings, block a Kodi repo submission): a skin import the Kodi repo of the release checked does not hold, or holds only in an older version. The add-on lists come from mirrors.kodi.tv; `--index <folder>` or `repo_index` uses saved ones, and `repo_import_check: false` turns the check off. CI, `--json`, `--github`, `--quiet` and `--isolated` runs check imports only with `--index` or `repo_index`.
- `images.double-slash` (error): an image path with a doubled slash, which a repo install cannot find once `media/` is packed.
- Includes a call loads from a resource add-on, such as `<include file="resource://resource.skin.kit/includes/Kit.xml">Frame</include>`, are read when the add-on is installed beside the skin or in the Kodi folders set. `xml.missing-include-file` covers `resource://` where Kodi loads nothing from it.
- A missing include file that Font.xml calls, and a Font.xml that does not parse, are reported.
- `kdk addon validate` gains `api.kodi-floor` (error), a Kodi Python name or argument newer than the branch used without a version check; `py.other-addon-settings` (error), a changed setting of another add-on; and `deps.undeclared-resource` (warning), a `resource://` path to an add-on that addon.xml does not import.

### Changed

- The names Skin Shortcuts and script.skinvariables write are taken from the skin's shortcuts files. A name they will not write is an error, also in a copy that never ran in Kodi.
- `none` as an image is `images.not-empty`, and `sortby="none"` is a warning that says why it works.
- Every window folder under a script add-on's `resources/skins/` is checked, and names only the active skin can define are left out.
- `py.kodi-files`: a setting counts as the user's choice only when they can see it and it is on/off or a list of options.

### Fixed

- Fonts and includes from the files Font.xml calls with `<include file>` are read, and no longer reported as undefined.
- An include only the default folder's Font.xml calls is no longer reported as unused for a folder that uses that Font.xml.
- Image paths made of `$VAR` values that never show together are no longer reported.
- The add-on check counts abort checks and yes/no dialogs made in the add-on's own functions, and no longer reports regex patterns as absolute paths.

## [3.5.0] - 2026-12-19

### Added

- Hints: a third severity for findings that break nothing in Kodi but may be a mistake. `xml.redundant`, an empty `<visible>` (`xml.empty-condition`) and `fonts.obsolete-unicode` are hints. The terminal summary and saved report count them apart, `--severity hint` lists them, the GUI has a Hints toggle that starts off, and hints never fail a run.
- Kodi 23 (Q) as a release in development, for skins and `kdk addon validate`; releases are named by number and codename.
- Image paths a texture builds from `$VAR` values are checked, nested variables included, at the value or texture that writes the file name.
- `includes.skinshortcuts-version` (error): the Skin Shortcuts version the skin's Kodi release installs cannot serve its shortcuts files or import.
- `repo.gui-below-release` (warning, blocks a Kodi repo submission): an `xbmc.gui` import below the release's version.
- `kdk addon validate` gains checks for view modes, playback and list items in plugins, eval and exec, XBMC. builtins, InstallAddon, analytics endpoints, unreached Python files, polling sleeps, special:// paths given to file calls, text file BOMs and line endings, language codes and upper-case file names.

### Changed

- A fractional font size is a warning.
- `includes.unused` names a use that does not count, such as one in the template of the Skin Shortcuts version not in use.
- The finding for a tag an include already sets says to put the override above the include.
- An en_gb msgstr unlike its msgid is an error in the add-on check.

### Fixed

- Include names given anywhere in a Skin Shortcuts template, such as a preset value or `$INCLUDE[...]`, count as used.
- An image file name that an action of the same item picks is not reported as untranslated.
- `$LOCALIZE` and `$NUMBER` image paths, and the default folder's Includes.xml in any letter case, are no longer reported.
- The add-on check no longer reports strings read from another add-on, Kodi string ids, web routes or stray `<year>` tags.

## [3.4.0] - 2026-11-21

### Added

- `kdk addon validate`: checks a Python add-on the way xbmc/repo-scripts reviews it (addon.xml, dependencies, files, language folders and strings, licenses, artwork, Python syntax, common review findings and Kodi API use). Its `--json` runs compare with `kdk compare`, and `kdk addon rules` lists its rules. `"partial": true` in the JSON marks a run that skipped checks, for a broken add-on or one without addon.xml.
- `kdk textures pack` packs a folder of images into a `Textures.xbt`, and `kdk textures unpack` writes one back out as images; the GUI offers both on its start screen and under its Tools button. A CLI-only install needs the `kdk[textures]` extra.
- The GUI is redesigned: a start screen with recent skins and drop-to-open, a Kodi release picker per skin, with a warning when that release will not load addon.xml's xbmc.gui import, a progress card with Cancel, a detail pane, grouping and filters.
- The GUI, and `kdk validate` in a terminal, say when a newer kdk is out. `update_check: false` in the user config or `KDK_NO_UPDATE_CHECK=1` turns it off; CI, `--json`, `--github`, `--quiet` and `--isolated` runs never check.
- `includes.cycle` (error): an include that reaches itself through its calls, which Kodi expands without end, so a window using it never finishes loading.
- `xml.theme-only-color` (warning): a color name only a theme's colors file defines, which the default theme shows transparent.
- `repo.language-case` (warning, blocks a Kodi repo submission): a language folder whose name is not all lowercase, which Weblate reads as a second copy.
- `xml.unknown-info` also covers `String.IsEqual`, `Contains`, `StartsWith` and `EndsWith` with other than two arguments, such as `String.Contains(Container.FolderPath,sources://,Left)`, which Kodi always reads as false.
- `xml.literal-tag` also covers `$NUMBER[]` and `$LOCALIZE[]` in a tag Kodi reads as written, and `xml.invalid-value` covers `$NUMBER[]` in a number attribute such as an animation's `time`.
- `xml.constant-not-substituted` covers a constant in a `min` or `max` attribute beside size text, such as `<width max="W">auto</width>`, where Kodi substitutes only the text.
- Conditions in `<autoscroll>`, a `<visible>` tag's `allowhiddenfocus` and a variable's `<value condition>` are checked, including undefined `$EXP` names.
- `xml.invalid-value` covers `sortby`, `sortorder` and `browse` on `<content>`.
- `includes.undefined` and `xml.undefined-constant` cover an include or constant name with spaces or line breaks around it, which Kodi looks up as written.
- `xml.empty-condition` covers an include call written with an empty condition, which Kodi never splices.
- `xml.missing-include-file` covers an include file whose root is not `<includes>`, which Kodi loads nothing from.
- `fonts.not-loaded` covers a `<fontset>` without an id, which Kodi never loads, and `fonts.uses-not-loaded` a use of a font only such a fontset defines.
- `labels.broken-string` covers a string sharing an entry with the one above it (no empty line between them), and a `strings.po` whose first entry is a string, which Kodi refuses whole.
- `labels.undefined` covers an English string with an empty msgid, which Kodi stores nothing for.
- `repo.no-en-gb` covers a skin whose strings sit only in `resources/language`, which Kodi does not read for a skin.
- `files.line-endings` and `files.bom` check every shipped text file, not only `.xml`, `.po`, `.txt`, `.py` and `.md`, and find Windows line endings anywhere in a file.

### Changed

- A font file the skin lacks is `fonts.missing-file` as a warning when the skin imports a `resource.font` add-on that may supply it.
- A duplicated font reports only the copy Kodi drops, naming the one it keeps.
- A row lands on the first line of a tag that spans lines, where a `kdk-ignore` comment above it applies.
- An enum attribute row names the attribute, such as `tween`, not its tag.
- A fault on an include line is reported once at the include, unless its value came from a call's param.
- Progress shows each file, window and font as it is checked.

### Fixed

- `kdk validate` no longer hangs on an include file with long runs of comments, or on a file that opens with many comments, and URL checks no longer slow down on very long URLs.
- Two include files naming each other, a processing instruction in a control, a `<res>` without a folder, and a label of a non-ASCII digit no longer stop the run.
- `$PARAM` names with dots, nested param defaults and include names built from params resolve, so their includes and variables are no longer undefined or unused.
- A comment-only include or variable counts as defined, and fonts only the shortcuts files use count as used.
- Includes.xml, include files and Font.xml come from the default xml folder when the skin's other folder lacks them.
- SendClick and Control.Message ids are checked in the window they name.
- `<enable>`, `<hitrect>`, multiimage `flipx`, `flipy` and `infill`, a label-style `<info>` with a prefix and postfix, `special://skin` font files and images written as URLs are no longer reported.
- Only a file directly in the xml folder counts as a custom window.
- A runtime-generated file the skin does not ship, such as a gitignored `script-skinshortcuts-includes.xml`, is no longer checked for line endings.

## [3.3.1] - 2026-11-07

### Changed

- kdk and KodiDevKit now release together under one version number, so there is no kdk 3.3.0.

### Fixed

- The label of a list that script.skinvariables fills with `info=get_encoded_string`, such as `$INFO[Container(4001).ListItemAbsolute(0).Label]`, counts as URL-encoded and is no longer reported as `xml.plugin-unencoded` or `xml.xsp-unencoded`. The list's `<content>` can be the encoder's path or a `$VAR` holding it.
- `xml.plugin-unencoded` checks every value in a plugin URL query, not only those before the first space, such as `$INFO[ListItem.Album]` in `?q=$INFO[ListItem.Artist] $INFO[ListItem.Album]`.

## [3.2.0] - 2026-10-22

### Added

- `xml.unknown-info-argument` (error): a `String.*` or `Integer.*` argument naming an info Kodi does not have, such as `String.IsEmpty(ListItem.Lable)`, which is always true.
- `xml.unknown-infolabel` (error): an `$INFO[]` in label text naming an info Kodi does not have, which shows nothing, or only its prefix.
- `xml.unknown-infolabel` also covers actions, static `<content>` items, the info argument of `$MAP[]` and the name in `<info>`.
- `xml.invalid-color` also covers color tag text such as `<textcolor>`, not only attributes.
- `labels.broken-string` (error): a `strings.po` string Kodi shows empty, cut short, or in English instead of the translation, because a line does not close or has text or spaces after its quote.
- `files.po-unclosed` (error): a `strings.po` string that does not close where Kodi never reads it, such as the header. Weblate cannot load the file.
- `files.po-trailing-text` (warning): text after a closing quote in `strings.po`, such as an unescaped `"`. msgfmt rejects it; Kodi and Weblate still read it.
- `xml.xsp-unencoded` (error): a runtime value in an `xsp=` smart playlist filter that is not URL-encoded, such as `%22$INFO[ListItem.Title]%22` or `%5B$ESCINFO[ListItem.Genre]%5D`. A value holding `&` or `|` empties the list, and `+` turns into a space.
- `xml.xsp-untraced` (warning): a runtime value in an `xsp=` filter that comes from outside the skin, which needs URL encoding unless whatever sets it already encodes it.
- `xml.plugin-unencoded` (error): a runtime value in a `plugin://` URL query that is not URL-encoded, such as `?query=$INFO[ListItem.Title]`. A value holding `&` reaches the add-on cut short, and `+` turns into a space; `$ESCINFO` adds quotes the add-on receives.
- `xml.plugin-untraced` (warning): a runtime value in a plugin URL query that comes from outside the skin.
- `xml.plugin-typed-text` and `xml.xsp-typed-text` (warnings): an edit control's typed text, `$INFO[Control.GetLabel(id).Index(1)]`, in a plugin URL query or an `xsp=` filter. No skin label can URL-encode it, so a typed `&` cuts the value.
- `repo.asset-transparency` (warning): an icon, screenshot or banner with transparent pixels, or a clearlogo without any. The add-on checker fails a repo PR on it, and only finds transparency in a PNG it reads as RGBA.
- `repo.no-screenshot`, `repo.too-many-screenshots` and `repo.asset-location` (warnings): a skin with no screenshot or more than 10 in `<assets>`, or with its icon or fanart outside the `resources` folder. Kodi repo reviewers refuse a skin on them.
- `kdk rules --json` gives each rule `blocking_warning`: `true` for a rule kdk reports as a warning that still blocks a Kodi repo submission, from the add-on checker or its reviewers.

### Changed

- `kdk rules --json` gives each rule an `addon_checker` level: `problem` when Kodi's add-on checker fails a repo PR on it, `warning`, or `null`.
- `repo.file-type` says the add-on checker only warns about a file ending outside its whitelist.
- An invalid attribute names the control that ignores it, such as `invalid attribute for <width>: min, which <control type=image> ignores`.
- Image paths in `images.wrong-path` and the case mismatch messages are written the way the skin writes them, without `media/`.
- A fault inside an include counts the windows it reaches, `(include 'X', in 2 windows)`, instead of calls.
- A repeated read-once tag where an include's copy is never read, or an own copy repeats the include's value, is `xml.include-duplicate-tag` (warning). `xml.duplicate-tag` keeps the errors.
- `xml.invalid-tag` follows the tags each control type reads: `<onfocus>` and `<onunfocus>` only on buttons and lists, `<pulseonselect>` only on buttons, no `<align>` or `<aligny>` on an image, and a list's `<defaultcontrol>` is accepted.
- `kdk-ignore` mutes warnings only. An error, or a warning that blocks a Kodi repo submission, stays listed and counted.
- The saved text report spells out `ERROR` and `WARNING` with `line N`, lists muted findings under the `kdk-ignore` comment that mutes them, and counts them beside the file name.

### Fixed

- An empty action from an include names the `$PARAM` in its text, not one in its condition, and an action whose condition is always false is not reported.
- The controls Kodi adds to `DialogContextMenu.xml` (1001 up) and `DialogGameControllers.xml` (100-799) are no longer undefined ids.
- `<texturesliderbardisabled>` and `<textureslidernibdisabled>` are valid on a sliderex; `<textureslidernibdisabled>` on a scrollbar is reported.
- `<monofont>` counts as a use of its font, and an undefined one is reported.
- An unused font is reported at its first definition, not its last.
- Two identical faults inside one include call are both reported, not just the first.
- An xsp value read from a static list item's property is traced through that item.

## [3.1.0] - 2026-10-18

### Changed

- A folded `kdk compare` row lists each file's line in `lines`, in the order of `files`.
- A strings.po or XML parse finding names its fault in `subject`, and `kdk compare` keeps different faults apart.
- A case mismatch on a `special://skin/` image path is an error, `images.unbundled-case-mismatch`, since Kodi loads that image from disk, where case matters.
- A `special://skin/media/` image path is an error, `images.special-skin-media`: the Kodi repo packs `media/` into `Textures.xbt`, so a repo install has no file there.
- `ids.use-name` is a warning: a Kodi window referred to by number works, and the message says its name is preferred.

### Fixed

- Images are checked in every tag Kodi reads as a texture, such as `<texturefocus>`, `<midtexture>` and `<texturesliderbar>`, not only in `<texture>`, `<icon>`, `<thumb>` and `<bordertexture>`.
- A known info label as a color, such as `colordiffuse="Skin.String(name)"`, is not reported as invalid.
- A slider `<action>`, a spincontrol `<subtype>` and the `align` and `aligny` attributes of `<aspectratio>` are accepted in any case.

## [3.0.1] - 2026-10-18

### Fixed

- The Linux and macOS binaries use the bundled Kodi data and run the Kodi Repo check.
- Bundled Kodi data that fails to load is listed in the notices.

## [3.0.0] - 2026-10-18

### Added

- `--release` checks against a chosen Kodi release and reports a skin that release will not load.
- `--isolated` ignores the user config and the skin's `.kdk.json`.
- `--exit-zero` exits 0 for any finished run.
- The summary names the Kodi release checked and anything that weakened the run, such as a `kodi_path` without Kodi's data in it.
- `--json` carries `format_version`, `kdk_version`, `kodi_release`, `info_source`, `notices` and a `muted` count, with paths relative to the skin.
- Every finding carries a stable `rule` id and a `subject`, the name it is about. `kdk rules` lists the ids with what each reports.
- `kdk compare` lists the findings a head run adds, mutes or fixes against a base, each side a skin folder or a saved run.
- A Kodi source checkout as `kodi_path` gives the info names its sources define, in place of the bundled list.
- A `kdk-ignore` comment takes a reason after `;`. Muted findings stay in `--json` and the saved report, marked with the comment's line and reason, and the summary counts them apart.
- A Kodi Repo check of `addon.xml`, artwork and language files against the Kodi repo's add-on checker rules, as warnings labeled "Kodi repo".
- File Integrity reports files Kodi repo review rejects, file names that clash on case-insensitive systems, 16-bit PNGs, and a BOM in any text file.
- New checks report:
  - Faults in `<map>` definitions and `$MAP[]` references.
  - Conditions Kodi cannot parse, and info names it does not know.
  - `$VAR` and `$INFO` in tags Kodi reads as written.
  - Constants that are undefined, or used where Kodi does not substitute them.
  - Includes, variables, expressions and constants Kodi drops as later duplicates, and includes with a `<param>` but no `<definition>`.
  - `<include file>` references Kodi cannot open or that lie outside the skin folder, and a Font.xml or Includes.xml named in the wrong case.
  - Undefined ids in every action and navigation tag, checked against the window that uses them.
  - Window names Kodi does not know, custom windows it refuses to load or whose id is outside 1100-1199, and window files the release never loads.
  - A `defaultcontrol` that can never take focus.
  - Read-once tags Kodi drops, and tags that repeat what the control's `<default>` sets.
  - A control nested in a control that is not a group, and a control type not written in lowercase.
  - Bool attributes whose spelling Kodi misreads, unknown viewtypes, and label blocks missing their closing `]`.
  - Undefined label ids in `viewtype`, `fallback`, `idloc` and any `$LOCALIZE`, and skin strings outside 31000-31999 on Kodi 22.
- Images are checked against Textures.xbt and theme bundles. An image found only in the bundle, and a bundle shipped beside its source images, are reported.

### Changed

- `kdk-ignore-file` needs the checks it covers and a reason. Without either it mutes nothing and is reported as a warning, as is a check name that does not exist.
- A run kdk cannot finish exits 2 instead of 1, and under `--json` prints an error object.
- A file that fails to parse is reported instead of skipped. One broken only by faults Kodi's parser tolerates is checked, with the fault still reported.
- An include or expression fault is reported once, at its definition, instead of at every call.
- An unused include is reported on the line that names it.
- A font file whose name does not end in .ttf, one with no extension included, is reported as never loaded, and Fonts.xml is no longer read.
- Label text that is an info Kodi knows, such as `Player.Title`, is reported as a missing `$INFO[]` wrapper.
- BOM and line ending findings say the Kodi repo's review rejects them, and leave the file name to the file field.
- `allowoverlay`, `<system>` in `<coordinates>`, and `borderpercent` are reported as tags Kodi does not read.
- Names only Kodi 23 adds are reported as unknown under Piers.

### Removed

- `skin_path` from `--json`.

### Fixed

- `--github` prints an absolute path for a skin outside the workspace instead of a run of `..`.
- No longer flagged: `selected` and `usealttexture` on both toggle controls, `focusedcolor` on spincontrol, `background`, `flip` and `infill` on every texture, `textwidth` on labels, grouplist auto width, group `enable` and `allowhiddenfocus` conditions, and a grouplist inside a grouplist.
- Counted as used: a variable named in a SetProperty value, `$VAR` and `$MAP` in any shortcuts file, and an include reached through a `$PARAM`-only name.
- Include params from the shortcuts files and `$PARAM` values forwarded from an outer include call are filled in, and a `$PARAM` font name is checked as each call fills it.
- Include files in subfolders and the generated shortcuts include file are loaded.
- An include whose condition is always false is skipped.
- A tag is called redundant only when every conditional default agrees, and windows that call no include are compared with their defaults too.
- Font duplicates are counted from the first unconditional copy.
- An add-on id of any type prefix is not reported as untranslated text.
- A nested add-on is reported once and its files left out.
- `noop` and `-` are reported as values Kodi does not read as empty, instead of as missing files.
- A skin that imports xbmc.python is checked as a skin.
- Entities declared in a DTD are never expanded.
- Issues come out in the same order on every run.
- A `special://skin/` image path is looked up from the skin folder and a bare one in `media/`, and a wrong path names where Kodi looks for it.
- The GUI lists findings with no line, such as 16-bit PNGs and file-level Kodi repo warnings.
- The GUI can validate again after a run finishes.
- A strings.po syntax error says what is wrong with the line, such as a msgstr that follows no msgid.
- Definitions in a file that a window's include call names count for every check.

## [2.0.0] - 2026-08-03

### Added

- `kdk issues` reads the last run's findings without validating again.
- `kdk-ignore` comments mute findings for a whole file or a single line.
- `--github` prints findings as GitHub Actions annotations, so a red run shows them inline instead of only in the log.
- `--strict` exits non-zero on warnings as well as errors.
- `--severity`, `--category`, `--list` and `-q` narrow or shorten the output.
- `kodi_release` setting to override the detected Kodi release.

### Changed

- `validate` prints the findings themselves, grouped by file. On a terminal it offers a category picker; redirected, it prints all of them.
- Progress is one self-updating line on a terminal and nothing at all when redirected. Per-file detail is behind `--debug`.
- Progress no longer reports issue counts. They were counted before filtering and disagreed with the summary.
- `-o` writes whichever format is selected, including `--json`.
- Kodi reference snapshots are committed rather than fetched at build time, so a source checkout validates correctly.
- `validate` prints its summary to stdout, so redirecting to a file captures it. Progress stays on stderr.
- `validate` reports the Kodi release and reference data it loaded; step-by-step engine detail is behind `--debug`.

### Removed

- PySide6 is no longer a runtime dependency, so a CLI install no longer pulls Qt. Install the GUI with `pip install kdk[gui]`; the GUI binaries are unaffected.

### Fixed

- Font findings name the include that defines the font instead of Fonts.xml.
- A font pulled into several fontsets is reported once rather than once per fontset.
- Font paths in a subdirectory are matched case-insensitively, so a case mismatch reports as one instead of as a missing file.
- Constants now resolve; bare names in whitelisted nodes and attributes were left untouched.
- `validate --json` exits non-zero when errors are found.
- `--debug` is accepted after the subcommand, not only before it.
- Line-ending and BOM errors now count toward the summary and the exit code.
- A check that crashes reports an error instead of passing silently.
- Script and service add-ons no longer always resolve to Omega.

## [1.1.0] - 2026-07-22

### Added

- Boolean conditions are checked against Kodi's parser: a `$VAR` or `$INFO` inside a condition, a misplaced operator, or an undefined `$EXP` is flagged instead of silently evaluating false at runtime.

## [1.0.1] - 2026-06-24

### Fixed

- No more false "control ID not defined" errors on reused includes or in Timers.xml.
- `pulseonselect` no longer flagged as invalid on mover controls.
- Errors in Defaults.xml now show at their source, not on every control that uses the default.

## [1.0.0] - 2026-05-11

Initial release.

- Standalone Kodi skin validator extracted from KodiDevKit.
- CLI (`kdk validate`) with terminal summary, JSON output, and text reports.
- PySide6 GUI with double-click to open issues at the offending line.
- Pre-built binaries for Linux, macOS (Apple Silicon), and Windows.
- Bundled Kodi reference snapshots (Omega + Piers) so it works without a Kodi install.

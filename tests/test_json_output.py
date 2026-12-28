"""The `--json` output of `kdk validate` (kdk-only, no editor counterpart)."""

import json
import os
import subprocess
import sys
from pathlib import Path

from kdk import __version__
from kdk.libs.infoprovider.provider import InfoProvider
from kdk.output.payload import render_json, render_rules

SRC = Path(__file__).resolve().parent.parent / "src"
SKIN = Path(__file__).resolve().parent / "fixtures" / "dirty_skin"

# rich set to None in sys.modules makes any `import rich` fail
RUN = ("import sys; sys.modules['rich'] = None; "
       "sys.argv = ['kdk', 'validate', '--json'] + sys.argv[1:]; "
       "from kdk.__main__ import main; sys.exit(main())")


def run_json(*args):
    """Run `kdk validate --json` on the dirty fixture with rich unimportable."""
    env = dict(os.environ, PYTHONPATH=str(SRC))
    return subprocess.run([sys.executable, "-c", RUN, str(SKIN), *args],
                          capture_output=True, text=True, env=env, check=False)


def test_json_runs_without_rich():
    """The JSON path never imports the terminal library."""
    proc = run_json()
    assert proc.returncode in (0, 1), proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["errors"] + payload["warnings"] > 0


def test_payload_carries_versions_release_and_notices():
    """A consumer can tell which kdk and format wrote the run, and what weakened it."""
    payload = json.loads(run_json().stdout)
    assert (payload["format_version"], payload["kdk_version"]) == (1, __version__)
    assert payload["kodi_release"] in ("omega", "piers")
    assert payload["info_source"] == "snapshot"
    assert isinstance(payload["notices"], list)



def test_bundled_data_that_cannot_load_is_a_notice(monkeypatch):
    """Bundled Kodi data that fails to load leaves a notice on the addon."""
    def fail(version):
        raise OSError("gone")

    provider = InfoProvider()
    monkeypatch.setattr(provider, "load_data", fail)
    provider.init_addon(str(SKIN))
    assert any("could not be loaded" in notice for notice in provider.addon.notices)


def test_payload_holds_no_absolute_path():
    """Nothing in the output names where the skin sits on disk."""
    proc = run_json()
    assert str(SKIN) not in proc.stdout
    assert "skin_path" not in json.loads(proc.stdout)


def test_paths_are_skin_relative_and_rows_sorted():
    """Every path key is relative to the skin, and rows run by file, then line."""
    root = os.path.join(os.sep, "skins", "skin.test")
    rows = [{"file": os.path.join(root, "16x9", "b.xml"), "line": 3, "message": "x"},
            {"file": os.path.join(root, "16x9", "a.xml"), "line": 9, "message": "y",
             "include_file": os.path.join(root, "16x9", "Includes.xml"),
             "call_file": os.path.join(root, "16x9", "a.xml")},
            {"file": os.path.join(root, "16x9", "a.xml"), "line": 2, "message": "z"}]
    result = {"skin_name": "skin.test", "skin_path": root, "timestamp": "", "duration": 0}
    out = render_json(result, {"Fonts": rows})["categories"]["Fonts"]
    assert [(r["file"], r["line"]) for r in out] == [("16x9/a.xml", 2), ("16x9/a.xml", 9), ("16x9/b.xml", 3)]
    assert (out[1]["include_file"], out[1]["call_file"]) == ("16x9/Includes.xml", "16x9/a.xml")
    assert rows[0]["file"].startswith(root)


def test_hints_are_totaled_apart_from_warnings():
    """Unmuted hint rows get their own total; a muted hint counts only as muted."""
    rows = [{"message": "a", "severity": "hint"}, {"message": "b", "severity": "hint", "muted": "x.xml:1"},
            {"message": "c", "severity": "warning"}]
    result = {"skin_name": "skin.test", "skin_path": os.sep, "timestamp": "", "duration": 0}
    payload = render_json(result, {"XML Validation": rows})
    assert (payload["warnings"], payload["hints"], payload["muted"]) == (1, 1, 1)


def test_rows_lead_with_file_line_rule_and_subject():
    """Each row opens with file, line, rule and subject; a line's rows run by rule."""
    root = os.path.join(os.sep, "skins", "skin.test")
    rows = [{"message": "b", "file": os.path.join(root, "a.xml"), "line": 4, "rule": "xml.invalid-tag", "subject": "x"},
            {"message": "a", "file": os.path.join(root, "a.xml"), "line": 4, "rule": "xml.invalid-attr", "subject": "y"}]
    result = {"skin_name": "skin.test", "skin_path": root, "timestamp": "", "duration": 0}
    out = render_json(result, {"XML Validation": rows})["categories"]["XML Validation"]
    assert [list(r)[:4] for r in out] == [["file", "line", "rule", "subject"]] * 2
    assert [r["rule"] for r in out] == ["xml.invalid-attr", "xml.invalid-tag"]


def test_rules_lists_every_registered_rule_with_its_check():
    """`kdk rules --json` lists each rule id, its check, what it reports and its checker level."""
    from kdk.libs.validation.rules import RULES

    env = dict(os.environ, PYTHONPATH=str(SRC))
    code = "import sys; sys.argv = ['kdk', 'rules', '--json']; from kdk.__main__ import main; sys.exit(main())"
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, check=False)
    payload = json.loads(proc.stdout)
    assert proc.returncode == 0
    assert [r["id"] for r in payload["rules"]] == sorted(RULES)
    assert {r["id"]: r["check"] for r in payload["rules"]}["fonts.undefined"] == "Fonts"
    assert all(r["description"] == RULES[r["id"]] for r in payload["rules"])
    levels = {r["id"]: r["addon_checker"] for r in payload["rules"]}
    assert (levels["repo.schema"], levels["repo.file-type"], levels["fonts.undefined"]) == ("problem", "warning", None)
    blocking = {r["id"]: r["blocking_warning"] for r in payload["rules"]}
    assert [blocking[r] for r in ("repo.schema", "repo.no-screenshot", "xml.parse-error", "fonts.undefined")] == [
        True, True, False, False]


# rules that never report an error or block, and a crashed check, which no skin author can fix
WITHOUT_FIX = set("""
fonts.file-case-mismatch fonts.core-file-case-mismatch fonts.obsolete-unicode fonts.fontset-missing-font13
fonts.duplicate fonts.inconsistent-missing fonts.inconsistent-extra fonts.unused
images.unavailable images.bundle-beside-sources images.not-in-sources images.case-mismatch images.wrong-path
ids.use-name ids.custom-window-range labels.missing-info labels.addon-id labels.not-translated
files.non-ascii-name files.python-script files.keymap files.leftover files.context-item files.po-trailing-text
repo.nested-addon repo.file-type repo.empty-asset repo.po-duplicate-id
xml.invalid-tag xml.invalid-attr xml.theme-only-color xml.unknown-viewtype xml.invalid-variable-value xml.type-case
xml.default-type-case xml.nested-control xml.redundant xml.include-duplicate-tag xml.plugin-untraced
xml.plugin-typed-text xml.xsp-untraced xml.xsp-typed-text xml.text-outside-definition xml.ignore-unknown-check
xml.ignore-file-incomplete kdk.unknown-check-type kdk.check-failed
""".split())


def test_every_blocking_rule_says_what_to_do():
    """Each rule that can block has a short fix without a full stop, and a short why or none."""
    from kdk.libs.validation.rules import BLOCKING_WARNINGS, RULES
    from kdk.output.fixes import FIXES

    assert set(FIXES) == set(RULES) - WITHOUT_FIX
    assert not BLOCKING_WARNINGS & WITHOUT_FIX
    assert [r for r, (fix, _) in FIXES.items() if not 0 < len(fix) <= 52 or fix.endswith(".")] == []
    assert [r for r, (_, why) in FIXES.items() if why and (why[-1] != "." or ". " in why or len(why) > 60)] == []
    assert [r for r, texts in FIXES.items() if any(t.count("`") % 2 or not t.isascii() for t in texts)] == []
    rows = {r["id"]: (r["fix"], r["why"]) for r in render_rules()["rules"]}
    assert rows == {**{rule: ("", "") for rule in WITHOUT_FIX}, **FIXES}


def test_dirty_skin_errors_have_a_fix():
    """Every error in the dirty fixture belongs to a rule that says what to do."""
    from kdk.output.fixes import FIXES

    categories = json.loads(run_json().stdout)["categories"]
    failing = {row["rule"] for rows in categories.values() for row in rows if row["severity"] == "error"}
    assert failing and failing <= set(FIXES)

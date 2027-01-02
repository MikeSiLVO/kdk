"""The add-on rule registry, report, compare and command line (kdk-only)."""

import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

from addons import METADATA, AddonCase, addon_xml, clean_files, index_entry
from kdk.addoncheck.fixes import FIXES, SHOWS
from kdk.addoncheck.report import render_json
from kdk.addoncheck.rules import ADDON_CHECKER, PREFIXES, RULES
from kdk.libs.validation.repo import ARTWORK
from kdk.output.compare import compare, mismatch
from kdk.output.payload import render_rules

SRC = Path(__file__).resolve().parent.parent / "src"
PACKAGE = SRC / "kdk" / "addoncheck"


def emitted_ids() -> set[str]:
    """Rule ids the package's checks write, read from its source."""
    found = set()
    for path in PACKAGE.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        found |= set(re.findall(r'finding\(\s*"([a-z]+\.[a-z0-9-]+)"', text))
        found |= set(re.findall(r'"repo\.[a-z-]+": "([a-z]+\.[a-z0-9-]+)"', text))
        found |= set(re.findall(r'_floor_rows\([^\n]*"(py\.[a-z0-9-]+)"', text))
        found |= {f"art.no-{kind}" for kind in ("icon", "fanart") if 'f"art.no-{kind}"' in text}
    return found


class TestRegistry(unittest.TestCase):
    """Registered ids against the ones the checks emit."""

    def test_every_emitted_id_is_registered(self):
        """No check writes an id the registry lacks."""
        self.assertEqual(emitted_ids() - set(RULES), set())

    def test_every_registered_id_is_emitted(self):
        """No registered id is dead."""
        self.assertEqual(set(RULES) - emitted_ids(), set())

    def test_prefixes_and_levels(self):
        """Every id has a known prefix, and every checker level is a registered id."""
        self.assertTrue(all(rule.split(".")[0] in PREFIXES for rule in RULES))
        self.assertEqual(set(ADDON_CHECKER) - set(RULES), set())

    def test_every_rule_says_what_to_do(self):
        """Every rule has a short fix without a full stop, and a why of one sentence or none."""
        self.assertEqual(set(FIXES), set(RULES))
        self.assertEqual([r for r, (fix, _) in FIXES.items() if not 0 < len(fix) <= 60 or fix.endswith(".")], [])
        self.assertEqual([r for r, (_, why) in FIXES.items() if why and (why[-1] != "." or ". " in why)], [])
        self.assertTrue(all((fix + why).isascii() for fix, why in FIXES.values()))
        rows = {row["id"]: (row["fix"], row["why"]) for row in render_rules()["addon_rules"]}
        self.assertEqual(rows, FIXES)

    def test_every_rule_says_what_a_finding_adds(self):
        """The rules json gives each rule a part of its findings to show, the message by default."""
        self.assertEqual(set(SHOWS) - set(RULES), set())
        shows = {row["id"]: row["shows"] for row in render_rules()["addon_rules"]}
        self.assertEqual(set(shows.values()), {"places", "subject", "fact", "message"})
        self.assertEqual([shows[r] for r in ("files.git", "strings.missing-id", "art.size", "py.removed-api")],
                         ["places", "subject", "fact", "message"])

    def test_artwork_text_names_the_allowed_sizes(self):
        """The art.size text names each size the check allows."""
        sizes = {f"{w}x{h}" for _, allowed, _, _ in ARTWORK.values() for w, h in allowed}
        self.assertEqual(set(re.findall(r"\d+x\d+", FIXES["art.size"][1])), sizes)

    def test_rules_json_keeps_the_skin_list(self):
        """`kdk rules --json` adds addon_rules beside the unchanged skin rules."""
        payload = render_rules()
        self.assertTrue(all("severity" not in row for row in payload["rules"]))
        self.assertEqual({row["id"] for row in payload["addon_rules"]}, set(RULES))
        self.assertTrue(all(row["severity"] in ("error", "warning", "hint") for row in payload["addon_rules"]))


class TestReport(AddonCase):
    """The JSON payload and comparing two add-on runs."""

    def payload(self, files: dict) -> dict:
        """JSON payload of a run on the files."""
        result = self.run_check(files)
        return render_json(result, result["issues"])

    def test_payload_shape(self):
        """Add-on metadata, Kodi release, totals and relative paths; no add-on check version."""
        payload = self.payload({**clean_files(), "resources/bad.json": "{"})
        for key, value in (("domain", "addon"), ("addon_id", "script.test"), ("addon_version", "1.0.0"),
                           ("provider_name", "Someone"), ("kodi_release", "omega"), ("errors", 1), ("hints", 1)):
            self.assertEqual(payload[key], value, key)
        self.assertNotIn("addoncheck_version", payload)
        self.assertEqual(payload["categories"]["Files"][0]["file"], "resources/bad.json")
        self.assertEqual(payload["bundled"], [])
        self.assertIs(payload["partial"], False)

    def test_partial_run(self):
        """A broken add-on, or one without addon.xml, runs fewer checks and says so."""
        broken = addon_xml(metadata=METADATA + "\n    <lifecyclestate type=\"broken\">Gone</lifecyclestate>")
        self.assertIs(self.payload({**clean_files(), "addon.xml": broken})["partial"], True)
        self.tmp_reset()
        self.assertIs(self.payload({"default.py": ""})["partial"], True)

    def test_bundled_folders(self):
        """Bundled third-party folders are listed relative to the add-on, sorted, with a slash."""
        self.tmp_reset()
        payload = self.payload({**clean_files(), "resources/lib/six/__init__.py": "",
                                "resources/lib/mine/__init__.py": "", "resources/lib/mine/LICENSE": "MIT",
                                "resources/lib/own/__init__.py": ""})
        self.assertEqual(payload["bundled"], ["resources/lib/mine/", "resources/lib/six/"])

    def test_bundled_by_a_license_file(self):
        """A package's license marks it as bundled; a source file or another project's does not."""
        files = {**clean_files(), "lib/__init__.py": "", "lib/main.py": "", "lib/vendor/__init__.py": "",
                 "lib/vendor/LICENSES.md": "MIT", "lib/vendor/js2py/__init__.py": ""}
        for name in ("license_proxy.py", "license_relay.py", "license.py", "LICENSE_MIT.py", "LICENSE-yt-dlp.txt",
                     "LICENSE-mitmproxy.txt", "licensing.md"):
            self.tmp_reset()
            self.assertEqual(self.payload({**files, f"lib/{name}": ""})["bundled"], ["lib/vendor/"], name)
        for name in ("LICENSE", "licence.txt", "LICENSE.rst", "COPYING", "COPYING3", "COPYING.LESSER", "LICENSE-MIT",
                     "LICENSE.APACHE2", "LICENSE-Apache-2.0.txt", "LICENSE_GPLv3.md"):
            self.tmp_reset()
            self.assertEqual(self.payload({**files, f"lib/{name}": ""})["bundled"], ["lib/"], name)

    def test_bundled_libraries(self):
        """A vendor folder names the libraries directly in it, a library itself; all files count."""
        payload = self.payload({**clean_files(), "lib/vendor/__init__.py": "", "lib/vendor/LICENSES.md": "MIT",
                                "lib/vendor/js2py/__init__.py": "", "lib/vendor/js2py/es6/__init__.py": "",
                                "lib/vendor/six.py": "", "resources/lib/requests/__init__.py": "",
                                "resources/lib/requests/packages/__init__.py": ""})
        self.assertEqual(payload["libraries"], [
            {"folder": "lib/vendor/", "files": 5, "names": ["js2py", "six"]},
            {"folder": "resources/lib/requests/", "files": 2, "names": ["requests"]}])
        self.tmp_reset()
        self.assertEqual(self.payload(clean_files())["libraries"], [])

    def test_own_library_is_not_bundled(self):
        """A module add-on's library folder and its own package stay out, licensed or not."""
        self.write_index("omega", index_entry("script.module.trakt", "1.0.0"))
        for addon_id, files, bundled in (
                ("script.module.trakt", ("trakt/__init__.py", "trakt/LICENSE", "six/__init__.py"), ["lib/six/"]),
                ("script.module.six", ("__init__.py", "LICENSE", "six/__init__.py", "six-1.16.dist-info/METADATA"), []),
                ("script.module.soup4", ("bs4/__init__.py", "bs4/LICENSE"), []),
                ("script.module.soup4", ("bs4/__init__.py", "six/__init__.py"), ["lib/bs4/", "lib/six/"]),
                ("script.module.tubed.api", ("tubed_api/__init__.py", "tubed_api/LICENSE", "service.py"), []),
                ("script.module.requests", ("requests/__init__.py", "requests/packages/urllib3/__init__.py"),
                 ["lib/requests/packages/urllib3/"]),
                ("script.test", ("six/__init__.py",), ["lib/six/"])):
            self.tmp_reset()
            tree = {**clean_files(addon_id), **{f"lib/{file}": "" for file in files}}
            if addon_id != "script.test":
                tree["addon.xml"] = tree["addon.xml"].replace(
                    '<extension point="xbmc.python.script" library="default.py"/>',
                    '<extension point="xbmc.python.module" library="lib"/>')
            self.assertEqual(self.run_check(tree, folder=addon_id)["bundled"], bundled, (addon_id, files))

    def test_compare_two_runs(self):
        """A fixed and a new finding between two add-on runs, with the add-on metadata on top."""
        base = self.payload({**clean_files(), "resources/bad.json": "{"})
        self.tmp_reset()
        head = self.payload({**clean_files(), "resources/bad.xml": '<?xml version="1.0"?>\n<a>'})
        self.assertIsNone(mismatch(base, head))
        result = compare(base, head)
        self.assertEqual((result["new"], result["fixed"], result["addon_id"]), (1, 1, "script.test"))
        self.assertIn("hints", result["head"])

    def test_compare_keeps_a_version_warning_across_versions(self):
        """A four-part version in both runs is the same finding, whatever the version."""
        base = self.payload(clean_files(version="0.0.6.3"))
        self.tmp_reset()
        head = self.payload(clean_files(version="0.0.7.1"))
        self.assertIn("addon.version-style", [r["rule"] for rows in head["categories"].values() for r in rows])
        result = compare(base, head)
        self.assertEqual((result["new"], result["fixed"]), (0, 0))

    def test_compare_refuses_a_skin_run(self):
        """An add-on run and a skin run cannot be compared."""
        head = self.payload(clean_files())
        skin = {k: v for k, v in head.items() if k != "domain"}
        self.assertIn("kinds of run", mismatch(skin, head) or "")

    def tmp_reset(self):
        """Empty the add-on folder so the next run starts from nothing."""
        import shutil

        shutil.rmtree(os.path.join(self.tmp, "script.test"), ignore_errors=True)


class TestCommandLine(AddonCase):
    """Exit codes and output of `kdk addon`."""

    def kdk(self, *args) -> subprocess.CompletedProcess:
        """Run kdk in a subprocess; returns the finished process."""
        env = dict(os.environ, PYTHONPATH=str(SRC))
        return subprocess.run([sys.executable, "-m", "kdk", *args], capture_output=True, text=True, env=env,
                              check=False)

    def test_exit_codes(self):
        """Errors exit 1, --exit-zero 0, hints alone 0, a bad release 2."""
        dirty = self.make({**clean_files(), "resources/bad.json": "{"}, "script.test")
        self.assertEqual(self.kdk("addon", "validate", dirty, "--release", "omega").returncode, 1)
        self.assertEqual(self.kdk("addon", "validate", dirty, "--release", "omega", "--exit-zero").returncode, 0)
        os.remove(os.path.join(dirty, "resources", "bad.json"))
        self.assertEqual(self.kdk("addon", "validate", dirty, "--release", "omega", "--strict").returncode, 0)
        self.assertEqual(self.kdk("addon", "validate", dirty, "--release", "leia").returncode, 2)

    def test_no_version_compare(self):
        """The version the Kodi repo already holds exits 1, and 0 with --no-version-compare."""
        self.write_index("omega", index_entry("script.test", "1.0.0"))
        run = ("addon", "validate", self.make(clean_files()), "--release", "omega", "--index", self.index)
        self.assertEqual(self.kdk(*run).returncode, 1)
        self.assertEqual(self.kdk(*run, "--no-version-compare").returncode, 0)

    def test_json_to_file(self):
        """With --json and -o the payload goes to the file and stdout stays empty."""
        path = self.make(clean_files())
        out = os.path.join(self.tmp, "run.json")
        proc = self.kdk("addon", "validate", path, "--release", "piers", "--json", "--isolated", "-o", out)
        self.assertEqual(proc.stdout, "")
        with open(out, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["domain"], "addon")

    def test_compare_saved_runs(self):
        """`kdk compare` takes two saved add-on runs and exits 1 on a new error."""
        path = self.make(clean_files())
        base, head = os.path.join(self.tmp, "base.json"), os.path.join(self.tmp, "head.json")
        self.kdk("addon", "validate", path, "--release", "omega", "--json", "-o", base)
        with open(os.path.join(path, "resources", "bad.json"), "w", encoding="utf-8") as f:
            f.write("{")
        self.kdk("addon", "validate", path, "--release", "omega", "--json", "-o", head)
        proc = self.kdk("compare", base, head, "--json")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(proc.stdout)["new"], 1)


if __name__ == "__main__":
    unittest.main()

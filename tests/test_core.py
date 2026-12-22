"""Runs of `validate_skin`: stopping one from another thread, checking imports (kdk-only)."""

import gzip
import os
import shutil
import threading
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest

from kdk import workers
from kdk.core import Cancelled, validate_skin
from kdk.libs.infoprovider import provider

SKIN = Path(__file__).resolve().parent / "fixtures" / "clean_skin"


def test_cancel_stops_the_run_at_its_next_progress_report():
    """Setting the event during a step raises Cancelled before any later step reports."""
    cancel = threading.Event()
    steps = []

    def report(step, _total, _message):
        steps.append(step)
        if step == 2:
            cancel.set()

    with pytest.raises(Cancelled):
        validate_skin(str(SKIN), isolated=True, progress_callback=report, cancel=cancel)
    assert max(steps) == 2


def test_a_crashed_check_is_an_error_beside_the_other_results(monkeypatch):
    """A check that raises gives one error row and a notice; the other checks still run."""
    def crash(self, progress_callback=None):
        raise RuntimeError("boom")

    monkeypatch.setattr(provider.InfoProvider, "check_maps", crash)
    result = validate_skin(str(SKIN), isolated=True)
    assert [(r["rule"], r["severity"], r["message"]) for r in result["issues"]["Maps"]] == [
        ("kdk.check-failed", "error", "Check failed: boom")]
    assert "The Maps check failed, so its results are missing: boom" in result["notices"]
    assert "Kodi Repo" in result["issues"]


@pytest.mark.parametrize("broken", [False, True])
def test_worker_processes_give_the_same_rows(monkeypatch, broken):
    """A run on worker processes gives the rows and notices of one without, also if none start."""
    dirty = str(SKIN.with_name("dirty_skin"))
    alone = validate_skin(dirty, isolated=True)
    started = []

    def pool(*args, **kwargs):
        started.append(args[0])
        if broken:
            raise OSError("no semaphores")
        return ProcessPoolExecutor(*args, **kwargs)

    monkeypatch.setattr(provider, "worker_count", lambda paths: 2)
    monkeypatch.setattr(workers, "ProcessPoolExecutor", pool)
    shared = validate_skin(dirty, isolated=True, parallel=True)
    assert started == [2]
    assert alone["issues"]["XML Validation"]
    assert (shared["issues"], shared["notices"]) == (alone["issues"], alone["notices"])


def test_a_worker_gives_each_files_own_notices(tmp_path, monkeypatch):
    """A file's notices come with it, whatever files the worker checked before."""
    skin = tmp_path / "skin.clean"
    shutil.copytree(SKIN, skin)
    addon = skin / "addon.xml"
    addon.write_text(addon.read_text(encoding="utf-8").replace("5.17.0", "5.18.0"), encoding="utf-8")
    calls = {"A.xml": ("one", "two"), "B.xml": ("two",)}
    for name, kits in calls.items():
        controls = "".join(f'<include file="resource://resource.skin.{kit}/a.xml">X</include>' for kit in kits)
        (skin / "720p" / name).write_text(f"<window><controls>{controls}</controls></window>", encoding="utf-8")
    monkeypatch.setattr(workers, "_loaded", [])
    monkeypatch.setattr(workers.logging, "disable", lambda level: None)
    workers._load(str(skin), {})
    for name in ("B.xml", "A.xml", "B.xml"):
        given = workers._check(str(skin / "720p" / name))[1]
        assert [notice.split()[0] for notice in given] == [f"resource.skin.{kit}" for kit in calls[name]]


def test_small_skins_start_no_workers(tmp_path):
    """Workers start only for enough XML, at most one per file; a dead link counts as empty."""
    big, small, dead = tmp_path / "a.xml", tmp_path / "b.xml", tmp_path / "c.xml"
    big.write_bytes(b" " * workers.MIN_BYTES)
    small.write_bytes(b" ")
    dead.symlink_to(tmp_path / "gone.xml")
    assert workers.worker_count([str(small), str(dead)]) == 1
    assert workers.worker_count([str(big), str(dead)]) == min(2, os.cpu_count() or 1)


def _import_run(tmp_path, monkeypatch, imports="", **kwargs):
    """Import rows, notices and download count for the clean skin with more imports, offline."""
    skin = tmp_path / "skin.clean"
    shutil.copytree(SKIN, skin)
    addon = skin / "addon.xml"
    addon.write_text(addon.read_text(encoding="utf-8").replace("</requires>", f"{imports}</requires>"), encoding="utf-8")
    asked = []
    monkeypatch.setattr(provider, "cache_root", lambda: tmp_path / "cache")
    monkeypatch.setattr(provider, "refresh_list", lambda folder, release: asked.append(release))
    result = validate_skin(str(skin), isolated=True, **kwargs)
    rows = [(r["rule"], r["subject"]) for r in result["issues"]["Kodi Repo"] if r["rule"].startswith("repo.import-")]
    return rows, [n for n in result["notices"] if "imports were not checked" in n], len(asked)


def test_imports_are_checked_against_the_index_given(tmp_path, monkeypatch):
    """An index folder checks imports without a download; one lacking the release is a notice."""
    wanted = '<import addon="script.old" version="2.0"/><import addon="script.gone" version="1.0"/>'
    index = tmp_path / "index"
    index.mkdir()
    for release in ("omega", "piers", "q"):
        listed = gzip.compress(b'<addons><addon id="script.old" version="1.9"/></addons>')
        (index / f"{release}.xml.gz").write_bytes(listed)
    run = _import_run(tmp_path, monkeypatch, wanted, config_overrides={"repo_index": str(index)})
    assert run == ([("repo.import-too-new", "script.old"), ("repo.import-missing", "script.gone")], [], 0)
    shutil.rmtree(tmp_path / "skin.clean")
    rows, notices, asked = _import_run(tmp_path, monkeypatch, wanted, config_overrides={"repo_index": str(tmp_path)})
    assert (rows, len(notices), asked) == ([], 1, 0)
    assert str(tmp_path) not in notices[0]


@pytest.mark.parametrize("kwargs, downloads", [
    ({}, 0), ({"online": True}, 1), ({"online": True, "config_overrides": {"repo_import_check": False}}, 0)])
def test_only_an_online_run_downloads_the_list(tmp_path, monkeypatch, kwargs, downloads):
    """A run downloads the list only when online and not turned off; a failed one is a notice."""
    rows, notices, asked = _import_run(tmp_path, monkeypatch, **kwargs)
    assert (rows, len(notices), asked) == ([], downloads, downloads)


def test_an_event_nobody_sets_lets_the_run_finish():
    """An unset event changes nothing; the run returns its issues."""
    result = validate_skin(str(SKIN), isolated=True, cancel=threading.Event())
    assert not result.get("error")
    assert "issues" in result

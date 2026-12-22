"""`InfoProvider` facade - combines `LoaderMixin` and `CheckerMixin` into a single public API."""

from __future__ import annotations

from ...output.cache import cache_root
from ...workers import issues_by_file, worker_count
from ..addon.repository import list_path, read_versions, refresh_list
from .loader import LoaderMixin
from .checker import CheckerMixin


class InfoProvider(LoaderMixin, CheckerMixin):
    """Entry point for one skin: loading its files and running the checks."""

    def __init__(self):
        self.addon = None
        self.template_root = None
        self.WINDOW_FILENAMES: list = []
        self.WINDOW_NAMES: list = []
        self.WINDOW_IDS: list = []
        self.MODELESS_IDS: set = set()
        self.DIALOG_IDS: set = set()
        self.OBSOLETE_WINDOW_FILES: dict = {}
        self.INFO_NAMES: dict = {}
        self.builtins: list = []
        self.conditions: list = []
        self.template_attribs: dict = {}
        self.template_values: dict = {}
        self.settings: dict = {}
        self.kodi_path: str | None = None
        self.parallel = False

    def _issues_by_file(self, paths):
        """Yield the issues of each file in order, from worker processes if allowed and worth it."""
        count = worker_count(paths) if self.parallel else 1
        return issues_by_file(self, paths, count) if count > 1 else super()._issues_by_file(paths)

    def repo_versions(self) -> dict[str, str] | None:
        """Version of each repo add-on, may download; None if off or, with a notice, no list."""
        folder = self.settings.get("repo_index")
        if not self.addon or not (folder or self.settings.get("repo_import_check")):
            return None
        release = self.addon.api_version
        fault = f"No usable {release}.xml.gz in the index folder"
        if not folder:
            folder = str(cache_root() / "repo")
            fault = f"The add-on list for {self.addon.release_label(release)} could not be downloaded"
            refresh_list(folder, release)
        versions = read_versions(list_path(folder, release))
        if versions is None:
            self.addon.add_notice(f"{fault}, so the skin's imports were not checked against the Kodi repo")
        return versions

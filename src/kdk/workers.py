"""Worker processes that check a skin's files side by side."""

from __future__ import annotations

import logging
import multiprocessing
import os
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .config import Settings
    from .libs.infoprovider.provider import InfoProvider

logger = logging.getLogger("kdk.workers")

MAX_WORKERS = 6
# each worker loads the whole skin first, wasted on a skin with little XML
MIN_BYTES = 500_000

_loaded: list[InfoProvider] = []


def _size(path: str) -> int:
    """Size of the file in bytes, 0 for a link to nothing."""
    return os.path.getsize(path) if os.path.exists(path) else 0


def worker_count(paths: list[str]) -> int:
    """Worker processes worth starting for the files; 1 means none."""
    if sum(map(_size, paths)) < MIN_BYTES:
        return 1
    return min(MAX_WORKERS, os.cpu_count() or 1, len(paths))


def _load(skin_path: str, settings: Settings | dict) -> None:
    """Load the skin in a new worker process, which logs nothing."""
    from .libs.infoprovider.provider import InfoProvider

    # the main process has logged the load already
    logging.disable(logging.CRITICAL)
    provider = InfoProvider()
    provider.load_settings(settings)
    provider.init_addon(skin_path)
    _loaded.append(provider)


def _check(path: str) -> tuple[list[dict] | None, list[str]]:
    """Check one file in a worker process, for its issues and the notices it gives."""
    addon = _loaded[0].addon
    # which files a worker had before varies, and would reorder the run's notices
    addon.notices = []
    return _loaded[0]._file_issues(path), addon.notices


def issues_by_file(provider: InfoProvider, paths: list[str], count: int) -> Iterator[list[dict] | None]:
    """Yield the issues of each file in order from workers, or from this process if they fail."""
    done, pool = 0, None
    try:
        pool = ProcessPoolExecutor(count, multiprocessing.get_context("spawn"), _load,
                                   (provider.addon.path, provider.settings))
        # largest first, or a slow window could start last
        futures = {path: pool.submit(_check, path) for path in sorted(paths, key=_size, reverse=True)}
        for path in paths:
            issues, notices = futures[path].result()
            for notice in notices:
                provider.addon.add_notice(notice)
            done += 1
            yield issues
    except (OSError, ImportError, BrokenProcessPool) as e:
        logger.info("Checking the files in one process: %s", e)
    finally:
        if pool:
            pool.shutdown(wait=False, cancel_futures=True)
    for path in paths[done:]:
        yield provider._file_issues(path)

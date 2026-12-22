"""Watched native FFF path indexes for session workspaces."""

from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from time import monotonic

from fff import FileFinder, MixedDirItem

from harness.workspaces.paths import Workspace
from harness.types.tool_result import ToolError

_INDEX_IDLE_SECONDS = 15 * 60
_MAX_INDEXES = 32
_INITIAL_SCAN_TIMEOUT_MS = 15_000


@dataclass
class _WatchedIndex:
    finder: FileFinder
    last_search: float
    ready: bool = False
    initial_scan_lock: Lock = field(default_factory=Lock)

    def wait_for_initial_scan(self) -> None:
        with self.initial_scan_lock:
            if not self.ready:
                self.ready = self.finder.wait_for_scan_blocking(timeout_ms=_INITIAL_SCAN_TIMEOUT_MS)
            if not self.ready:
                raise RuntimeError("The workspace path index is still scanning")


class WorkspacePathSearch:
    def __init__(self) -> None:
        self._indexes: OrderedDict[Path, _WatchedIndex] = OrderedDict()
        self._lock = Lock()

    def close(self) -> None:
        with self._lock:
            indexes = list(self._indexes.values())
            self._indexes.clear()
        for index in indexes:
            index.finder.close()

    def search(self, root: Path, query: str, limit: int, include_directories: bool) -> list[str]:
        workspace = Workspace(root)
        index = self._get_index(workspace.root)
        index.wait_for_initial_scan()
        find = index.finder.mixed_search if include_directories else index.finder.search
        paths: dict[str, None] = {}
        page = 0
        while True:
            result = find(query, page_index=page, page_size=limit)
            for entry in result.items:
                relative = Path(entry.relative_path)
                if (
                    not relative.parts or relative.anchor or ".." in relative.parts
                    or not entry.relative_path.isprintable()
                ):
                    continue
                is_directory = isinstance(entry, MixedDirItem)
                try:
                    target = workspace.resolve(relative.as_posix())
                    exists_as_expected = target.is_dir() if is_directory else target.is_file()
                except (ToolError, OSError, ValueError, RuntimeError):
                    continue
                if exists_as_expected:
                    path = relative.as_posix() + ("/" if is_directory else "")
                    paths[path] = None
                    if len(paths) == limit:
                        return list(paths)
            page += 1
            if not result.items or page * limit >= result.total_matched:
                return list(paths)

    def _get_index(self, root: Path) -> _WatchedIndex:
        with self._lock:
            now = monotonic()
            # Eviction drops the cache reference. In-flight callers keep the native finder
            # alive until they finish, after which FFF releases its index and watcher.
            while self._indexes:
                oldest_root = next(iter(self._indexes))
                if now - self._indexes[oldest_root].last_search < _INDEX_IDLE_SECONDS:
                    break
                del self._indexes[oldest_root]

            index = self._indexes.get(root)
            if index is None:
                if len(self._indexes) >= _MAX_INDEXES:
                    self._indexes.popitem(last=False)
                finder = FileFinder(root, enable_mmap_cache=False, enable_content_indexing=False, watch=True)
                index = _WatchedIndex(finder, now)
                self._indexes[root] = index
            index.last_search = now
            self._indexes.move_to_end(root)
            return index

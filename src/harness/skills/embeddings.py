"""SQLite-backed background skill embedding index and semantic ranking."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
import hashlib
import importlib.util
import logging
import math
from pathlib import Path
import queue
import sqlite3
import struct
import threading
import time
from typing import Any, Protocol, runtime_checkable

from harness.skills.skills_config import Skill

logger = logging.getLogger(__name__)

DEFAULT_EMBEDDING_MODEL_ID = "BAAI/bge-small-en-v1.5"
_BATCH_SIZE = 32


def fastembed_available() -> bool:
    """Return whether the optional ``fastembed`` package can be imported."""
    return importlib.util.find_spec("fastembed") is not None


def skill_content_hash(name: str, description: str) -> str:
    """Return a stable SHA-256 hex digest for a skill's name and description."""
    return hashlib.sha256(f"{name}\n{description}".encode("utf-8")).hexdigest()


def _normalize_vector(vec: Iterable[float]) -> list[float]:
    """Return an L2-normalized copy of ``vec`` in pure Python."""
    floats = [float(x) for x in vec]
    norm = math.sqrt(sum(x * x for x in floats))
    if norm == 0.0:
        return floats
    return [x / norm for x in floats]


def _pack_vector(vec: Sequence[float]) -> bytes:
    """Pack a sequence of floats into little-endian float32 bytes."""
    return struct.pack(f"<{len(vec)}f", *vec)


def _unpack_vector(blob: bytes, dims: int) -> tuple[float, ...]:
    """Unpack little-endian float32 bytes into a tuple of floats."""
    return struct.unpack(f"<{dims}f", blob)


@runtime_checkable
class Embedder(Protocol):
    """Protocol for text embedding providers."""

    model_id: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed a sequence of texts into float vectors."""
        ...


class FastEmbedder:
    """Lazy wrapper around ``fastembed.TextEmbedding``."""

    def __init__(self, model_id: str = DEFAULT_EMBEDDING_MODEL_ID) -> None:
        self.model_id = model_id
        self._model: Any = None
        self._lock = threading.Lock()

    def _get_model(self) -> Any:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is None:
                from fastembed import TextEmbedding

                self._model = TextEmbedding(model_name=self.model_id)
        return self._model

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed texts, lazily importing ``fastembed`` on first non-empty call."""
        if not texts:
            return []
        model = self._get_model()
        raw_vectors = list(model.embed(list(texts)))
        return [_normalize_vector(vec) for vec in raw_vectors]


class SkillEmbeddingIndex:
    """SQLite-backed cache and background indexer for skill description embeddings."""

    def __init__(
        self,
        db_path: Path,
        *,
        embedder: Embedder | None = None,
        model_id: str | None = None,
    ) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)

        if embedder is not None:
            self._embedder: Embedder = embedder
            self.model_id = model_id or embedder.model_id
        else:
            resolved_model_id = model_id or DEFAULT_EMBEDDING_MODEL_ID
            self._embedder = FastEmbedder(resolved_model_id)
            self.model_id = resolved_model_id

        self._db_lock = threading.Lock()
        self._conn: sqlite3.Connection | None = sqlite3.connect(
            self._db_path,
            check_same_thread=False,
            timeout=30.0,
        )
        with self._db_lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS skill_embeddings (
                    model_id TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    dims INTEGER NOT NULL,
                    vector BLOB NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (model_id, content_hash)
                )
                """
            )
            self._conn.commit()

        self._lock = threading.Lock()
        self._idle_cond = threading.Condition(self._lock)
        self._pending_hashes: set[str] = set()
        self._queue: queue.Queue[tuple[str, str] | None] = queue.Queue()
        self._worker: threading.Thread | None = None
        self._closed = False

    def _cached_hashes(self) -> set[str]:
        with self._db_lock:
            if self._conn is None:
                return set()
            rows = self._conn.execute(
                "SELECT content_hash FROM skill_embeddings WHERE model_id = ?",
                (self.model_id,),
            ).fetchall()
        return {row[0] for row in rows}

    def status_for(self, skills: Sequence[Skill]) -> dict[str, int | str | bool]:
        """Return read-only index status for the given skills."""
        hashes = [skill_content_hash(skill.name, skill.description) for skill in skills]
        cached = self._cached_hashes()
        with self._lock:
            pending = set(self._pending_hashes)
        return {
            "model_id": self.model_id,
            "total": len(skills),
            "indexed_count": sum(1 for h in hashes if h in cached),
            "pending_count": sum(1 for h in hashes if h in pending),
        }

    def enqueue_missing(self, skills: Iterable[Skill]) -> int:
        """Queue uncached skills for background embedding without blocking."""
        items = [
            (skill_content_hash(skill.name, skill.description), f"{skill.name}: {skill.description}")
            for skill in skills
        ]
        if not items:
            return 0

        cached = self._cached_hashes()
        enqueued = 0
        with self._lock:
            if self._closed:
                return 0
            for content_hash, text in items:
                if content_hash in cached or content_hash in self._pending_hashes:
                    continue
                self._pending_hashes.add(content_hash)
                self._queue.put((content_hash, text))
                enqueued += 1

            if enqueued > 0 and (self._worker is None or not self._worker.is_alive()):
                self._worker = threading.Thread(
                    target=self._worker_loop,
                    name="skill-embedding-worker",
                    daemon=True,
                )
                self._worker.start()

        return enqueued

    def _worker_loop(self) -> None:
        while True:
            first = self._queue.get()
            if first is None:
                self._queue.task_done()
                break

            batch: list[tuple[str, str]] = [first]
            stop_after_batch = False
            while len(batch) < _BATCH_SIZE:
                try:
                    nxt = self._queue.get_nowait()
                except queue.Empty:
                    break
                if nxt is None:
                    self._queue.task_done()
                    stop_after_batch = True
                    break
                batch.append(nxt)

            try:
                self._process_batch(batch)
            finally:
                with self._idle_cond:
                    for content_hash, _ in batch:
                        self._pending_hashes.discard(content_hash)
                    if not self._pending_hashes:
                        self._idle_cond.notify_all()
                for _ in batch:
                    self._queue.task_done()

            if stop_after_batch:
                break

    def _process_batch(self, batch: list[tuple[str, str]]) -> None:
        texts = [text for _, text in batch]
        try:
            vectors = self._embedder.embed(texts)
        except ImportError as exc:
            logger.debug("Skill embedding skipped; embedder dependency unavailable: %s", exc)
            return
        except Exception as exc:
            logger.warning("Failed to compute skill embeddings: %s", exc)
            return

        if len(vectors) != len(batch):
            logger.warning(
                "Embedder returned %d vectors for %d texts; skipping batch",
                len(vectors),
                len(batch),
            )
            return

        now = time.time()
        rows: list[tuple[str, str, int, bytes, float]] = []
        for (content_hash, _), vec in zip(batch, vectors, strict=True):
            normalized = _normalize_vector(vec)
            if not normalized:
                continue
            rows.append((self.model_id, content_hash, len(normalized), _pack_vector(normalized), now))

        if not rows:
            return

        with self._db_lock:
            if self._conn is None:
                return
            self._conn.executemany(
                """
                INSERT OR REPLACE INTO skill_embeddings
                    (model_id, content_hash, dims, vector, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                rows,
            )
            self._conn.commit()

    def rank_skills(
        self,
        query: str,
        skills: Sequence[Skill],
        *,
        min_similarity: float = 0.25,
    ) -> dict[str, int]:
        """Rank skills by cosine similarity against ``query`` using cached vectors."""
        if not query.strip() or not skills or self._closed:
            return {}

        skill_hashes = [skill_content_hash(skill.name, skill.description) for skill in skills]
        target_hashes = set(skill_hashes)

        with self._db_lock:
            if self._conn is None:
                return {}
            rows = self._conn.execute(
                "SELECT content_hash, dims, vector FROM skill_embeddings WHERE model_id = ?",
                (self.model_id,),
            ).fetchall()

        vectors_by_hash: dict[str, tuple[float, ...]] = {}
        for content_hash, dims, blob in rows:
            if content_hash in target_hashes and dims > 0 and len(blob) == dims * 4:
                vectors_by_hash[content_hash] = _unpack_vector(blob, dims)

        if not vectors_by_hash:
            return {}

        try:
            query_vectors = self._embedder.embed([query])
        except ImportError as exc:
            logger.debug("Skill query embedding skipped; embedder dependency unavailable: %s", exc)
            return {}
        except Exception as exc:
            logger.warning("Failed to embed skill search query: %s", exc)
            return {}

        if not query_vectors or not query_vectors[0]:
            return {}

        query_vec = _normalize_vector(query_vectors[0])
        scored: list[tuple[float, int, str]] = []
        for idx, (skill, content_hash) in enumerate(zip(skills, skill_hashes, strict=True)):
            cached_vec = vectors_by_hash.get(content_hash)
            if cached_vec is None or len(cached_vec) != len(query_vec):
                continue
            similarity = sum(q * v for q, v in zip(query_vec, cached_vec, strict=True))
            if similarity >= min_similarity:
                scored.append((similarity, idx, skill.name))

        scored.sort(key=lambda item: (-item[0], item[1]))
        return {name: rank for rank, (_, _, name) in enumerate(scored, start=1)}

    def wait_idle(self, timeout: float | None = 5.0) -> bool:
        """Wait until all currently enqueued embedding jobs finish."""
        with self._idle_cond:
            if not self._pending_hashes:
                return True
            self._idle_cond.wait_for(
                lambda: not self._pending_hashes or self._closed,
                timeout=timeout,
            )
            return not self._pending_hashes

    def close(self) -> None:
        """Stop the background worker and close the SQLite connection."""
        with self._idle_cond:
            if self._closed:
                return
            self._closed = True
            worker = self._worker
            if worker is not None and worker.is_alive():
                self._queue.put(None)
            self._idle_cond.notify_all()

        if worker is not None and worker.is_alive():
            worker.join(timeout=5.0)

        with self._db_lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None


_INDEX_CACHE_LOCK = threading.Lock()
_INDEX_CACHE: dict[Path, SkillEmbeddingIndex] = {}


def get_embedding_index(data_dir: Path) -> SkillEmbeddingIndex:
    """Return the process-level ``SkillEmbeddingIndex`` for ``data_dir``."""
    resolved = Path(data_dir).resolve()
    with _INDEX_CACHE_LOCK:
        existing = _INDEX_CACHE.get(resolved)
        if existing is not None and not existing._closed:
            return existing
        db_path = resolved / "cache" / "skill_embeddings" / "embeddings.sqlite"
        index = SkillEmbeddingIndex(db_path)
        _INDEX_CACHE[resolved] = index
        return index

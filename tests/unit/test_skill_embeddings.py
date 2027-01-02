"""Unit tests for the SQLite-backed skill embedding index."""

from __future__ import annotations

from collections.abc import Sequence
import hashlib
from pathlib import Path
import sys
import threading

import pytest

from harness.enums import SkillScope
from harness.skills import (
    DEFAULT_EMBEDDING_MODEL_ID,
    FastEmbedder,
    Skill,
    SkillEmbeddingIndex,
    get_embedding_index,
    skill_content_hash,
)


def _make_skill(tmp_path: Path, name: str, description: str, body: str = "body") -> Skill:
    skill_dir = tmp_path / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    skill_path = skill_dir / "SKILL.md"
    skill_path.write_text(f"---\nname: {name}\ndescription: {description}\n---\n{body}\n")
    return Skill(
        name=name,
        description=description,
        path=skill_path,
        scope=SkillScope.WORKSPACE,
        root=tmp_path,
    )


class FakeEmbedder:
    """Deterministic keyword-based fake embedder for unit tests."""

    def __init__(self, model_id: str = "fake-model-v1") -> None:
        self.model_id = model_id
        self.calls: list[list[str]] = []
        self.lock = threading.Lock()
        self.started = threading.Event()
        self.release: threading.Event | None = None
        self.raise_error: Exception | None = None

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if self.raise_error is not None:
            raise self.raise_error
        with self.lock:
            self.calls.append(list(texts))
        self.started.set()
        if self.release is not None:
            self.release.wait(timeout=5.0)

        vectors: list[list[float]] = []
        for text in texts:
            lower = text.lower()
            vec = [
                1.0 if ("deploy" in lower or "kubernetes" in lower) else 0.0,
                1.0 if ("sql" in lower or "database" in lower) else 0.0,
                1.0 if ("email" in lower or "draft" in lower) else 0.0,
                0.1,
            ]
            vectors.append(vec)
        return vectors


def test_skill_content_hash_ignores_body_changes(tmp_path: Path) -> None:
    s1 = _make_skill(tmp_path, "alpha", "Deploy services", body="Version 1 instructions")
    s2 = _make_skill(tmp_path, "alpha", "Deploy services", body="Completely different body")
    s3 = _make_skill(tmp_path, "alpha", "Deploy services v2", body="Version 1 instructions")

    expected = hashlib.sha256(b"alpha\nDeploy services").hexdigest()
    assert skill_content_hash(s1.name, s1.description) == expected
    assert skill_content_hash(s1.name, s1.description) == skill_content_hash(s2.name, s2.description)
    assert skill_content_hash(s1.name, s1.description) != skill_content_hash(s3.name, s3.description)


def test_enqueue_missing_deduplicates_pending_and_cached(tmp_path: Path) -> None:
    embedder = FakeEmbedder()
    embedder.release = threading.Event()
    index = SkillEmbeddingIndex(tmp_path / "embeddings.sqlite", embedder=embedder)
    try:
        skills = [
            _make_skill(tmp_path, "deploy-app", "Deploy kubernetes services"),
            _make_skill(tmp_path, "sql-helper", "Query SQL databases"),
        ]

        first_count = index.enqueue_missing(skills)
        assert first_count == 2
        assert embedder.started.wait(timeout=2.0)

        # While the worker is still blocked on embedder.release, repeated enqueues deduplicate.
        assert index.enqueue_missing(skills) == 0

        embedder.release.set()
        assert index.wait_idle(timeout=5.0) is True

        # Once cached in SQLite, enqueueing again is a no-op.
        assert index.enqueue_missing(skills) == 0

        embedded_texts = [text for call in embedder.calls for text in call]
        assert len(embedded_texts) == 2
    finally:
        embedder.release.set()
        index.close()


def test_sqlite_persistence_and_model_id_isolation(tmp_path: Path) -> None:
    db_path = tmp_path / "cache" / "embeddings.sqlite"
    skills = [
        _make_skill(tmp_path, "deploy-app", "Deploy kubernetes services"),
        _make_skill(tmp_path, "draft-email", "Draft a short email"),
    ]

    embedder_a1 = FakeEmbedder(model_id="model-a")
    idx_a1 = SkillEmbeddingIndex(db_path, embedder=embedder_a1)
    try:
        assert idx_a1.enqueue_missing(skills) == 2
        assert idx_a1.wait_idle(timeout=5.0) is True
    finally:
        idx_a1.close()

    # Reopening with the same model_id should see cached embeddings and rank without re-indexing.
    embedder_a2 = FakeEmbedder(model_id="model-a")
    idx_a2 = SkillEmbeddingIndex(db_path, embedder=embedder_a2)
    try:
        assert idx_a2.enqueue_missing(skills) == 0
        ranks = idx_a2.rank_skills("kubernetes deploy", skills, min_similarity=0.5)
        assert ranks == {"deploy-app": 1}
        # Only the query itself was embedded by embedder_a2.
        assert embedder_a2.calls == [["kubernetes deploy"]]
    finally:
        idx_a2.close()

    # A different model_id on the same SQLite file is isolated.
    embedder_b = FakeEmbedder(model_id="model-b")
    idx_b = SkillEmbeddingIndex(db_path, embedder=embedder_b)
    try:
        assert idx_b.rank_skills("kubernetes deploy", skills) == {}
        assert embedder_b.calls == []
        assert idx_b.enqueue_missing(skills) == 2
        assert idx_b.wait_idle(timeout=5.0) is True
    finally:
        idx_b.close()


def test_rank_skills_graceful_when_uncached_or_import_error(tmp_path: Path) -> None:
    db_path = tmp_path / "embeddings.sqlite"
    skills = [_make_skill(tmp_path, "deploy-app", "Deploy kubernetes services")]

    # 1. No cached vectors -> returns {} immediately and never calls embedder.
    embedder = FakeEmbedder()
    index = SkillEmbeddingIndex(db_path, embedder=embedder)
    try:
        assert index.rank_skills("deploy", skills) == {}
        assert embedder.calls == []

        # Populate cache, then simulate ImportError on query embedding.
        assert index.enqueue_missing(skills) == 1
        assert index.wait_idle(timeout=5.0) is True

        embedder.raise_error = ImportError("fastembed is not installed")
        assert index.rank_skills("deploy", skills) == {}
    finally:
        index.close()


def test_fastembedder_lazy_import_and_get_embedding_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delitem(sys.modules, "fastembed", raising=False)
    fast_embedder = FastEmbedder()
    assert fast_embedder.model_id == DEFAULT_EMBEDDING_MODEL_ID
    assert "fastembed" not in sys.modules
    assert fast_embedder.embed([]) == []
    assert "fastembed" not in sys.modules

    idx1 = get_embedding_index(tmp_path)
    idx2 = get_embedding_index(tmp_path / ".")
    try:
        assert idx1 is idx2
        expected_db = (tmp_path.resolve() / "cache" / "skill_embeddings" / "embeddings.sqlite")
        assert expected_db.exists()
    finally:
        idx1.close()


def test_status_for_and_fastembed_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util
    from harness.skills.embeddings import fastembed_available

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object() if name == "fastembed" else None)
    assert fastembed_available() is True

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    assert fastembed_available() is False

    embedder = FakeEmbedder(model_id="test-model")
    embedder.release = threading.Event()
    index = SkillEmbeddingIndex(tmp_path / "status.sqlite", embedder=embedder)
    try:
        skills = [
            _make_skill(tmp_path, "deploy-app", "Deploy kubernetes services"),
            _make_skill(tmp_path, "sql-helper", "Query SQL databases"),
        ]
        assert index.status_for(skills) == {
            "model_id": "test-model",
            "total": 2,
            "indexed_count": 0,
            "pending_count": 0,
        }

        assert index.enqueue_missing(skills) == 2
        assert embedder.started.wait(timeout=2.0)
        assert index.status_for(skills) == {
            "model_id": "test-model",
            "total": 2,
            "indexed_count": 0,
            "pending_count": 2,
        }

        embedder.release.set()
        assert index.wait_idle(timeout=5.0) is True
        assert index.status_for(skills) == {
            "model_id": "test-model",
            "total": 2,
            "indexed_count": 2,
            "pending_count": 0,
        }
    finally:
        index.close()

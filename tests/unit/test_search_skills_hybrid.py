"""Tests for hybrid (keyword + semantic + RRF) skill search."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.skills.registry import SkillRegistry
from harness.skills.skills_config import Skill
from harness.tools.search_skills import make_search_skills


def _write_disk_skill(
    root: Path,
    folder: str,
    name: str,
    description: str,
    *,
    disable_model_invocation: bool = False,
) -> None:
    skill_dir = root / folder / "skills" / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    extra = "disable-model-invocation: true\n" if disable_model_invocation else ""
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n{extra}---\nInstructions for {name}.\n",
        encoding="utf-8",
    )


class _StubEmbeddingIndex:
    def __init__(self, ranks: dict[str, int] | None = None) -> None:
        self._ranks = ranks or {}
        self.calls: list[tuple[str, list[str]]] = []

    def rank_skills(
        self,
        query: str,
        skills: list[Skill],
        *,
        min_similarity: float = 0.25,
    ) -> dict[str, int]:
        self.calls.append((query, [s.name for s in skills]))
        return dict(self._ranks)


def test_search_skills_hybrid_rrf_merges_keyword_and_semantic_ranks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    _write_disk_skill(workspace, ".agents", "deploy", "Deploy application to production.")
    _write_disk_skill(workspace, ".agents", "deploy-preview", "Deploy preview environment.")
    _write_disk_skill(workspace, ".agents", "release", "Runs deploy checks before tagging.")
    _write_disk_skill(workspace, ".agents", "ship-it", "Automates staging rollout.")

    registry = SkillRegistry()
    registry.discover_skills(workspace)

    # Lexical ranks for "deploy": deploy=1, deploy-preview=2, release=3.
    # Semantic ranks boost "release" (1) and "ship-it" (2), and rank "deploy" (3).
    # RRF scores (k=60):
    # - deploy:  1/61 + 1/63
    # - release: 1/63 + 1/61 (tie with deploy -> lexical rank 1 beats 3)
    # - deploy-preview: 1/62
    # - ship-it: 1/62 (tie with deploy-preview -> lexical rank 2 beats None)
    stub = _StubEmbeddingIndex({"release": 1, "ship-it": 2, "deploy": 3})
    search = make_search_skills(registry, catalog_names=["deploy"], embedding_index=stub)

    res = search(query="deploy", limit=10)
    assert res["search_mode"] == "hybrid"
    assert res["query"] == "deploy"
    assert res["total_matches"] == 4
    assert [item["name"] for item in res["skills"]] == [
        "deploy",
        "release",
        "deploy-preview",
        "ship-it",
    ]
    assert res["skills"][0]["in_catalog"] is True
    assert res["skills"][1]["in_catalog"] is False


def test_search_skills_surfaces_semantic_only_synonym_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    _write_disk_skill(
        workspace,
        ".agents",
        "branch-hygiene",
        "Squash commits, rebase feature branches, and tidy commit logs.",
    )
    _write_disk_skill(
        workspace,
        ".agents",
        "hidden-skill",
        "Should not be passed to embedding index.",
        disable_model_invocation=True,
    )

    registry = SkillRegistry()
    registry.discover_skills(workspace)

    stub = _StubEmbeddingIndex({"branch-hygiene": 1})
    search = make_search_skills(registry, embedding_index=stub)

    res = search(query="clean git history", limit=5)
    assert res["search_mode"] == "hybrid"
    assert res["total_matches"] == 1
    assert [item["name"] for item in res["skills"]] == ["branch-hygiene"]
    assert stub.calls == [("clean git history", ["branch-hygiene"])]


def test_search_skills_falls_back_to_keyword_when_semantic_ranks_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    _write_disk_skill(workspace, ".agents", "deploy", "Deploy application to production.")
    _write_disk_skill(workspace, ".agents", "branch-hygiene", "Tidy commit logs.")

    registry = SkillRegistry()
    registry.discover_skills(workspace)

    stub = _StubEmbeddingIndex({})
    search = make_search_skills(registry, embedding_index=stub)

    res = search(query="deploy", limit=5)
    assert res["search_mode"] == "keyword"
    assert res["total_matches"] == 1
    assert [item["name"] for item in res["skills"]] == ["deploy"]


def test_search_skills_without_embedding_index_uses_keyword_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    _write_disk_skill(workspace, ".agents", "deploy", "Deploy application to production.")

    registry = SkillRegistry()
    registry.discover_skills(workspace)

    search = make_search_skills(registry)
    res = search(query="deploy", limit=5)
    assert res["search_mode"] == "keyword"
    assert res["total_matches"] == 1
    assert [item["name"] for item in res["skills"]] == ["deploy"]

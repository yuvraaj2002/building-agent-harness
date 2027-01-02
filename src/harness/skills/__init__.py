"""Project skill discovery and loading."""

from harness.skills.catalog import (
    CatalogEntry as CatalogEntry,
    SkillCatalogResult as SkillCatalogResult,
    build_skill_catalog as build_skill_catalog,
    truncate_skill_description as truncate_skill_description,
)
from harness.skills.embeddings import (
    DEFAULT_EMBEDDING_MODEL_ID as DEFAULT_EMBEDDING_MODEL_ID,
    Embedder as Embedder,
    FastEmbedder as FastEmbedder,
    SkillEmbeddingIndex as SkillEmbeddingIndex,
    get_embedding_index as get_embedding_index,
    skill_content_hash as skill_content_hash,
)
from harness.skills.registry import SkillRegistry as SkillRegistry
from harness.skills.skills_config import (
    DEFAULT_MAX_SKILL_CATALOG_CHARS as DEFAULT_MAX_SKILL_CATALOG_CHARS,
    DEFAULT_MAX_SKILL_DESCRIPTION_CHARS as DEFAULT_MAX_SKILL_DESCRIPTION_CHARS,
    InvalidSkill as InvalidSkill,
    MAX_SKILL_BYTES as MAX_SKILL_BYTES,
    MIN_SKILL_CATALOG_CHARS as MIN_SKILL_CATALOG_CHARS,
    MIN_SKILL_DESCRIPTION_CHARS as MIN_SKILL_DESCRIPTION_CHARS,
    Skill as Skill,
    WorkspaceSkillPreview as WorkspaceSkillPreview,
)

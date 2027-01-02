"""Persist partial per-session settings overrides."""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, model_validator
from typing import Literal

from harness.enums import SkillSource
from harness.session_events.transcript_store import check_storage_directory
from harness.settings.workspace import (
    DisabledSkillRef,
    ToolApprovalPolicy,
    WorkspaceSettings,
    WorkspaceSettingsError,
    normalize_disabled_skills,
    normalize_skill_sources,
)
from harness.skills.skills_config import (
    MIN_SKILL_CATALOG_CHARS,
    MIN_SKILL_DESCRIPTION_CHARS,
)

_ToolName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]+$")]


class SessionAgentSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_steps: int | None = Field(default=None, gt=0)
    max_run_seconds: float | None = Field(default=None, gt=0, allow_inf_nan=False)

    @field_validator("max_steps", "max_run_seconds", mode="before")
    @classmethod
    def _no_null(cls, value):
        if value is None:
            raise ValueError("null overrides are not allowed")
        return value

    @field_validator("max_steps", mode="before")
    @classmethod
    def _strict_int(cls, value):
        if value is not None and type(value) is not int:
            raise ValueError("max_steps must be a strict integer")
        return value


class SessionSettings(BaseModel):
    """Full persisted session override document; provider and model are a pair.

    Requests replace this document. Credentials are application-level and are
    rejected as unknown fields.
    """

    model_config = ConfigDict(extra="forbid", strict=True)
    agent: SessionAgentSettings | None = None
    disabled_tools: list[_ToolName] | None = None
    skill_sources: list[SkillSource] | None = None
    disabled_skills: list[DisabledSkillRef] | None = None
    tool_approval: ToolApprovalPolicy | None = None
    provider: Literal["openrouter", "deepseek", "groq", "ollama"] | None = Field(
        default=None, description="Explicit provider selection. Set with model; omit both to clear the selection.",
    )
    model: str | None = Field(
        default=None, min_length=1, max_length=200,
        description="Explicit model ID for provider. Set with provider; omit both to clear the selection.",
    )
    context_window: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    compaction_threshold_ratio: float | None = Field(default=None, gt=0, le=1, allow_inf_nan=False)
    tail_preservation_ratio: float | None = Field(default=None, ge=0, lt=1, allow_inf_nan=False)
    max_tool_output_chars: int | None = Field(default=None, ge=256)
    hot_tail_messages: int | None = Field(default=None, ge=0)
    max_skill_description_chars: int | None = Field(default=None, ge=MIN_SKILL_DESCRIPTION_CHARS)
    max_skill_catalog_chars: int | None = Field(default=None, ge=MIN_SKILL_CATALOG_CHARS)
    skill_search_mode: Literal["hybrid", "keyword"] | None = None

    @field_validator(
        "agent", "disabled_tools", "skill_sources", "disabled_skills", "tool_approval", "provider", "model",
        "context_window", "max_output_tokens", "compaction_threshold_ratio", "tail_preservation_ratio",
        "max_tool_output_chars", "hot_tail_messages", "max_skill_description_chars", "max_skill_catalog_chars",
        "skill_search_mode",
        mode="before",
    )
    @classmethod
    def _no_null(cls, value):
        if value is None:
            raise ValueError("null overrides are not allowed")
        return value

    @model_validator(mode="after")
    def _validate_limits(self):
        if (
            self.context_window is not None
            and self.max_output_tokens is not None
            and self.max_output_tokens >= self.context_window
        ):
            raise ValueError("max_output_tokens must be smaller than context_window")
        return self

    @field_validator("disabled_tools")
    @classmethod
    def _normalize(cls, value):
        return sorted(set(value))

    @field_validator("skill_sources", mode="before")
    @classmethod
    def _normalize_skill_sources(cls, value):
        if value is None:
            raise ValueError("null overrides are not allowed")
        return normalize_skill_sources(value)

    @field_validator("disabled_skills", mode="before")
    @classmethod
    def _normalize_disabled_skills(cls, value):
        if value is None:
            raise ValueError("null overrides are not allowed")
        return normalize_disabled_skills(value)

    def effective(self, defaults: WorkspaceSettings) -> WorkspaceSettings:
        data = defaults.model_dump()
        override = self.model_dump(exclude_unset=True, exclude_none=True)
        if "agent" in override:
            data["agent"].update(override["agent"])
        for key in (
            "disabled_tools",
            "skill_sources",
            "disabled_skills",
            "tool_approval",
            "compaction_threshold_ratio",
            "tail_preservation_ratio",
            "max_tool_output_chars",
            "hot_tail_messages",
            "max_skill_description_chars",
            "max_skill_catalog_chars",
            "skill_search_mode",
        ):
            if key in override:
                data[key] = override[key]
        return WorkspaceSettings.model_validate(data)


class SessionSettingsResponse(BaseModel):
    """Saved overrides and the merged settings the next run would use."""

    overrides: SessionSettings
    effective: WorkspaceSettings


class SessionSettingsStore:
    def __init__(self, data_root: Path):
        self.data_root = Path(data_root)

    @staticmethod
    def _path(value) -> Path:
        if hasattr(value, "path"):
            value = value.path
        return Path(value).parent / "settings.json"

    def _check(self, path: Path) -> None:
        # Never accept a transcript outside app data or follow linked ancestors.
        relative = path.parent.relative_to(self.data_root)
        component = self.data_root
        check_storage_directory(component)
        for part in relative.parts:
            component = component / part
            check_storage_directory(component)

    def load(self, path) -> SessionSettings:
        target = self._path(path)
        try:
            self._check(target)
            try:
                mode = target.lstat().st_mode
            except FileNotFoundError:
                return SessionSettings()
            if not stat.S_ISREG(mode):
                raise ValueError("settings.json must be a regular file")
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            with os.fdopen(os.open(target, flags), encoding="utf-8") as file:
                if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                    raise ValueError("settings.json must be a regular file")
                return SessionSettings.model_validate_json(file.read())
        except (OSError, RuntimeError, ValueError) as exc:
            raise WorkspaceSettingsError(f"Could not read session settings at {target}: {exc}") from exc

    def save(self, path, settings: SessionSettings) -> None:
        target = self._path(path)
        try:
            self._check(target)
            if not target.parent.is_dir():
                raise FileNotFoundError("session directory no longer exists")
            if target.exists() or target.is_symlink():
                if not stat.S_ISREG(target.lstat().st_mode):
                    raise ValueError("settings.json must be a regular file")
            validated = SessionSettings.model_validate(settings.model_dump(exclude_unset=True, exclude_none=True))
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent, prefix=".settings-", delete=False) as file:
                temp = Path(file.name)
                json.dump(validated.model_dump(mode="json", exclude_unset=True, exclude_none=True), file)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            try:
                os.replace(temp, target)
            finally:
                temp.unlink(missing_ok=True)
        except (OSError, RuntimeError, ValueError, ValidationError) as exc:
            raise WorkspaceSettingsError(f"Could not save session settings at {target}: {exc}") from exc

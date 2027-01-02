"""Persist workspace settings in the same app-data namespace as workspace transcripts."""

import json
import logging
import os
import re
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, model_validator

from harness.enums import SkillScope, SkillSource
from harness.memory import context_config
from harness.session_events.transcript_store import (
    application_storage_root,
    check_storage_directory,
    workspace_storage_directory,
)
from harness.settings.models import AgentSettings
from harness.skills.skills_config import (
    DEFAULT_MAX_SKILL_CATALOG_CHARS,
    DEFAULT_MAX_SKILL_DESCRIPTION_CHARS,
    DEFAULT_SKILL_SOURCES,
    MIN_SKILL_CATALOG_CHARS,
    MIN_SKILL_DESCRIPTION_CHARS,
)


_ToolName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]+$")]
_WORKSPACE_ID = re.compile(r"[0-9a-f]{64}")
_LOGGER = logging.getLogger(__name__)


class ToolApprovalPolicy(BaseModel):
    """Approval requirements for available workspace tools."""

    model_config = ConfigDict(extra="forbid", strict=True, revalidate_instances="always")

    mode: Literal["never", "always", "selected"] = "never"
    tools: list[_ToolName] = Field(default_factory=list, description="Tool names; empty unless mode is selected.")

    @field_validator("tools")
    @classmethod
    def _normalize_tools(cls, names: list[str]) -> list[str]:
        return sorted(set(names))

    @model_validator(mode="after")
    def _check_tools_mode(self) -> Self:
        if self.tools and self.mode != "selected":
            raise ValueError("tools must be empty unless mode is selected")
        return self

    def requires_approval(self, tool_name: str) -> bool:
        return self.mode == "always" or (self.mode == "selected" and tool_name in self.tools)


def normalize_skill_sources(sources: object) -> list[SkillSource]:
    """Deduplicate skill sources and sort into canonical precedence order."""
    if not isinstance(sources, list):
        raise ValueError("skill_sources must be a list")
    if not sources:
        raise ValueError("skill_sources must include at least one source")
    parsed: set[SkillSource] = set()
    for item in sources:
        if not isinstance(item, str):
            raise ValueError("skill_sources entries must be strings")
        parsed.add(SkillSource(item))
    return [source for source in DEFAULT_SKILL_SOURCES if source in parsed]


class DisabledSkillRef(BaseModel):
    """Reference to a specific discovered skill entry (name, scope, source)."""

    model_config = ConfigDict(extra="forbid", strict=True, revalidate_instances="always")

    name: Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]
    scope: SkillScope
    source: SkillSource

    @field_validator("scope", mode="before")
    @classmethod
    def _coerce_scope(cls, value: object) -> SkillScope:
        if isinstance(value, str):
            return SkillScope(value)
        raise ValueError("scope must be a valid SkillScope string")

    @field_validator("source", mode="before")
    @classmethod
    def _coerce_source(cls, value: object) -> SkillSource:
        if isinstance(value, str):
            return SkillSource(value)
        raise ValueError("source must be a valid SkillSource string")


def normalize_disabled_skills(entries: object) -> list[DisabledSkillRef]:
    """Validate, deduplicate, and canonically sort disabled skill references."""
    if not isinstance(entries, list):
        raise ValueError("disabled_skills must be a list")
    deduped: dict[tuple[str, SkillScope, SkillSource], DisabledSkillRef] = {}
    for item in entries:
        entry = DisabledSkillRef.model_validate(item)
        key = (entry.name, entry.scope, entry.source)
        deduped.setdefault(key, entry)
    return [
        deduped[key]
        for key in sorted(deduped, key=lambda item: (item[0], str(item[1]), str(item[2])))
    ]


class SkillRiskCacheEntry(BaseModel):
    """Cached static risk-scan result keyed by skill content SHA-256."""

    model_config = ConfigDict(extra="forbid", strict=True, revalidate_instances="always")

    content_sha256: str
    risk_level: Literal["low", "medium", "high"]
    findings: list[str] = Field(default_factory=list)


class WorkspaceSettings(BaseModel):
    """Workspace agent limits and tool policy; the API checks tool catalog membership."""

    model_config = ConfigDict(extra="forbid", strict=True, revalidate_instances="always")

    disabled_tools: list[_ToolName] = Field(default_factory=list)
    skill_sources: list[SkillSource] = Field(default_factory=lambda: list(DEFAULT_SKILL_SOURCES))
    disabled_skills: list[DisabledSkillRef] = Field(default_factory=list)
    trust_workspace_skills: bool | None = None
    skill_risk_cache: dict[str, SkillRiskCacheEntry] = Field(default_factory=dict)
    tool_approval: ToolApprovalPolicy = Field(default_factory=ToolApprovalPolicy)
    agent: AgentSettings = Field(default_factory=AgentSettings)
    compaction_threshold_ratio: float = Field(
        default=context_config.COMPACTION_THRESHOLD_RATIO, gt=0, le=1, allow_inf_nan=False,
    )
    tail_preservation_ratio: float = Field(
        default=context_config.TAIL_PRESERVATION_RATIO, ge=0, lt=1, allow_inf_nan=False,
    )
    max_tool_output_chars: int = Field(
        default=context_config.MAX_TOOL_OUTPUT_CHARS, ge=256,
    )
    hot_tail_messages: int = Field(
        default=context_config.HOT_TAIL_MESSAGES, ge=0,
    )
    max_skill_description_chars: int = Field(
        default=DEFAULT_MAX_SKILL_DESCRIPTION_CHARS, ge=MIN_SKILL_DESCRIPTION_CHARS,
    )
    max_skill_catalog_chars: int = Field(
        default=DEFAULT_MAX_SKILL_CATALOG_CHARS, ge=MIN_SKILL_CATALOG_CHARS,
    )
    skill_search_mode: Literal["hybrid", "keyword"] = "hybrid"

    @field_validator("disabled_tools")
    @classmethod
    def _normalize_disabled_tools(cls, names: list[str]) -> list[str]:
        return sorted(set(names))

    @field_validator("skill_sources", mode="before")
    @classmethod
    def _normalize_skill_sources(cls, sources: object) -> list[SkillSource]:
        return normalize_skill_sources(sources)

    @field_validator("disabled_skills", mode="before")
    @classmethod
    def _normalize_disabled_skills(cls, entries: object) -> list[DisabledSkillRef]:
        return normalize_disabled_skills(entries)


class WorkspaceSettingsError(RuntimeError):
    """The workspace settings could not be loaded or saved safely."""


class WorkspaceSettingsNotFoundError(LookupError):
    """The workspace ID does not name a registered workspace."""


class WorkspaceSettingsStore:
    def __init__(self, data_root: Path) -> None:
        try:
            self.data_root = application_storage_root(data_root)
        except (OSError, RuntimeError, ValueError) as exc:
            raise WorkspaceSettingsError(f"Invalid workspace settings data root: {data_root}") from exc

    def _path(self, workspace_root: str | Path) -> Path:
        # Verify it still names a real directory. API-specific access checks and
        # catalog validation stay at the API boundary.
        try:
            return workspace_storage_directory(
                self.data_root, workspace_root, require_directory=True,
            ) / "settings.json"
        except (OSError, RuntimeError, ValueError) as exc:
            raise WorkspaceSettingsError(f"Could not locate workspace settings for {workspace_root}: {exc}") from exc

    def _path_for_id(self, workspace_id: str) -> Path:
        if not _WORKSPACE_ID.fullmatch(workspace_id):
            raise WorkspaceSettingsNotFoundError(workspace_id)
        return self.data_root / "workspaces" / workspace_id / "settings.json"

    def _check_directories(self, path: Path) -> None:
        for component in (self.data_root, path.parent.parent, path.parent):
            check_storage_directory(component)

    @staticmethod
    def _has_regular_file(path: Path) -> bool:
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            return False
        if not stat.S_ISREG(mode):
            raise ValueError(f"Unsafe workspace settings file: {path} (expected a regular file, not a link)")
        return True

    def _read(self, path: Path) -> WorkspaceSettings | None:
        try:
            self._check_directories(path)
            if not self._has_regular_file(path):
                return None
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            with os.fdopen(os.open(path, flags), encoding="utf-8") as file:
                if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                    raise ValueError(f"Unsafe workspace settings file: {path}")
                data = file.read()
        except (OSError, RuntimeError, ValueError) as exc:
            raise WorkspaceSettingsError(f"Could not read workspace settings at {path}: {exc}") from exc

        try:
            settings = WorkspaceSettings.model_validate_json(data)
            if "disabled_tools" not in settings.model_fields_set:
                raise ValueError("missing disabled_tools field")
            return settings
        except ValueError as exc:
            raise WorkspaceSettingsError(f"Invalid workspace settings in {path}: {exc}") from exc

    def load(self, workspace_root: str | Path) -> WorkspaceSettings:
        settings = self._read(self._path(workspace_root))
        return settings if settings is not None else WorkspaceSettings()

    def list_registered(self) -> list[tuple[str, Path]]:
        """Read the app-owned registry without inspecting project directories."""
        registry = self.data_root / "workspaces"
        try:
            check_storage_directory(self.data_root)
            check_storage_directory(registry)
            entries = sorted(registry.iterdir(), key=lambda path: path.name)
        except FileNotFoundError:
            return []
        except (OSError, RuntimeError, ValueError) as exc:
            raise WorkspaceSettingsError(f"Could not list workspace registry: {exc}") from exc

        workspaces = []
        for entry in entries:
            if not _WORKSPACE_ID.fullmatch(entry.name):
                _LOGGER.warning("Skipping invalid workspace registry entry %s: invalid ID", entry.name)
                continue
            try:
                workspaces.append((entry.name, self.resolve_by_id(entry.name)))
            except (WorkspaceSettingsError, WorkspaceSettingsNotFoundError) as exc:
                _LOGGER.warning("Skipping invalid workspace registry entry %s: %s", entry.name, exc)
        return sorted(workspaces, key=lambda item: (str(item[1]), item[0]))

    def save(self, workspace_root: str | Path, settings: WorkspaceSettings) -> None:
        self._write(self._path(workspace_root), settings, mode="upsert")

    def register(self, workspace_root: str | Path) -> tuple[str, WorkspaceSettings]:
        path = self._path(workspace_root)
        settings = self._read(path)
        if settings is None:
            defaults = WorkspaceSettings(tool_approval=ToolApprovalPolicy(mode="always"))
            self._write(path, defaults, mode="create")
            settings = self._read(path)
            if settings is None:
                raise WorkspaceSettingsError(f"Workspace settings disappeared after publication at {path}")
        canonical = Path(workspace_root).expanduser().resolve(strict=True)
        self._publish_metadata(path.parent, canonical)
        if self.resolve_by_id(path.parent.name) != canonical:
            raise WorkspaceSettingsError(f"Workspace metadata does not match {canonical}")
        return path.parent.name, settings

    def _publish_metadata(self, directory: Path, canonical: Path) -> None:
        metadata = directory / "workspace.json"
        try:
            self._check_directories(directory / "settings.json")
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, prefix=".workspace-", delete=False) as file:
                temporary = Path(file.name)
                try:
                    json.dump({"path": str(canonical)}, file)
                    file.write("\n")
                    file.flush()
                    os.fsync(file.fileno())
                except BaseException:
                    temporary.unlink(missing_ok=True)
                    raise
            try:
                try:
                    os.link(temporary, metadata)
                except FileExistsError:
                    pass
            finally:
                temporary.unlink(missing_ok=True)
        except (OSError, ValueError) as exc:
            raise WorkspaceSettingsError(f"Could not publish workspace metadata at {metadata}: {exc}") from exc

    def _recover_legacy_workspace_path(self, workspace_dir: Path, workspace_id: str) -> Path | None:
        """Recover canonical workspace path from legacy session transcripts when workspace.json is absent."""
        sessions_dir = workspace_dir / "sessions"
        check_storage_directory(sessions_dir)
        try:
            session_dirs = sorted(sessions_dir.iterdir(), key=lambda item: item.name)
        except FileNotFoundError:
            return None
        read_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        for session_dir in session_dirs:
            try:
                check_storage_directory(session_dir)
                events_path = session_dir / "events.jsonl"
                if not self._has_regular_file(events_path):
                    continue
                with os.fdopen(os.open(events_path, read_flags), encoding="utf-8") as stream:
                    if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                        continue
                    first_line = stream.readline(65537)
                if not first_line or len(first_line) > 65536:
                    continue
                record = json.loads(first_line)
                if not isinstance(record, dict):
                    continue
                payload = record.get("payload") if isinstance(record.get("payload"), dict) else record.get("data")
                if not isinstance(payload, dict):
                    continue
                nested = payload.get("session") if isinstance(payload.get("session"), dict) else {}
                raw_path = payload.get("workspace") or nested.get("workspace") or payload.get("source_repo")
                if not isinstance(raw_path, str) or not raw_path or not Path(raw_path).is_absolute():
                    continue
                canonical = Path(raw_path).resolve()
                if workspace_storage_directory(self.data_root, canonical).name == workspace_id:
                    return canonical
            except (OSError, RuntimeError, ValueError, TypeError, json.JSONDecodeError):
                continue
        return None

    def resolve_by_id(self, workspace_id: str) -> Path:
        """Resolve a registered or transcript-backed ID only from validated app-owned metadata."""
        settings_path = self._path_for_id(workspace_id)
        settings = self._read(settings_path)
        metadata = settings_path.parent / "workspace.json"
        try:
            self._check_directories(metadata)
            if not self._has_regular_file(metadata):
                recovered = self._recover_legacy_workspace_path(settings_path.parent, workspace_id)
                if recovered is not None:
                    return recovered
                if settings is None:
                    raise WorkspaceSettingsNotFoundError(workspace_id)
                raise ValueError("missing workspace metadata")
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            with os.fdopen(os.open(metadata, flags), encoding="utf-8") as file:
                if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                    raise ValueError("metadata is not a regular file")
                data = json.load(file)
            value = data["path"]
            if not isinstance(value, str) or not value or not Path(value).is_absolute():
                raise ValueError("invalid workspace path")
            canonical = Path(value)
            if workspace_storage_directory(self.data_root, canonical).name != workspace_id:
                raise ValueError("workspace path does not match its ID")
            if canonical != canonical.resolve():
                raise ValueError("workspace path is not canonical")
            return canonical
        except WorkspaceSettingsNotFoundError:
            raise
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            raise WorkspaceSettingsError(f"Invalid or missing workspace metadata at {metadata}: {exc}") from exc

    def require_known_id(self, workspace_id: str) -> None:
        """Verify workspace_id has valid app-owned settings or workspace metadata."""
        settings_path = self._path_for_id(workspace_id)
        if self._read(settings_path) is not None:
            return
        self.resolve_by_id(workspace_id)

    def load_by_id(self, workspace_id: str) -> WorkspaceSettings:
        settings = self._read(self._path_for_id(workspace_id))
        if settings is None:
            raise WorkspaceSettingsNotFoundError(workspace_id)
        return settings

    def save_by_id(self, workspace_id: str, settings: WorkspaceSettings) -> None:
        self._write(self._path_for_id(workspace_id), settings, mode="replace")

    def _write(
        self, path: Path, settings: WorkspaceSettings, *, mode: Literal["create", "replace", "upsert"],
    ) -> None:
        try:
            validated = WorkspaceSettings.model_validate(settings.model_dump(warnings=False))
        except ValidationError as exc:
            raise WorkspaceSettingsError(f"Invalid workspace settings for {path}: {exc}") from exc

        try:
            # History deletion can rmdir an empty workspace namespace between
            # mkdir and temp-file creation. Once created, the temp file keeps
            # the namespace non-empty until settings.json is published.
            for attempt in range(2):
                self._check_directories(path)
                if mode == "replace":
                    if not self._has_regular_file(path):
                        raise WorkspaceSettingsNotFoundError(path.parent.name)
                else:
                    if mode == "upsert":
                        self._has_regular_file(path)
                    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                try:
                    file = NamedTemporaryFile(
                        mode="w", encoding="utf-8", dir=path.parent, prefix=".settings-", delete=False,
                    )
                except FileNotFoundError:
                    if attempt:
                        raise
                    continue
                temporary = Path(file.name)
                try:
                    with file:
                        json.dump(validated.model_dump(mode="json"), file, indent=2)
                        file.write("\n")
                        file.flush()
                        os.fsync(file.fileno())
                    if mode == "create":
                        # Publish the complete file only if the name is still
                        # free. A competing registration or edit wins otherwise.
                        try:
                            os.link(temporary, path)
                        except FileExistsError:
                            pass
                    else:
                        temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
                return
        except (OSError, RuntimeError, ValueError) as exc:
            raise WorkspaceSettingsError(f"Could not save workspace settings for {path}: {exc}") from exc

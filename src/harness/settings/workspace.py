"""Persist tool settings in the same app-data namespace as workspace transcripts."""

import json
import os
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, model_validator

from harness.session_events.transcript_store import application_storage_root, workspace_storage_directory


_ToolName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]+$")]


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


class WorkspaceSettings(BaseModel):
    """Workspace tool policy; membership in the live catalog is checked by the API."""

    model_config = ConfigDict(extra="forbid", strict=True, revalidate_instances="always")

    disabled_tools: list[_ToolName] = Field(default_factory=list)
    tool_approval: ToolApprovalPolicy = Field(default_factory=ToolApprovalPolicy)

    @field_validator("disabled_tools")
    @classmethod
    def _normalize_disabled_tools(cls, names: list[str]) -> list[str]:
        return sorted(set(names))


class WorkspaceSettingsError(RuntimeError):
    """The workspace settings could not be loaded or saved safely."""


class WorkspaceSettingsStore:
    def __init__(self, data_root: Path) -> None:
        try:
            self.data_root = application_storage_root(data_root)
        except (OSError, RuntimeError, ValueError) as exc:
            raise WorkspaceSettingsError(f"Invalid workspace settings data root: {data_root}") from exc

    def _path(self, workspace_root: str | Path) -> Path:
        # Verify it still names a real directory. API-specific access checks and
        # catalog validation stay at the API boundary.
        return workspace_storage_directory(
            self.data_root, workspace_root, require_directory=True,
        ) / "settings.json"

    @staticmethod
    def _has_regular_file(path: Path) -> bool:
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            return False
        if not stat.S_ISREG(mode):
            raise ValueError(f"Unsafe workspace settings file: {path} (expected a regular file, not a link)")
        return True

    def load(self, workspace_root: str | Path) -> WorkspaceSettings:
        try:
            path = self._path(workspace_root)
            if not self._has_regular_file(path):
                return WorkspaceSettings()
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            with os.fdopen(os.open(path, flags), encoding="utf-8") as file:
                if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                    raise ValueError(f"Unsafe workspace settings file: {path}")
                data = file.read()
        except (OSError, RuntimeError, ValueError) as exc:
            raise WorkspaceSettingsError(f"Could not read workspace settings for {workspace_root}: {exc}") from exc

        try:
            settings = WorkspaceSettings.model_validate_json(data)
            if "disabled_tools" not in settings.model_fields_set:
                raise ValueError("missing disabled_tools field")
            return settings
        except ValueError as exc:
            raise WorkspaceSettingsError(f"Invalid workspace settings in {path}: {exc}") from exc

    def save(self, workspace_root: str | Path, settings: WorkspaceSettings) -> None:
        try:
            validated = WorkspaceSettings.model_validate(settings)
        except ValidationError as exc:
            raise WorkspaceSettingsError(f"Invalid workspace settings for {workspace_root}: {exc}") from exc

        try:
            # History deletion can rmdir an empty workspace namespace between
            # mkdir and temp-file creation. Once created, the temp file keeps
            # the namespace non-empty until it is replaced by settings.json.
            for attempt in range(2):
                path = self._path(workspace_root)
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
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
                return
        except (OSError, RuntimeError, ValueError) as exc:
            raise WorkspaceSettingsError(f"Could not save workspace settings for {workspace_root}: {exc}") from exc

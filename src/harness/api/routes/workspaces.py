"""Workspace registration, settings, and app-owned data management."""

import base64
import binascii
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from harness.api.deps import get_session_store
from harness.api.local import require_local_settings_write
from harness.api.services.workspace_inspector import (
    checkout_branch,
    commit_and_push,
    detect_editors,
    get_machine_name,
    inspect_git,
    open_workspace_target,
)
from harness.api.store import SessionInUseError, SessionRepository
from harness.enums import SkillSource
from harness.settings.models import AgentSettings
from harness.settings.workspace import (
    DisabledSkillRef,
    SkillRiskCacheEntry,
    ToolApprovalPolicy,
    WorkspaceSettings,
    WorkspaceSettingsError,
    WorkspaceSettingsNotFoundError,
    WorkspaceSettingsStore,
)
from harness.skills import SkillRegistry
from harness.skills.risk_scan import compute_skill_sha256, scan_skill_risks
from harness.tools import ToolRegistry
from harness.workspaces.inspection import WorkspaceInspection, WorkspaceInspector

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


class RegisterWorkspaceRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


class RegisteredWorkspace(WorkspaceInspection):
    id: str
    settings: WorkspaceSettings


class WorkspaceSummary(BaseModel):
    id: str
    path: str


class WorkspaceList(BaseModel):
    items: list[WorkspaceSummary]


class SessionSummary(BaseModel):
    id: str = Field(description="Stable session identifier.")
    title: str = Field(description="First-user-message title, or New conversation before a user message.")
    created_at: datetime = Field(description="Immutable session creation time.")
    updated_at: datetime = Field(description="Time of the latest saved session activity.")


class WorkspaceSessionPage(BaseModel):
    items: list[SessionSummary] = Field(description="Lightweight session summaries; transcript messages are not loaded.")
    next_cursor: str | None = Field(description="Opaque cursor for the next page, or null when finished.")


class WorkspaceSkillTrustItem(BaseModel):
    name: str
    description: str
    source: SkillSource
    overrides_user_skill: bool
    risk_level: Literal["low", "medium", "high"] = "low"
    risk_findings: list[str] = Field(default_factory=list)
    content_sha256: str | None = None


class WorkspaceSkillsTrustResponse(BaseModel):
    trust_workspace_skills: bool | None
    workspace_skills: list[WorkspaceSkillTrustItem]


class EditorOption(BaseModel):
    id: str
    label: str


class WorkspaceGitStatus(BaseModel):
    is_git_repo: bool
    branch: str | None
    detached: bool
    upstream: str | None
    branches: list[str]
    ahead: int
    behind: int
    changed_files: int
    insertions: int
    deletions: int
    has_uncommitted_changes: bool


class WorkspaceInspectorResponse(BaseModel):
    machine_name: str
    workspace_path: str
    editors: list[EditorOption]
    git: WorkspaceGitStatus


class OpenWorkspaceRequest(BaseModel):
    target: Literal["finder", "vscode", "cursor", "zed", "windsurf"]


class CheckoutBranchRequest(BaseModel):
    branch: str = Field(min_length=1, max_length=1024)


class CommitPushRequest(BaseModel):
    message: str = ""
    stage_all: bool = True
    push: bool = True


class CommitPushResponse(BaseModel):
    committed: bool
    pushed: bool
    commit_sha: str | None
    branch: str | None
    error: str | None
    git: WorkspaceGitStatus


class WorkspaceSettingsPatch(BaseModel):
    """Partial update payload for workspace settings."""

    model_config = ConfigDict(extra="forbid", strict=True)

    disabled_tools: list[str] | None = None
    skill_sources: list[str] | None = None
    disabled_skills: list[dict[str, object]] | None = None
    trust_workspace_skills: bool | None = None
    tool_approval: ToolApprovalPolicy | None = None
    agent: AgentSettings | None = None
    compaction_threshold_ratio: float | None = None
    tail_preservation_ratio: float | None = None
    max_tool_output_chars: int | None = None
    hot_tail_messages: int | None = None
    max_skill_description_chars: int | None = None
    max_skill_catalog_chars: int | None = None
    skill_search_mode: Literal["hybrid", "keyword"] | None = None


_SKILL_TOOL_NAMES = frozenset({"load_skill", "search_skills", "run_skill_script"})


def _validate_unknown_tools(updated: WorkspaceSettings, current: WorkspaceSettings) -> None:
    # Obsolete names may round-trip in the same field, but not be newly added.
    catalog = ToolRegistry.builtin_tool_names() | _SKILL_TOOL_NAMES
    unknown = set(updated.disabled_tools) - catalog - set(current.disabled_tools)
    unknown |= set(updated.tool_approval.tools) - catalog - set(current.tool_approval.tools)
    if unknown:
        raise HTTPException(422, detail=f"Unknown tool names: {', '.join(sorted(unknown))}")


def _encode_cursor(item: SessionSummary) -> str:
    payload = json.dumps([item.created_at.isoformat(), item.id], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(payload).decode().rstrip("=")


def _decode_cursor(value: str) -> tuple[datetime, str]:
    try:
        payload = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        created_at, session_id = json.loads(payload)
        timestamp = datetime.fromisoformat(created_at)
        if timestamp.tzinfo is None or not isinstance(session_id, str) or not session_id:
            raise ValueError
        return timestamp, session_id
    except (binascii.Error, ValueError, TypeError, json.JSONDecodeError):
        raise HTTPException(400, "Invalid session cursor.") from None


@router.get("", response_model=WorkspaceList)
def list_workspaces(store: SessionRepository = Depends(get_session_store)) -> WorkspaceList:
    """List registered workspaces by path and ID, including unavailable project folders."""
    try:
        entries = WorkspaceSettingsStore(store.data_root).list_registered()
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, detail=str(exc)) from exc
    return WorkspaceList(items=[WorkspaceSummary(id=identifier, path=str(path)) for identifier, path in entries])


@router.post("", response_model=RegisteredWorkspace)
def register_workspace(
    body: RegisterWorkspaceRequest,
    request: Request,
    store: SessionRepository = Depends(get_session_store),
) -> RegisteredWorkspace:
    """Inspect a workspace and initialize settings if it has none."""
    require_local_settings_write(request)
    inspector = WorkspaceInspector(body.path)
    inspection = inspector.inspect()
    try:
        workspace_id, settings = WorkspaceSettingsStore(store.data_root).register(inspector.directory)
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, detail=str(exc)) from exc
    return RegisteredWorkspace(id=workspace_id, settings=settings, **inspection.model_dump())


@router.get("/{workspace_id}/settings", response_model=WorkspaceSettings)
def get_workspace_settings(
    workspace_id: str,
    store: SessionRepository = Depends(get_session_store),
) -> WorkspaceSettings:
    """Return settings for a known workspace ID, even if its folder is unavailable."""
    try:
        return WorkspaceSettingsStore(store.data_root).load_by_id(workspace_id)
    except WorkspaceSettingsNotFoundError:
        raise HTTPException(404, "Workspace not found.") from None
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, detail=str(exc)) from exc


@router.get(
    "/{workspace_id}/sessions", response_model=WorkspaceSessionPage,
    summary="List workspace sessions",
    description=(
        "Returns lightweight metadata only, ordered by created_at descending and then id descending. "
        "The opaque cursor continues that order without overlap. Missing legacy titles use New conversation; "
        "malformed or incomplete session metadata is skipped."
    ),
    responses={400: {"description": "Invalid cursor."}, 404: {"description": "Workspace not found."}},
)
def list_workspace_sessions(
    workspace_id: str,
    limit: int = Query(default=20, ge=1, le=100, description="Page size, from 1 to 100."),
    cursor: str | None = Query(default=None, max_length=1024,
                               description="Opaque next_cursor returned by the previous page."),
    store: SessionRepository = Depends(get_session_store),
) -> WorkspaceSessionPage:
    """List lightweight session metadata with stable created-time pagination."""
    try:
        WorkspaceSettingsStore(store.data_root).require_known_id(workspace_id)
        metadata = store.workspace_session_metadata(workspace_id)
    except WorkspaceSettingsNotFoundError:
        raise HTTPException(404, "Workspace not found.") from None
    except (WorkspaceSettingsError, OSError, ValueError) as exc:
        raise HTTPException(500, detail=str(exc)) from exc

    summaries = []
    for value in metadata:
        try:
            created_at = datetime.fromisoformat(value["created_at"])
            updated_at = datetime.fromisoformat(value["updated_at"])
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            if updated_at.tzinfo is None:
                updated_at = updated_at.replace(tzinfo=timezone.utc)
            summaries.append(SessionSummary(
                id=value["session_id"], title=value.get("title") or "New conversation",
                created_at=created_at, updated_at=updated_at,
            ))
        except (KeyError, ValueError, TypeError):
            continue
    summaries.sort(key=lambda item: (item.created_at, item.id), reverse=True)
    if cursor:
        boundary = _decode_cursor(cursor)
        summaries = [item for item in summaries if (item.created_at, item.id) < boundary]
    page = summaries[:limit]
    next_cursor = _encode_cursor(page[-1]) if len(summaries) > limit and page else None
    return WorkspaceSessionPage(items=page, next_cursor=next_cursor)


@router.put("/{workspace_id}/settings", response_model=WorkspaceSettings)
def update_workspace_settings(
    workspace_id: str,
    body: WorkspaceSettings,
    request: Request,
    store: SessionRepository = Depends(get_session_store),
) -> WorkspaceSettings:
    """Replace settings for subsequent runs in a known workspace."""
    require_local_settings_write(request)
    try:
        settings_store = WorkspaceSettingsStore(store.data_root)
        current = settings_store.load_by_id(workspace_id)
        _validate_unknown_tools(body, current)
        settings_store.save_by_id(workspace_id, body)
    except WorkspaceSettingsNotFoundError:
        raise HTTPException(404, "Workspace not found.") from None
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, detail=str(exc)) from exc
    return body


@router.patch("/{workspace_id}/settings", response_model=WorkspaceSettings)
def patch_workspace_settings(
    workspace_id: str,
    body: WorkspaceSettingsPatch,
    request: Request,
    store: SessionRepository = Depends(get_session_store),
) -> WorkspaceSettings:
    """Partially update settings for subsequent runs in a known workspace."""
    require_local_settings_write(request)
    try:
        settings_store = WorkspaceSettingsStore(store.data_root)
        current = settings_store.load_by_id(workspace_id)
        merged = current.model_dump()
        merged.update(body.model_dump(exclude_unset=True))
        try:
            updated = WorkspaceSettings.model_validate(merged)
        except ValidationError as exc:
            raise HTTPException(422, detail=exc.errors()) from None
        _validate_unknown_tools(updated, current)
        settings_store.save_by_id(workspace_id, updated)
    except WorkspaceSettingsNotFoundError:
        raise HTTPException(404, "Workspace not found.") from None
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, detail=str(exc)) from exc
    return updated


@router.get("/{workspace_id}/skills-trust", response_model=WorkspaceSkillsTrustResponse)
def get_workspace_skills_trust(
    workspace_id: str,
    store: SessionRepository = Depends(get_session_store),
) -> WorkspaceSkillsTrustResponse:
    """Return workspace skill trust status and a preview of workspace-scoped skills."""
    try:
        settings_store = WorkspaceSettingsStore(store.data_root)
        settings = settings_store.load_by_id(workspace_id)
        workspace_path = settings_store.resolve_by_id(workspace_id)
    except WorkspaceSettingsNotFoundError:
        raise HTTPException(404, "Workspace not found.") from None
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, detail=str(exc)) from exc

    previews = SkillRegistry().discover_workspace_skills_preview(
        workspace_path,
        sources=settings.skill_sources,
    )
    items: list[WorkspaceSkillTrustItem] = []
    cache_changed = False
    for item in previews:
        skill_path = workspace_path / f".{item.source.value}" / "skills" / item.name / "SKILL.md"
        risk_level: Literal["low", "medium", "high"] = "low"
        risk_findings: list[str] = []
        content_sha256: str | None = None
        if skill_path.is_file():
            content_sha256 = compute_skill_sha256(skill_path)
            cache_key = f"{item.source.value}:{item.name}"
            cached = settings.skill_risk_cache.get(cache_key)
            if cached is not None and cached.content_sha256 == content_sha256:
                risk_level = cached.risk_level
                risk_findings = list(cached.findings)
            else:
                report = scan_skill_risks(skill_path)
                content_sha256 = report.content_sha256
                risk_level = report.risk_level
                risk_findings = list(report.findings)
                settings.skill_risk_cache[cache_key] = SkillRiskCacheEntry(
                    content_sha256=content_sha256,
                    risk_level=risk_level,
                    findings=risk_findings,
                )
                cache_changed = True
        items.append(
            WorkspaceSkillTrustItem(
                name=item.name,
                description=item.description,
                source=item.source,
                overrides_user_skill=item.overrides_user_skill,
                risk_level=risk_level,
                risk_findings=risk_findings,
                content_sha256=content_sha256,
            )
        )
    if cache_changed:
        try:
            settings_store.save(workspace_path, settings)
        except WorkspaceSettingsError as exc:
            raise HTTPException(500, detail=str(exc)) from exc
    return WorkspaceSkillsTrustResponse(
        trust_workspace_skills=settings.trust_workspace_skills,
        workspace_skills=items,
    )


def _resolve_workspace_path(workspace_id: str, store: SessionRepository) -> Path:
    try:
        return WorkspaceSettingsStore(store.data_root).resolve_by_id(workspace_id)
    except WorkspaceSettingsNotFoundError:
        raise HTTPException(404, "Workspace not found.") from None
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, detail=str(exc)) from exc


@router.get("/{workspace_id}/inspector", response_model=WorkspaceInspectorResponse)
def get_workspace_inspector(
    workspace_id: str,
    store: SessionRepository = Depends(get_session_store),
) -> WorkspaceInspectorResponse:
    """Return host metadata, available editors, and Git status for a workspace."""
    workspace_path = _resolve_workspace_path(workspace_id, store)
    return WorkspaceInspectorResponse(
        machine_name=get_machine_name(),
        workspace_path=str(workspace_path),
        editors=[EditorOption(**editor) for editor in detect_editors()],
        git=WorkspaceGitStatus(**inspect_git(workspace_path)),
    )


@router.post("/{workspace_id}/open")
def open_workspace(
    workspace_id: str,
    body: OpenWorkspaceRequest,
    request: Request,
    store: SessionRepository = Depends(get_session_store),
) -> dict[str, bool | str]:
    """Open a registered workspace in Finder or a supported local editor."""
    require_local_settings_write(request)
    workspace_path = _resolve_workspace_path(workspace_id, store)
    open_workspace_target(workspace_path, body.target)
    return {"opened": True, "target": body.target}


@router.post("/{workspace_id}/git/checkout")
def checkout_workspace_branch(
    workspace_id: str,
    body: CheckoutBranchRequest,
    request: Request,
    store: SessionRepository = Depends(get_session_store),
) -> dict[str, str | None | WorkspaceGitStatus]:
    """Switch a workspace Git repository to an existing local branch."""
    require_local_settings_write(request)
    workspace_path = _resolve_workspace_path(workspace_id, store)
    updated = checkout_branch(workspace_path, body.branch)
    return {"branch": updated["branch"], "git": WorkspaceGitStatus(**updated)}


@router.post("/{workspace_id}/git/commit-push", response_model=CommitPushResponse)
def commit_and_push_workspace(
    workspace_id: str,
    body: CommitPushRequest,
    request: Request,
    store: SessionRepository = Depends(get_session_store),
) -> CommitPushResponse:
    """Commit uncommitted changes and optionally push commits for a workspace."""
    require_local_settings_write(request)
    workspace_path = _resolve_workspace_path(workspace_id, store)
    result = commit_and_push(
        workspace_path,
        message=body.message,
        stage_all=body.stage_all,
        push=body.push,
    )
    return CommitPushResponse(
        committed=result["committed"],
        pushed=result["pushed"],
        commit_sha=result["commit_sha"],
        branch=result["branch"],
        error=result["error"],
        git=WorkspaceGitStatus(**result["git"]),
    )


@router.delete("/{workspace_id}")
def delete_workspace(
    workspace_id: str,
    request: Request,
    store: SessionRepository = Depends(get_session_store),
) -> dict[str, list[str]]:
    """Delete all harness-owned data for an ID, never the project's files."""
    require_local_settings_write(request)
    try:
        deleted = store.delete_workspace(workspace_id)
    except SessionInUseError:
        raise HTTPException(409, detail={"error": "run_in_progress"}) from None
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "Workspace not found.") from None
    except OSError as exc:
        raise HTTPException(500, "Could not delete workspace data.") from exc
    return {"deleted_session_ids": deleted}

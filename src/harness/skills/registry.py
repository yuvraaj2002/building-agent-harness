"""Index skills and look up metadata or instructions by name."""

from collections.abc import Collection
from pathlib import Path
import logging
import re
import threading
from typing import cast

import yaml
from skills_ref.validator import validate_metadata

from harness.skills.skills_config import (
    InvalidSkill,
    MAX_SKILL_BYTES,
    Skill,
    SkillScope,
    SkillSource,
    WorkspaceSkillPreview,
)
from harness.types.tool_result import ToolError

CLAUDE_FRONTMATTER_FIELDS = frozenset({
    "disable-model-invocation", "user-invocable", "allowed-tools", "argument-hint",
    "context", "agent", "model", "hooks", "effort", "shell",
})
_ALLOWED_TOOL_TOKEN_RE = re.compile(r"[^,\s()]+(?:\([^)]*\))?")
logger = logging.getLogger(__name__)

_CacheKey = tuple[Path, SkillScope, SkillSource]
_DirFingerprint = tuple[bool, int | None, tuple[tuple[str, int | None, int | None], ...]]
_ShadowSnapshot = tuple[
    tuple[str, SkillScope, SkillSource, tuple[tuple[SkillScope, SkillSource], ...]],
    ...,
]

_SKILL_CACHE_LOCK = threading.Lock()
_SKILL_CACHE: dict[_CacheKey, tuple[_DirFingerprint, dict[str, Skill], tuple[InvalidSkill, ...]]] = {}
_LAST_LOGGED_SHADOWS: dict[Path | None, _ShadowSnapshot] = {}


class _OversizedSkillError(ValueError):
    """Raised when a SKILL.md file exceeds MAX_SKILL_BYTES."""

    def __init__(self, message: str, *, size_bytes: int) -> None:
        super().__init__(message)
        self.size_bytes = size_bytes


def _source_fingerprint(directory: Path | None) -> _DirFingerprint:
    """Build a cheap deterministic fingerprint for one skills source directory."""
    if directory is None:
        return (False, None, ())
    try:
        dir_stat = directory.stat()
        entries: list[tuple[str, int | None, int | None]] = []
        for child in directory.iterdir():
            skill_file = child / "SKILL.md"
            try:
                st = skill_file.stat()
            except OSError:
                entries.append((child.name, None, None))
            else:
                entries.append((child.name, st.st_mtime_ns, st.st_size))
    except OSError:
        return (False, None, ())
    entries.sort()
    return (True, dir_stat.st_mtime_ns, tuple(entries))


class SkillRegistry:
    def __init__(self) -> None:
        self._skills: dict[str, Skill] = {}
        self._shadows: dict[str, list[Skill]] = {}
        self._disabled_skills: list[Skill] = []
        self._invalid_skills: list[InvalidSkill] = []

    @classmethod
    def clear_cache(cls) -> None:
        """Clear the shared module-level skill discovery cache."""
        with _SKILL_CACHE_LOCK:
            _SKILL_CACHE.clear()
            _LAST_LOGGED_SHADOWS.clear()

    @property
    def shadowed_skills(self) -> dict[str, tuple[Skill, ...]]:
        """Return shadowed copies keyed by winning skill name in precedence order."""
        return {name: tuple(items) for name, items in self._shadows.items()}

    def shadows_for(self, name: str) -> tuple[Skill, ...]:
        """Return shadowed copies for a winning skill name in precedence order."""
        return tuple(self._shadows.get(name, ()))

    @property
    def disabled_skills(self) -> tuple[Skill, ...]:
        """Return skills skipped during the last discovery due to disabled_skills."""
        return tuple(self._disabled_skills)

    @property
    def invalid_skills(self) -> tuple[InvalidSkill, ...]:
        """Return skills skipped during the last discovery due to validation or size errors."""
        return tuple(self._invalid_skills)

    _CANONICAL_SOURCES: tuple[tuple[str, SkillSource], ...] = (
        (".agents", SkillSource.AGENTS),
        (".claude", SkillSource.CLAUDE),
        (".codex", SkillSource.CODEX),
    )

    def _scan_scope_source(
        self,
        root: Path,
        *,
        scope: SkillScope,
        source: SkillSource,
        folder: str,
    ) -> tuple[dict[str, Skill], tuple[InvalidSkill, ...]]:
        directory = root / folder / "skills"
        resolved_dir: Path | None = None
        if directory.exists():
            resolved_dir = directory.resolve(strict=True)
            if not resolved_dir.is_relative_to(root):
                label = "project root" if scope == "workspace" else "user home"
                raise ValueError(f"skills directory escapes the {label}")
        fingerprint = _source_fingerprint(resolved_dir)
        cache_key: _CacheKey = (root, scope, source)
        with _SKILL_CACHE_LOCK:
            cached = _SKILL_CACHE.get(cache_key)
        if cached is not None and cached[0] == fingerprint:
            return cached[1], cached[2]
        self._invalid_skills = []
        if resolved_dir is not None and fingerprint[0]:
            source_skills = self._scan_directory(
                resolved_dir, scope=scope, source=source, skip_invalid=True,
            )
            source_invalid = tuple(self._invalid_skills)
        else:
            source_skills = {}
            source_invalid = ()
        with _SKILL_CACHE_LOCK:
            _SKILL_CACHE[cache_key] = (fingerprint, source_skills, source_invalid)
        return source_skills, source_invalid

    def discover_skills(
        self,
        workspace: str | Path | None,
        *,
        sources: Collection[SkillSource] | None = None,
        disabled_skills: Collection[tuple[str, SkillScope, SkillSource]] = (),
        include_workspace_skills: bool = True,
    ) -> dict[str, Skill]:
        """Discover skills in precedence order, keeping the first name found."""
        skills: dict[str, Skill] = {}
        shadows: dict[str, list[Skill]] = {}
        disabled_found: list[Skill] = []
        invalid_found: list[InvalidSkill] = []
        allowed_sources = set(sources) if sources is not None else None
        disabled_keys: set[tuple[str, SkillScope, SkillSource]] = {
            (name, scope, source) for name, scope, source in disabled_skills
        }
        workspace_root: Path | None = None
        scopes: list[tuple[Path, SkillScope]] = []
        if include_workspace_skills and workspace is not None:
            root = Path(workspace).expanduser().resolve()
            if root.is_dir():
                workspace_root = root
                scopes.append((root, SkillScope.WORKSPACE))
        scopes.append((Path.home().resolve(), SkillScope.USER))
        for root, scope in scopes:
            for folder, source in self._CANONICAL_SOURCES:
                if allowed_sources is not None and source not in allowed_sources:
                    continue
                source_skills, source_invalid = self._scan_scope_source(
                    root, scope=scope, source=source, folder=folder,
                )
                invalid_found.extend(source_invalid)
                for name, skill in source_skills.items():
                    if (name, scope, source) in disabled_keys:
                        disabled_found.append(skill)
                        continue
                    if name in skills:
                        shadows.setdefault(name, []).append(skill)
                    else:
                        skills[name] = skill
        self._skills = skills
        self._shadows = shadows
        self._disabled_skills = disabled_found
        self._invalid_skills = invalid_found
        self._log_shadow_collisions(workspace_root, skills, shadows)
        return skills

    def discover_workspace_skills_preview(
        self,
        workspace: str | Path | None,
        *,
        sources: Collection[SkillSource] | None = None,
    ) -> list[WorkspaceSkillPreview]:
        """Inspect workspace skills without mutating registry state or trusting them."""
        if workspace is None:
            return []
        root = Path(workspace).expanduser().resolve()
        if not root.is_dir():
            return []
        allowed_sources = set(sources) if sources is not None else None
        scanner = SkillRegistry()
        user_skill_names: set[str] = set()
        user_root = Path.home().resolve()
        for folder, source in self._CANONICAL_SOURCES:
            if allowed_sources is not None and source not in allowed_sources:
                continue
            source_skills, _ = scanner._scan_scope_source(
                user_root, scope=SkillScope.USER, source=source, folder=folder,
            )
            user_skill_names.update(source_skills)

        seen_workspace: set[str] = set()
        previews: list[WorkspaceSkillPreview] = []
        for folder, source in self._CANONICAL_SOURCES:
            if allowed_sources is not None and source not in allowed_sources:
                continue
            source_skills, _ = scanner._scan_scope_source(
                root, scope=SkillScope.WORKSPACE, source=source, folder=folder,
            )
            for name, skill in source_skills.items():
                if name in seen_workspace:
                    continue
                seen_workspace.add(name)
                previews.append(
                    WorkspaceSkillPreview(
                        name=skill.name,
                        description=skill.description,
                        source=skill.source,
                        overrides_user_skill=(name in user_skill_names),
                    )
                )
        return previews

    @staticmethod
    def _log_shadow_collisions(
        workspace_root: Path | None,
        skills: dict[str, Skill],
        shadows: dict[str, list[Skill]],
    ) -> None:
        snapshot: _ShadowSnapshot = tuple(
            (
                name,
                skills[name].scope,
                skills[name].source,
                tuple((shadowed.scope, shadowed.source) for shadowed in shadowed_list),
            )
            for name, shadowed_list in sorted(shadows.items())
        )
        with _SKILL_CACHE_LOCK:
            previous = _LAST_LOGGED_SHADOWS.get(workspace_root)
            changed = snapshot != previous
            if changed:
                _LAST_LOGGED_SHADOWS[workspace_root] = snapshot
        if not snapshot:
            return
        log_fn = logger.info if changed else logger.debug
        for name, winner_scope, winner_source, shadowed_refs in snapshot:
            log_fn(
                "Skill '%s' (%s/%s) shadows %s",
                name,
                winner_scope,
                winner_source,
                ", ".join(f"{s_scope}/{s_source}" for s_scope, s_source in shadowed_refs),
                extra={
                    "event": "skill_shadowed",
                    "skill_name": name,
                    "winner": {"scope": str(winner_scope), "source": str(winner_source)},
                    "shadows": [
                        {"scope": str(s_scope), "source": str(s_source)}
                        for s_scope, s_source in shadowed_refs
                    ],
                },
            )

    def _scan_directory(
        self, root: Path, *, scope: SkillScope, source: SkillSource = SkillSource.AGENTS,
        skip_invalid: bool = False,
    ) -> dict[str, Skill]:
        root = root.resolve(strict=True)
        skills: dict[str, Skill] = {}
        scan_invalid: list[InvalidSkill] = []
        for directory in sorted(root.iterdir()):
            path = directory / "SKILL.md"
            if not path.is_file():
                continue
            try:
                if not path.resolve().is_relative_to(root):
                    raise ValueError(f"{path}: skill file escapes the skills root")
                size_bytes = path.stat().st_size
                if size_bytes > MAX_SKILL_BYTES:
                    raise _OversizedSkillError(
                        f"skill file exceeds {MAX_SKILL_BYTES} bytes ({size_bytes} bytes)",
                        size_bytes=size_bytes,
                    )
                metadata = self._read_frontmatter(path)
                # Claude extensions can also appear in shared .agents skills.
                standard_metadata = {
                    key: value for key, value in metadata.items()
                    if key not in CLAUDE_FRONTMATTER_FIELDS
                }
                errors = validate_metadata(standard_metadata, directory)
                if errors:
                    raise ValueError(", ".join(errors))
                if metadata["name"] != directory.name or not directory.name.isascii():
                    raise ValueError("invalid skill name or directory name mismatch")
                description = cast(str, metadata["description"]).strip()
                disable_model_invocation = bool(metadata.get("disable-model-invocation", False))
                user_invocable = bool(metadata.get("user-invocable", True))
                allowed_tools = self._parse_allowed_tools(metadata.get("allowed-tools"))
            except (ValueError, OSError, yaml.YAMLError) as exc:
                if skip_invalid:
                    logger.warning("Skipping invalid skill %s: %s", path, exc)
                    scan_invalid.append(
                        InvalidSkill(
                            name=directory.name,
                            scope=scope,
                            source=source,
                            reason=str(exc),
                            size_bytes=exc.size_bytes if isinstance(exc, _OversizedSkillError) else None,
                            max_bytes=MAX_SKILL_BYTES if isinstance(exc, _OversizedSkillError) else None,
                        )
                    )
                    continue
                raise ValueError(f"{path}: {exc}") from exc
            skills[directory.name] = Skill(
                directory.name,
                description,
                path,
                scope,
                root,
                source,
                disable_model_invocation=disable_model_invocation,
                user_invocable=user_invocable,
                allowed_tools=allowed_tools,
            )
        self._invalid_skills = scan_invalid
        return skills

    @staticmethod
    def _parse_allowed_tools(raw: object) -> tuple[str, ...]:
        """Parse frontmatter allowed-tools into a deduplicated tuple of base tool names."""
        if raw is None:
            return ()
        if isinstance(raw, str):
            tokens = _ALLOWED_TOOL_TOKEN_RE.findall(raw)
        elif isinstance(raw, list):
            tokens = []
            for item in raw:
                if not isinstance(item, str):
                    raise ValueError("allowed-tools entries must be strings")
                tokens.extend(_ALLOWED_TOOL_TOKEN_RE.findall(item))
        else:
            raise ValueError("allowed-tools must be a string or list of strings")

        normalized: list[str] = []
        for token in tokens:
            base = token.split("(", 1)[0].strip()
            if base:
                normalized.append(base)
        return tuple(dict.fromkeys(normalized))

    @staticmethod
    def _read_frontmatter(path: Path) -> dict[str, object]:
        with path.open("rb") as file:
            data = file.read(MAX_SKILL_BYTES + 1)
        if len(data) > MAX_SKILL_BYTES:
            raise ValueError(f"skill file exceeds {MAX_SKILL_BYTES} bytes")
        lines = data.decode("utf-8").replace("\r\n", "\n").splitlines(keepends=True)
        if not lines or lines[0].rstrip("\n") != "---":
            raise ValueError("expected YAML frontmatter at the start of the file")
        frontmatter_lines: list[str] = []
        for line in lines[1:]:
            if line.rstrip("\n") == "---":
                metadata = yaml.safe_load("".join(frontmatter_lines))
                if not isinstance(metadata, dict):
                    raise ValueError("frontmatter must be a YAML mapping")
                if any(not isinstance(key, str) for key in metadata):
                    raise ValueError("frontmatter field names must be strings")
                return metadata
            frontmatter_lines.append(line)
        raise ValueError("missing closing frontmatter delimiter")

    def load_skill_instructions(self, name: str) -> str:
        skill = self._skills.get(name)
        if skill is None:
            raise ToolError("not_found", f"unknown skill: {name}")
        path = skill.path.resolve(strict=True)
        if not path.is_relative_to(skill.root):
            raise ToolError("path_outside_workspace", f"skill file escapes the skills root: {name}")
        if not path.is_file():
            raise ToolError("wrong_path_type", f"skill path must be a regular file: {name}")
        with path.open("rb") as file:
            data = file.read(MAX_SKILL_BYTES + 1)
        if len(data) > MAX_SKILL_BYTES:
            raise ToolError("invalid_arguments", f"skill file exceeds {MAX_SKILL_BYTES} bytes: {name}")
        text = data.decode("utf-8").replace("\r\n", "\n")
        opening, _, remainder = text.partition("\n")
        _, delimiter, instructions = (remainder + "\n").partition("\n---\n")
        if opening != "---" or not delimiter:
            raise ToolError("invalid_arguments", f"invalid skill frontmatter: {name}")
        return instructions.strip()

    def list_skill_resources(self, name: str, *, limit: int = 50) -> list[str]:
        """Return sorted relative POSIX paths of bundled files in a skill directory."""
        skill = self._skills.get(name)
        if skill is None:
            raise ToolError("not_found", f"unknown skill: {name}")
        skill_dir = skill.path.parent.resolve(strict=True)
        if not skill_dir.is_relative_to(skill.root):
            raise ToolError("path_outside_workspace", f"skill directory escapes the skills root: {name}")
        resources: list[str] = []
        for entry in skill_dir.rglob("*"):
            try:
                resolved = entry.resolve(strict=True)
            except OSError:
                continue
            if not resolved.is_relative_to(skill_dir) or not resolved.is_file():
                continue
            rel = entry.relative_to(skill_dir).as_posix()
            if rel == "SKILL.md":
                continue
            resources.append(rel)
        return sorted(resources)[:limit]

    def load_skill_resource(self, name: str, resource_path: str) -> str:
        """Read a bundled resource file from a discovered skill directory."""
        skill = self._skills.get(name)
        if skill is None:
            raise ToolError("not_found", f"unknown skill: {name}")
        if not resource_path or Path(resource_path).is_absolute():
            raise ToolError("invalid_arguments", "resource_path must be a non-empty relative path")
        skill_dir = skill.path.parent.resolve(strict=True)
        if not skill_dir.is_relative_to(skill.root):
            raise ToolError("path_outside_workspace", f"skill directory escapes the skills root: {name}")
        try:
            target = (skill_dir / resource_path).resolve(strict=True)
        except FileNotFoundError as exc:
            raise ToolError("not_found", f"unknown skill resource: {resource_path}") from exc
        if not target.is_relative_to(skill_dir):
            raise ToolError("path_outside_workspace", f"resource path escapes skill directory: {resource_path}")
        if not target.is_file():
            raise ToolError("wrong_path_type", f"resource path must be a regular file: {resource_path}")
        with target.open("rb") as file:
            data = file.read(MAX_SKILL_BYTES + 1)
        if len(data) > MAX_SKILL_BYTES:
            raise ToolError("invalid_arguments", f"skill resource exceeds {MAX_SKILL_BYTES} bytes: {resource_path}")
        return data.decode("utf-8", errors="replace")

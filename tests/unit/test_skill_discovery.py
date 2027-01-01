from pathlib import Path

import pytest

from harness.skills import Skill, SkillRegistry
from harness.types.tool_result import ToolError


def test_discovers_skill_metadata_from_yaml(tmp_path: Path) -> None:
    skill = tmp_path / "review-changes"
    skill.mkdir()
    path = skill / "SKILL.md"
    path.write_text(
        "---\nname: review-changes\ndescription: >-\n"
        "  Review a diff\n  for regressions.\n---\nInstructions go here.\n",
        encoding="utf-8",
    )

    assert SkillRegistry()._scan_directory(tmp_path, scope="workspace") == {
        "review-changes": Skill("review-changes", "Review a diff for regressions.", path, "workspace", tmp_path.resolve())
    }


@pytest.mark.parametrize(
    "contents",
    [
        "---\nname: wrong-name\ndescription: Review changes.\n---\n",
        "---\nname: review-changes\ndescription: []\n---\n",
        "---\nname: review-changes\ndescription: Review changes.\n",
    ],
)
def test_reports_invalid_skill_path(tmp_path: Path, contents: str) -> None:
    directory = tmp_path / "review-changes"
    directory.mkdir()
    (directory / "SKILL.md").write_text(contents, encoding="utf-8")

    with pytest.raises(ValueError, match=r"review-changes/SKILL\.md"):
        SkillRegistry()._scan_directory(tmp_path, scope="workspace")


@pytest.mark.parametrize(
    ("field", "error"),
    [
        ("unknown-field: example", "Unexpected fields in frontmatter"),
        ("compatibility: " + "a" * 501, "Compatibility exceeds 500 character limit"),
    ],
)
def test_discovery_applies_reference_validation(tmp_path: Path, field: str, error: str) -> None:
    directory = tmp_path / "review-changes"
    directory.mkdir()
    (directory / "SKILL.md").write_text(
        f"---\nname: review-changes\ndescription: Review changes.\n{field}\n---\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=error):
        SkillRegistry()._scan_directory(tmp_path, scope="workspace")


def test_rejects_skill_file_outside_root(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    directory = root / "review-changes"
    directory.mkdir(parents=True)
    outside = tmp_path / "outside.md"
    outside.touch()
    (directory / "SKILL.md").symlink_to(outside)

    with pytest.raises(ValueError, match="escapes the skills root"):
        SkillRegistry()._scan_directory(root, scope="workspace")


def test_runtime_keeps_unselected_skills_out_of_model_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from harness.api.runtime_factory import build_runtime_for_session
    from harness.enums import RoleEnum
    from harness.types import Session
    from harness.types.message import Message

    directory = tmp_path / "review-changes"
    directory.mkdir()
    path = directory / "SKILL.md"
    path.write_text(
        "---\nname: review-changes\ndescription: Review changes.\n---\nDetailed instructions.\n",
        encoding="utf-8",
    )

    runtime, resources, _ = build_runtime_for_session(Session(id="skills-test"))
    try:
        body = runtime.adapter._request([Message(role=RoleEnum.USER, content="Inspect the workspace.")], runtime.adapter.model)
        prompt = body["messages"][0]["content"]
        assert "Review changes." not in prompt
        assert "Detailed instructions." not in prompt
        assert str(tmp_path) not in prompt
        assert all(tool["function"]["name"] != "load_skill" for tool in body.get("tools", []))
    finally:
        resources.close()


def test_load_rechecks_skill_path_after_discovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    root = tmp_path / ".agents" / "skills"
    directory = root / "review-changes"
    directory.mkdir(parents=True)
    path = directory / "SKILL.md"
    path.write_text(
        "---\nname: review-changes\ndescription: Review changes.\n---\nDetailed instructions.\n",
        encoding="utf-8",
    )
    registry = SkillRegistry()
    registry.discover_skills(tmp_path)
    outside = tmp_path / "outside.md"
    path.rename(outside)
    path.symlink_to(outside)

    with pytest.raises(ToolError, match="escapes the skills root") as exc:
        registry.load_skill_instructions("review-changes")
    assert exc.value.code == "path_outside_workspace"


def test_project_skills_are_discovered_from_agents_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    top_level_skill = tmp_path / "skills" / "demo"
    top_level_skill.mkdir(parents=True)
    (top_level_skill / "SKILL.md").write_text(
        "---\nname: demo\ndescription: Demo\n---\nInstructions.\n", encoding="utf-8",
    )

    registry = SkillRegistry()
    assert registry.discover_skills(tmp_path) == {}

    agents_skills = tmp_path / ".agents" / "skills"
    agents_skills.parent.mkdir()
    top_level_skill.parent.rename(agents_skills)
    registry.discover_skills(tmp_path)
    assert registry.load_skill_instructions("demo") == "Instructions."


def test_project_skills_must_stay_in_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    project = tmp_path / "project"
    agents = project / ".agents"
    agents.mkdir(parents=True)
    (agents / "skills").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="escapes the project root"):
        SkillRegistry().discover_skills(project)


def test_user_and_project_skills_are_combined(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    project = tmp_path / "project"
    home.mkdir()
    project.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    def write_skill(root: Path, name: str, body: str) -> None:
        directory = root / ".agents" / "skills" / name
        directory.mkdir(parents=True)
        (directory / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: {body}\n---\n{body}\n", encoding="utf-8",
        )

    write_skill(home, "personal", "Personal instructions")
    write_skill(home, "review", "User review")
    write_skill(project, "review", "Project review")
    write_skill(project, "local", "Local instructions")
    global_registry = SkillRegistry()
    global_registry.discover_skills(None)
    assert global_registry.load_skill_instructions("review") == "User review"
    registry = SkillRegistry()
    skills = registry.discover_skills(project)
    assert set(skills) == {"personal", "review", "local"}
    assert {name: skill.scope for name, skill in skills.items()} == {
        "personal": "user", "review": "workspace", "local": "workspace",
    }
    assert registry.load_skill_instructions("personal") == "Personal instructions"
    assert registry.load_skill_instructions("review") == "Project review"
    assert registry.load_skill_instructions("local") == "Local instructions"


def test_user_skills_recheck_their_own_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    directory = home / ".agents" / "skills" / "personal"
    directory.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: home)
    path = directory / "SKILL.md"
    path.write_text("---\nname: personal\ndescription: Personal\n---\nInstructions.\n", encoding="utf-8")
    registry = SkillRegistry()
    registry.discover_skills(None)
    outside = tmp_path / "outside.md"
    path.rename(outside)
    path.symlink_to(outside)
    with pytest.raises(ToolError, match="escapes the skills root"):
        registry.load_skill_instructions("personal")


def test_skill_sources_follow_scope_and_source_precedence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    locations = [
        (workspace, ".agents", "workspace", "agents"),
        (workspace, ".claude", "workspace", "claude"),
        (workspace, ".codex", "workspace", "codex"),
        (home, ".agents", "user", "agents"),
        (home, ".claude", "user", "claude"),
        (home, ".codex", "user", "codex"),
    ]
    for index, (root, folder, _, _) in enumerate(locations):
        # Each name occurs at this location and every lower-priority location.
        for name in ["shared", *(f"skill-{n}" for n in range(index + 1))]:
            directory = root / folder / "skills" / name
            directory.mkdir(parents=True)
            (directory / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: Example\n---\nLocation {index}.\n",
                encoding="utf-8",
            )
    registry = SkillRegistry()
    skills = registry.discover_skills(workspace)
    assert registry.load_skill_instructions("shared") == "Location 0."
    for index, (_, _, scope, source) in enumerate(locations):
        skill = skills[f"skill-{index}"]
        assert (skill.scope, skill.source) == (scope, source)
        assert registry.load_skill_instructions(skill.name) == f"Location {index}."


@pytest.mark.parametrize("folder", [".agents", ".claude", ".codex"])
def test_user_skill_directory_cannot_escape_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, folder: str,
) -> None:
    home = tmp_path / "home"
    directory = home / folder
    directory.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (directory / "skills").symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(Path, "home", lambda: home)
    with pytest.raises(ValueError, match="escapes the user home"):
        SkillRegistry().discover_skills(None)


def test_discovery_accepts_claude_fields_and_skips_invalid_skills(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    root = home / ".agents" / "skills"
    for name, extra in [("valid", "disable-model-invocation: true"), ("invalid", "unknown-field: x")]:
        directory = root / name
        directory.mkdir(parents=True)
        (directory / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: Example\n{extra}\n---\nInstructions.\n",
            encoding="utf-8",
        )
    monkeypatch.setattr(Path, "home", lambda: home)
    registry = SkillRegistry()
    assert set(registry.discover_skills(None)) == {"valid"}
    assert registry.load_skill_instructions("valid") == "Instructions."


def test_missing_workspace_still_lists_user_skills(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    directory = home / ".agents" / "skills" / "personal"
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(
        "---\nname: personal\ndescription: Personal\n---\nInstructions.\n", encoding="utf-8",
    )
    monkeypatch.setattr(Path, "home", lambda: home)
    assert set(SkillRegistry().discover_skills(tmp_path / "missing")) == {"personal"}


def test_message_request_accepts_only_skill_names_list() -> None:
    from pydantic import ValidationError
    from harness.api.schemas.sessions import CreateMessageRequest

    assert CreateMessageRequest(content="Hello").skill_names == []
    assert CreateMessageRequest(content="Hello", skill_names=["first", "second"]).skill_names == ["first", "second"]
    with pytest.raises(ValidationError):
        CreateMessageRequest(content="Hello", skill_name="first")
    with pytest.raises(ValidationError):
        CreateMessageRequest(content="Hello", skill_names=["a", "b", "c", "d"])


def test_multiple_selected_skills_are_loaded_in_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from harness.api.runtime_factory import build_runtime_for_session
    from harness.enums import RoleEnum
    from harness.types import Session
    from harness.types.message import Message
    from harness.types.tool_result import ToolError

    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr("harness.api.runtime_factory.provider_registry.create_model", lambda *args, **kwargs: object())
    for name in ("first", "second", "third", "fourth"):
        directory = tmp_path / ".agents" / "skills" / name
        directory.mkdir(parents=True)
        (directory / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: Skill {name}.\n---\nInstructions for {name}.\n",
            encoding="utf-8",
        )
    session = Session(id="multi-skill-test", workspace=str(tmp_path))
    runtime, _, _ = build_runtime_for_session(session, skill_names=["second", "first", "second"])
    _, _, _, messages = runtime._model_input([Message(role=RoleEnum.USER, content="Hello")])
    assert messages[0].content.index("Instructions for second") < messages[0].content.index("Instructions for first")
    assert "Instructions for third" not in messages[0].content
    with pytest.raises(ToolError, match="at most three"):
        build_runtime_for_session(session, skill_names=["first", "second", "third", "fourth"])


def test_discover_skills_reuses_cache_across_instances(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    skill_dir = workspace / ".agents" / "skills" / "alpha"
    home.mkdir()
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: alpha\ndescription: Alpha skill.\n---\nInstructions.\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(Path, "home", lambda: home)
    SkillRegistry.clear_cache()

    scan_calls = 0
    original_scan = SkillRegistry._scan_directory

    def counting_scan(self: SkillRegistry, root: Path, **kwargs: object) -> dict[str, Skill]:
        nonlocal scan_calls
        scan_calls += 1
        return original_scan(self, root, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(SkillRegistry, "_scan_directory", counting_scan)

    first = SkillRegistry().discover_skills(workspace)
    assert set(first) == {"alpha"}
    assert scan_calls == 1

    # Fresh SkillRegistry instance should hit the shared cache without re-scanning.
    second = SkillRegistry().discover_skills(workspace)
    assert second == first
    assert scan_calls == 1


def test_discover_skills_cache_invalidates_on_modify_add_delete_and_new_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import os
    import shutil

    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    SkillRegistry.clear_cache()

    # Initially no skills/ directory exists.
    assert SkillRegistry().discover_skills(workspace) == {}

    # Creating a previously missing skills/ directory invalidates the cached empty entry.
    alpha_dir = workspace / ".agents" / "skills" / "alpha"
    alpha_dir.mkdir(parents=True)
    alpha_file = alpha_dir / "SKILL.md"
    alpha_file.write_text(
        "---\nname: alpha\ndescription: Version 1.\n---\nBody 1.\n",
        encoding="utf-8",
    )
    skills = SkillRegistry().discover_skills(workspace)
    assert skills["alpha"].description == "Version 1."

    # Modifying SKILL.md invalidates the cache immediately.
    alpha_file.write_text(
        "---\nname: alpha\ndescription: Version 2.\n---\nBody 2.\n",
        encoding="utf-8",
    )
    st = alpha_file.stat()
    os.utime(alpha_file, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    skills = SkillRegistry().discover_skills(workspace)
    assert skills["alpha"].description == "Version 2."

    # Adding a new skill folder invalidates the cache immediately.
    beta_dir = workspace / ".agents" / "skills" / "beta"
    beta_dir.mkdir(parents=True)
    (beta_dir / "SKILL.md").write_text(
        "---\nname: beta\ndescription: Beta.\n---\nBeta body.\n",
        encoding="utf-8",
    )
    assert set(SkillRegistry().discover_skills(workspace)) == {"alpha", "beta"}

    # Deleting a skill folder invalidates the cache immediately.
    shutil.rmtree(beta_dir)
    assert set(SkillRegistry().discover_skills(workspace)) == {"alpha"}


def test_discover_skills_source_filtering_reuses_per_source_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from harness.enums import SkillSource

    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    SkillRegistry.clear_cache()

    for folder, desc in ((".agents", "from-agents"), (".claude", "from-claude")):
        d = workspace / folder / "skills" / "shared"
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(
            f"---\nname: shared\ndescription: {desc}\n---\nBody.\n",
            encoding="utf-8",
        )

    scan_calls = 0
    original_scan = SkillRegistry._scan_directory

    def counting_scan(self: SkillRegistry, root: Path, **kwargs: object) -> dict[str, Skill]:
        nonlocal scan_calls
        scan_calls += 1
        return original_scan(self, root, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(SkillRegistry, "_scan_directory", counting_scan)

    # Warm all sources once.
    all_skills = SkillRegistry().discover_skills(workspace)
    assert all_skills["shared"].description == "from-agents"
    assert scan_calls == 2

    # Filtering to CLAUDE only reuses the cached .claude entry with zero new scans.
    claude_only = SkillRegistry().discover_skills(workspace, sources=[SkillSource.CLAUDE])
    assert claude_only["shared"].description == "from-claude"
    assert scan_calls == 2

    # Mutating the returned dict must not corrupt the cache.
    claude_only.clear()
    after_mutation = SkillRegistry().discover_skills(workspace, sources=[SkillSource.CLAUDE])
    assert after_mutation["shared"].description == "from-claude"
    assert scan_calls == 2


def test_discover_skills_excludes_oversized_skill_and_records_invalid_skills(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import os
    from harness.enums import SkillScope, SkillSource
    from harness.skills import InvalidSkill, MAX_SKILL_BYTES

    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    SkillRegistry.clear_cache()

    oversized_dir = workspace / ".agents" / "skills" / "too-big"
    oversized_dir.mkdir(parents=True)
    oversized_file = oversized_dir / "SKILL.md"
    header = "---\nname: too-big\ndescription: Oversized skill.\n---\n"
    oversized_content = header + ("x" * (MAX_SKILL_BYTES + 100 - len(header.encode("utf-8"))))
    oversized_file.write_text(oversized_content, encoding="utf-8")

    ok_dir = workspace / ".agents" / "skills" / "small"
    ok_dir.mkdir(parents=True)
    (ok_dir / "SKILL.md").write_text(
        "---\nname: small\ndescription: Small skill.\n---\nBody.\n",
        encoding="utf-8",
    )

    registry = SkillRegistry()
    discovered = registry.discover_skills(workspace)
    assert set(discovered) == {"small"}
    assert len(registry.invalid_skills) == 1
    entry = registry.invalid_skills[0]
    assert isinstance(entry, InvalidSkill)
    assert entry.name == "too-big"
    assert entry.scope == SkillScope.WORKSPACE
    assert entry.source == SkillSource.AGENTS
    assert entry.size_bytes == oversized_file.stat().st_size
    assert entry.max_bytes == MAX_SKILL_BYTES
    assert entry.oversized is True
    assert str(MAX_SKILL_BYTES) in entry.reason

    # Fresh SkillRegistry hitting the cache should still expose invalid_skills.
    cached_registry = SkillRegistry()
    assert set(cached_registry.discover_skills(workspace)) == {"small"}
    assert cached_registry.invalid_skills == (entry,)

    # Shrinking the file under MAX_SKILL_BYTES invalidates the cache and discovers it.
    oversized_file.write_text(
        "---\nname: too-big\ndescription: Now valid.\n---\nShort body.\n",
        encoding="utf-8",
    )
    st = oversized_file.stat()
    os.utime(oversized_file, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    updated_registry = SkillRegistry()
    assert set(updated_registry.discover_skills(workspace)) == {"small", "too-big"}
    assert updated_registry.invalid_skills == ()


def test_scan_directory_raises_for_oversized_skill_when_skip_invalid_false(tmp_path: Path) -> None:
    from harness.skills import MAX_SKILL_BYTES

    skill_dir = tmp_path / "too-big"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(
        "---\nname: too-big\ndescription: Oversized.\n---\n" + ("a" * MAX_SKILL_BYTES),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=f"exceeds {MAX_SKILL_BYTES} bytes"):
        SkillRegistry()._scan_directory(tmp_path, scope="workspace", skip_invalid=False)


def test_read_frontmatter_rejects_unbounded_file_missing_closing_delimiter(tmp_path: Path) -> None:
    from harness.skills import MAX_SKILL_BYTES

    skill_file = tmp_path / "SKILL.md"
    # Exceeds MAX_SKILL_BYTES and has no closing '---'
    skill_file.write_text("---\nname: unbounded\ndescription: " + ("a" * MAX_SKILL_BYTES), encoding="utf-8")

    with pytest.raises(ValueError, match=f"exceeds {MAX_SKILL_BYTES} bytes"):
        SkillRegistry._read_frontmatter(skill_file)

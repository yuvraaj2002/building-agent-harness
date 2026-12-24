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

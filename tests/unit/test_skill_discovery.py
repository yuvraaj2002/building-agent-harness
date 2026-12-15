from pathlib import Path

import pytest

from harness.skills import Skill, SkillRegistry, discover_skills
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

    assert discover_skills(tmp_path) == {
        "review-changes": Skill("review-changes", "Review a diff for regressions.", path)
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
        discover_skills(tmp_path)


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
        discover_skills(tmp_path)


def test_rejects_skill_file_outside_root(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    directory = root / "review-changes"
    directory.mkdir(parents=True)
    outside = tmp_path / "outside.md"
    outside.touch()
    (directory / "SKILL.md").symlink_to(outside)

    with pytest.raises(ValueError, match="escapes the skills root"):
        discover_skills(root)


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

    _, model, _ = build_runtime_for_session(Session(id="skills-test"))
    try:
        body = model._request([Message(role=RoleEnum.USER, content="Inspect the workspace.")], model.model, None)
        prompt = body["messages"][0]["content"]
        assert "Review changes." not in prompt
        assert "Detailed instructions." not in prompt
        assert str(tmp_path) not in prompt
        assert all(tool["function"]["name"] != "load_skill" for tool in body.get("tools", []))
    finally:
        model.close()


def test_load_rechecks_skill_path_after_discovery(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    directory = root / "review-changes"
    directory.mkdir(parents=True)
    path = directory / "SKILL.md"
    path.write_text(
        "---\nname: review-changes\ndescription: Review changes.\n---\nDetailed instructions.\n",
        encoding="utf-8",
    )
    registry = SkillRegistry(root)
    outside = tmp_path / "outside.md"
    path.rename(outside)
    path.symlink_to(outside)

    with pytest.raises(ToolError, match="escapes the skills root") as exc:
        registry.load("review-changes")
    assert exc.value.code == "path_outside_workspace"


def test_project_skills_are_discovered_from_agents_directory(tmp_path: Path) -> None:
    top_level_skill = tmp_path / "skills" / "demo"
    top_level_skill.mkdir(parents=True)
    (top_level_skill / "SKILL.md").write_text(
        "---\nname: demo\ndescription: Demo\n---\nInstructions.\n", encoding="utf-8",
    )

    assert SkillRegistry.from_project(tmp_path) is None

    agents_skills = tmp_path / ".agents" / "skills"
    agents_skills.parent.mkdir()
    top_level_skill.parent.rename(agents_skills)
    registry = SkillRegistry.from_project(tmp_path)
    assert registry is not None
    assert registry.load("demo") == "Instructions."


def test_project_skills_must_stay_in_project(tmp_path: Path) -> None:
    project = tmp_path / "project"
    agents = project / ".agents"
    agents.mkdir(parents=True)
    (agents / "skills").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="escapes the project root"):
        SkillRegistry.from_project(project)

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
    from harness.types import Session

    directory = tmp_path / "review-changes"
    directory.mkdir()
    path = directory / "SKILL.md"
    path.write_text(
        "---\nname: review-changes\ndescription: Review changes.\n---\nDetailed instructions.\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("HARNESS_SKILLS_DIR", str(tmp_path))
    _, model, _ = build_runtime_for_session(Session(id="skills-test"))
    try:
        body = model.request_body([])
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

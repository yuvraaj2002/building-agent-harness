from pathlib import Path

import pytest

from harness.skills import Skill, discover_skills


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

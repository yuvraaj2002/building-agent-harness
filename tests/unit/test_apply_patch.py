from pathlib import Path

import pytest

from harness.tools.apply_patch import make_apply_patch
from harness.types.tool_result import ToolError


CREATE = """\
diff --git a/new/file.txt b/new/file.txt
new file mode 100644
--- /dev/null
+++ b/new/file.txt
@@ -0,0 +1 @@
+created
"""

UPDATE = """\
--- a/edit.txt
+++ b/edit.txt
@@ -1,2 +1,2 @@
 keep
-before
+after
"""

DELETE = """\
--- a/delete.txt
+++ /dev/null
@@ -1 +0,0 @@
-delete
"""


def test_rejects_oversize_result_before_publishing_any_file(tmp_path, monkeypatch):
    monkeypatch.setattr('harness.tools.apply_patch.MAX_TARGET_BYTES', 10)
    (tmp_path / 'edit.txt').write_text('keep\n')
    oversized = '--- a/edit.txt\n+++ b/edit.txt\n@@ -1 +1,2 @@\n keep\n+too large\n'

    with pytest.raises(ToolError, match='patch result exceeds'):
        make_apply_patch(tmp_path)(CREATE + oversized)

    assert (tmp_path / 'edit.txt').read_text() == 'keep\n'
    assert not (tmp_path / 'new/file.txt').exists()


def test_applies_create_update_and_delete(tmp_path):
    (tmp_path / "edit.txt").write_text("keep\nbefore\n")
    (tmp_path / "delete.txt").write_text("delete\n")

    result = make_apply_patch(tmp_path)(CREATE + UPDATE + DELETE)

    assert result["paths"] == ["new/file.txt", "edit.txt", "delete.txt"]
    assert (tmp_path / "new/file.txt").read_text() == "created\n"
    assert (tmp_path / "edit.txt").read_text() == "keep\nafter\n"
    assert not (tmp_path / "delete.txt").exists()


def test_context_mismatch_leaves_all_targets_unchanged(tmp_path):
    (tmp_path / "edit.txt").write_text("keep\nchanged\n")
    (tmp_path / "delete.txt").write_text("delete\n")

    with pytest.raises(ToolError) as error:
        make_apply_patch(tmp_path)(CREATE + UPDATE + DELETE)

    assert error.value.code == "command_failed"
    assert not (tmp_path / "new").exists()
    assert (tmp_path / "edit.txt").read_text() == "keep\nchanged\n"
    assert (tmp_path / "delete.txt").read_text() == "delete\n"


@pytest.mark.parametrize("path", ["../outside", ".GIT/config", "link/file.txt"])
def test_rejects_paths_outside_workspace_and_git_metadata(tmp_path, path):
    root = tmp_path / "workspace"
    root.mkdir()
    (tmp_path / "file.txt").write_text("outside\n")
    (root / "link").symlink_to(tmp_path, target_is_directory=True)

    with pytest.raises(ToolError) as error:
        make_apply_patch(root)(CREATE.replace("new/file.txt", path))

    assert error.value.code == "path_outside_workspace"
    assert (tmp_path / "file.txt").read_text() == "outside\n"


def test_publish_io_error_restores_earlier_write_and_created_directories(tmp_path, monkeypatch):
    (tmp_path / "edit.txt").write_text("keep\nbefore\n")
    original_replace = Path.replace

    def fail_edit(source, target):
        if target.name == "edit.txt" and source.parent.name == "staged":
            raise OSError("simulated write failure")
        return original_replace(source, target)

    monkeypatch.setattr(Path, "replace", fail_edit)
    with pytest.raises(ToolError) as error:
        make_apply_patch(tmp_path)(CREATE + UPDATE)

    assert error.value.code == "io_error"
    assert not (tmp_path / "new").exists()
    assert (tmp_path / "edit.txt").read_text() == "keep\nbefore\n"


def test_symlink_added_during_publication_rolls_back_prior_files(tmp_path, monkeypatch):
    target = tmp_path / "edit.txt"
    target.write_text("keep\nbefore\n")
    original_replace = Path.replace

    def swap_edit_after_create(source, destination):
        result = original_replace(source, destination)
        if destination.name == "file.txt":
            target.unlink()
            target.symlink_to(tmp_path / "outside.txt")
        return result

    monkeypatch.setattr(Path, "replace", swap_edit_after_create)
    with pytest.raises(ToolError) as error:
        make_apply_patch(tmp_path)(CREATE + UPDATE)

    assert error.value.code == "io_error"
    assert not (tmp_path / "new").exists()
    assert target.is_symlink()
    assert not (tmp_path / "outside.txt").exists()

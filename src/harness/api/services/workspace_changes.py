"""List Git changes within a session's workspace."""

from pathlib import Path

from harness.api.services.files import WorkspaceFileService
from harness.api.store import SessionRepository
from harness.workspaces.git import GitClient

MAX_CHANGES = 500


class WorkspaceChangesService:
    """List Git changes in a workspace."""

    def list(self, session_id: str, store: SessionRepository) -> dict:
        return self.list_for_root(WorkspaceFileService.workspace_root(session_id, store))

    def list_for_root(self, root: Path) -> dict:
        git = GitClient(root)
        if not git.is_work_tree():
            return {"is_git_repo": False, "changes": [], "truncated": False}

        prefix = git.run("rev-parse", "--show-prefix").removesuffix(b"\n")
        # Status supplies untracked and conflicted files, and also works before the first commit.
        status = git.run(
            "--literal-pathspecs", "status", "--porcelain=v1", "-z", "--no-renames",
            "--untracked-files=all", "--ignore-submodules=dirty", "--", ".",
        )
        status_changes: dict[str, str] = {}
        for record in status.split(b"\0"):
            if len(record) < 4:
                continue
            state, name = record[:2], record[3:]
            if not name.startswith(prefix):
                continue
            path = name[len(prefix):].decode("utf-8", errors="replace")
            if state == b"??":
                kind = "untracked"
            elif b"U" in state or state in (b"AA", b"DD"):
                kind = "conflicted"
            elif b"D" in state:
                kind = "deleted"
            elif b"A" in state:
                kind = "added"
            else:
                kind = "modified"
            status_changes[path] = kind

        has_head = bool(git.run("rev-parse", "--verify", "HEAD", allow_failure=True))
        if has_head:
            # Comparing to HEAD combines staged and unstaged changes and omits changes
            # that were staged and then completely reverted in the working tree.
            output = git.run(
                "--literal-pathspecs", "diff", "--relative", "--name-status", "-z",
                "--find-renames", "--no-ext-diff", "--no-textconv", "HEAD", "--", ".",
            )
            changes: dict[str, str] = {}
            records = iter(output.split(b"\0"))
            for code in records:
                if not code:
                    continue
                name = next(records, b"")
                if code.startswith((b"R", b"C")):
                    name = next(records, b"")
                if not name:
                    continue
                kind = {
                    b"A": "added", b"D": "deleted", b"R": "renamed",
                    b"C": "added", b"U": "conflicted",
                }.get(code[:1], "modified")
                changes[name.decode("utf-8", errors="replace")] = kind
            for path, kind in status_changes.items():
                if kind == "untracked":
                    changes.setdefault(path, kind)
                elif kind == "conflicted":
                    changes[path] = kind
        else:
            changes = status_changes

        ordered = sorted(changes.items())
        return {
            "is_git_repo": True,
            "changes": [{"path": path, "status": kind} for path, kind in ordered[:MAX_CHANGES]],
            "truncated": len(ordered) > MAX_CHANGES,
        }

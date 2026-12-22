"""Session-bound workspace path resolution (not an OS sandbox)."""

from dataclasses import dataclass
from pathlib import Path

from harness.types.tool_result import ToolError


@dataclass(frozen=True)
class Workspace:
    """Bind a trusted session workspace once, then resolve paths within it.

    The application must authorize the root before constructing this object.
    Model-provided tool arguments must never select the root.
    """

    root: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "root", self.root.resolve())

    def resolve(self, relative_path: str) -> Path:
        """Return an absolute path constrained to this workspace.

        - Use the absolute workspace root bound at construction time.
        - Resolve relative_path against it, including '..' and symlinks.
        - Require the resolved path to be inside the workspace or its root.
        - Return the absolute Path, or raise ToolError with code
          'path_outside_workspace' if the path escapes the workspace.
        - Do not require the target to exist; the calling tool handles that check.

        Example:
            workspace = Workspace(Path('/projects/my-app'))
            workspace.resolve('src/main.py')  # Path('/projects/my-app/src/main.py')
            workspace.resolve('../secret')   # raises ToolError

        This checks containment, not authorization of the workspace itself.
        It does not protect against concurrent filesystem replacement.
        """
        candidate = (self.root / relative_path).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise ToolError("path_outside_workspace", f"path escapes workspace: {relative_path}") from exc
        return candidate

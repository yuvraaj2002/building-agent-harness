from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_harness_data(tmp_path, monkeypatch):
    """API tests must never write transcripts into the user's application data."""
    monkeypatch.setenv("HARNESS_DATA_DIR", str(tmp_path / "harness-data"))
    monkeypatch.setattr("harness.local_env.LOCAL_ENV_FILE", tmp_path / ".env")
    for name in ("HARNESS_PROVIDER", "HARNESS_MODEL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def sample_workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "README.md").write_text("# Sample workspace\n", encoding="utf-8")
    (workspace / "main.py").write_text(
        'def greet(name):\n    return f"Hello, {name}!"\n',
        encoding="utf-8",
    )
    return workspace

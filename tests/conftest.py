import pytest


@pytest.fixture(autouse=True)
def isolate_harness_data(tmp_path, monkeypatch):
    """API tests must never write transcripts into the user's application data."""
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "sessions.db"))
    monkeypatch.setenv("HARNESS_DATA_DIR", str(tmp_path / "harness-data"))

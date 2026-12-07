import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from harness.api.app import create_app

MODEL = "LiquidAI/lfm2.5-1.2b-instruct:latest"


def install_transport(monkeypatch, *, loaded=None, metadata=128000, ps_status=200, show_status=200):
    client_type = httpx.AsyncClient

    def handler(request):
        if request.url.path == "/api/ps":
            return httpx.Response(ps_status, json={"models": loaded or []})
        assert request.url.path == "/api/show"
        assert json.loads(request.content)["model"] == MODEL
        return httpx.Response(show_status, json={"model_info": {
            "general.architecture": "lfm2", "lfm2.context_length": metadata,
        }})

    monkeypatch.setattr("harness.api.routes.models.httpx.AsyncClient",
                        lambda **kwargs: client_type(**kwargs, transport=httpx.MockTransport(handler)))


def test_context_uses_active_allocation_not_model_metadata(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "context.db"))
    install_transport(monkeypatch, loaded=[{"name": MODEL.removesuffix(":latest"), "context_length": 4096}])
    with TestClient(create_app()) as client:
        response = client.get("/models/context", params={"model": MODEL})
    assert response.status_code == 200
    assert response.json() == {"model": MODEL, "active_context_length": 4096,
                               "model_context_length": 128000, "status": "loaded"}


def test_unloaded_model_does_not_substitute_theoretical_capacity(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "unloaded.db"))
    install_transport(monkeypatch, loaded=[{"name": "qwen3:4b", "context_length": 32768}])
    with TestClient(create_app()) as client:
        result = client.get("/models/context", params={"model": MODEL}).json()
    assert result["active_context_length"] is None
    assert result["model_context_length"] == 128000
    assert result["status"] == "not_loaded"


def test_context_handles_missing_active_counts_and_partial_server_failure(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "partial.db"))
    install_transport(monkeypatch, loaded=[{"name": MODEL}], show_status=500)
    with TestClient(create_app()) as client:
        result = client.get("/models/context", params={"model": MODEL}).json()
    assert result["status"] == "unavailable"
    assert result["active_context_length"] is None
    assert result["model_context_length"] is None


def test_context_failure_is_explicit_and_does_not_change_sessions(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "offline.db"))
    install_transport(monkeypatch, ps_status=500, show_status=500)
    with TestClient(create_app()) as client:
        sid = client.post("/sessions", json={"model": MODEL}).json()["id"]
        assert client.get("/models/context", params={"model": MODEL}).status_code == 502
        assert client.get(f"/sessions/{sid}").json()["messages"] == []
        assert client.get("/models/context").status_code == 422
        assert client.get("/models/context", params={"model": " "}).status_code == 422

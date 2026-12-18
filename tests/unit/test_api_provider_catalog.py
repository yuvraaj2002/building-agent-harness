import httpx
from fastapi.testclient import TestClient

from harness.api.app import create_app
from harness.api.services.providers import ProviderService


def test_provider_catalog_discovers_models_and_redacts_credentials(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)

    def fetch(base_url, path, api_key):
        assert api_key is None
        if "openrouter" in base_url:
            return [{"id": "openai/gpt-4o-mini", "name": "GPT-4o mini", "supported_parameters": ["tools"]}]
        if "localhost" in base_url:
            return [{"name": "llama3.2", "details": {"family": "llama"}}]
        return []

    monkeypatch.setattr(ProviderService, "_fetch_models", staticmethod(fetch))
    with TestClient(create_app(), base_url="http://localhost:8000", client=("127.0.0.1", 12345)) as client:
        response = client.get("/providers/models")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert {provider["provider"] for provider in body["providers"]} == {"openrouter", "deepseek", "groq", "ollama"}
    openrouter = next(item for item in body["providers"] if item["provider"] == "openrouter")
    assert any(model["modelId"] == "openai/gpt-4o-mini" for model in openrouter["models"])
    assert any(model["modelId"] == "openrouter/free" for model in openrouter["models"])
    assert "api_key" not in response.text
    assert "Authorization" not in response.text


def test_provider_catalog_isolates_provider_failure(monkeypatch):
    def fetch(base_url, path, api_key):
        if "openrouter" in base_url:
            raise httpx.ReadTimeout("upstream timeout")
        return []

    monkeypatch.setattr(ProviderService, "_fetch_models", staticmethod(fetch))
    with TestClient(create_app(), base_url="http://localhost:8000", client=("127.0.0.1", 12345)) as client:
        response = client.get("/providers/models")

    assert response.status_code == 200
    providers = {item["provider"]: item for item in response.json()["providers"]}
    assert providers["openrouter"]["status"] in {"unavailable", "offline", "not_configured"}
    assert "deepseek" in providers
    assert "groq" in providers
    assert "ollama" in providers

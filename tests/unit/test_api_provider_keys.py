import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from harness.api.app import create_app
from harness.providers import credentials
from harness.providers.registry import provider_registry
from harness.tools import ToolRegistry


class MemoryVault:
    def __init__(self):
        self.keys = {}
        self.locked = False

    def set_password(self, service, account, password):
        if self.locked:
            raise RuntimeError(f"Backend error containing {password}")
        self.keys[service, account] = password

    def get_password(self, service, account):
        return self.keys.get((service, account))

    def delete_password(self, service, account):
        del self.keys[service, account]


@pytest.fixture
def credential_api(monkeypatch, tmp_path):
    vault = MemoryVault()
    monkeypatch.setenv("HARNESS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(credentials.ProviderCredentials, "_vault", classmethod(lambda cls: vault))
    with TestClient(create_app(), base_url="http://localhost:8000", client=("127.0.0.1", 12345)) as client:
        yield client, vault


@pytest.mark.parametrize(
    ("provider", "probe"),
    [
        ("deepseek", "https://api.deepseek.com/models"),
        ("openrouter", "https://openrouter.ai/api/v1/models/user"),
        ("groq", "https://api.groq.com/openai/v1/models"),
    ],
)
def test_validates_and_activates_key(credential_api, monkeypatch, tmp_path, provider, probe):
    client, vault = credential_api

    def validate(request):
        assert request.method == "GET"
        assert str(request.url) == probe
        assert request.headers["authorization"] == "Bearer first-secret"
        return httpx.Response(200)

    original_client = httpx.Client

    def provider_client(**kwargs):
        assert kwargs == {"timeout": 5, "trust_env": False, "follow_redirects": False}
        return original_client(transport=httpx.MockTransport(validate), **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(httpx, "Client", provider_client)
        response = client.post("/providers/keys", json={"provider": provider, "apiKey": "first-secret"})
    assert response.status_code == 200
    result = response.json()
    assert result == {"ok": True, "provider": provider, "keyRef": result["keyRef"]}
    assert result["keyRef"].startswith(f"building-agent-harness:{provider}:api_key:")
    assert "first-secret" not in response.text
    assert list(vault.keys.values()) == ["first-secret"]
    statuses = client.get("/providers/keys").json()
    assert next(entry for entry in statuses if entry["provider"] == provider) == {
        "provider": provider, "status": "configured", "source": "keyring", "baseUrl": None,
    }

    config = (tmp_path / "providers" / f"{provider}.json").read_text()
    assert "first-secret" not in config
    assert json.loads(config)["provider"] == provider
    monkeypatch.setenv(f"{provider.upper()}_API_KEY", "environment-key")
    model = provider_registry.create_model(provider, model="test-model", registry=ToolRegistry())
    try:
        assert model.api_key == "first-secret"
        assert probe.startswith(model.base_url + "/")
    finally:
        model.close()


def test_saves_local_ollama_endpoint_without_an_api_key(credential_api, monkeypatch):
    client, vault = credential_api
    requests = []

    def validate(request):
        requests.append(request)
        assert str(request.url) == "http://127.0.0.1:11434/v1/models"
        assert "authorization" not in request.headers
        return httpx.Response(200, json={"data": []})

    original_client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client",
        lambda **kw: original_client(transport=httpx.MockTransport(validate), **kw),
    )
    response = client.post("/providers/keys", json={
        "provider": "ollama", "baseUrl": "http://127.0.0.1:11434/v1",
    })
    assert response.status_code == 200, response.text
    assert response.json()["keyRef"] == "building-agent-harness:ollama:endpoint"
    assert not vault.keys
    assert requests
    assert credentials.ProviderCredentials.load("ollama") == (None, "http://127.0.0.1:11434/v1")

    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
    model = provider_registry.create_model("ollama", model="llama3.2", registry=ToolRegistry())
    try:
        assert model.api_key is None
        assert model.base_url == "http://127.0.0.1:11434/v1"
    finally:
        model.close()


def test_models_list_probe_paths_cover_cloud_providers():
    from harness.api.services.providers import _MODELS_LIST_PATHS
    from harness.providers.registry import provider_registry

    assert set(_MODELS_LIST_PATHS) == set(provider_registry.providers)


def test_rotates_and_keeps_previous_key_on_failure(credential_api, monkeypatch):
    client, vault = credential_api

    def save(key, url="http://127.0.0.1:9090/v1/"):
        return client.post("/providers/keys", json={
            "provider": "deepseek", "apiKey": key, "baseUrl": url, "validate": False,
        })

    first = save("first-secret")
    assert first.status_code == 200
    vault.locked = True
    failed = save("second-secret")
    assert failed.status_code == 502
    assert "second-secret" not in failed.text
    assert credentials.ProviderCredentials.load("deepseek") == ("first-secret", "http://127.0.0.1:9090/v1")
    vault.locked = False

    def fail_replace(self, target):
        raise OSError("Unable to publish config")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail_replace)
        assert save("second-secret").status_code == 502
    assert list(vault.keys.values()) == ["first-secret"]

    rotated = save("third-secret", "https://custom.example/v1")
    assert rotated.status_code == 200
    assert rotated.json()["keyRef"] != first.json()["keyRef"]
    assert list(vault.keys.values()) == ["third-secret"]
    model = provider_registry.create_model("deepseek", model="test-model", registry=ToolRegistry())
    try:
        assert model.api_key == "third-secret"
        assert model.base_url == "https://custom.example/v1"
    finally:
        model.close()


@pytest.mark.parametrize("provider", ["deepseek", "openrouter", "groq"])
def test_custom_endpoint_uses_models_list_probe(credential_api, monkeypatch, provider):
    client, vault = credential_api
    probes = []

    def validate(request):
        assert request.method == "GET"
        probes.append(str(request.url))
        assert request.headers["authorization"] == "Bearer custom-secret"
        return httpx.Response(200)

    original_client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client",
        lambda **kw: original_client(transport=httpx.MockTransport(validate), **kw),
    )
    response = client.post("/providers/keys", json={
        "provider": provider, "apiKey": "custom-secret", "baseUrl": "https://custom.example/v1",
    })
    assert response.status_code == 200
    assert probes == ["https://custom.example/v1/models"]
    assert list(vault.keys.values()) == ["custom-secret"]


@pytest.mark.parametrize(("upstream", "expected"), [(401, 401), (403, 401), (503, 502), (302, 502), (None, 502)])
def test_validation_failure_never_persists_key(credential_api, monkeypatch, upstream, expected):
    client, vault = credential_api

    def validate(request):
        assert str(request.url) == "https://custom.example/v1/models"
        if upstream is None:
            raise httpx.ReadTimeout("secret-input", request=request)
        return httpx.Response(upstream, headers={"Location": "https://other.example"}, text="secret-input")

    original_client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: original_client(transport=httpx.MockTransport(validate), **kw))
    response = client.post("/providers/keys", json={
        "provider": "deepseek", "apiKey": "secret-input", "baseUrl": "https://custom.example/v1",
    })
    assert response.status_code == expected
    assert "secret-input" not in response.text
    assert not vault.keys


@pytest.mark.parametrize("fields", [
    {"provider": "secret-input"},
    {"apiKey": {"nested": "secret-input"}},
    {"apiKey": "bad secret-input"},
    {"baseUrl": "http://example.com/secret-input"},
    {"baseUrl": "https://user:secret-input@example.com"},
    {"baseUrl": "https://example.com/secret-input"},
    {"validate": False},
    {"validate": "false"},
])
def test_rejects_invalid_input_without_echoing_secret(credential_api, fields):
    client, vault = credential_api
    response = client.post("/providers/keys", json={"provider": "deepseek", "apiKey": "secret-input", **fields})
    assert response.status_code == 400
    assert "secret-input" not in response.text
    assert not vault.keys


def test_rejects_cross_origin_and_non_json_writes(credential_api):
    client, vault = credential_api
    payload = {"provider": "deepseek", "apiKey": "secret-input"}
    assert client.post("/providers/keys", json=payload, headers={"origin": "https://other.example"}).status_code == 403
    assert client.post("/providers/keys", json=payload, headers={"host": "other.example"}).status_code == 403
    assert client.post("/providers/keys", data=payload).status_code == 400
    assert client.post("/providers/keys", content='{"apiKey":"secret-input"', headers={
        "content-type": "application/json",
    }).json() == {"detail": "Invalid provider credential request."}
    with TestClient(create_app(), base_url="http://localhost:8000", client=("192.0.2.1", 12345)) as remote:
        assert remote.post("/providers/keys", json=payload).status_code == 403
    assert not vault.keys


@pytest.mark.parametrize("origin", ["tauri://localhost", "http://tauri.localhost"])
def test_desktop_ui_can_save_provider_keys(credential_api, origin):
    client, vault = credential_api
    preflight = client.options("/providers/keys", headers={
        "Origin": origin,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type",
    })
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == origin
    response = client.post("/providers/keys", headers={"Origin": origin}, json={
        "provider": "deepseek", "apiKey": "desktop-test-key",
        "baseUrl": "http://localhost:9090/v1", "validate": False,
    })
    assert response.status_code == 200
    assert list(vault.keys.values()) == ["desktop-test-key"]


def test_provider_status_reports_missing_environment_and_saved_keys(credential_api, monkeypatch):
    client, vault = credential_api
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    def statuses():
        response = client.get("/providers/keys")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert "secret" not in response.text
        assert "keyRef" not in response.text
        return {entry["provider"]: entry for entry in response.json()}

    assert all(entry["status"] == "not_configured" for entry in statuses().values())
    monkeypatch.setenv("OPENROUTER_API_KEY", "environment-secret")
    assert statuses()["openrouter"]["source"] == "environment"
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fallback-secret")
    saved = client.post("/providers/keys", json={
        "provider": "deepseek", "apiKey": "vault-secret",
        "baseUrl": "https://custom.example/v1/", "validate": False,
    })
    assert saved.status_code == 200
    assert statuses()["deepseek"] == {
        "provider": "deepseek", "status": "configured", "source": "keyring",
        "baseUrl": "https://custom.example/v1",
    }
    vault.keys.clear()
    assert statuses()["deepseek"]["status"] == "unavailable"
    assert client.get("/providers/keys", headers={"Origin": "https://other.example"}).status_code == 403

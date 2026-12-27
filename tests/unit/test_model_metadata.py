import json
from math import ceil

import httpx
import pytest

from harness.enums import RoleEnum
from harness.providers import DeepSeekAdapter, GroqAdapter, ModelMetadata, OllamaAdapter, OpenRouterAdapter
from harness.providers.errors import ContextLengthExceeded, is_context_length_error
from harness.providers.model_metadata import MODEL_METADATA, resolve_model_metadata
from harness.types import Message


ADAPTERS = [DeepSeekAdapter, GroqAdapter, OllamaAdapter, OpenRouterAdapter]


@pytest.mark.parametrize("adapter", ADAPTERS)
def test_unknown_model_uses_configurable_local_limits_without_network(adapter, monkeypatch):
    monkeypatch.setenv("HARNESS_CONTEXT_WINDOW", "12000")
    monkeypatch.setenv("HARNESS_MAX_OUTPUT_TOKENS", "600")

    def no_network(request):
        pytest.fail(f"Budgeting made a network request: {request.url}")

    with httpx.Client(transport=httpx.MockTransport(no_network)) as client:
        model = adapter(model="a-new-model", client=client, api_key="fixture-key")
        messages = [Message(role=RoleEnum.USER, content="Estimate code/JSON: {'path': 'one.py'}")]
        body = model._request(messages, model.model)
        estimate = model.estimate_prompt(messages)
        assert model.metadata.context_window == 12000
        assert model.metadata.max_output_tokens == 600
        assert estimate.context_window == 12000
        assert estimate.reserved_output == 600
        assert estimate.input_tokens == ceil(len(json.dumps(body, ensure_ascii=False, separators=(",", ":"))) / 3.5)
        assert not model.metadata.supports_token_count_api


def test_registry_is_data_driven_for_new_models(monkeypatch):
    metadata = ModelMetadata(context_window=64_000, max_output_tokens=2_000)
    monkeypatch.setitem(MODEL_METADATA, ("example-provider", "brand-new-model"), metadata)
    assert resolve_model_metadata("example-provider", "brand-new-model") == metadata


@pytest.mark.parametrize("options", [
    {"context_window": 0}, {"max_output_tokens": 0},
    {"context_window": 100, "max_output_tokens": 100},
    {"context_window": True}, {"max_output_tokens": -1},
])
def test_invalid_limits_fail_early(options):
    with pytest.raises(ValueError):
        ModelMetadata(**options)


@pytest.mark.parametrize("adapter", ADAPTERS)
def test_per_adapter_override_controls_generation_output_reserve(adapter):
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, text=(
            'data: {"choices":[{"delta":{"content":"OK"},"finish_reason":"stop"}]}\n\n'
            'data: [DONE]\n\n'
        ))

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        model = adapter(model="new-model", client=client, api_key="fixture-key",
                        metadata=ModelMetadata(context_window=20_000, max_output_tokens=750))
        model.generate([Message(role=RoleEnum.USER, content="Hello")])
    assert requests[0].get("max_tokens", requests[0].get("max_completion_tokens")) == 750


@pytest.mark.parametrize("adapter", ADAPTERS)
@pytest.mark.parametrize("payload", [
    {"error": {"code": "context_length_exceeded", "message": "too long"}},
    {"error": {"code": 400, "type": "context_length_exceeded", "message": "too long"}},
    {"error": {"message": "This model's maximum context length is 4096 tokens."}},
    {"error": "the input exceeds the context window"},
])
def test_context_rejections_have_a_typed_error(adapter, payload):
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(400, json=payload))) as client:
        model = adapter(model="test", api_key="fixture-key", client=client)
        with pytest.raises(ContextLengthExceeded):
            model.generate([Message(role=RoleEnum.USER, content="Hello")])


@pytest.mark.parametrize("status,payload", [
    (429, {"error": {"message": "maximum context length"}}),
    (400, {"error": {"message": "quota exceeded"}}),
    (413, {"error": {"message": "payload too large"}}),
    (400, {"error": {"code": "invalid_api_key"}}),
    (500, {"error": {"code": "context_length_exceeded"}}),
])
def test_other_failures_do_not_trigger_context_recovery(status, payload):
    assert not is_context_length_error(status, payload)


def test_streamed_context_error_is_typed():
    payload = {"error": {"code": "context_length_exceeded", "message": "too long"}}
    response = httpx.Response(200, text=f'data: {json.dumps(payload)}\n\n')
    with httpx.Client(transport=httpx.MockTransport(lambda _: response)) as client:
        model = DeepSeekAdapter(model="test", api_key="fixture-key", client=client)
        with pytest.raises(ContextLengthExceeded):
            model.generate([Message(role=RoleEnum.USER, content="Hello")])


def test_plain_text_context_rejection_is_typed():
    response = httpx.Response(400, text="Input exceeds the context window")
    with httpx.Client(transport=httpx.MockTransport(lambda _: response)) as client:
        model = OllamaAdapter(model="test", api_key="fixture-key", client=client)
        with pytest.raises(ContextLengthExceeded):
            model.generate([Message(role=RoleEnum.USER, content="Hello")])


def test_catalog_limits_are_endpoint_scoped_and_overridable(monkeypatch):
    from harness.providers.model_metadata import record_catalog_limits

    monkeypatch.setattr('harness.providers.model_metadata.CATALOG_LIMITS', {})
    record_catalog_limits('openrouter', 'test-model', 'https://one/v1/', {
        'context_length': 100000, 'top_provider': {'max_completion_tokens': 8000},
    })
    limits = resolve_model_metadata('openrouter', 'test-model', 'https://one/v1')
    assert (limits.context_window, limits.max_output_tokens) == (100000, 8000)
    assert limits.context_window_source == 'catalog'
    assert resolve_model_metadata('openrouter', 'test-model', 'https://two/v1').context_window_source == 'fallback'
    monkeypatch.setenv('HARNESS_CONTEXT_WINDOW', '50000')
    monkeypatch.setenv('HARNESS_MODEL_LIMITS', json.dumps({
        'openrouter/test-model': {'context_window': 60000, 'max_output_tokens': 1000},
    }))
    limits = resolve_model_metadata('openrouter', 'test-model', 'https://one/v1')
    assert (limits.context_window, limits.max_output_tokens) == (60000, 1000)
    assert limits.context_window_source == 'override'
    assert resolve_model_metadata('groq', 'test-model').context_window == 50000


@pytest.mark.parametrize('entry', [
    {'context_length': True}, {'context_length': -100},
    {'context_length': '10000'}, {'top_provider': []},
])
def test_invalid_catalog_fields_use_clear_fallback(monkeypatch, entry):
    from harness.providers.model_metadata import record_catalog_limits

    monkeypatch.setattr('harness.providers.model_metadata.CATALOG_LIMITS', {})
    record_catalog_limits('example', 'test', 'endpoint', entry)
    limits = resolve_model_metadata('example', 'test', 'endpoint')
    assert limits.context_window == 32768
    assert limits.context_window_source == 'fallback'


def test_partial_small_catalog_window_reserves_valid_output(monkeypatch):
    from harness.providers.model_metadata import record_catalog_limits

    monkeypatch.setattr('harness.providers.model_metadata.CATALOG_LIMITS', {})
    record_catalog_limits('example', 'test', 'endpoint', {'context_length': 2048})
    limits = resolve_model_metadata('example', 'test', 'endpoint')
    assert limits.context_window == 2048
    assert limits.max_output_tokens == 256
    assert limits.max_output_tokens_source == 'fallback'


@pytest.mark.parametrize('override', [
    {'context_window': 0}, {'max_output_tokens': True},
    {'context_window': 4000, 'max_output_tokens': 4000},
])
def test_invalid_per_model_overrides_fail_explicitly(monkeypatch, override):
    monkeypatch.setenv('HARNESS_MODEL_LIMITS', json.dumps({'example/test': override}))
    with pytest.raises(ValueError):
        resolve_model_metadata('example', 'test')


def test_catalog_ttl_hit_and_expiry_evicts_on_read(monkeypatch):
    from harness.providers import model_metadata

    monkeypatch.setattr(model_metadata, 'CATALOG_LIMITS', {})
    now = [100.0]
    monkeypatch.setattr(model_metadata.time, 'monotonic', lambda: now[0])

    model_metadata.record_catalog_limits('openrouter', 'ttl-model', 'https://one/v1', {
        'context_length': 64000, 'top_provider': {'max_completion_tokens': 8192},
    })
    assert ('openrouter', 'ttl-model', 'https://one/v1') in model_metadata.CATALOG_LIMITS

    now[0] = 699.9  # 599.9s elapsed (< 600s)
    hit = model_metadata.resolve_model_metadata('openrouter', 'ttl-model', 'https://one/v1')
    assert (hit.context_window, hit.max_output_tokens, hit.context_window_source) == (64000, 8192, 'catalog')

    now[0] = 700.0  # 600.0s elapsed (expired)
    expired = model_metadata.resolve_model_metadata('openrouter', 'ttl-model', 'https://one/v1')
    assert expired.context_window_source == 'fallback'
    assert expired.context_window == 32768
    assert ('openrouter', 'ttl-model', 'https://one/v1') not in model_metadata.CATALOG_LIMITS


def test_get_or_fetch_model_metadata_caches_refreshes_and_falls_back(monkeypatch):
    from harness.providers import model_metadata

    monkeypatch.setattr(model_metadata, 'CATALOG_LIMITS', {})
    now = [10.0]
    monkeypatch.setattr(model_metadata.time, 'monotonic', lambda: now[0])
    calls = []

    def fetcher(provider, model, endpoint):
        calls.append((provider, model, endpoint))
        return {'context_length': 128000, 'top_provider': {'max_completion_tokens': 16000}}

    first = model_metadata.get_or_fetch_model_metadata(
        'openrouter', 'gpt-test', 'https://one/v1', fetcher=fetcher,
    )
    assert (first.context_window, first.max_output_tokens, first.context_window_source) == (128000, 16000, 'catalog')
    assert len(calls) == 1

    now[0] = 310.0  # Fresh cache hit
    second = model_metadata.get_or_fetch_model_metadata(
        'openrouter', 'gpt-test', 'https://one/v1', fetcher=fetcher,
    )
    assert (second.context_window, second.max_output_tokens) == (128000, 16000)
    assert len(calls) == 1

    now[0] = 610.0  # Expired -> refetch
    third = model_metadata.get_or_fetch_model_metadata(
        'openrouter', 'gpt-test', 'https://one/v1', fetcher=fetcher,
    )
    assert (third.context_window, third.max_output_tokens) == (128000, 16000)
    assert len(calls) == 2

    # Failure or missing limits falls back gracefully to known/fallback metadata.
    def failing_fetcher(provider, model, endpoint):
        raise RuntimeError('network down')

    fallback = model_metadata.get_or_fetch_model_metadata(
        'deepseek', 'deepseek-flash', 'https://api.deepseek.com', fetcher=failing_fetcher,
    )
    assert fallback.context_window == 1_000_000
    assert fallback.context_window_source == 'known'

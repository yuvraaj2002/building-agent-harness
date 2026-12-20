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
        assert not model.metadata.supports_structured_output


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

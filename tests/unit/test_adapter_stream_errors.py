"""The common wire/HTTP boundary must preserve every adapter's failures."""

import json

import httpx
import pytest

from harness.enums import RoleEnum
from harness.providers import DeepSeekAdapter, GroqAdapter, OllamaAdapter, OpenRouterAdapter
from harness.types import Message


@pytest.fixture(params=[DeepSeekAdapter, GroqAdapter, OllamaAdapter, OpenRouterAdapter])
def adapter(request):
    return request.param


def framed(*chunks, done=True):
    data = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
    return data + ("data: [DONE]\n\n" if done else "")


def choice(delta=None, finish=None):
    return {"choices": [{"delta": delta or {}, "finish_reason": finish}]}


@pytest.mark.parametrize("body,error", [
    ("data: {broken}\n\ndata: [DONE]\n\n", "invalid completion stream"),
    ('data: {"choices": []}', "invalid completion stream"),
    (framed(choice({"content": "partial"}), done=False), "ended before completion"),
    (framed({"error": {"message": "upstream"}}), "reported an error"),
    (framed(choice({"refusal": "refused"})), "refused the request"),
    (framed(choice(finish="content_filter")), "complete answer or tool batch"),
    (framed(choice(finish="tool_calls")), "complete answer or tool batch"),
    (framed(choice(finish="stop"), choice({"content": "late"})), "invalid completion stream"),
    (framed(choice({"tool_calls": [{"index": 0}]})), "invalid completion stream"),
])
def test_stream_failures_preserve_public_errors(adapter, body, error):
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, text=body))) as client:
        model = adapter(model="test", api_key="fixture-key", client=client)
        with pytest.raises(RuntimeError, match=error):
            model.generate([Message(role=RoleEnum.USER, content="hello")])


@pytest.mark.parametrize("status", [401, 429, 500])
def test_http_status_and_borrowed_client_ownership(adapter, status):
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(status))) as client:
        model = adapter(model="test", api_key="fixture-key", client=client)
        with pytest.raises(RuntimeError, match=rf"rejected the request \(HTTP {status}\)"):
            model.generate([Message(role=RoleEnum.USER, content="hello")])
        model.close()
        assert not client.is_closed


def test_connection_failure_preserves_public_error(adapter):
    def fail(request):
        raise httpx.ReadError("disconnected", request=request)

    with httpx.Client(transport=httpx.MockTransport(fail)) as client:
        model = adapter(model="test", api_key="fixture-key", client=client)
        with pytest.raises(RuntimeError, match="connection failed during generation"):
            model.generate([Message(role=RoleEnum.USER, content="hello")])


def test_owned_client_is_closed(adapter):
    model = adapter(model="test", api_key="fixture-key")
    model.close()
    assert model._client.is_closed

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from harness.api.app import create_app
from harness.enums import RoleEnum
from harness.providers import DeepSeekAdapter, GroqAdapter, OllamaAdapter, OpenRouterAdapter
from harness.tools import ToolRegistry
from harness.types import Message, ToolSpec


def stream(*chunks, complete=True):
    events = [": heartbeat\n\n"]
    events.extend(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
    if complete:
        events.append("data: [DONE]\n\n")
    return httpx.Response(200, text="".join(events), headers={"content-type": "text/event-stream"})


def choice(delta=None, finish=None):
    return {"choices": [{"delta": delta or {}, "finish_reason": finish}]}


USAGE = {"choices": [], "usage": {"prompt_tokens": 27, "completion_tokens": 5}}


def test_ollama_local_streams_a_tool_call_without_authentication():
    registry = ToolRegistry()
    registry.register(ToolSpec("echo", "Echo a value", {"type": "object"}, lambda: "echo"))

    def respond(request):
        assert str(request.url) == "http://localhost:11434/v1/chat/completions"
        assert "authorization" not in request.headers
        body = json.loads(request.content)
        assert body["model"] == "llama3.2"
        assert body["stream"] is True
        assert body["tools"][0]["function"]["name"] == "echo"
        return stream(
            choice({"tool_calls": [
                {"index": 0, "id": "echo-call", "function": {"name": "echo", "arguments": "{}"}},
            ]}),
            choice(finish="tool_calls"), USAGE,
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        model = OllamaAdapter(model="llama3.2", registry=registry, client=client)
        reply = model.generate([Message(role=RoleEnum.USER, content="Call echo.")])

    assert reply.tool_calls[0].name == "echo"
    assert reply.usage.output_tokens == 5


def test_ollama_structured_output_uses_json_schema_without_a_key():
    class Extracted(BaseModel):
        label: str

    def respond(request):
        assert "authorization" not in request.headers
        body = json.loads(request.content)
        assert body["response_format"] == {
            "type": "json_schema",
            "json_schema": {"name": "Extracted", "schema": Extracted.model_json_schema()},
        }
        return stream(choice({"content": '{"label":"local"}'}), choice(finish="stop"), USAGE)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        model = OllamaAdapter(model="llama3.2", client=client)
        result = model.generate_structured([Message(role=RoleEnum.USER, content="Extract")], Extracted)

    assert result.value == Extracted(label="local")


def test_groq_streams_a_tool_call_reasoning_and_usage():
    model_id = "openai/gpt-oss-20b"
    registry = ToolRegistry()
    registry.register(ToolSpec("echo", "Echo a value", {"type": "object"}, lambda: "echo"))
    messages = [Message(role=RoleEnum.USER, content="Call echo.")]

    def respond(request):
        assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer fixture-key"
        body = json.loads(request.content)
        assert body["model"] == model_id
        assert body["stream"] is True
        assert body["include_reasoning"] is True
        assert body["max_completion_tokens"] > 0
        assert "max_tokens" not in body
        assert body["tools"][0]["function"]["name"] == "echo"
        return stream(
            choice({"reasoning": "Use echo."}),
            choice({"tool_calls": [
                {"index": 0, "id": "echo-call", "function": {"name": "echo", "arguments": "{}"}},
            ]}),
            {**choice(finish="tool_calls"), "x_groq": {"usage": USAGE["usage"]}},
        )

    tokens = []
    with httpx.Client(transport=httpx.MockTransport(respond)) as upstream:
        model = GroqAdapter(model=model_id, registry=registry, api_key="fixture-key", client=upstream)
        assert model.estimate_prompt(messages).reserved_output > 0
        reply = model.generate(messages, on_token=lambda kind, text: tokens.append((kind, text)))

    assert tokens == [("thinking", "Use echo.")]
    assert reply.tool_calls[0].id == "echo-call"
    assert reply.usage.input_tokens == 27
    assert reply.usage.output_tokens == 5


@pytest.mark.parametrize("adapter,model", [
    (OpenRouterAdapter, "example/reasoning:free"), (DeepSeekAdapter, "deepseek-flash"),
])
def test_cloud_tool_loop_and_private_continuation_survive_restart(monkeypatch, tmp_path, adapter, model, sample_workspace):
    monkeypatch.setenv("HARNESS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv(adapter.api_key_env, "test-key")
    executed = []
    requests = []
    registry = ToolRegistry()
    registry.register(ToolSpec(
        "echo", "Echo a test value", {"type": "object", "properties": {"value": {"type": "string"}},
                                     "required": ["value"]},
        lambda value: executed.append(value) or value,
    ))
    monkeypatch.setattr("harness.api.runtime_factory.from_workspace", lambda **_: registry)
    reasoning = ({"reasoning_content": "visible thinking"}
                 if adapter is DeepSeekAdapter else
                 {"reasoning_details": [
                     {"index": 0, "type": "reasoning.text", "text": "visible thinking"},
                     {"index": 1, "type": "reasoning.encrypted", "data": "opaque replay"},
                 ]})

    def respond(request):
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": model, "context_length": 64000}]})
        assert request.headers["authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) == 1:
            assert body["model"] == model
            assert body.get("thinking") == {"type": "enabled"} or body.get("reasoning") == {"enabled": True}
            return stream(
                choice(reasoning),
                choice({"tool_calls": [
                    {"index": 0, "id": "one", "function": {"name": "echo", "arguments": '{"val'}},
                    {"index": 1, "id": "two", "function": {"name": "echo", "arguments": '{"val'}},
                ]}),
                choice({"tool_calls": [
                    {"index": 1, "function": {"arguments": 'ue":"second"}'}},
                    {"index": 0, "function": {"arguments": 'ue":"first"}'}},
                ]}),
                choice(finish="tool_calls"), USAGE,
            )
        return stream(choice(reasoning), choice({"content": "All "}), choice({"content": "done."}),
                      choice(finish="stop"), USAGE)

    original_init = adapter.__init__
    with httpx.Client(transport=httpx.MockTransport(respond)) as upstream:
        def use_fixture(self, **kwargs):
            original_init(self, client=upstream, **kwargs)
        monkeypatch.setattr(adapter, "__init__", use_fixture)
        with TestClient(create_app()) as client:
            created = client.post("/sessions", json={"provider": adapter.provider, "model": model, "workspace_path": str(sample_workspace)})
            assert created.status_code == 201, created.text
            path = "/sessions/" + created.json()["id"]
            response = client.post(f"{path}/messages", json={"content": "Echo both values."})
            assert '"delta": "All "' in response.text
            assert response.text.count('event: thinking\ndata: {"delta": "visible thinking"}') == 2
            assert "opaque replay" not in response.text
            assert executed == ["first", "second"]
            assert [item["tool_call_id"] for item in requests[1]["messages"] if item["role"] == "tool"] == ["one", "two"]
        with TestClient(create_app()) as client:
            public = client.get(path).json()
            assert public["input_tokens"] == 54
            assert public["output_tokens"] == 10
            assert public["messages"][1]["usage"]["input_tokens"] == 27
            assert public["context"]["count_source"] == "provider_reported_usage"
            assert "visible thinking" not in json.dumps(public)
            assert "opaque replay" not in json.dumps(public)
            response = client.post(f"{path}/messages", json={"content": "Continue."})
            assert '"status": "ok"' in response.text
            replayed = [item for item in requests[2]["messages"] if item["role"] == "assistant"]
            assert len(replayed) == 2
            assert all(all(item[key] == value for key, value in reasoning.items()) for item in replayed)
    assert "visible thinking" in next(tmp_path.rglob("events.jsonl")).read_text()


def test_explicit_cloud_key_overrides_process_environment(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "env-key")
    with httpx.Client() as client:
        assert OpenRouterAdapter(model="example/model", client=client).api_key == "env-key"
        assert OpenRouterAdapter(model="example/model", client=client, api_key="explicit-key").api_key == "explicit-key"


@pytest.mark.parametrize("adapter", [OpenRouterAdapter, DeepSeekAdapter])
def test_structured_call_uses_model_override_and_reports_usage(adapter):
    class Extracted(BaseModel):
        label: str

    messages = [Message(role=RoleEnum.USER, content="Extract a label")]
    sent = []

    def respond(request):
        body = json.loads(request.content)
        sent.append(body)
        return stream(choice({"content": '{"label":'}), choice({"content": '"example"}'}),
                      choice(finish="stop"), USAGE)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        model = adapter(model="default-model", client=client, api_key="test-key")
        result = model.generate_structured(messages, Extracted, model="other-model")
    assert result.value == Extracted(label="example")
    assert result.usage.output_tokens == 5
    assert sent[0]["model"] == "other-model"
    if adapter is DeepSeekAdapter:
        assert sent[0]["response_format"]["type"] == "json_object"
        assert "properties" in sent[0]["messages"][0]["content"]
    else:
        assert sent[0]["response_format"]["json_schema"]["schema"] == Extracted.model_json_schema()


def test_truncated_tool_stream_never_returns_a_proposal():
    registry = ToolRegistry()
    registry.register(ToolSpec("echo", "Echo", {"type": "object"}, lambda: None))
    response = stream(choice({"tool_calls": [
        {"index": 0, "id": "one", "function": {"name": "echo", "arguments": "{}"}},
    ]}), choice(finish="tool_calls"), complete=False)
    with httpx.Client(transport=httpx.MockTransport(lambda _: response)) as client:
        model = DeepSeekAdapter(model="deepseek-flash", registry=registry, client=client, api_key="test-key")
        with pytest.raises(RuntimeError, match="ended before completion"):
            model.generate([Message(role=RoleEnum.USER, content="Echo")])


def test_preflight_counts_the_serialized_request_and_reserves_output():
    requests = []

    def catalog(request):
        requests.append(request.method)
        return httpx.Response(200, json={"data": [{"id": "example/small", "context_length": 4100}]})

    with httpx.Client(transport=httpx.MockTransport(catalog)) as client:
        model = OpenRouterAdapter(model="example/small", api_key="test-key", client=client)
        messages = [Message(role=RoleEnum.USER, content="Estimate my input.")]
        initial = model.estimate_prompt(messages)
        model.registry.register(ToolSpec("echo", "Echo a tool input", {"type": "object"}, lambda: None))
        estimate = model.estimate_prompt(messages)
        snapshots = []
        assert model.preflight(messages, snapshots.append)

    assert requests == ["GET"]
    assert estimate.input_tokens > initial.input_tokens
    assert snapshots[0].count_source == "request_utf8_estimate"
    assert snapshots[0].input_tokens == estimate.input_tokens
    assert snapshots[0].context_window == 4100


@pytest.mark.parametrize("late_delta,late_finish,valid", [
    ({"content": "", "role": "assistant"}, "stop", True),
    ({"content": "extra"}, "stop", False),
    ({}, "tool_calls", False),
])
def test_terminal_usage_choice(late_delta, late_finish, valid):
    terminal = choice(late_delta, late_finish)
    terminal["usage"] = USAGE["usage"]
    response = stream(choice({"content": "OK"}), choice(finish="stop"), terminal)
    with httpx.Client(transport=httpx.MockTransport(lambda _: response)) as client:
        model = OpenRouterAdapter(model="test", client=client, api_key="test-key")
        messages = [Message(role=RoleEnum.USER, content="Hello")]
        if valid:
            result = model.generate(messages)
            assert result.content == "OK"
            assert result.usage.input_tokens == 27
        else:
            with pytest.raises(RuntimeError, match="invalid completion stream"):
                model.generate(messages)

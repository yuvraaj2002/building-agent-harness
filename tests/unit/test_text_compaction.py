from harness.settings.workspace import WorkspaceSettingsStore
import httpx
import pytest

from harness.enums import RoleEnum
from harness.memory.context_manager import ContextManager
from harness.providers import DeepSeekAdapter, GroqAdapter, ModelAdapter, OllamaAdapter, OpenRouterAdapter, PromptEstimate
from harness.providers.model_metadata import ModelMetadata
from harness.types import Message, ToolCall
from harness.types.context import ContextSnapshot


class TextModel:
    metadata = ModelMetadata(context_window=100_000, max_output_tokens=4096)
    provider = "deepseek"

    def __init__(self, response=None):
        self.response = response or Message(role=RoleEnum.ASSISTANT, content="## What is done\nVerified.")
        self.calls = []
        self.closed = False

    def generate(self, messages, *, on_token=None, model=None, tools=True):
        self.calls.append((messages, model))
        return self.response

    def estimate_prompt(self, messages, *, model=None):
        self.calls.append((messages, model))
        return PromptEstimate(model, 100, 100_000, 4096)

    def preflight(self, messages, on_context=None, *, model=None):
        return False

    def close(self):
        self.closed = True


def history():
    return [Message(role=RoleEnum.USER, content="Fix the parser"),
            Message(role=RoleEnum.ASSISTANT, content="Fixed and tested")]


def test_text_only_adapter_satisfies_protocol_and_compacts():
    engine = TextModel()
    assert isinstance(engine, ModelAdapter)
    compactor = ContextManager(ModelMetadata(), summarizer=engine, model="summary-model")
    assert compactor.select_prefix(history(), input_budget=100_000) == 2
    summary = compactor.compact(history())
    assert summary.summarized_through_message_index == 1
    assert summary.text == engine.response.content
    assert summary.to_text().startswith("Session context summary\nPrior conversation through message 1.")
    assert len(engine.calls) == 1  # Prefix selection is local, without a model endpoint.
    prompt = engine.calls[0][0][0].content
    for heading in ["Objective and success metrics", "Constraints", "Key decisions taken", "What is done", "What is left"]:
        assert heading in prompt
    assert '"index": 1' in prompt
    assert engine.calls[0][1] == "summary-model"


@pytest.mark.parametrize("response", [
    Message(role=RoleEnum.ASSISTANT, content="   "),
    Message(role=RoleEnum.ASSISTANT, content="partial", stop_reason="length"),
    Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="one", name="echo", arguments={})]),
])
def test_compaction_rejects_unusable_answers(response):
    with pytest.raises(RuntimeError, match="complete text summary"):
        ContextManager(ModelMetadata(), summarizer=TextModel(response), model="summary").compact(history())


def test_custom_summary_prompt_is_used_for_estimation_and_generation():
    engine = TextModel()
    compactor = ContextManager(ModelMetadata(), summarizer=engine, model="summary")
    compactor.select_prefix(history(), input_budget=100_000, system_prompt="Custom instructions")
    compactor.compact(history(), system_prompt="Custom instructions")
    assert len(engine.calls) == 1
    assert engine.calls[0][0][0].content.startswith("Custom instructions\n\n")


def test_preview_uses_injected_compactor_without_closing_it():
    engine = TextModel()

    preview = ContextManager(ModelMetadata(), summarizer=engine, model="summary").preview
    result = preview(history(), ContextSnapshot(
        model="summary", context_window=100_000, requested_context_window=100_000,
        input_tokens=100, reserved_output=4096, threshold_tokens=100_001,
    ))
    assert result.text == engine.response.content
    assert not engine.closed


@pytest.mark.parametrize("adapter", [DeepSeekAdapter, GroqAdapter, OllamaAdapter, OpenRouterAdapter])
def test_plain_generation_preserves_usage_and_model_override(adapter):
    import json

    def respond(request):
        body = json.loads(request.content)
        assert body["model"] == "override"
        assert "response_format" not in body
        return httpx.Response(200, text=(
            'data: {"choices":[{"delta":{"content":"Markdown answer"},"finish_reason":"stop"}],'
            '"usage":{"prompt_tokens":12,"completion_tokens":4}}\n\ndata: [DONE]\n\n'
        ))

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        model = adapter(model="default", api_key="fixture-key", client=client)
        result = model.generate(history(), model="override")
    assert result.content == "Markdown answer"
    assert result.usage.input_tokens == 12
    assert result.usage.output_tokens == 4


def test_text_compaction_endpoint_persists_summary_and_continues(monkeypatch, tmp_path, sample_workspace):
    import json

    from fastapi.testclient import TestClient
    from harness.api.app import create_app

    monkeypatch.setenv("HARNESS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fixture-key")
    requests = []
    summary_text = "## Objective and success metrics\nFix parser.\n## What is done\nVerified."

    def respond(request):
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) == 2:
            assert "tools" not in body
            assert "Objective and success metrics" in body["messages"][-1]["content"]
            answer = summary_text
        else:
            answer = "Done"
        return httpx.Response(200, text=(
            f'data: {json.dumps({"choices": [{"delta": {"content": answer}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 100, "completion_tokens": 10}})}\n\n'
            'data: [DONE]\n\n'
        ))

    original_init = DeepSeekAdapter.__init__
    with httpx.Client(transport=httpx.MockTransport(respond)) as upstream:
        def init(self, **kwargs):
            original_init(self, client=upstream, **kwargs)

        monkeypatch.setattr(DeepSeekAdapter, "__init__", init)
        with TestClient(create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 12345)) as client:
            created = client.post("/sessions", json={
                "workspace_id": WorkspaceSettingsStore(client.app.state.sessions.data_root).register(sample_workspace)[0],
            })
            assert created.status_code == 201
            assert client.put(f"/sessions/{created.json()['id']}/settings", json={"provider": "deepseek", "model": "deepseek-flash"}).status_code == 200
            route = f'/sessions/{created.json()["id"]}'
            response = client.post(f"{route}/messages", json={"content": "Fix the parser"})
            assert '"status": "ok"' in response.text
            compacted = client.post(f"{route}/compact")
            assert compacted.status_code == 200, compacted.text
            assert compacted.json()["summary"] == {"text": summary_text, "summarized_through_message_index": 1}
        with TestClient(create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 12345)) as client:
            restored = client.get(route).json()
            assert restored["messages"][-1]["compaction_preview"].endswith(summary_text)
            response = client.post(f"{route}/messages", json={"content": "Continue"})
            assert '"status": "ok"' in response.text
            assert summary_text in requests[-1]["messages"][1]["content"]


@pytest.mark.parametrize('adapter_type', [DeepSeekAdapter, GroqAdapter, OllamaAdapter, OpenRouterAdapter])
def test_shared_adapter_compaction_disables_tools_for_only_that_call(adapter_type):
    import json

    from harness.memory.context_manager import ContextManager
    from harness.tools import ToolRegistry
    from harness.types import ToolSpec

    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, text=(
            'data: {"choices":[{"delta":{"content":"Summary or answer"},"finish_reason":"stop"}]}\n\n'
            'data: [DONE]\n\n'
        ))

    registry = ToolRegistry()
    registry.register(ToolSpec('inspect', 'Inspect workspace', {'type': 'object'}, lambda: 'result'))
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = adapter_type(model='test', api_key='fixture', client=client, registry=registry)
        manager = ContextManager(adapter.metadata, summarizer=adapter, model='test')
        messages = [Message(role=RoleEnum.USER, content='Inspect workspace')]
        adapter.generate(messages)
        manager.compact(history())
        adapter.generate(messages)
        assert adapter.registry is registry
        assert len(registry.specs()) == 1
        assert adapter.estimate_prompt(messages, tools=False).input_tokens < adapter.estimate_prompt(messages).input_tokens
    assert 'tools' in requests[0]
    assert 'tools' not in requests[1]
    assert 'tools' in requests[2]

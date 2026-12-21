"""Compaction can use any text model, with optional schema integration fallback."""

from types import SimpleNamespace

import pytest

from harness.enums import RoleEnum
from harness.memory.context_compaction import ContextCompactor
from harness.types import Message, ToolCall


class TextOnlyModel:
    def __init__(self, *, structured=False):
        self.metadata = SimpleNamespace(supports_structured_output=structured)
        self.calls = []

    def generate(self, messages, *, model=None):
        self.calls.append((messages, model))
        return Message(role=RoleEnum.ASSISTANT, content="## What is left\nContinue the task.")


def history():
    return [Message(role=RoleEnum.USER, content="Fix src/parser.py"),
            Message(role=RoleEnum.ASSISTANT, content="Passed: pytest tests/test_parser.py")]


def test_text_only_model_needs_no_preflight_estimator_or_capabilities():
    model = TextOnlyModel()
    compactor = ContextCompactor(model, model="arbitrary-model")
    assert compactor.select_prefix(history(), input_budget=20_000) == 2
    assert model.calls == []
    summary = compactor.compact(history())
    assert summary.text.startswith("## What is left")
    assert summary.summarized_through_message_index == 1
    assert len(model.calls) == 1
    prompt = model.calls[0][0][0].content
    for literal in ["exact file paths", "commands that passed", "failing test names", "error snippets", "rejected approaches"]:
        assert literal in prompt


@pytest.mark.parametrize("supported,enabled", [(False, True), (True, False)])
def test_structured_integration_requires_both_metadata_and_explicit_opt_in(supported, enabled):
    def forbidden(*args):
        pytest.fail("Structured callback must not run without both gates")

    model = TextOnlyModel(structured=supported)
    summary = ContextCompactor(
        model, model="any", prefer_structured=enabled, structured_summarizer=forbidden,
    ).compact(history())
    assert summary.text.startswith("## What is left")
    assert len(model.calls) == 1


@pytest.mark.parametrize("failure", [ValueError("bad JSON"), TypeError("invalid fields"), NotImplementedError("unsupported")])
def test_structured_errors_fall_back_to_normal_markdown(failure):
    def invalid(*args):
        raise failure

    model = TextOnlyModel(structured=True)
    summary = ContextCompactor(
        model, model="any", prefer_structured=True, structured_summarizer=invalid,
    ).compact(history())
    assert summary.text.startswith("## What is left")
    assert len(model.calls) == 1


@pytest.mark.parametrize("result", [{"invalid": []}, '{"malformed":', {"text": "  ", "summarized_through_message_index": 100}])
def test_structured_parse_or_schema_failure_falls_back_to_markdown(result):
    model = TextOnlyModel(structured=True)
    summary = ContextCompactor(
        model, model="any", prefer_structured=True, structured_summarizer=lambda *_: result,
    ).compact(history())
    assert summary.summarized_through_message_index == 1
    assert summary.text.startswith("## What is left")
    assert len(model.calls) == 1


def test_valid_structured_integration_cannot_choose_the_coverage_boundary():
    model = TextOnlyModel(structured=True)
    summary = ContextCompactor(
        model, model="any", prefer_structured=True,
        structured_summarizer=lambda *_: {"text": "Verified summary", "summarized_through_message_index": 500},
    ).compact(history())
    assert summary.summarized_through_message_index == 1
    assert summary.text == "Verified summary"
    assert model.calls == []


def tool_history():
    return [
        Message(role=RoleEnum.USER, content="Read src/parser.py"),
        Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="read", name="read_file", arguments={"path": "src/parser.py"})]),
        Message(role=RoleEnum.TOOL, name="read_file", content="START\n" + "verbose source\n" * 1000 + "\nEND: tests/test_parser.py::test_error failed"),
        Message(role=RoleEnum.ASSISTANT, content="The test still fails."),
    ]


def test_bulky_tool_outputs_are_excerpted_without_mutating_the_transcript():
    messages = tool_history()
    original = [message.model_dump() for message in messages]
    model = TextOnlyModel()
    compactor = ContextCompactor(model, model="any", max_tool_output_chars=256)
    assert compactor.select_prefix(messages, input_budget=20_000) == len(messages)
    compactor.compact(messages)
    prompt = model.calls[0][0][0].content
    assert "Tool output excerpt:" in prompt
    assert "characters omitted" in prompt
    assert "START" in prompt
    assert "tests/test_parser.py::test_error failed" in prompt
    assert len(prompt) < len(messages[2].content)
    assert [message.model_dump() for message in messages] == original


def test_tool_output_excerpting_can_be_disabled():
    messages = tool_history()
    model = TextOnlyModel()
    ContextCompactor(model, model="any", max_tool_output_chars=None).compact(messages)
    prompt = model.calls[0][0][0].content
    assert "Tool output excerpt:" not in prompt
    assert "verbose source\\n" * 1000 in prompt


def test_preview_does_not_require_estimation_capability_and_closes_on_failure(monkeypatch):
    from harness.api.runtime_factory import _build_compaction_preview
    from harness.providers.model_metadata import ModelMetadata
    from harness.types.context import ContextSnapshot

    model = TextOnlyModel()
    model.provider = "custom-provider"
    model.metadata = ModelMetadata(context_window=20_000, max_output_tokens=1000)
    closed = []

    def fail(messages, *, model=None):
        raise RuntimeError("summary generation failed")

    model.generate = fail
    model.close = lambda: closed.append(True)

    def create(provider, *, model: str, registry, metadata):
        assert provider == "custom-provider"
        assert registry.specs() == []
        return engine

    engine = model
    monkeypatch.setattr("harness.api.runtime_factory.provider_registry.create_model", create)
    preview = _build_compaction_preview(model, "arbitrary-id")
    snapshot = ContextSnapshot(
        model="arbitrary-id", context_window=20_000, requested_context_window=20_000,
        input_tokens=100, reserved_output=1000, threshold_tokens=15_200,
    )
    with pytest.raises(RuntimeError, match="summary generation failed"):
        preview(history(), snapshot)
    assert closed == [True]


@pytest.mark.parametrize("status,error", [
    (404, {"message": "Endpoint not found"}),
    (400, {"code": "unsupported_response_format"}),
    (422, {"message": "JSON schema output is unsupported"}),
])
def test_unsupported_structured_http_mode_falls_back_to_markdown(status, error):
    import httpx

    def unsupported(*args):
        response = httpx.Response(status, json={"error": error}, request=httpx.Request("POST", "https://provider.test/schema"))
        response.raise_for_status()

    model = TextOnlyModel(structured=True)
    summary = ContextCompactor(
        model, model="any", prefer_structured=True, structured_summarizer=unsupported,
    ).compact(history())
    assert summary.text.startswith("## What is left")
    assert len(model.calls) == 1


@pytest.mark.parametrize("status,error", [
    (401, {"message": "Structured output requires authentication"}),
    (429, {"message": "Quota exhausted"}),
    (400, {"code": "context_length_exceeded"}),
])
def test_unrelated_structured_http_errors_are_not_hidden(status, error):
    import httpx

    def rejected(*args):
        response = httpx.Response(status, json={"error": error}, request=httpx.Request("POST", "https://provider.test/schema"))
        response.raise_for_status()

    model = TextOnlyModel(structured=True)
    with pytest.raises(httpx.HTTPStatusError):
        ContextCompactor(
            model, model="any", prefer_structured=True, structured_summarizer=rejected,
        ).compact(history())
    assert model.calls == []

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from harness.api import runtime_factory
from harness.enums import RoleEnum
from harness.memory.context_config import MAX_TOOL_OUTPUT_CHARS
from harness.providers import ModelAdapter
from harness.providers.model_metadata import ModelMetadata
from harness.runtime import AgentRuntime
from harness.session_events.events import SessionEventType
from harness.tools.registry import ToolRegistry, ToolSpec
from harness.types import Message, Session, ToolCall


def _make_runtime_deps(tool_call_id: str, output: str) -> tuple[ModelAdapter, ToolRegistry]:
    responses = iter([
        Message(
            role=RoleEnum.ASSISTANT,
            tool_calls=[ToolCall(id=tool_call_id, name="big_tool", arguments={})],
        ),
        Message(role=RoleEnum.ASSISTANT, content="Done."),
    ])
    model = Mock(spec=ModelAdapter, generate=Mock(side_effect=lambda *_a, **_kw: next(responses)))
    registry = ToolRegistry()
    registry.register(ToolSpec("big_tool", "Return test output", {"type": "object", "properties": {}}, lambda: output))
    return model, registry


def test_under_threshold_output_passes_through_without_offload(tmp_path: Path) -> None:
    output = "hello\nworld"
    offload_dir = tmp_path / "tool_outputs"
    model, registry = _make_runtime_deps("call_1", output)
    runtime = AgentRuntime(
        model=model,
        registry=registry,
        max_tool_output_chars=100,
        tool_output_dir=offload_dir,
    )
    session = Session(id="s1", messages=[Message(role=RoleEnum.USER, content="run")])
    events = []

    produced = runtime.advance(session, on_event=events.append)

    tool_msg = produced[1]
    assert tool_msg.content == output
    assert not offload_dir.exists()
    tool_result_event = next(e for e in events if e.type == SessionEventType.TOOL_RESULT)
    assert tool_result_event.data["tool_call_id"] == "call_1"
    assert tool_result_event.data["name"] == "big_tool"
    assert tool_result_event.data["result"] == output
    assert "offloaded_path" not in tool_result_event.data


def test_over_threshold_output_is_capped_and_offloaded(tmp_path: Path) -> None:
    lines = [f"line-{i:03d}: " + ("x" * 20) for i in range(20)]
    output = "\n".join(lines)
    offload_dir = tmp_path / "tool_outputs"
    model, registry = _make_runtime_deps("call_big", output)
    runtime = AgentRuntime(
        model=model,
        registry=registry,
        max_tool_output_chars=100,
        tool_output_dir=offload_dir,
    )
    session = Session(id="s2", messages=[Message(role=RoleEnum.USER, content="run")])
    events = []

    produced = runtime.advance(session, on_event=events.append)

    tool_msg = produced[1]
    expected_file = offload_dir / "call_big.txt"
    assert expected_file.is_file()
    assert expected_file.read_text(encoding="utf-8") == output

    assert len(tool_msg.content) < len(output)
    assert tool_msg.content.startswith(output[:50])
    assert tool_msg.content.endswith(output[-50:])
    omitted = len(output) - 100
    assert f"{omitted} characters omitted" in tool_msg.content
    assert "20 lines total" in tool_msg.content
    assert str(expected_file) in tool_msg.content

    tool_result_event = next(e for e in events if e.type == SessionEventType.TOOL_RESULT)
    assert tool_result_event.data["tool_call_id"] == "call_big"
    assert tool_result_event.data["name"] == "big_tool"
    assert tool_result_event.data["result"] == output
    assert tool_result_event.data["error"] is None
    assert tool_result_event.data["error_code"] is None
    assert tool_result_event.data["message"]["content"] == tool_msg.content
    assert tool_result_event.data["offloaded_path"] == str(expected_file)


def test_over_threshold_without_tool_output_dir_caps_cleanly() -> None:
    output = "A" * 200
    model, registry = _make_runtime_deps("call_nodir", output)
    runtime = AgentRuntime(
        model=model,
        registry=registry,
        max_tool_output_chars=40,
        tool_output_dir=None,
    )
    session = Session(id="s3", messages=[Message(role=RoleEnum.USER, content="run")])
    events = []

    produced = runtime.advance(session, on_event=events.append)

    tool_msg = produced[1]
    assert tool_msg.content.startswith("A" * 20)
    assert tool_msg.content.endswith("A" * 20)
    assert "160 characters omitted" in tool_msg.content
    assert "full output was not saved" in tool_msg.content

    tool_result_event = next(e for e in events if e.type == SessionEventType.TOOL_RESULT)
    assert "offloaded_path" not in tool_result_event.data


def test_max_tool_output_chars_none_disables_capping(tmp_path: Path) -> None:
    output = "Z" * (MAX_TOOL_OUTPUT_CHARS + 500)
    offload_dir = tmp_path / "tool_outputs"
    model, registry = _make_runtime_deps("call_uncapped", output)
    runtime = AgentRuntime(
        model=model,
        registry=registry,
        max_tool_output_chars=None,
        tool_output_dir=offload_dir,
    )
    session = Session(id="s4", messages=[Message(role=RoleEnum.USER, content="run")])

    produced = runtime.advance(session)

    assert produced[1].content == output
    assert not offload_dir.exists()


@pytest.mark.parametrize("unsafe_id", ["../../etc/passwd", "", "call:1/2?*", ".."])
def test_tool_call_id_is_sanitized_for_offload_filename(tmp_path: Path, unsafe_id: str) -> None:
    output = "B" * 200
    offload_dir = tmp_path / "tool_outputs"
    model, registry = _make_runtime_deps(unsafe_id, output)
    runtime = AgentRuntime(
        model=model,
        registry=registry,
        max_tool_output_chars=40,
        tool_output_dir=offload_dir,
    )
    session = Session(id="s5", messages=[Message(role=RoleEnum.USER, content="run")])

    produced = runtime.advance(session)

    saved_files = list(offload_dir.iterdir())
    assert len(saved_files) == 1
    saved = saved_files[0]
    assert saved.parent.resolve() == offload_dir.resolve()
    assert saved.suffix == ".txt"
    assert saved.read_text(encoding="utf-8") == output
    assert str(saved) in produced[1].content


@pytest.mark.parametrize("bad_limit", [0, -10, True])
def test_invalid_max_tool_output_chars_raises(bad_limit: object) -> None:
    model = Mock(spec=ModelAdapter)
    with pytest.raises(ValueError, match="max_tool_output_chars"):
        AgentRuntime(model=model, registry=ToolRegistry(), max_tool_output_chars=bad_limit)  # type: ignore[arg-type]


def test_runtime_factory_wires_tool_output_dir_under_data_dir(monkeypatch, tmp_path: Path) -> None:
    workspace = tmp_path / "repo"
    workspace.mkdir()
    data_dir = tmp_path / "app_data"
    monkeypatch.setattr(
        runtime_factory.provider_registry,
        "create_model",
        lambda *args, **kwargs: SimpleNamespace(metadata=ModelMetadata(), close=lambda: None),
    )
    monkeypatch.setattr(runtime_factory, "_build_tool_registry", lambda *args, **kwargs: ToolRegistry())
    session = Session(id="sess-1", workspace=str(workspace), provider="deepseek", model="test")

    runtime, resources, _ = runtime_factory.build_runtime_for_session(session, data_dir=data_dir)
    try:
        assert runtime.tool_output_dir is not None
        assert runtime.tool_output_dir.is_relative_to(data_dir.resolve())
        assert not runtime.tool_output_dir.is_relative_to(workspace.resolve())
        assert runtime.tool_output_dir.name == "tool_outputs"
        assert runtime.max_tool_output_chars == MAX_TOOL_OUTPUT_CHARS
    finally:
        resources.close()

from datetime import datetime, timezone

from harness.enums import RoleEnum
from harness.types import Message, Session
from harness.api.store import SessionRepository
from harness.session_events import TranscriptStore
from harness.session_events.events import RuntimeEvent, SessionEventHandler, SessionEventType


def test_session_defaults_include_timestamps_and_zero_tokens() -> None:
    session = Session(id="s1")

    assert session.messages == []
    assert session.model is None
    assert session.workspace is None
    assert session.input_tokens == 0
    assert session.output_tokens == 0
    assert session.total_tokens == 0
    assert isinstance(session.created_at, datetime)
    assert session.created_at.tzinfo is not None
    assert session.updated_at >= session.created_at


def test_append_message_updates_updated_at() -> None:
    session = Session(id="s1")
    before = session.updated_at

    session.append_message(Message(role=RoleEnum.USER, content="hi"))

    assert len(session.messages) == 1
    assert session.messages[0].created_at.tzinfo == timezone.utc
    assert session.updated_at >= before


def test_add_usage_accumulates_and_sets_total() -> None:
    session = Session(id="s1")
    session.add_usage(input_tokens=10, output_tokens=3)
    session.add_usage(input_tokens=2, output_tokens=1)

    assert session.input_tokens == 12
    assert session.output_tokens == 4
    assert session.total_tokens == 16


def test_provider_selection_and_reply_identity_survive_reopen(tmp_path) -> None:
    transcripts = TranscriptStore(tmp_path / "data")
    store = SessionRepository(transcripts=transcripts)
    session = store.create(provider="openrouter", model="example/model-a")
    transcript = store.open_transcript(session.id)
    assert transcript.read_events()[0].payload["provider"] == "openrouter"
    reply = Message(role=RoleEnum.ASSISTANT, content="Hello", provider="openrouter", model="example/model-a")
    SessionEventHandler(transcript, session_id=session.id).emit(RuntimeEvent(
        type=SessionEventType.ASSISTANT_MESSAGE,
        data={"message_index": 0, "message": reply.model_dump(mode="json")},
    ))
    session.provider = "deepseek"
    session.model = "example/model-b"
    store.save(session)
    reopened = SessionRepository(transcripts=transcripts).get(session.id)
    assert reopened is not None
    assert (reopened.provider, reopened.model) == ("deepseek", "example/model-b")
    assert (reopened.messages[0].provider, reopened.messages[0].model) == ("openrouter", "example/model-a")

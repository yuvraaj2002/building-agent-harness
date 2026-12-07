from datetime import datetime, timezone

from harness.enums import RoleEnum
from harness.types import Message, Session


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

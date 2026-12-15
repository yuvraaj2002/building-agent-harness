"""Reconstruct session state from durable transcript events."""

from harness.providers import DEFAULT_MODEL
from harness.session_events.events import SessionEvent, SessionEventType
from harness.session_events.transcript import Transcript
from harness.types import Message, Session
from harness.types.context import ContextSnapshot
from harness.types.message import ProviderContinuation


_MESSAGE_EVENTS = {
    SessionEventType.USER_MESSAGE,
    SessionEventType.ASSISTANT_MESSAGE,
    SessionEventType.TOOL_RESULT,
    SessionEventType.MESSAGE_UPDATED,
}


def replay_session(transcript: Transcript, session_id: str) -> Session | None:
    events = transcript.read_events()
    start = 0
    for index, event in enumerate(events):
        if event.session_id is not None and event.session_id != session_id:
            raise ValueError(f"Event {event.event_id} belongs to another session")
        if event.type == SessionEventType.SESSION_IMPORTED:
            # Older audit records can predate the session header/message schema.
            start = index

    session = None
    for event in events[start:]:
        if event.type == SessionEventType.SESSION_STARTED:
            if session is not None:
                raise ValueError(f"Duplicate session header in {transcript.path}")
            session = Session.model_validate({
                "created_at": event.timestamp,
                "updated_at": event.timestamp,
                **event.payload,
                "id": session_id,
            })
        elif event.type == SessionEventType.SESSION_IMPORTED:
            session = Session.model_validate(event.payload["session"])
            if session.id != session_id:
                raise ValueError(f"Imported history belongs to another session: {transcript.path}")
        elif session is not None:
            _apply_event(session, event)
        else:
            raise ValueError(f"Missing session header in {transcript.path}")

    # Session replay can include data recorded before the current model policy.
    if session is not None and session.provider == "ollama" and session.model is not None:
        name = session.model.strip().removesuffix(":latest").casefold()
        if name != DEFAULT_MODEL.removesuffix(":latest").casefold():
            session.model = DEFAULT_MODEL
            session.context = None
    return session


def _apply_event(session: Session, event: SessionEvent) -> None:
    data = event.payload
    if event.type in _MESSAGE_EVENTS:
        _apply_message(session, event)
    elif event.type == SessionEventType.CONTEXT_UPDATED:
        session.context = ContextSnapshot.model_validate(data)
    elif event.type == SessionEventType.SESSION_UPDATED:
        updated = {
            **session.model_dump(exclude={"messages", "total_tokens"}),
            **data,
            "id": session.id,
        }
        metadata = Session.model_validate(updated)
        session.provider = metadata.provider
        session.model = metadata.model
        session.context = metadata.context
        session.input_tokens = metadata.input_tokens
        session.output_tokens = metadata.output_tokens
        session.updated_at = metadata.updated_at if "updated_at" in data else event.timestamp
        return
    else:
        return
    session.updated_at = event.timestamp


def _apply_message(session: Session, event: SessionEvent) -> None:
    message = Message.model_validate(event.payload["message"])
    index = event.payload["message_index"]
    if event.type == SessionEventType.MESSAGE_UPDATED:
        if not 0 <= index < len(session.messages):
            raise ValueError(f"Message update targets a missing message at index {index}")
        message.provider_continuation = session.messages[index].provider_continuation
        session.messages[index] = message
        return
    if index != len(session.messages):
        raise ValueError(f"Unexpected transcript message index {index}; expected {len(session.messages)}")
    if event.type == SessionEventType.ASSISTANT_MESSAGE and "provider_continuation" in event.payload:
        message.provider_continuation = ProviderContinuation.model_validate(event.payload["provider_continuation"])
    session.messages.append(message)
    if event.type == SessionEventType.ASSISTANT_MESSAGE and message.usage is not None:
        session.input_tokens += message.usage.input_tokens or 0
        session.output_tokens += message.usage.output_tokens or 0

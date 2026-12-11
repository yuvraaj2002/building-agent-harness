from fastapi import Request

from harness.api.store import SessionStore
from harness.session_events import TranscriptStore


def get_session_store(request: Request) -> SessionStore:
    return request.app.state.sessions


def get_transcript_store(request: Request) -> TranscriptStore:
    return request.app.state.transcripts

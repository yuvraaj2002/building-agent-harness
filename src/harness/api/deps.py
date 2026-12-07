from fastapi import Request

from harness.api.store import SessionStore


def get_session_store(request: Request) -> SessionStore:
    return request.app.state.sessions

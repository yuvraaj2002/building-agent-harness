from fastapi import Request

from harness.api.services.terminal import TerminalManager
from harness.api.store import SessionRepository
from harness.workspaces.path_search import WorkspacePathSearch


def get_session_store(request: Request) -> SessionRepository:
    return request.app.state.sessions


def get_workspace_path_search(request: Request) -> WorkspacePathSearch:
    return request.app.state.workspace_path_search


def get_terminal_manager(request: Request) -> TerminalManager:
    return request.app.state.terminal_manager

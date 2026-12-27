from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from scalar_fastapi import AgentScalarConfig, add_scalar_reference

from harness.api.local import LOCAL_UI_ORIGINS
from harness.api.routes.approvals import router as approvals_router
from harness.api.routes.context import router as context_router
from harness.api.routes.files import router as files_router
from harness.api.routes.health import router as health_router
from harness.api.routes.providers import router as providers_router
from harness.api.routes.sessions import router as sessions_router
from harness.api.routes.steering import router as steering_router
from harness.api.routes.skills import router as skills_router
from harness.api.routes.terminal import router as terminal_router
from harness.api.routes.workspaces import router as workspaces_router
from harness.api.services.terminal import TerminalManager
from harness.api.store import SessionRepository
from harness.session_events import TranscriptStore
from harness.workspaces.path_search import WorkspacePathSearch


@asynccontextmanager
async def lifespan(application: FastAPI):
    transcripts = TranscriptStore()
    application.state.transcripts = transcripts
    application.state.sessions = SessionRepository(transcripts)
    application.state.workspace_path_search = WorkspacePathSearch()
    application.state.terminal_manager = TerminalManager()
    try:
        yield
    finally:
        await application.state.terminal_manager.close_all()
        application.state.workspace_path_search.close()


def create_app() -> FastAPI:
    """Build the HTTP API that will bridge the React UI to AgentRuntime."""
    application = FastAPI(
        title="Building Agent Harness",
        version="0.1.0",
        description="HTTP/SSE bridge for the local coding-agent harness UI.",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=LOCAL_UI_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(workspaces_router)
    application.include_router(files_router)
    application.include_router(health_router)
    application.include_router(providers_router)
    application.include_router(sessions_router)
    application.include_router(approvals_router)
    application.include_router(steering_router)
    application.include_router(context_router)
    application.include_router(skills_router)
    application.include_router(terminal_router)
    add_scalar_reference(application, route="/scalar", agent=AgentScalarConfig(disabled=True), telemetry=False)

    @application.get("/docs", include_in_schema=False)
    def docs_redirect() -> RedirectResponse:
        return RedirectResponse("/scalar")

    return application


app = create_app()

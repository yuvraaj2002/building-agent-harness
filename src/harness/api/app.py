from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from scalar_fastapi import AgentScalarConfig, add_scalar_reference

from harness.api.routes.context import router as context_router
from harness.api.routes.files import router as files_router
from harness.api.routes.health import router as health_router
from harness.api.routes.models import router as models_router
from harness.api.routes.sessions import router as sessions_router
from harness.api.routes.skills import router as skills_router
from harness.api.routes.workspaces import router as workspaces_router
from harness.api.store import SessionStore
from harness.session_events import TranscriptStore
from harness.workspaces.path_search import WorkspacePathSearch

# Vite dev server (direct) + same-origin via /api proxy.
CORS_ORIGINS = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
]


@asynccontextmanager
async def lifespan(application: FastAPI):
    transcripts = TranscriptStore()
    application.state.transcripts = transcripts
    application.state.sessions = SessionStore(transcripts)
    application.state.workspace_path_search = WorkspacePathSearch()
    try:
        yield
    finally:
        application.state.workspace_path_search.close()


def create_app() -> FastAPI:
    """Build the HTTP API that will bridge the React UI to AgentRuntime."""
    application = FastAPI(
        title="Building Agent Harness",
        version="0.1.0",
        description="HTTP/SSE bridge for the local coding-agent harness UI.",
        lifespan=lifespan,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(workspaces_router)
    application.include_router(files_router)
    application.include_router(health_router)
    application.include_router(models_router)
    application.include_router(sessions_router)
    application.include_router(skills_router)
    application.include_router(context_router)
    add_scalar_reference(application, agent=AgentScalarConfig(disabled=True), telemetry=False)
    return application


app = create_app()

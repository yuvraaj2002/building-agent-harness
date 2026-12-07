import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from harness.api.routes.health import router as health_router
from harness.api.routes.sessions import router as sessions_router
from harness.api.store import SessionStore

DEFAULT_DB_PATH = Path(".harness/sessions.db")


@asynccontextmanager
async def lifespan(application: FastAPI):
    db_path = Path(os.environ.get("HARNESS_DB_PATH", str(DEFAULT_DB_PATH))).expanduser()
    store = SessionStore(db_path)
    application.state.sessions = store
    try:
        yield
    finally:
        store.close()


def create_app() -> FastAPI:
    """Build the HTTP API that will bridge the React UI to AgentRuntime."""
    application = FastAPI(
        title="Building Agent Harness",
        version="0.1.0",
        description="HTTP/SSE bridge for the local coding-agent harness UI.",
        lifespan=lifespan,
    )
    application.include_router(health_router)
    application.include_router(sessions_router)
    return application


app = create_app()

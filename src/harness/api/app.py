from fastapi import FastAPI

from harness.api.routes.health import router as health_router


def create_app() -> FastAPI:
    """Build the HTTP API that will bridge the React UI to AgentRuntime."""
    application = FastAPI(
        title="Building Agent Harness",
        version="0.1.0",
        description="HTTP/SSE bridge for the local coding-agent harness UI.",
    )
    application.include_router(health_router)
    return application


app = create_app()

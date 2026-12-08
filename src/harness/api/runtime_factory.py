from __future__ import annotations

import os
from pathlib import Path

from harness.providers import DEFAULT_HOST, DEFAULT_MODEL, OllamaModel
from harness.providers.model import Model
from harness.runtime import AgentRuntime, DEFAULT_MAX_STEPS, DEFAULT_MAX_RUN_SECONDS
from harness.tools import ToolRegistry, build_default_registry
from harness.types import Session


def build_runtime_for_session(
    session: Session, *, max_steps: int = DEFAULT_MAX_STEPS,
    max_run_seconds: float = DEFAULT_MAX_RUN_SECONDS,
) -> tuple[AgentRuntime, Model, ToolRegistry]:
    """Construct model + registry + runtime for an API session."""
    workspace = Path(session.workspace) if session.workspace else None
    registry = build_default_registry(workspace=workspace)

    label = (session.model or DEFAULT_MODEL).strip() or DEFAULT_MODEL
    host = os.environ.get("OLLAMA_HOST", DEFAULT_HOST)
    model = OllamaModel(registry, model=label, host=host)

    runtime = AgentRuntime(
        model=model, registry=registry, preflight=model.preflight, max_steps=max_steps,
        max_run_seconds=max_run_seconds,
    )
    return runtime, model, registry

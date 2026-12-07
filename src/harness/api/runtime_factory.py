from __future__ import annotations

import os
from pathlib import Path

from harness.providers import DEFAULT_HOST, DEFAULT_MODEL, FakeModel, OllamaModel
from harness.providers.model import Model
from harness.runtime import AgentRuntime
from harness.tools import ToolRegistry, build_default_registry
from harness.types import Session


def build_runtime_for_session(session: Session, *, max_steps: int = 20) -> tuple[AgentRuntime, Model, ToolRegistry]:
    """Construct model + registry + runtime for an API session."""
    workspace = Path(session.workspace) if session.workspace else None
    registry = build_default_registry(workspace=workspace)

    label = (session.model or DEFAULT_MODEL).strip()
    if label in {"fake-model", "fake"}:
        model: Model = FakeModel()
    else:
        host = os.environ.get("OLLAMA_HOST", DEFAULT_HOST)
        model = OllamaModel(registry, model=label, host=host)

    return AgentRuntime(model=model, registry=registry, max_steps=max_steps), model, registry

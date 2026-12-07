"""Read model context metadata without loading a model or changing its settings."""

import asyncio
import os
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from harness.providers import DEFAULT_HOST

router = APIRouter(prefix="/models", tags=["models"])


class ModelContext(BaseModel):
    model: str
    active_context_length: int | None = None
    model_context_length: int | None = None
    status: Literal["loaded", "not_loaded", "unavailable"]


def positive_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def canonical_name(name: str) -> str:
    return name.removesuffix(":latest").casefold()


async def read_model_context(model: str) -> ModelContext:
    host = os.environ.get("OLLAMA_HOST", DEFAULT_HOST).rstrip("/")
    async with httpx.AsyncClient(base_url=host, timeout=5) as client:
        running, details = await asyncio.gather(
            client.get("/api/ps"), client.post("/api/show", json={"model": model}),
            return_exceptions=True,
        )
    result = ModelContext(model=model, status="unavailable")
    valid_responses = 0
    if isinstance(running, httpx.Response) and running.is_success:
        try:
            payload = running.json()
            models = payload.get("models") if isinstance(payload, dict) else None
            if isinstance(models, list):
                valid_responses += 1
                result.status = "not_loaded"
                for loaded in models:
                    if not isinstance(loaded, dict):
                        continue
                    name = loaded.get("name") or loaded.get("model")
                    if isinstance(name, str) and canonical_name(name) == canonical_name(model):
                        result.active_context_length = positive_int(loaded.get("context_length"))
                        result.status = "loaded" if result.active_context_length else "unavailable"
                        break
        except ValueError:
            pass
    if isinstance(details, httpx.Response) and details.is_success:
        try:
            payload = details.json()
            info = payload.get("model_info") if isinstance(payload, dict) else None
            if isinstance(info, dict):
                valid_responses += 1
                architecture = info.get("general.architecture")
                result.model_context_length = positive_int(info.get(f"{architecture}.context_length"))
                if result.model_context_length is None:
                    lengths = [positive_int(value) for key, value in info.items() if key.endswith(".context_length")]
                    if len(lengths) == 1:
                        result.model_context_length = lengths[0]
        except ValueError:
            pass
    if not valid_responses:
        raise HTTPException(status_code=502, detail="Could not read model context from Ollama.")
    return result


@router.get("/context", response_model=ModelContext)
async def get_model_context(model: str = Query(min_length=1)) -> ModelContext:
    """Return the active allocation separately from the model file's metadata."""
    name = model.strip()
    if not name:
        raise HTTPException(status_code=422, detail="model must not be blank")
    return await read_model_context(name)

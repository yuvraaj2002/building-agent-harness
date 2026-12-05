from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class ToolSpec:
    """One registered tool: metadata for the model plus a callable handler."""

    name: str
    description: str
    parameters: dict[str, object]
    handler: Callable[..., object]

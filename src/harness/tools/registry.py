from harness.tools.echo import ECHO_PARAMETERS, echo
from harness.types import ToolCall, ToolResult, ToolSpec


class ToolRegistry:
    """Name → ToolSpec map used to validate and execute model-proposed tool calls."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"tool already registered: {spec.name}")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def execute(self, tool_call: ToolCall) -> ToolResult:
        spec = self._tools.get(tool_call.name)
        if spec is None:
            return ToolResult(
                tool_call_id=tool_call.id,
                error=f"unknown tool '{tool_call.name}'",
            )

        try:
            result = spec.handler(**tool_call.arguments)
        except TypeError as exc:
            return ToolResult(tool_call_id=tool_call.id, error=f"invalid arguments: {exc}")
        except Exception as exc:  # noqa: BLE001 - surface tool failures to the model loop
            return ToolResult(tool_call_id=tool_call.id, error=str(exc))

        return ToolResult(tool_call_id=tool_call.id, result=result)


def build_default_registry() -> ToolRegistry:
    """Registry with the built-in tools needed for the fake-model loop."""
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="echo",
            description="Echo text back to the caller.",
            parameters=ECHO_PARAMETERS,
            handler=echo,
        )
    )
    return registry

from enum import Enum
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Annotated, Optional
from uuid import uuid4

import typer

from harness.enums import RoleEnum
from harness.providers import DEFAULT_HOST, DEFAULT_MODEL, FakeModel, OllamaModel
from harness.runtime import AgentRuntime
from harness.tools import build_default_registry
from harness.types import Message, Session

app = typer.Typer(help="Local coding agent harness.")


class Provider(str, Enum):
    ollama = "ollama"
    fake = "fake"


def _print_produced(messages: list[Message]) -> None:
    for message in messages:
        if message.role == RoleEnum.ASSISTANT:
            if message.tool_calls:
                names = ", ".join(
                    f"{call.name}({call.arguments})" for call in message.tool_calls
                )
                typer.echo(f"assistant: tool_calls → {names}")
            if message.content:
                typer.echo(f"assistant: {message.content}")
        elif message.role == RoleEnum.TOOL:
            label = message.name or "tool"
            typer.echo(f"tool[{label}]: {message.content}")


def _handle_user_turn(session: Session, runtime: AgentRuntime, text: str) -> None:
    session.messages.append(Message(role=RoleEnum.USER, content=text))
    typer.echo(f"[{len(session.messages)}] user: {text}")
    produced = runtime.advance(session)
    _print_produced(produced)


@app.command()
def run(
    task: Annotated[
        Optional[str],
        typer.Argument(help="Optional first task. Omit to start an empty interactive session."),
    ] = None,
    repo: Annotated[
        Optional[Path],
        typer.Option(
            "--repo",
            help="Workspace root for list_files / read_file / search_files tools.",
        ),
    ] = None,
    provider: Annotated[
        Provider,
        typer.Option("--provider", help="LLM backend."),
    ] = Provider.ollama,
    model: Annotated[
        str,
        typer.Option("--model", help="Ollama model name (ignored for --provider fake)."),
    ] = DEFAULT_MODEL,
    host: Annotated[
        str,
        typer.Option("--host", help="Ollama base URL (ignored for --provider fake)."),
    ] = DEFAULT_HOST,
) -> None:
    """Interactive session: keep entering messages until Ctrl+C."""
    if provider is Provider.ollama and repo is None:
        raise typer.BadParameter(
            "Ollama runs need a workspace; pass --repo PATH",
            param_hint="--repo",
        )

    workspace = repo.resolve() if repo is not None else None
    if workspace is not None and not workspace.is_dir():
        raise typer.BadParameter(f"not a directory: {workspace}", param_hint="--repo")

    session = Session(id=str(uuid4()), messages=[])
    registry = build_default_registry(workspace=workspace)

    if provider is Provider.fake:
        llm: FakeModel | OllamaModel = FakeModel()
    else:
        llm = OllamaModel(registry, model=model, host=host)

    runtime = AgentRuntime(model=llm, registry=registry)
    typer.echo(f"session: {session.id}")
    typer.echo(f"provider: {provider.value}")
    if provider is Provider.ollama:
        typer.echo(f"model: {model}")
        typer.echo(f"host: {host.rstrip('/')}")
    if workspace is not None:
        typer.echo(f"repo: {workspace}")
    tools = ", ".join(registry.names()) or "(none)"
    typer.echo(f"tools: {tools}")
    typer.echo("Interactive mode — empty line ignored, Ctrl+C or Ctrl+D to end.")

    try:
        if task is not None and task.strip():
            _handle_user_turn(session, runtime, task.strip())

        while True:
            try:
                line = typer.prompt("you")
            except typer.Abort:
                break

            text = line.strip()
            if not text:
                continue
            _handle_user_turn(session, runtime, text)
    except KeyboardInterrupt:
        typer.echo("")
    finally:
        if isinstance(llm, OllamaModel):
            llm.close()

    typer.echo(f"ended — {len(session.messages)} message(s) in session {session.id}")


@app.command()
def version() -> None:
    """Print the installed package version."""
    typer.echo(package_version("building-agent-harness"))


if __name__ == "__main__":
    app()

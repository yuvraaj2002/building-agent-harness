from importlib.metadata import version as package_version
from typing import Annotated, Optional
from uuid import uuid4

import typer

from harness.enums import RoleEnum
from harness.types import Message, Session

app = typer.Typer(help="Local coding agent harness.")


def _append_user_message(session: Session, text: str) -> None:
    session.messages.append(Message(role=RoleEnum.USER, content=text))
    typer.echo(f"[{len(session.messages)}] user: {text}")


@app.command()
def run(
    task: Annotated[
        Optional[str],
        typer.Argument(help="Optional first task. Omit to start an empty interactive session."),
    ] = None,
) -> None:
    """Interactive session: keep entering messages until Ctrl+C."""
    session = Session(id=str(uuid4()), messages=[])
    typer.echo(f"session: {session.id}")
    typer.echo("Interactive mode — empty line ignored, Ctrl+C or Ctrl+D to end.")

    if task is not None and task.strip():
        _append_user_message(session, task.strip())

    try:
        while True:
            try:
                line = typer.prompt("you")
            except typer.Abort:
                break

            text = line.strip()
            if not text:
                continue
            _append_user_message(session, text)
    except KeyboardInterrupt:
        typer.echo("")

    typer.echo(f"ended — {len(session.messages)} message(s) in session {session.id}")


@app.command()
def version() -> None:
    """Print the installed package version."""
    typer.echo(package_version("building-agent-harness"))


if __name__ == "__main__":
    app()

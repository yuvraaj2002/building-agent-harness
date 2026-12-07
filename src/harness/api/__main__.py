"""CLI entry: `python -m harness.api` or the `harness` console script."""

from __future__ import annotations

import argparse
from importlib.metadata import version as package_version


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="harness",
        description="Building Agent Harness HTTP/SSE API (UI bridge).",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Bind address (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Bind port (default: 8000).",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Auto-reload on code changes (dev only).",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Print package version and exit.",
    )
    args = parser.parse_args(argv)

    if args.version:
        print(package_version("building-agent-harness"))
        return

    import uvicorn

    print(f"API listening on http://{args.host}:{args.port}")
    print(f"health: http://{args.host}:{args.port}/health")
    uvicorn.run(
        "harness.api.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()

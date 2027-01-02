"""CLI entry: `python -m harness.api` or the `vire` (`harness` alias) console script."""

from __future__ import annotations

import argparse
from importlib.metadata import version as package_version

from harness.api.local import is_loopback


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="vire",
        description="Vire HTTP/SSE API (local coding-agent harness bridge).",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Loopback bind address (default: 127.0.0.1).",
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
        print(package_version("virecode"))
        return
    if not is_loopback(args.host):
        parser.error("--host must be a loopback address")

    import uvicorn

    host_label = f"[{args.host}]" if ":" in args.host else args.host
    print(f"API listening on http://{host_label}:{args.port}")
    print(f"health: http://{host_label}:{args.port}/health")
    uvicorn.run(
        "harness.api.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()

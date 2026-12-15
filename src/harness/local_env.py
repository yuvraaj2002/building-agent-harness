"""Read local development settings without exporting them to subprocesses."""

import os
from pathlib import Path

from dotenv import dotenv_values

LOCAL_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def read_local_settings(*names: str) -> tuple[str | None, ...]:
    """Read requested settings, with the process environment taking precedence."""
    file_settings = (
        dotenv_values(LOCAL_ENV_FILE, interpolate=False)
        if any(name not in os.environ for name in names) else {}
    )
    return tuple(os.environ.get(name, file_settings.get(name)) for name in names)

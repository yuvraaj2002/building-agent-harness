"""Read and write the user-level Harness settings file."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import ValidationError

from harness.settings.models import HarnessSettings


class SettingsError(RuntimeError):
    """The user settings file could not be read or written."""


class SettingsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path if path is not None else Path.home() / ".harness" / "settings.json"

    def load(self) -> HarnessSettings:
        try:
            data = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return HarnessSettings()
        except (OSError, UnicodeError) as exc:
            raise SettingsError(f"Could not read settings at {self.path}") from exc
        try:
            return HarnessSettings.model_validate_json(data)
        except (ValidationError, ValueError) as exc:
            raise SettingsError(f"Invalid settings in {self.path}; check the JSON and limit values.") from exc

    def save(self, settings: HarnessSettings) -> None:
        temporary: Path | None = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as file:
                temporary = Path(file.name)
                json.dump(settings.model_dump(mode="json"), file, indent=2, allow_nan=False)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            temporary.replace(self.path)
        except OSError as exc:
            raise SettingsError(f"Could not save settings at {self.path}") from exc
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

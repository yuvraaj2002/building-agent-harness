"""Store provider secrets in the native OS vault and active endpoints in local config."""

import hashlib
import importlib
import json
import logging
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4

from keyring.backend import KeyringBackend

from harness.session_events import application_data_dir

_SERVICE = "building-agent-harness"
_LOGGER = logging.getLogger(__name__)


class CredentialStorageError(RuntimeError):
    """Credential configuration or the OS vault could not be accessed."""


class ProviderCredentials:
    """Save and load provider keys through the native OS vault.

    Only endpoint metadata and vault references are stored in local config.
    """

    @classmethod
    def _backend_specs(cls) -> tuple[tuple[str, str], ...]:
        """Return native OS vault backend candidates for this platform."""
        if sys.platform == "darwin":
            return (("keyring.backends.macOS", "Keyring"),)
        if sys.platform == "win32":
            return (("keyring.backends.Windows", "WinVaultKeyring"),)
        if sys.platform.startswith("linux"):
            return (("keyring.backends.SecretService", "Keyring"),)
        return ()

    @classmethod
    def _load_backend(cls, module_name: str, class_name: str) -> KeyringBackend:
        module = importlib.import_module(module_name)
        return getattr(module, class_name)()

    @classmethod
    def _vault(cls) -> KeyringBackend:
        # Select system backends directly so third-party plaintext backends cannot
        # be picked through keyring's automatic selection or config. Prefer the
        # highest-priority viable backend, matching the user's desktop keyring.
        candidates: list[tuple[float, KeyringBackend]] = []
        for module_name, class_name in cls._backend_specs():
            try:
                backend = cls._load_backend(module_name, class_name)
                priority = float(backend.priority)
            except Exception as exc:
                _LOGGER.debug("Provider vault backend %s.%s is unavailable: %s", module_name, class_name, exc)
                continue
            candidates.append((priority, backend))
        if not candidates:
            raise CredentialStorageError(
                "No supported OS credential vault is available. Use macOS Keychain, "
                "Windows Credential Manager, or a Linux Secret Service."
            )
        return max(candidates, key=lambda item: item[0])[1]

    @classmethod
    def _config_path(cls, provider: str) -> Path:
        return application_data_dir().resolve() / "providers" / f"{provider}.json"

    @classmethod
    @contextmanager
    def _locked_config(cls, path: Path) -> Iterator[None]:
        with path.with_suffix(".lock").open("a+b") as lock:
            if sys.platform == "win32":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock, fcntl.LOCK_UN)

    @classmethod
    def _read_config(cls, path: Path) -> tuple[str, UUID | None] | None:
        try:
            raw = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        config = json.loads(raw)
        endpoint = config["baseUrl"]
        if not isinstance(endpoint, str) or not endpoint:
            raise ValueError("Invalid provider endpoint")
        key_id = config.get("keyId")
        return endpoint, UUID(key_id) if key_id is not None else None

    @classmethod
    def _key_ref(cls, path: Path, provider: str, base_url: str, key_id: UUID) -> str:
        # Scope credentials to the data directory and complete endpoint. Editing
        # the config cannot redirect an existing credential to a different URL.
        scope = hashlib.sha256(json.dumps([str(path), base_url, key_id.hex]).encode()).hexdigest()
        return f"{_SERVICE}:{provider}:api_key:{scope}"

    @classmethod
    def load(cls, provider: str) -> tuple[str | None, str] | None:
        """Return the stored key and its associated endpoint, when configured."""
        try:
            path = cls._config_path(provider)
            try:
                path.stat()
            except FileNotFoundError:
                return None
            with cls._locked_config(path):
                config = cls._read_config(path)
                if config is None:
                    return None
                endpoint, key_id = config
                if key_id is None:
                    return None, endpoint
                key = cls._vault().get_password(_SERVICE, cls._key_ref(path, provider, endpoint, key_id))
            if not key:
                raise CredentialStorageError("The saved key is missing from the OS keyring. Save it again.")
            return key, endpoint
        except CredentialStorageError:
            raise
        except Exception:
            raise CredentialStorageError("Could not read provider settings or the OS keyring.") from None

    @classmethod
    def _delete_inactive_key(cls, vault: KeyringBackend, key_ref: str) -> None:
        try:
            vault.delete_password(_SERVICE, key_ref)
        except Exception:
            _LOGGER.warning("Could not remove an inactive provider key from the OS keyring.")

    @classmethod
    def save(cls, provider: str, api_key: str | None, base_url: str) -> str:
        """Store a new vault entry, then atomically activate it through the config."""
        temp_path = None
        try:
            path = cls._config_path(provider)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with cls._locked_config(path):
                previous = cls._read_config(path)
                key_id = uuid4() if api_key is not None else None
                key_ref = (
                    cls._key_ref(path, provider, base_url, key_id)
                    if key_id is not None
                    else f"{_SERVICE}:{provider}:endpoint"
                )
                with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
                    temp_path = Path(stream.name)
                    json.dump({"provider": provider, "baseUrl": base_url, "keyId": str(key_id) if key_id else None}, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
                vault = cls._vault() if api_key is not None or (previous is not None and previous[1] is not None) else None
                if vault is not None:
                    vault.set_password(_SERVICE, key_ref, api_key)
                try:
                    temp_path.replace(path)
                except OSError:
                    if vault is not None:
                        cls._delete_inactive_key(vault, key_ref)
                    raise
                if vault is not None and previous is not None and previous[1] is not None:
                    cls._delete_inactive_key(vault, cls._key_ref(path, provider, previous[0], previous[1]))
                return key_ref
        except CredentialStorageError:
            raise
        except Exception:
            raise CredentialStorageError("Could not save the provider key. Check the OS keyring and local configuration.") from None
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass

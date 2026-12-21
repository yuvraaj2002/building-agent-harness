import os
import sys
import types

import pytest
from keyring.backend import KeyringBackend

from harness.providers import credentials


class FakeBackend(KeyringBackend):
    def __init__(self, priority):
        self._priority = priority

    @property
    def priority(self):
        if isinstance(self._priority, Exception):
            raise self._priority
        return self._priority

    def get_password(self, service, username):
        raise NotImplementedError

    def set_password(self, service, username, password):
        raise NotImplementedError


def _fake_loader(monkeypatch, selection):
    calls = []

    def load(cls, module_name, class_name):
        calls.append((module_name, class_name))
        result = selection.get((module_name, class_name))
        if isinstance(result, Exception):
            raise result
        if result is None:
            raise ImportError(f"{module_name}.{class_name} is unavailable")
        return result

    monkeypatch.setattr(credentials.ProviderCredentials, "_load_backend", classmethod(load))
    return calls


def test_backend_specs_cover_macos_windows_and_linux(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert credentials.ProviderCredentials._backend_specs() == (("keyring.backends.macOS", "Keyring"),)

    monkeypatch.setattr(sys, "platform", "win32")
    assert credentials.ProviderCredentials._backend_specs() == (("keyring.backends.Windows", "WinVaultKeyring"),)

    monkeypatch.setattr(sys, "platform", "linux")
    assert credentials.ProviderCredentials._backend_specs() == (("keyring.backends.SecretService", "Keyring"),)

    monkeypatch.setattr(sys, "platform", "freebsd")
    assert credentials.ProviderCredentials._backend_specs() == ()


def test_vault_selects_macos_keychain(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    backend = FakeBackend(5)
    calls = _fake_loader(monkeypatch, {("keyring.backends.macOS", "Keyring"): backend})

    assert credentials.ProviderCredentials._vault() is backend
    assert calls == [("keyring.backends.macOS", "Keyring")]


def test_vault_selects_windows_credential_manager(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    backend = FakeBackend(5)
    calls = _fake_loader(monkeypatch, {("keyring.backends.Windows", "WinVaultKeyring"): backend})

    assert credentials.ProviderCredentials._vault() is backend
    assert calls == [("keyring.backends.Windows", "WinVaultKeyring")]


def test_vault_selects_linux_secret_service(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    secret_service = FakeBackend(5)
    calls = _fake_loader(monkeypatch, {
        ("keyring.backends.SecretService", "Keyring"): secret_service,
    })

    assert credentials.ProviderCredentials._vault() is secret_service
    assert calls == [("keyring.backends.SecretService", "Keyring")]


@pytest.mark.parametrize("platform", ["darwin", "win32", "linux"])
def test_vault_skips_unavailable_backends(monkeypatch, platform):
    monkeypatch.setattr(sys, "platform", platform)
    _fake_loader(monkeypatch, {
        ("keyring.backends.macOS", "Keyring"): RuntimeError("Keychain unavailable"),
        ("keyring.backends.Windows", "WinVaultKeyring"): RuntimeError("Credential Manager unavailable"),
        ("keyring.backends.SecretService", "Keyring"): RuntimeError("Secret Service unavailable"),
    })

    with pytest.raises(credentials.CredentialStorageError, match="No supported OS credential vault"):
        credentials.ProviderCredentials._vault()


def test_vault_rejects_unsupported_platform(monkeypatch):
    monkeypatch.setattr(sys, "platform", "freebsd")
    _fake_loader(monkeypatch, {})

    with pytest.raises(credentials.CredentialStorageError, match="No supported OS credential vault"):
        credentials.ProviderCredentials._vault()


def test_vault_does_not_use_keyring_automatic_selection(monkeypatch):
    import keyring
    import keyring.core

    def fail():
        raise AssertionError("keyring's automatic backend selection must not be used")

    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")
    monkeypatch.setattr(keyring, "get_keyring", fail)
    monkeypatch.setattr(keyring.core, "get_keyring", fail)
    monkeypatch.setattr(sys, "platform", "darwin")
    backend = FakeBackend(5)
    calls = _fake_loader(monkeypatch, {("keyring.backends.macOS", "Keyring"): backend})

    assert credentials.ProviderCredentials._vault() is backend
    assert calls == [("keyring.backends.macOS", "Keyring")]


def test_vault_returns_native_backend_on_supported_platform():
    specs = credentials.ProviderCredentials._backend_specs()
    if not specs:
        pytest.skip("OS credential vault is not supported on this platform")
    try:
        backend = credentials.ProviderCredentials._vault()
    except credentials.CredentialStorageError:
        pytest.skip("OS credential vault is unavailable in this environment")
    assert type(backend).__module__ in {module for module, _ in specs}


def _install_fake_msvcrt(monkeypatch):
    calls = []

    class FakeMsvcrt(types.ModuleType):
        LK_LOCK = 1
        LK_UNLCK = 3

        def locking(self, fd, mode, nbytes):
            calls.append((fd, mode, nbytes, os.lseek(fd, 0, os.SEEK_CUR)))

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "msvcrt", FakeMsvcrt("msvcrt"))
    return calls


def test_locked_config_uses_windows_file_locking(monkeypatch, tmp_path):
    calls = _install_fake_msvcrt(monkeypatch)
    path = tmp_path / "deepseek.json"

    with credentials.ProviderCredentials._locked_config(path):
        assert path.with_suffix(".lock").exists()
        assert [call[1:] for call in calls] == [(1, 1, 0)]
    assert [call[1:] for call in calls] == [
        (1, 1, 0),
        (3, 1, 0),
    ]
    assert calls[0][0] == calls[1][0]
    assert isinstance(calls[0][0], int)


def test_locked_config_releases_windows_lock_on_error(monkeypatch, tmp_path):
    calls = _install_fake_msvcrt(monkeypatch)
    path = tmp_path / "deepseek.json"

    with pytest.raises(RuntimeError, match="boom"):
        with credentials.ProviderCredentials._locked_config(path):
            raise RuntimeError("boom")
    assert [(call[1], call[2]) for call in calls] == [(1, 1), (3, 1)]

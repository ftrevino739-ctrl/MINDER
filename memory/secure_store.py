"""Fail-closed access to supported operating-system credential vaults.

This module intentionally rejects plaintext, null, environment, and arbitrary
third-party keyring backends. It is intended for long-lived OAuth credentials;
it does not silently fall back to config/api_keys.json.
"""
from __future__ import annotations

import importlib
from typing import Any


class SecureStoreError(RuntimeError):
    """The OS credential vault is missing, unsupported, or unavailable."""


_SUPPORTED_BACKENDS = {
    ("keyring.backends.Windows", "WinVaultKeyring"),
    ("keyring.backends.macOS", "Keyring"),
    ("keyring.backends.SecretService", "Keyring"),
    ("keyring.backends.kwallet", "DBusKeyring"),
}
_SERVICE_PREFIX = "MINDER"


def _keyring_module():
    try:
        return importlib.import_module("keyring")
    except Exception:
        raise SecureStoreError(
            "Install MINDER's keyring dependency and configure an OS credential vault."
        ) from None


def _backend():
    keyring = _keyring_module()
    try:
        backend = keyring.get_keyring()
        identity = (type(backend).__module__, type(backend).__name__)
        priority = float(getattr(backend, "priority", 0))
    except Exception:
        raise SecureStoreError(
            "The operating-system credential vault could not be initialized."
        ) from None

    if identity not in _SUPPORTED_BACKENDS or priority < 1:
        raise SecureStoreError(
            "No supported operating-system credential vault is active. "
            "MINDER will not store OAuth tokens in plaintext."
        )
    return keyring


def backend_name() -> str:
    """Return a non-secret, human-readable backend name."""
    _backend()
    keyring = _keyring_module()
    try:
        backend = keyring.get_keyring()
        return f"{type(backend).__module__}.{type(backend).__name__}"
    except Exception:
        raise SecureStoreError(
            "The operating-system credential vault could not be inspected."
        ) from None


def _service(service: str) -> str:
    value = str(service or "").strip()
    if not value or len(value) > 120 or any(ord(ch) < 32 for ch in value):
        raise ValueError("Credential service name is invalid.")
    return f"{_SERVICE_PREFIX}/{value}"


def _username(username: str) -> str:
    value = str(username or "").strip()
    if not value or len(value) > 240 or any(ord(ch) < 32 for ch in value):
        raise ValueError("Credential account name is invalid.")
    return value


def set_secret(service: str, username: str, secret: str) -> None:
    """Store and read-back verify a secret in the approved OS vault."""
    if not isinstance(secret, str) or not secret:
        raise ValueError("Credential value must be a non-empty string.")
    if len(secret) > 1_000_000:
        raise ValueError("Credential value exceeds the supported size.")
    service_name, account = _service(service), _username(username)
    keyring = _backend()
    try:
        keyring.set_password(service_name, account, secret)
        stored = keyring.get_password(service_name, account)
        if stored != secret:
            raise SecureStoreError(
                "The operating-system credential vault did not verify the saved value."
            )
    except SecureStoreError:
        raise
    except Exception:
        raise SecureStoreError(
            "The operating-system credential vault rejected the credential."
        ) from None


def get_secret(service: str, username: str) -> str | None:
    """Read a secret; absence is None, vault failure is an explicit error."""
    service_name, account = _service(service), _username(username)
    keyring = _backend()
    try:
        value = keyring.get_password(service_name, account)
    except Exception:
        raise SecureStoreError(
            "The operating-system credential vault could not read this credential."
        ) from None
    if value is not None and not isinstance(value, str):
        raise SecureStoreError("The operating-system credential vault returned invalid data.")
    return value or None


def delete_secret(service: str, username: str) -> bool:
    """Delete a secret, returning False when no matching credential exists."""
    service_name, account = _service(service), _username(username)
    keyring = _backend()
    try:
        existing = keyring.get_password(service_name, account)
        if existing is None:
            return False
        keyring.delete_password(service_name, account)
        if keyring.get_password(service_name, account) is not None:
            raise SecureStoreError(
                "The operating-system credential vault did not confirm deletion."
            )
        return True
    except SecureStoreError:
        raise
    except Exception:
        raise SecureStoreError(
            "The operating-system credential vault could not delete this credential."
        ) from None

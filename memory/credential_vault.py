"""Store MINDER configuration secrets in the OS credential vault when one exists.

Windows Credential Manager, macOS Keychain, and Linux Secret Service / KWallet
are the only accepted backends. They are the same backends
``memory.secure_store`` already allows. If none is active, secrets stay in
``config/api_keys.json`` exactly as before. This module never logs secret
values and never claims a missing vault is encrypted storage.
"""
from __future__ import annotations

import copy
import threading
from typing import Any

from memory import secure_store

MARK = "__minder_secret__"
_SERVICE = "config-secrets"
_EXACT = {
    "api_key",
    "gemini_api_key",
    "access_token",
    "refresh_token",
    "id_token",
    "client_secret",
}
_SUFFIXES = (
    "_api_key",
    "_access_token",
    "_refresh_token",
    "_client_secret",
)

_lock = threading.Lock()
_cache: dict[str, str] = {}
_unreadable: set[str] = set()


def is_secret_field(name: str) -> bool:
    key = str(name or "").strip().lower()
    return key in _EXACT or key.endswith(_SUFFIXES)


def is_reference(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and set(value.keys()) == {MARK}
        and isinstance(value.get(MARK), str)
        and bool(value[MARK].strip())
        and len(value[MARK]) <= 240
        and not any(ord(ch) < 32 for ch in value[MARK])
    )


def vault_status() -> dict:
    """Non-secret description of where new API secrets will be written."""
    try:
        backend = secure_store.backend_name()
    except Exception:
        return {
            "active": False,
            "backend": "",
            "storage": "config-file",
            "detail": (
                "No supported OS credential vault is active. API keys remain "
                "in the local config file, protected only by file permissions."
            ),
        }
    return {
        "active": True,
        "backend": backend,
        "storage": "os-vault",
        "detail": f"API secrets are stored in {backend}. The config file keeps a reference, not the secret.",
    }


def was_unreadable(account: str) -> bool:
    with _lock:
        return account in _unreadable


def as_secret(value: Any) -> str:
    """Return a secret string. References are resolved; failures become ''."""
    if isinstance(value, str):
        return value
    if not is_reference(value):
        return ""
    return _read_account(str(value[MARK]))


def reveal_config(data: dict) -> dict:
    """Return a copy with vault references replaced by secret strings.

    A vault that cannot be read yields an empty string for that field and
    remembers the failure so a later save does not treat the blank as deletion.
    """
    if not isinstance(data, dict):
        return {}
    if not _contains_reference(data):
        return data
    return _reveal(data)


def protect_for_disk(data: dict, previous: dict | None) -> dict:
    """Return a copy safe to write. Plaintext secrets move into the vault.

    The caller's in-memory config is not modified. If the vault is missing or
    rejects a write, the plaintext value is kept so MINDER does not lock the
    user out or pretend the secret was moved.
    """
    if not isinstance(data, dict):
        return {}
    if not vault_status()["active"]:
        return data
    return _protect(data, previous if isinstance(previous, dict) else {}, "")


def _contains_reference(node: Any) -> bool:
    if is_reference(node):
        return True
    if isinstance(node, dict):
        return any(_contains_reference(value) for value in node.values())
    if isinstance(node, list):
        return any(_contains_reference(value) for value in node)
    return False


def _reveal(node: Any) -> Any:
    if is_reference(node):
        return _read_account(str(node[MARK]))
    if isinstance(node, dict):
        return {key: _reveal(value) for key, value in node.items()}
    if isinstance(node, list):
        return [_reveal(value) for value in node]
    return node


def _read_account(account: str) -> str:
    with _lock:
        cached = _cache.get(account)
    if cached is not None:
        return cached
    try:
        secret = secure_store.get_secret(_SERVICE, account)
    except Exception:
        with _lock:
            _unreadable.add(account)
            _cache.pop(account, None)
        return ""
    if not isinstance(secret, str) or not secret:
        with _lock:
            _unreadable.discard(account)
            _cache.pop(account, None)
        return ""
    with _lock:
        _unreadable.discard(account)
        _cache[account] = secret
    return secret


def _protect(node: Any, previous: Any, path: str) -> Any:
    if isinstance(node, dict) and not is_reference(node):
        prev = previous if isinstance(previous, dict) else {}
        protected = {}
        for key, value in node.items():
            child = f"{path}/{key}" if path else str(key)
            if is_secret_field(str(key)):
                protected[key] = _protect_secret(child, value, prev.get(key))
            else:
                protected[key] = _protect(value, prev.get(key), child)
        return protected
    if isinstance(node, list):
        prev_list = previous if isinstance(previous, list) else []
        return [
            _protect(value, prev_list[i] if i < len(prev_list) else None, f"{path}[{i}]")
            for i, value in enumerate(node)
        ]
    return copy.deepcopy(node)


def _protect_secret(account: str, value: Any, previous: Any) -> Any:
    if is_reference(value):
        return {MARK: str(value[MARK])}
    if not isinstance(value, str):
        return copy.deepcopy(value)
    text = value.strip()
    if not text:
        if is_reference(previous) and was_unreadable(str(previous[MARK])):
            return {MARK: str(previous[MARK])}
        if is_reference(previous):
            _delete_account(str(previous[MARK]))
        elif account:
            _delete_account(account)
        return ""
    if len(account) > 240 or any(ord(ch) < 32 for ch in account):
        return text
    try:
        secure_store.set_secret(_SERVICE, account, text)
    except Exception:
        return text
    with _lock:
        _cache[account] = text
        _unreadable.discard(account)
    return {MARK: account}


def _delete_account(account: str) -> None:
    try:
        secure_store.delete_secret(_SERVICE, account)
    except Exception:
        return
    with _lock:
        _cache.pop(account, None)
        _unreadable.discard(account)

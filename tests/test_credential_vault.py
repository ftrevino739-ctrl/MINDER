"""OS credential vault coverage for provider secrets. No real vault is contacted."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memory import config_manager, credential_vault, secure_store


class _Vault:
    def __init__(self):
        self.values = {}

    def backend_name(self):
        return "keyring.backends.Windows.WinVaultKeyring"

    def set_secret(self, service, username, secret):
        self.values[(service, username)] = secret

    def get_secret(self, service, username):
        return self.values.get((service, username))

    def delete_secret(self, service, username):
        self.values.pop((service, username), None)
        return True


class CredentialVaultTests(unittest.TestCase):
    def setUp(self):
        credential_vault._cache.clear()
        credential_vault._unreadable.clear()

    def test_inactive_vault_keeps_plaintext_config(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "config"
            config_file = root / "api_keys.json"
            with (
                patch.object(config_manager, "CONFIG_DIR", root),
                patch.object(config_manager, "CONFIG_FILE", config_file),
                patch.object(secure_store, "backend_name", side_effect=secure_store.SecureStoreError("no vault")),
            ):
                config_manager.save_provider_config(
                    "openai_compat@groq",
                    {"model": "test-model", "api_key": "plain-secret"},
                )
                raw = json.loads(config_file.read_text(encoding="utf-8"))
                stored = raw["providers"]["creds"]["openai_compat@groq"]
                self.assertEqual(stored["api_key"], "plain-secret")
                self.assertEqual(
                    config_manager.get_provider_config("openai_compat@groq")["api_key"],
                    "plain-secret",
                )

    def test_active_vault_round_trip_hides_secret_on_disk(self):
        vault = _Vault()
        secret = "vault-only-secret-value"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "config"
            config_file = root / "api_keys.json"
            with (
                patch.object(config_manager, "CONFIG_DIR", root),
                patch.object(config_manager, "CONFIG_FILE", config_file),
                patch.object(secure_store, "backend_name", vault.backend_name),
                patch.object(secure_store, "set_secret", vault.set_secret),
                patch.object(secure_store, "get_secret", vault.get_secret),
                patch.object(secure_store, "delete_secret", vault.delete_secret),
            ):
                config_manager.save_api_keys(secret)
                config_manager.save_provider_config(
                    "openai_compat@groq",
                    {"model": "llama", "api_key": secret},
                )
                disk = config_file.read_text(encoding="utf-8")
                self.assertNotIn(secret, disk)
                raw = json.loads(disk)
                self.assertTrue(credential_vault.is_reference(raw["gemini_api_key"]))
                self.assertEqual(config_manager.get_gemini_key(), secret)
                loaded = config_manager.get_provider_config("openai_compat@groq")
                self.assertEqual(loaded["api_key"], secret)
                self.assertEqual(loaded["model"], "llama")

                config_manager.save_provider_config("openai_compat@groq", {"api_key": ""})
                self.assertEqual(
                    config_manager.get_provider_config("openai_compat@groq")["api_key"],
                    "",
                )
                self.assertNotIn(secret, config_file.read_text(encoding="utf-8"))

    def test_unreadable_vault_is_not_treated_as_deletion(self):
        vault = _Vault()
        secret = "keep-me-if-the-vault-blips"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "config"
            config_file = root / "api_keys.json"
            with (
                patch.object(config_manager, "CONFIG_DIR", root),
                patch.object(config_manager, "CONFIG_FILE", config_file),
                patch.object(secure_store, "backend_name", vault.backend_name),
                patch.object(secure_store, "set_secret", vault.set_secret),
                patch.object(secure_store, "delete_secret", vault.delete_secret),
            ):
                with patch.object(secure_store, "get_secret", vault.get_secret):
                    config_manager.save_provider_config(
                        "anthropic@anthropic",
                        {"api_key": secret, "model": "claude"},
                    )
                credential_vault._cache.clear()

                def fail_read(*_args, **_kwargs):
                    raise secure_store.SecureStoreError("vault offline")

                with patch.object(secure_store, "get_secret", side_effect=fail_read):
                    self.assertEqual(
                        config_manager.get_provider_config("anthropic@anthropic")["api_key"],
                        "",
                    )
                    config_manager.save_provider_config(
                        "anthropic@anthropic", {"model": "claude-next"}
                    )
                disk = config_file.read_text(encoding="utf-8")
                self.assertNotIn(secret, disk)
                with patch.object(secure_store, "get_secret", vault.get_secret):
                    credential_vault._cache.clear()
                    loaded = config_manager.get_provider_config("anthropic@anthropic")
                self.assertEqual(loaded["api_key"], secret)
                self.assertEqual(loaded["model"], "claude-next")

    def test_vault_rejection_keeps_plaintext_and_does_not_echo_it(self):
        secret = "rejected-secret-value"

        def reject(*_args, **_kwargs):
            raise secure_store.SecureStoreError("backend refused the credential")

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "config"
            config_file = root / "api_keys.json"
            with (
                patch.object(config_manager, "CONFIG_DIR", root),
                patch.object(config_manager, "CONFIG_FILE", config_file),
                patch.object(secure_store, "backend_name", return_value="keyring.backends.Windows.WinVaultKeyring"),
                patch.object(secure_store, "set_secret", side_effect=reject),
            ):
                config_manager.save_provider_config("openai_compat@groq", {"api_key": secret})
                stored = json.loads(config_file.read_text(encoding="utf-8"))
                self.assertEqual(
                    stored["providers"]["creds"]["openai_compat@groq"]["api_key"],
                    secret,
                )


if __name__ == "__main__":
    unittest.main()

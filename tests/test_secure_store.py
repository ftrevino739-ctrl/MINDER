"""Tests for the fail-closed operating-system credential vault adapter."""
from __future__ import annotations

import sys
import types
import unittest
from unittest.mock import patch

from memory import secure_store


class SupportedBackend:
    __module__ = "keyring.backends.Windows"

    priority = 5


class UnsupportedBackend:
    __module__ = "keyring.backends.file"

    priority = 1


class SecureStoreTests(unittest.TestCase):
    def fake_keyring(self, backend=None):
        values = {}

        def set_password(service, username, value):
            values[(service, username)] = value

        def get_password(service, username):
            return values.get((service, username))

        def delete_password(service, username):
            values.pop((service, username), None)

        module = types.SimpleNamespace(
            get_keyring=lambda: backend or SupportedBackend(),
            set_password=set_password,
            get_password=get_password,
            delete_password=delete_password,
        )
        return module, values

    def test_supported_backend_round_trip_and_delete(self):
        fake, values = self.fake_keyring()
        with patch.dict(sys.modules, {"keyring": fake}):
            secure_store.set_secret("chatgpt/profile-1", "registration-A", "opaque-token")
            self.assertEqual(
                secure_store.get_secret("chatgpt/profile-1", "registration-A"),
                "opaque-token",
            )
            self.assertIn(
                ("MINDER/chatgpt/profile-1", "registration-A"), values
            )
            self.assertTrue(
                secure_store.delete_secret("chatgpt/profile-1", "registration-A")
            )
            self.assertIsNone(
                secure_store.get_secret("chatgpt/profile-1", "registration-A")
            )
            self.assertFalse(
                secure_store.delete_secret("chatgpt/profile-1", "registration-A")
            )

    def test_unsupported_plaintext_backend_fails_closed(self):
        fake, _ = self.fake_keyring(UnsupportedBackend())
        with patch.dict(sys.modules, {"keyring": fake}):
            with self.assertRaisesRegex(secure_store.SecureStoreError, "will not store"):
                secure_store.set_secret("chatgpt", "profile", "token")

    def test_missing_keyring_dependency_fails_closed(self):
        with patch.dict(sys.modules, {"keyring": None}):
            with self.assertRaises(secure_store.SecureStoreError):
                secure_store.get_secret("chatgpt", "profile")

    def test_invalid_secret_and_identifiers_are_rejected(self):
        fake, _ = self.fake_keyring()
        with patch.dict(sys.modules, {"keyring": fake}):
            for value in ("", None, 12):
                with self.assertRaises(ValueError):
                    secure_store.set_secret("chatgpt", "profile", value)
            with self.assertRaises(ValueError):
                secure_store.get_secret("", "profile")
            with self.assertRaises(ValueError):
                secure_store.get_secret("chatgpt", "")

    def test_backend_exception_does_not_echo_secret(self):
        class Broken:
            __module__ = "keyring.backends.Windows"
            priority = 5

        fake, _ = self.fake_keyring(Broken())
        def fail(*_args, **_kwargs):
            raise RuntimeError("opaque-token leaked by fake backend")
        fake.set_password = fail
        with patch.dict(sys.modules, {"keyring": fake}):
            with self.assertRaises(secure_store.SecureStoreError) as caught:
                secure_store.set_secret("chatgpt", "profile", "opaque-token")
            self.assertNotIn("opaque-token", str(caught.exception))


if __name__ == "__main__":
    unittest.main()

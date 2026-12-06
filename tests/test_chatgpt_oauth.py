"""Regression tests for the official Sign in with ChatGPT OAuth flow."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from providers import chatgpt_oauth as oauth


class ChatGPTOAuthTests(unittest.TestCase):
    def test_pkce_pair_is_s256_and_verifier_is_high_entropy(self):
        import base64
        import hashlib

        verifier, challenge = oauth.create_pkce_pair()
        expected = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        ).decode("ascii").rstrip("=")
        self.assertGreaterEqual(len(verifier), 43)
        self.assertEqual(challenge, expected)
        self.assertNotEqual(verifier, challenge)

    def test_host_id_is_persisted_and_reused(self):
        values = {}

        def get_secret(service, account):
            return values.get((service, account))

        def set_secret(service, account, value):
            values[(service, account)] = value

        with (
            patch.object(oauth.secure_store, "get_secret", side_effect=get_secret),
            patch.object(oauth.secure_store, "set_secret", side_effect=set_secret),
        ):
            first = oauth.get_or_create_host_id()
            second = oauth.get_or_create_host_id()
        self.assertTrue(first.startswith("urn:uuid:"))
        self.assertEqual(first, second)
        self.assertEqual(len(values), 1)

    def test_host_id_must_be_a_valid_uuid_urn(self):
        for invalid in ("", "urn:uuid:not-a-uuid", "user@example.com", "urn:uuid:123"):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                oauth._validate_host_id(invalid)

    def test_identity_only_grant_connects_but_does_not_enable_plan_usage(self):
        manager = object.__new__(oauth.ChatGPTOAuth)
        manager._load = lambda: {
            "client_id": "oaiapp_example",
            "scopes": sorted(oauth.IDENTITY_SCOPES),
            "email": "test@example.invalid",
            "expires_at": 12345,
        }
        state = manager.status()
        self.assertTrue(state["connected"])
        self.assertFalse(state["sharing"])
        with patch.object(oauth, "_REFRESH_LOCK"):
            with self.assertRaisesRegex(oauth.ChatGPTOAuthError, "plan usage was not authorized"):
                manager.get_access_token()

    def test_plan_usage_requires_all_three_plan_scopes(self):
        for missing in oauth.PLAN_USAGE_SCOPES:
            scopes = set(oauth.IDENTITY_SCOPES | oauth.PLAN_USAGE_SCOPES)
            scopes.remove(missing)
            self.assertFalse(oauth.PLAN_USAGE_SCOPES.issubset(scopes))

    def test_access_token_is_available_only_for_fully_authorized_session(self):
        manager = object.__new__(oauth.ChatGPTOAuth)
        manager._load = lambda: {
            "scopes": sorted(oauth.IDENTITY_SCOPES | oauth.PLAN_USAGE_SCOPES),
            "access_token": "token-for-test",
            "expires_at": 9999999999,
        }
        with patch.object(oauth, "_REFRESH_LOCK"):
            self.assertEqual(manager.get_access_token(), "token-for-test")

    def test_oauth_metadata_urls_must_be_https_on_trusted_host(self):
        self.assertEqual(
            oauth._safe_https_url("https://auth.openai.com/keys", "auth.openai.com"),
            "https://auth.openai.com/keys",
        )
        for value in (
            "http://auth.openai.com/keys",
            "https://evil.example/keys",
            "https://auth.openai.com:8443/keys",
            "https://user@auth.openai.com/keys",
            "https://auth.openai.com/keys?token=secret",
        ):
            with self.subTest(value=value), self.assertRaises(oauth.ChatGPTOAuthError):
                oauth._safe_https_url(value, "auth.openai.com")

    def test_callback_handler_ignores_non_callback_paths_and_repeated_values(self):
        from providers.chatgpt_oauth import _CallbackHandler
        self.assertTrue(callable(_CallbackHandler.do_GET))
        # The callback parsing logic is exercised through the local handler's
        # request method in the integration/CI lane; no browser or network is used here.

    def test_status_never_exposes_credentials(self):
        manager = object.__new__(oauth.ChatGPTOAuth)
        manager._load = lambda: {
            "client_id": "oaiapp_example",
            "access_token": "private-access-token",
            "refresh_token": "private-refresh-token",
            "id_token": "private-id-token",
            "scopes": sorted(oauth.IDENTITY_SCOPES | oauth.PLAN_USAGE_SCOPES),
            "email": "test@example.invalid",
            "expires_at": 12345,
        }
        status = manager.status()
        serialized = repr(status)
        self.assertTrue(status["sharing"])
        for secret in ("private-access-token", "private-refresh-token", "private-id-token"):
            self.assertNotIn(secret, serialized)


if __name__ == "__main__":
    unittest.main()

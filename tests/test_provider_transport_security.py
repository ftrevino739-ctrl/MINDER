"""Credential transport safeguards for custom OpenAI-compatible endpoints."""
from __future__ import annotations

import unittest

from providers.llm_openai import (
    OpenAICompatLLM,
    _is_loopback,
    _validate_transport,
)


class ProviderTransportSecurityTests(unittest.TestCase):
    def test_loopback_http_with_api_key_is_allowed_for_local_runtime(self):
        url = "http://127.0.0.1:11434/v1"
        self.assertTrue(_is_loopback(url))
        _validate_transport(url, "local-test-key")

    def test_constructor_rejects_remote_http_credentials_before_client_import(self):
        with self.assertRaisesRegex(ValueError, "plain HTTP"):
            OpenAICompatLLM({
                "base_url": "http://model.example.test/v1",
                "api_key": "test-secret",
            })

    def test_ipv6_loopback_is_recognised(self):
        self.assertTrue(_is_loopback("http://[::1]:11434/v1"))
        _validate_transport("http://[::1]:11434/v1", "local-test-key")

    def test_remote_http_with_api_key_is_rejected(self):
        for url in (
            "http://192.168.1.40:1234/v1",
            "http://10.0.0.8:8080/v1",
            "http://model.example.test/v1",
        ):
            with self.subTest(url=url):
                with self.assertRaisesRegex(ValueError, "plain HTTP"):
                    _validate_transport(url, "test-secret")

    def test_remote_https_with_api_key_is_allowed(self):
        _validate_transport("https://api.example.test/v1", "test-secret")

    def test_remote_http_without_api_key_remains_available(self):
        # Preserves explicitly configured self-hosted endpoints that do not
        # require authentication, while refusing to expose bearer credentials.
        _validate_transport("http://192.168.1.40:1234/v1", "")

    def test_url_embedded_credentials_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Do not put credentials"):
            _validate_transport("https://user:password@example.test/v1", "")

    def test_query_and_fragment_are_rejected(self):
        for url in (
            "https://api.example.test/v1?token=secret",
            "https://api.example.test/v1#secret",
        ):
            with self.subTest(url=url):
                with self.assertRaisesRegex(ValueError, "query strings"):
                    _validate_transport(url, "")

    def test_non_http_schemes_and_missing_hosts_are_rejected(self):
        for url in ("ftp://api.example.test/v1", "file:///tmp/model", "http:///v1"):
            with self.subTest(url=url):
                with self.assertRaisesRegex(ValueError, "HTTP or HTTPS"):
                    _validate_transport(url, "")

    def test_invalid_ports_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Invalid provider address"):
            _validate_transport("http://127.0.0.1:99999/v1", "")


if __name__ == "__main__":
    unittest.main()

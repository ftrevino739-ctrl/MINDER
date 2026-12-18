"""Provider role assignment writes config and never stores or returns secrets."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from memory import config_manager


class ProviderRoleTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self._old_config_dir = config_manager.CONFIG_DIR
        self._old_config_file = config_manager.CONFIG_FILE
        config_manager.CONFIG_DIR = Path(self._temporary.name) / "config"
        config_manager.CONFIG_FILE = config_manager.CONFIG_DIR / "api_keys.json"

    def tearDown(self) -> None:
        config_manager.CONFIG_DIR = self._old_config_dir
        config_manager.CONFIG_FILE = self._old_config_file
        self._temporary.cleanup()

    def test_catalog_includes_requested_services_and_skips_disabled(self) -> None:
        from core.provider_roles import selectable_llms

        rows = {row["id"]: row for row in selectable_llms()}
        for service in (
            "openai_compat@ollama", "openai_compat@lmstudio",
            "openai_compat@openai_api", "anthropic", "openai_compat@gemini",
            "openai_compat@xai", "openai_compat@mistral", "openai_compat@deepseek",
            "openai_compat@openrouter", "openai_compat@groq",
            "openai_compat@cerebras", "openai_compat@together",
            "openai_compat@fireworks", "openai_compat@huggingface",
        ):
            self.assertIn(service, rows)
        self.assertNotIn("openai_compat@bedrock", rows)
        self.assertNotIn("openai_compat@vertex", rows)
        self.assertNotIn("openai_compat@custom", rows)
        self.assertFalse(rows["openai_compat@ollama"]["needs_key"])
        self.assertTrue(rows["openai_compat@gemini"]["needs_key"])

    def test_conversation_assignment_is_explicit_and_keeps_secrets(self) -> None:
        from core.provider_roles import assign_role

        config_manager.save_provider_config(
            "openai_compat@groq", {"api_key": "sk-test-secret-value", "model": "llama-old"}
        )
        result = assign_role("conversation", "openai_compat@groq")
        self.assertTrue(result["reconnect"])
        self.assertNotIn("sk-test", result["message"])
        self.assertEqual(config_manager.get_provider_mode(), "pipeline")
        self.assertEqual(config_manager.get_pipeline()["llm"], "openai_compat@groq")
        stored = config_manager.get_provider_config("openai_compat@groq")
        self.assertEqual(stored["api_key"], "sk-test-secret-value")
        self.assertEqual(stored["model"], "llama-old")
        self.assertEqual(stored["base_url"], "https://api.groq.com/openai/v1")
        self.assertNotIn("sk-test", result["message"])

    def test_same_conversation_provider_does_not_reconnect(self) -> None:
        from core.provider_roles import assign_role

        assign_role("conversation", "openai_compat@ollama")
        again = assign_role("conversation", "openai_compat@ollama")
        self.assertFalse(again["reconnect"])
        self.assertIn("ya usa", again["message"])

    def test_coding_role_does_not_replace_the_conversation(self) -> None:
        from core.provider_roles import assign_role

        assign_role("conversation", "openai_compat@ollama")
        result = assign_role("coding", "openai_compat@deepseek")
        self.assertFalse(result["reconnect"])
        self.assertEqual(config_manager.get_pipeline()["llm"], "openai_compat@ollama")
        self.assertEqual(config_manager.get_coding_provider(), "openai_compat@deepseek")

    def test_gemini_live_is_left_only_when_the_user_assigns_another_engine(self) -> None:
        from core.provider_roles import assign_role

        config_manager.save_provider_mode("gemini")
        result = assign_role("conversation", "openai_compat@gemini")
        self.assertTrue(result["reconnect"])
        self.assertIn("Gemini Live", result["message"])
        self.assertEqual(config_manager.get_provider_mode(), "pipeline")
        stored = config_manager.get_provider_config("openai_compat@gemini")
        self.assertIn("generativelanguage.googleapis.com", stored["base_url"])

    def test_disabled_and_unknown_providers_are_refused(self) -> None:
        from core.provider_roles import assign_role

        with self.assertRaises(ValueError):
            assign_role("conversation", "openai_compat@bedrock")
        with self.assertRaises(ValueError):
            assign_role("tasks", "not-a-provider")
        self.assertEqual(config_manager.get_pipeline(), {})

    def test_model_name_is_stored_without_a_network_call(self) -> None:
        from core.provider_roles import assign_role, set_model

        assign_role("tasks", "openai_compat@mistral")
        result = set_model("openai_compat@mistral", "mistral-small-latest")
        self.assertFalse(result["reconnect"])
        self.assertEqual(
            config_manager.get_provider_config("openai_compat@mistral")["model"],
            "mistral-small-latest",
        )
        with self.assertRaises(ValueError):
            set_model("openai_compat@mistral", "sk-live-secret")

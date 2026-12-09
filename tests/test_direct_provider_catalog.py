import unittest
from urllib.parse import urlsplit

from providers import registry
from providers.llm_openai import (
    CATALOG, PRESETS, OpenAICompatLLM, _choose_openrouter_free_model,
    _is_free_model, _openrouter_tool_support,
)


class DirectProviderCatalogTests(unittest.TestCase):
    def test_free_claude_code_is_not_a_minder_provider(self):
        self.assertNotIn("free_claude_code", {row["id"] for row in CATALOG})

    def test_catalog_has_no_legacy_fcc_local_proxy(self):
        import inspect
        import providers.llm_openai as adapter
        source = inspect.getsource(adapter)
        self.assertNotIn("127.0.0.1:8082", source)
        self.assertNotIn("is_fcc", source)

    def test_direct_provider_catalog_has_unique_ids(self):
        ids = [row["id"] for row in CATALOG]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 62)

    def test_every_named_provider_uses_a_known_preset(self):
        for row in CATALOG:
            if row["id"] == "custom":
                continue
            self.assertIn(row["values"]["base_url"], PRESETS.values(), row["id"])

    def test_openai_api_is_separate_from_chatgpt_oauth(self):
        rows = {row["id"]: row for row in CATALOG}
        self.assertIn("openai_api", rows)
        self.assertEqual(rows["openai_chatgpt_oauth"]["auth_mode"], "oauth")
        self.assertFalse(rows["openai_chatgpt_oauth"]["enabled"])
        self.assertEqual(rows["github_copilot_oauth"]["auth_mode"], "oauth")
        self.assertFalse(rows["github_copilot_oauth"]["enabled"])

    def test_non_openai_protocols_are_not_misrepresented_as_ready(self):
        rows = {row["id"]: row for row in CATALOG}
        for provider_id in ("azure_openai", "gemini", "vertex", "bedrock",
                            "cloudflare"):
            self.assertFalse(rows[provider_id]["enabled"], provider_id)

    def test_anthropic_uses_its_native_registered_adapter(self):
        self.assertNotIn("anthropic", {row["id"] for row in CATALOG})
        declaration = registry.get_declaration("anthropic")
        self.assertIsNotNone(declaration)
        self.assertEqual(declaration["caps"]["tool_format"], "anthropic")
        self.assertTrue(declaration["caps"]["tools"])
        self.assertIn("api_key", {field.key for field in declaration["needs"]})

    def test_local_models_are_first_class_direct_providers(self):
        rows = {row["id"]: row for row in CATALOG}
        for provider_id in ("ollama", "lmstudio", "llamacpp", "vllm", "jan"):
            self.assertTrue(rows[provider_id]["local"])

    def test_remote_catalog_endpoints_require_https(self):
        # Hosted requests carry API credentials in Authorization headers.
        # Local runtimes may use HTTP on loopback; remote catalog entries may not.
        for row in CATALOG:
            if row.get("local") is not False:
                continue
            endpoint = str((row.get("values") or {}).get("base_url") or "").strip()
            if not endpoint:
                continue
            self.assertEqual(
                urlsplit(endpoint).scheme,
                "https",
                f"{row['id']} would send credentials over a non-HTTPS endpoint",
            )

    def test_openrouter_auto_selects_only_confirmed_free_models(self):
        rows = [
            {"id": "paid/model", "pricing": {"prompt": "0.1", "completion": "0.2"},
             "supported_parameters": ["tools"], "context_length": 100000},
            {"id": "free/basic:free", "supported_parameters": [],
             "context_length": 8000},
            {"id": "free/tools:free",
             "supported_parameters": ["tools", "tool_choice"],
             "context_length": 32000},
        ]
        self.assertEqual(_choose_openrouter_free_model(rows), "free/tools:free")

    def test_openrouter_auto_fails_closed_when_free_models_cannot_call_tools(self):
        with self.assertRaisesRegex(RuntimeError, "native tool calling"):
            _choose_openrouter_free_model([
                {
                    "id": "free/chat-only:free",
                    "supported_parameters": ["tools"],
                    "context_length": 128000,
                },
                {
                    "id": "free/text-only:free",
                    "supported_parameters": [],
                    "context_length": 32000,
                },
            ])

    def test_openrouter_auto_fails_closed_without_free_models(self):
        with self.assertRaisesRegex(RuntimeError, "no confirmed free models"):
            _choose_openrouter_free_model([
                {"id": "paid/model", "pricing": {"prompt": "0.1", "completion": "0.2"}}
            ])

    def test_openrouter_manual_model_requires_both_native_tool_parameters(self):
        supported, detail = _openrouter_tool_support({
            "supported_parameters": ["tools", "tool_choice"]
        })
        self.assertTrue(supported)
        self.assertEqual(detail, "")

        supported, detail = _openrouter_tool_support({
            "supported_parameters": ["tools"]
        })
        self.assertFalse(supported)
        self.assertIn("tool_choice", detail)

        supported, detail = _openrouter_tool_support({})
        self.assertFalse(supported)
        self.assertIn("did not report", detail)

    def test_openrouter_manual_model_capability_controls_runtime_tools(self):
        llm = OpenAICompatLLM({
            "base_url": PRESETS["OpenRouter"],
            "api_key": "test-key",
            "model": "vendor/chat-only",
        })
        llm._model_rows = lambda timeout=8.0: [{
            "id": "vendor/chat-only",
            "supported_parameters": ["tools"],
        }]
        ready, detail = llm.ensure_tools_known()
        self.assertFalse(ready)
        self.assertIn("tool_choice", detail)
        self.assertFalse(llm.caps["tools"])

    def test_openrouter_unknown_manual_capability_fails_closed(self):
        llm = OpenAICompatLLM({
            "base_url": PRESETS["OpenRouter"],
            "api_key": "test-key",
            "model": "vendor/unknown",
        })
        llm._model_rows = lambda timeout=8.0: [{"id": "vendor/unknown"}]
        ready, detail = llm.ensure_tools_known()
        self.assertFalse(ready)
        self.assertIn("did not report", detail)
        self.assertFalse(llm.caps["tools"])

    def test_openrouter_auto_keeps_a_confirmed_native_tool_model(self):
        rows = [{
            "id": "vendor/free-tools:free",
            "supported_parameters": ["tools", "tool_choice"],
            "context_length": 64000,
        }]
        llm = OpenAICompatLLM({
            "base_url": PRESETS["OpenRouter"],
            "api_key": "test-key",
            "model": "auto",
        })
        llm._model_rows = lambda timeout=8.0: rows
        ready, detail = llm.ensure_tools_known()
        self.assertTrue(ready)
        self.assertEqual(detail, "")
        self.assertEqual(llm._resolved_auto_model, "vendor/free-tools:free")
        self.assertTrue(llm.caps["tools"])

    def test_xkiro_model_capability_controls_runtime_tools(self):
        llm = OpenAICompatLLM({
            "base_url": PRESETS["xKiro"],
            "api_key": "test-key",
            "model": "xkiro/tool-model",
        })
        llm._model_rows = lambda timeout=8.0: [{
            "id": "xkiro/tool-model",
            "capabilities": {"tools": True},
        }]
        ready, detail = llm.ensure_tools_known()
        self.assertTrue(ready)
        self.assertEqual(detail, "")
        self.assertTrue(llm.caps["tools"])

        llm = OpenAICompatLLM({
            "base_url": PRESETS["xKiro"],
            "api_key": "test-key",
            "model": "xkiro/chat-model",
        })
        llm._model_rows = lambda timeout=8.0: [{
            "id": "xkiro/chat-model",
            "capabilities": {"tools": False},
        }]
        ready, detail = llm.ensure_tools_known()
        self.assertFalse(ready)
        self.assertIn("does not advertise", detail)
        self.assertFalse(llm.caps["tools"])

    def test_xkiro_unknown_model_capability_fails_closed(self):
        llm = OpenAICompatLLM({
            "base_url": PRESETS["xKiro"],
            "api_key": "test-key",
            "model": "xkiro/unknown",
        })
        llm._model_rows = lambda timeout=8.0: [{"id": "xkiro/unknown"}]
        ready, detail = llm.ensure_tools_known()
        self.assertFalse(ready)
        self.assertIn("did not report", detail)
        self.assertFalse(llm.caps["tools"])

    def test_zero_price_and_free_suffix_detection(self):
        self.assertTrue(_is_free_model({"id": "x/y:free"}))
        self.assertTrue(_is_free_model({
            "id": "x/y", "pricing": {"prompt": "0", "completion": "0"}
        }))
        self.assertFalse(_is_free_model({
            "id": "x/y", "pricing": {"prompt": "0.0001", "completion": "0.0001"}
        }))


if __name__ == "__main__":
    unittest.main()

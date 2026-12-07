import unittest

from providers.llm_openai import (
    _choose_openrouter_free_model,
    _is_free_model,
)


class OpenRouterFreeModelTests(unittest.TestCase):
    def test_free_suffix_is_recognised(self):
        self.assertTrue(_is_free_model({"id": "vendor/model:free"}))

    def test_zero_price_is_recognised(self):
        self.assertTrue(_is_free_model({
            "id": "vendor/model",
            "pricing": {"prompt": "0", "completion": "0"},
        }))

    def test_paid_model_is_not_marked_free(self):
        self.assertFalse(_is_free_model({
            "id": "vendor/model",
            "pricing": {"prompt": "0.000001", "completion": "0.000002"},
        }))

    def test_auto_prefers_free_model_with_tool_support(self):
        rows = [
            {"id": "vendor/paid", "pricing": {"prompt": "0.1", "completion": "0.1"},
             "supported_parameters": ["tools"], "context_length": 100000},
            {"id": "vendor/free-small:free", "supported_parameters": [],
             "context_length": 8000},
            {"id": "vendor/free-tools:free",
             "supported_parameters": ["tools", "tool_choice"],
             "context_length": 32000},
        ]
        self.assertEqual(_choose_openrouter_free_model(rows), "vendor/free-tools:free")

    def test_auto_refuses_free_model_without_full_tool_contract(self):
        with self.assertRaisesRegex(RuntimeError, "native tool calling"):
            _choose_openrouter_free_model([
                {
                    "id": "vendor/chat-only:free",
                    "supported_parameters": ["tools"],
                },
            ])

    def test_auto_never_chooses_paid_when_no_free_model_exists(self):
        with self.assertRaisesRegex(RuntimeError, "no confirmed free models"):
            _choose_openrouter_free_model([
                {"id": "vendor/paid", "pricing": {"prompt": "0.01", "completion": "0.02"}}
            ])


if __name__ == "__main__":
    unittest.main()

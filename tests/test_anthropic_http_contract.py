"""Mocked HTTP contract tests for the native Anthropic provider."""
from __future__ import annotations

import asyncio
import json
import unittest
from types import SimpleNamespace

from providers.llm_anthropic import AnthropicMessagesLLM


class FakeResponse:
    status_code = 200
    text = ""

    def __init__(self, data=None, lines=()):
        self._data = data or {}
        self._lines = list(lines)

    def json(self):
        return self._data

    async def aread(self):
        return b""

    async def aiter_lines(self):
        for line in self._lines:
            yield line


class FakeSyncClient:
    def __init__(self, response, calls):
        self.response = response
        self.calls = calls

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return self.response

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        return self.response


class FakeAsyncStream:
    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        return self.response

    async def __aexit__(self, *_args):
        return False


class FakeAsyncClient:
    def __init__(self, response, calls):
        self.response = response
        self.calls = calls

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    def stream(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return FakeAsyncStream(self.response)


def make_adapter(response):
    calls = []

    def sync_factory(**_kwargs):
        return FakeSyncClient(response, calls)

    def async_factory(**_kwargs):
        return FakeAsyncClient(response, calls)

    adapter = object.__new__(AnthropicMessagesLLM)
    adapter.base = "https://api.anthropic.com"
    adapter.key = "test-api-key-never-sent-to-network"
    adapter.model = "claude-test-model"
    adapter.max_tokens = 2048
    adapter.timeout = 30.0
    adapter.caps = {"tools": True, "tool_format": "anthropic", "vision": True}
    adapter._trust_env = True
    adapter._httpx = SimpleNamespace(Client=sync_factory,
                                     AsyncClient=async_factory)
    return adapter, calls


class AnthropicHttpContractTests(unittest.TestCase):
    def test_complete_sends_native_tools_and_api_key_auth(self):
        response = FakeResponse({
            "content": [
                {"type": "text", "text": "Opening it."},
                {"type": "tool_use", "id": "toolu_7",
                 "name": "open_app", "input": {"app": "Notepad"}},
            ]
        })
        adapter, calls = make_adapter(response)
        text, tool_calls = adapter.complete(
            [
                {"role": "system", "content": "You are MINDER."},
                {"role": "user", "content": "Open Notepad."},
            ],
            tools=[{
                "name": "open_app",
                "description": "Open an installed application",
                "input_schema": {
                    "type": "object",
                    "properties": {"app": {"type": "string"}},
                    "required": ["app"],
                },
            }],
        )

        self.assertEqual(text, "Opening it.")
        self.assertEqual(tool_calls[0].id, "toolu_7")
        self.assertEqual(tool_calls[0].args, {"app": "Notepad"})
        method, url, request = calls[0]
        self.assertEqual((method, url), (
            "POST", "https://api.anthropic.com/v1/messages"))
        self.assertEqual(request["headers"]["x-api-key"],
                         "test-api-key-never-sent-to-network")
        self.assertNotIn("authorization", request["headers"])
        self.assertNotIn("bearer", request["headers"])
        self.assertEqual(request["headers"]["anthropic-version"], "2023-06-01")
        self.assertFalse(request["json"]["stream"])
        self.assertEqual(request["json"]["max_tokens"], 2048)
        self.assertEqual(request["json"]["system"], "You are MINDER.")
        self.assertEqual(request["json"]["tools"][0]["input_schema"]["type"], "object")

    def test_streaming_chat_emits_text_and_reconstructed_tool_call(self):
        frames = [
            ("message_start", {"type": "message_start",
                               "message": {"id": "msg_test"}}),
            ("content_block_start", {
                "type": "content_block_start", "index": 0,
                "content_block": {"type": "text", "text": ""},
            }),
            ("content_block_delta", {
                "type": "content_block_delta", "index": 0,
                "delta": {"type": "text_delta", "text": "Opening."},
            }),
            ("content_block_start", {
                "type": "content_block_start", "index": 1,
                "content_block": {"type": "tool_use", "id": "toolu_8",
                                  "name": "open_app", "input": {}},
            }),
            ("content_block_delta", {
                "type": "content_block_delta", "index": 1,
                "delta": {"type": "input_json_delta",
                          "partial_json": r'{"app":'},
            }),
            ("content_block_delta", {
                "type": "content_block_delta", "index": 1,
                "delta": {"type": "input_json_delta",
                          "partial_json": r'"Notepad"}'},
            }),
            ("content_block_stop", {
                "type": "content_block_stop", "index": 1,
            }),
            ("message_stop", {"type": "message_stop"}),
        ]
        lines = []
        for event_name, data in frames:
            lines.extend([f"event: {event_name}", "data: " + json.dumps(data), ""])
        adapter, calls = make_adapter(FakeResponse(lines=lines))

        async def collect():
            events = []
            async for item in adapter.chat(
                [{"role": "user", "content": "Open Notepad."}],
                tools=[{"name": "open_app", "input_schema": {"type": "object"}}],
                stream=True,
            ):
                events.append(item)
            return events

        events = asyncio.run(collect())

        self.assertEqual(events[0], {"text": "Opening."})
        self.assertEqual(len(events), 2)
        tool = events[1]["tool_calls"][0]
        self.assertEqual(tool.id, "toolu_8")
        self.assertEqual(tool.name, "open_app")
        self.assertEqual(tool.args, {"app": "Notepad"})
        self.assertEqual(calls[0][1], "https://api.anthropic.com/v1/messages")
        self.assertTrue(calls[0][2]["json"]["stream"])

    def test_models_uses_anthropic_models_endpoint(self):
        response = FakeResponse({
            "data": [
                {"id": "claude-a", "display_name": "Claude A",
                 "lifecycle": "active"},
                {"id": "claude-b", "display_name": "Claude B",
                 "lifecycle": "deprecated"},
            ],
            "has_more": False,
            "last_id": "claude-b",
        })
        adapter, calls = make_adapter(response)
        self.assertEqual(adapter.models(), ["claude-a", "claude-b"])
        self.assertEqual(adapter.model_options(), [
            ("claude-a", "Claude A"),
            ("claude-b", "Claude B · DEPRECATED"),
        ])
        self.assertTrue(all(call[1] == "https://api.anthropic.com/v1/models"
                            for call in calls))


if __name__ == "__main__":
    unittest.main()

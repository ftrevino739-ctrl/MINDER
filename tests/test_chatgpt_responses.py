"""Tests for the ChatGPT plan-usage Responses API adapter."""
from __future__ import annotations

import asyncio
import json
import unittest
from unittest.mock import patch

from providers.llm_chatgpt import (
    ChatGPTResponsesLLM,
    _error_message,
    parse_function_item,
    to_responses_input,
    to_responses_tools,
)


class FakeStreamResponse:
    status_code = 200

    def __init__(self, lines=(), status_code=200, body=None):
        self.lines = list(lines)
        self.status_code = status_code
        self.body = body or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def aiter_lines(self):
        for line in self.lines:
            yield line

    async def aread(self):
        return json.dumps(self.body).encode("utf-8")


class FakeAsyncClient:
    calls = []
    response = None

    def __init__(self, **_kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    def stream(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.response


def sse(*events):
    lines = []
    for name, data in events:
        lines.extend([f"event: {name}", "data: " + json.dumps(data), ""])
    return lines


class ChatGPTResponsesTests(unittest.TestCase):
    def setUp(self):
        FakeAsyncClient.calls = []
        self.adapter = object.__new__(ChatGPTResponsesLLM)
        self.adapter.model = "model-for-test"
        self.adapter.timeout = 15.0
        self.adapter.auth = type(
            "Auth", (), {"get_access_token": lambda _self: "test-access-token"}
        )()

    def test_system_and_tool_history_convert_to_responses_input(self):
        instructions, items = to_responses_input([
            {"role": "system", "content": "You are MINDER."},
            {"role": "user", "content": "Open Notepad."},
            {"role": "assistant", "tool_calls": [{
                "id": "call_1", "type": "function",
                "function": {"name": "open_app", "arguments": '{"app":"Notepad"}'},
            }]},
            {"role": "tool", "tool_call_id": "call_1",
             "name": "open_app", "content": "Opened Notepad."},
            {"role": "assistant", "content": "Done."},
        ])
        self.assertEqual(instructions, "You are MINDER.")
        self.assertEqual(items[1], {
            "type": "function_call", "call_id": "call_1",
            "name": "open_app", "arguments": '{"app":"Notepad"}',
        })
        self.assertEqual(items[2], {
            "type": "function_call_output", "call_id": "call_1",
            "output": "Opened Notepad.",
        })
        self.assertEqual(items[3], {"role": "assistant", "content": "Done."})

    def test_tools_convert_to_responses_native_function_shape(self):
        self.assertEqual(to_responses_tools([{
            "type": "function",
            "function": {
                "name": "open_app", "description": "Open an app",
                "parameters": {"type": "object", "properties": {}},
            },
        }]), [{
            "type": "function", "name": "open_app",
            "description": "Open an app",
            "parameters": {"type": "object", "properties": {}},
        }])

    def test_function_call_item_requires_name_and_call_id(self):
        call = parse_function_item({
            "type": "function_call", "call_id": "call_2", "name": "system_status",
            "arguments": '{"detail":true}',
        })
        self.assertEqual(call.id, "call_2")
        self.assertEqual(call.args, {"detail": True})
        self.assertIsNone(parse_function_item({
            "type": "function_call", "name": "missing-id", "arguments": "{}"
        }))

    def test_chat_uses_responses_api_streaming_no_storage_and_bearer_oauth(self):
        FakeAsyncClient.response = FakeStreamResponse(sse(
            ("response.output_text.delta", {
                "type": "response.output_text.delta", "delta": "Ready."
            }),
            ("response.completed", {
                "type": "response.completed", "response": {"output": []}
            }),
        ))
        with patch("httpx.AsyncClient", FakeAsyncClient):
            async def collect():
                return [item async for item in self.adapter.chat(
                    [
                        {"role": "system", "content": "You are MINDER."},
                        {"role": "user", "content": "Say ready."},
                    ],
                    tools=[],
                )]
            events = asyncio.run(collect())
        self.assertEqual(events, [{"text": "Ready."}])
        method, url, request = FakeAsyncClient.calls[0]
        self.assertEqual((method, url), (
            "POST", "https://api.openai.com/v1/responses"))
        self.assertEqual(
            request["headers"]["Authorization"], "Bearer test-access-token")
        self.assertFalse(request["json"]["store"])
        self.assertTrue(request["json"]["stream"])
        self.assertEqual(request["json"]["instructions"], "You are MINDER.")
        self.assertEqual(request["json"]["input"][0]["content"], "Say ready.")

    def test_chat_emits_native_function_call_from_completed_stream_item(self):
        FakeAsyncClient.response = FakeStreamResponse(sse(
            ("response.output_item.done", {
                "type": "response.output_item.done",
                "item": {
                    "type": "function_call", "call_id": "call_9",
                    "name": "open_app", "arguments": '{"app":"Notepad"}',
                },
            }),
            ("response.completed", {
                "type": "response.completed", "response": {"output": []}
            }),
        ))
        with patch("httpx.AsyncClient", FakeAsyncClient):
            async def collect():
                return [item async for item in self.adapter.chat(
                    [{"role": "user", "content": "Open Notepad."}],
                    tools=[{"type": "function", "function": {
                        "name": "open_app",
                        "parameters": {"type": "object", "properties": {}},
                    }}],
                )]
            events = asyncio.run(collect())
        self.assertEqual(len(events), 1)
        tool = events[0]["tool_calls"][0]
        self.assertEqual((tool.id, tool.name, tool.args),
                         ("call_9", "open_app", {"app": "Notepad"}))

    def test_failed_or_incomplete_stream_does_not_claim_success(self):
        FakeAsyncClient.response = FakeStreamResponse(sse(
            ("response.failed", {
                "type": "response.failed",
                "response": {"error": {"code": "subscription_sharing_user_not_eligible",
                                       "status": 403}},
            }),
        ))
        with patch("httpx.AsyncClient", FakeAsyncClient):
            async def collect():
                return [item async for item in self.adapter.chat(
                    [{"role": "user", "content": "Hello"}]
                )]
            with self.assertRaisesRegex(RuntimeError, "subscription_sharing_user_not_eligible"):
                asyncio.run(collect())

        FakeAsyncClient.response = FakeStreamResponse(sse(
            ("response.output_text.delta", {
                "type": "response.output_text.delta", "delta": "Partial"
            }),
        ))
        with patch("httpx.AsyncClient", FakeAsyncClient):
            async def incomplete():
                return [item async for item in self.adapter.chat(
                    [{"role": "user", "content": "Hello"}]
                )]
            with self.assertRaisesRegex(RuntimeError, "without response.completed"):
                asyncio.run(incomplete())

    def test_error_diagnostics_keep_status_code_and_machine_code(self):
        message = _error_message(429, {
            "error": {"code": "subscription_sharing_usage_limit_exceeded",
                      "param": "model", "message": "Usage limit reached."}
        })
        self.assertIn("HTTP 429", message)
        self.assertIn("subscription_sharing_usage_limit_exceeded", message)
        self.assertIn("param=model", message)


if __name__ == "__main__":
    unittest.main()

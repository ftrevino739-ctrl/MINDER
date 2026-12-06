"""Pure protocol tests for MINDER's native Anthropic Messages adapter."""
from __future__ import annotations

import base64
import unittest

from providers.base import FunctionCall
from providers.llm_anthropic import (
    _message_content,
    parse_anthropic_response,
    parse_stream_block,
    stream_tool_calls,
    to_anthropic_messages,
)


class AnthropicMessageTests(unittest.TestCase):
    def test_system_messages_are_separated_from_conversation(self):
        system, messages = to_anthropic_messages([
            {"role": "system", "content": "You are MINDER."},
            {"role": "user", "content": "Hello."},
        ])
        self.assertEqual(system, "You are MINDER.")
        self.assertEqual(messages, [{"role": "user", "content": "Hello."}])

    def test_native_tool_use_and_grouped_tool_results_preserve_ids(self):
        system, messages = to_anthropic_messages([
            {"role": "assistant", "content": "Checking that now.",
             "tool_calls": [
                 {"id": "toolu_1", "type": "function",
                  "function": {"name": "open_app", "arguments": '{"app":"Notepad"}'}},
                 {"id": "toolu_2", "type": "function",
                  "function": {"name": "system_status", "arguments": "{}"}},
             ]},
            {"role": "tool", "tool_call_id": "toolu_1",
             "name": "open_app", "content": "Opened Notepad."},
            {"role": "tool", "tool_call_id": "toolu_2",
             "name": "system_status", "content": "CPU 12%."},
            {"role": "assistant", "content": "Done."},
        ])
        self.assertEqual(system, "")
        self.assertEqual(messages[0]["role"], "assistant")
        self.assertEqual(messages[0]["content"][0]["text"], "Checking that now.")
        self.assertEqual(messages[0]["content"][1], {
            "type": "tool_use", "id": "toolu_1", "name": "open_app",
            "input": {"app": "Notepad"},
        })
        self.assertEqual(messages[1]["role"], "user")
        self.assertEqual([x["tool_use_id"] for x in messages[1]["content"]],
                         ["toolu_1", "toolu_2"])
        self.assertEqual(messages[2], {"role": "assistant", "content": "Done."})

    def test_base64_and_url_images_use_anthropic_image_blocks(self):
        encoded = base64.b64encode(b"tiny-image").decode("ascii")
        blocks = _message_content([
            {"type": "image_url", "image_url": {
                "url": f"data:image/png;base64,{encoded}"}},
            {"type": "image_url", "image_url": {
                "url": "https://example.test/image.webp"}},
            {"type": "text", "text": "Describe these."},
        ])
        self.assertEqual(blocks[0]["type"], "image")
        self.assertEqual(blocks[0]["source"]["type"], "base64")
        self.assertEqual(blocks[0]["source"]["media_type"], "image/png")
        self.assertEqual(blocks[1]["source"], {
            "type": "url", "url": "https://example.test/image.webp"})
        self.assertEqual(blocks[2], {"type": "text", "text": "Describe these."})

    def test_unsupported_or_invalid_image_is_not_sent_as_raw_payload(self):
        blocks = _message_content([
            {"type": "image_url", "image_url": {
                "url": "data:image/svg+xml;base64,PHN2Zz4="}},
            {"type": "image_url", "image_url": {
                "url": "data:image/png;base64,not-base64!"}},
            {"type": "image_url", "image_url": {
                "url": "http://insecure.example.test/image.png"}},
        ])
        self.assertTrue(all(block["type"] == "text" for block in blocks))
        self.assertEqual(len(blocks), 3)

    def test_response_extracts_text_and_tool_use(self):
        text, calls = parse_anthropic_response({
            "content": [
                {"type": "thinking", "thinking": "internal"},
                {"type": "text", "text": "Opening it."},
                {"type": "tool_use", "id": "toolu_1",
                 "name": "open_app", "input": {"app": "Notepad"}},
            ]
        })
        self.assertEqual(text, "Opening it.")
        self.assertEqual(calls, [
            FunctionCall(id="toolu_1", name="open_app", args={"app": "Notepad"})
        ])

    def test_streaming_reassembles_partial_tool_json(self):
        blocks = {}
        parse_stream_block("content_block_start", {
            "index": 2,
            "content_block": {"type": "tool_use", "id": "toolu_2",
                              "name": "open_app", "input": {}},
        }, blocks)
        self.assertEqual(parse_stream_block("content_block_delta", {
            "index": 2, "delta": {"type": "input_json_delta",
                                  "partial_json": '{"app":'}
        }, blocks), "")
        parse_stream_block("content_block_delta", {
            "index": 2, "delta": {"type": "input_json_delta",
                                  "partial_json": '"Notepad"}'}
        }, blocks)
        self.assertEqual(parse_stream_block("content_block_delta", {
            "index": 0, "delta": {"type": "text_delta", "text": "Opening."}
        }, blocks), "Opening.")
        self.assertEqual(stream_tool_calls(blocks), [
            FunctionCall(id="toolu_2", name="open_app", args={"app": "Notepad"})
        ])

    def test_invalid_streamed_tool_json_fails_closed_to_empty_arguments(self):
        blocks = {0: {"id": "toolu_1", "name": "open_app",
                      "initial": {}, "json": '{"app":'}}
        calls = stream_tool_calls(blocks)
        self.assertEqual(calls[0].args, {})


if __name__ == "__main__":
    unittest.main()

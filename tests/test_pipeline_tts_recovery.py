"""Bounded recovery tests for streamed speech synthesis."""
from __future__ import annotations

import unittest

from providers.engine_pipeline import PipelineEngine


class IdleLLM:
    caps = {"tools": False, "vision": False, "tool_format": None}

    async def chat(self, messages, tools=None, *, stream=True):
        if False:
            yield {}


class PipelineTTSRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_transient_failure_before_first_audio_retries_once(self):
        class RecoveringTTS:
            def __init__(self):
                self.calls = 0

            async def speak(self, text, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    raise ConnectionError("temporary connection reset")
                yield b"\x01\x00" * 8

        tts = RecoveringTTS()
        logs = []
        engine = PipelineEngine(IdleLLM(), tts=tts, log=logs.append)

        await engine._speak("Hello.")

        self.assertEqual(tts.calls, 2)
        messages = []
        while not engine._queue.empty():
            messages.append(engine._queue.get_nowait())
        audio = [message.data for message in messages if message.data]
        self.assertEqual(audio, [b"\x01\x00" * 8])
        self.assertTrue(any("retrying synthesis once" in line for line in logs))
        self.assertGreater(engine._timing.get("spoke_s", 0), 0)

        await engine.close()

    async def test_failure_after_partial_audio_does_not_repeat_sentence(self):
        class FailingTTS:
            def __init__(self):
                self.calls = 0

            async def speak(self, text, **kwargs):
                self.calls += 1
                yield b"\x01\x00" * 8
                raise ConnectionError("connection lost mid-stream")

        tts = FailingTTS()
        engine = PipelineEngine(IdleLLM(), tts=tts)
        reports = []
        engine._report = lambda *args: reports.append(args)

        await engine._speak("Hello.")

        self.assertEqual(tts.calls, 1)
        messages = []
        while not engine._queue.empty():
            messages.append(engine._queue.get_nowait())
        audio = [message.data for message in messages if message.data]
        self.assertEqual(audio, [b"\x01\x00" * 8])
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0][0], "the voice")

        await engine.close()

    async def test_empty_audio_and_authentication_errors_are_not_retried(self):
        class InvalidTTS:
            def __init__(self):
                self.calls = 0

            async def speak(self, text, **kwargs):
                self.calls += 1
                raise RuntimeError("401 invalid API key")
                yield b""

        tts = InvalidTTS()
        engine = PipelineEngine(IdleLLM(), tts=tts)
        reports = []
        engine._report = lambda *args: reports.append(args)

        await engine._speak("Hello.")

        self.assertEqual(tts.calls, 1)
        self.assertEqual(len(reports), 1)

        await engine.close()


    async def test_text_reply_and_turn_end_survive_tts_failure(self):
        class ReplyLLM:
            caps = {"tools": False, "vision": False, "tool_format": None}

            async def chat(self, messages, tools=None, *, stream=True):
                yield {"text": "The browser is ready."}

        class BrokenTTS:
            async def speak(self, text, **kwargs):
                raise RuntimeError("voice provider unavailable")
                yield b""

        engine = PipelineEngine(ReplyLLM(), tts=BrokenTTS())
        reports = []
        engine._report = lambda *args: reports.append(args)
        engine._history = [{"role": "user", "content": "Is the browser ready?"}]

        await engine._generate()

        messages = []
        while not engine._queue.empty():
            messages.append(engine._queue.get_nowait())
        spoken_text = [
            message.server_content.output_transcription.text
            for message in messages
            if message.server_content
            and message.server_content.output_transcription
        ]
        turn_ends = [
            message for message in messages
            if message.server_content and message.server_content.turn_complete
        ]

        self.assertEqual(spoken_text, ["The browser is ready."])
        self.assertEqual(len(turn_ends), 1)
        self.assertEqual(engine._history[-1], {
            "role": "assistant", "content": "The browser is ready."
        })
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0][0], "the voice")

        await engine.close()


if __name__ == "__main__":
    unittest.main()

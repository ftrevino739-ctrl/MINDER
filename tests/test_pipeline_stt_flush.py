"""Regression tests for microphone flush lifecycle."""
from __future__ import annotations

import unittest

from providers.engine_pipeline import PipelineEngine


class IdleLLM:
    caps = {"tools": False, "vision": False, "tool_format": None}

    async def chat(self, messages, tools=None, *, stream=True):
        if False:
            yield {}


class CountingSTT:
    def __init__(self):
        self.calls = 0

    async def transcribe(self, pcm, sample_rate):
        self.calls += 1
        return "late transcript"


class PipelineSTTFlushTests(unittest.IsolatedAsyncioTestCase):
    async def test_flush_after_close_does_not_run_stt_or_emit(self):
        stt = CountingSTT()
        engine = PipelineEngine(IdleLLM(), stt=stt)
        engine._mic = [b"\\x00\\x00" * 16000]
        engine._mic_bytes = len(engine._mic[0])

        await engine.close()
        result = await engine.flush_microphone()

        self.assertEqual(result, "")
        self.assertEqual(stt.calls, 0)
        self.assertEqual(len(engine._mic), 1)


if __name__ == "__main__":
    unittest.main()

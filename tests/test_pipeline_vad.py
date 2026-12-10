"""Regression tests for local-pipeline voice activity detection."""
from __future__ import annotations

import unittest
from unittest.mock import patch

import numpy as np

from providers.engine_pipeline import PipelineEngine
from providers import audio


class IdleLLM:
    caps = {"tools": False, "vision": False, "tool_format": None}

    async def chat(self, messages, tools=None, *, stream=True):
        if False:
            yield {}


class PipelineVADTests(unittest.IsolatedAsyncioTestCase):
    async def test_quiet_gap_resets_subthreshold_speech_accumulator(self):
        engine = PipelineEngine(IdleLLM())
        loud = np.full(2400, 0.03, dtype=np.float32)  # 150 ms at 16 kHz
        quiet = np.zeros(1600, dtype=np.float32)      # 100 ms at 16 kHz

        with patch.object(audio, "to_float32", side_effect=[loud, quiet, loud]):
            await engine._watch_for_turn_end(b"\x01\x00" * 2400)
            self.assertFalse(engine._vad_started)
            self.assertEqual(engine._vad_speech_ms, 150.0)

            await engine._watch_for_turn_end(b"\x00\x00" * 1600)
            self.assertFalse(engine._vad_started)
            self.assertEqual(engine._vad_speech_ms, 0.0)

            await engine._watch_for_turn_end(b"\x01\x00" * 2400)
            self.assertFalse(engine._vad_started)
            self.assertEqual(engine._vad_speech_ms, 150.0)

        await engine.close()

    async def test_continuous_speech_still_crosses_minimum_duration(self):
        engine = PipelineEngine(IdleLLM())
        loud = np.full(2400, 0.03, dtype=np.float32)

        with patch.object(audio, "to_float32", return_value=loud):
            await engine._watch_for_turn_end(b"\x01\x00" * 2400)
            await engine._watch_for_turn_end(b"\x01\x00" * 2400)

        self.assertTrue(engine._vad_started)
        self.assertEqual(engine._vad_speech_ms, 300.0)
        await engine.close()


if __name__ == "__main__":
    unittest.main()

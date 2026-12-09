"""User-facing feedback for speech turns that Whisper cannot recognise."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from providers.engine_pipeline import PipelineEngine


class EmptyRecognizer:
    async def transcribe(self, pcm: bytes, sample_rate: int = 16000) -> str:
        return ""


class SpeechRecognitionFeedbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_long_unrecognised_recording_is_not_silent(self):
        messages = []
        engine = PipelineEngine(
            SimpleNamespace(caps={}),
            EmptyRecognizer(),
            log=messages.append,
        )
        # A short 300 ms command is still long enough to be intentional.
        # Do not silently swallow it when the recognizer returns no words.
        engine._mic = [bytes(int(16_000 * 0.3) * 2)]
        engine._mic_bytes = len(engine._mic[0])

        result = await engine.flush_microphone(sample_rate=16_000)

        self.assertEqual(result, "")
        self.assertTrue(
            any("couldn't recognise any words" in item.lower()
                for item in messages),
            messages,
        )
        self.assertFalse(engine._history)

        await engine.close()

    async def test_short_intentional_audio_gets_feedback(self):
        messages = []
        engine = PipelineEngine(
            SimpleNamespace(caps={}),
            EmptyRecognizer(),
            log=messages.append,
        )
        engine._mic = [bytes(int(16_000 * 0.3) * 2)]
        engine._mic_bytes = len(engine._mic[0])

        self.assertEqual(await engine.flush_microphone(sample_rate=16_000), "")
        self.assertTrue(
            any("couldn't recognise any words" in item.lower()
                for item in messages),
            messages,
        )
        await engine.close()

    async def test_empty_buffer_does_not_emit_a_false_recognition_warning(self):
        messages = []
        engine = PipelineEngine(
            SimpleNamespace(caps={}),
            EmptyRecognizer(),
            log=messages.append,
        )

        self.assertEqual(await engine.flush_microphone(), "")
        self.assertEqual(messages, [])

        await engine.close()


if __name__ == "__main__":
    unittest.main()

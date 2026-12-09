"""A provider that fails to warm up must not disappear silently."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from providers.engine_pipeline import PipelineEngine


class FailedHearing:
    def __init__(self):
        self.transcribe_calls = 0

    async def warmup(self, log=None):
        raise RuntimeError("model download failed")

    async def transcribe(self, pcm: bytes, sample_rate: int = 16_000) -> str:
        self.transcribe_calls += 1
        raise RuntimeError("recognizer should not be called after failed warm-up")


class FailedSpeaking:
    def __init__(self):
        self.speak_calls = 0

    async def warmup(self, log=None):
        return False

    async def speak(self, text: str, **kwargs):
        self.speak_calls += 1
        yield b"fake audio"


class PipelineWarmupFeedbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_hearing_and_speaking_failures_are_explained(self):
        messages: list[str] = []
        engine = PipelineEngine(
            SimpleNamespace(caps={}),
            stt=FailedHearing(),
            tts=FailedSpeaking(),
            log=messages.append,
        )

        await engine.warmup()

        combined = "\n".join(messages).lower()
        self.assertIn("hearing", combined)
        self.assertIn("model download failed", combined)
        self.assertIn("typed requests still work", combined)
        self.assertIn("speaking", combined)
        self.assertIn("written replies remain available", combined)
        self.assertFalse(engine.caps["audio_in"])
        self.assertFalse(engine.caps["audio_out"])
        self.assertFalse(engine._mic)

        await engine.close()

    async def test_failed_audio_parts_are_not_retried_on_every_turn(self):
        messages: list[str] = []
        hearing = FailedHearing()
        speaking = FailedSpeaking()
        engine = PipelineEngine(
            SimpleNamespace(caps={}),
            stt=hearing,
            tts=speaking,
            log=messages.append,
        )

        await engine.warmup()
        engine._mic = [bytes(16_000 * 2)]
        engine._mic_bytes = len(engine._mic[0])

        self.assertEqual(await engine.flush_microphone(), "")
        await engine._speak("This answer should stay written.")

        self.assertEqual(hearing.transcribe_calls, 0)
        self.assertEqual(speaking.speak_calls, 0)
        self.assertFalse(engine.caps["audio_in"])
        self.assertFalse(engine.caps["audio_out"])

        await engine.close()

    async def test_missing_optional_parts_do_not_claim_false_failures(self):
        messages: list[str] = []
        engine = PipelineEngine(
            SimpleNamespace(caps={}),
            stt=None,
            tts=None,
            log=messages.append,
        )

        await engine.warmup()

        self.assertEqual(messages, [])
        await engine.close()


if __name__ == "__main__":
    unittest.main()

"""A provider that fails to warm up must not disappear silently."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from providers.engine_pipeline import PipelineEngine


class FailedHearing:
    async def warmup(self, log=None):
        raise RuntimeError("model download failed")


class FailedSpeaking:
    async def warmup(self, log=None):
        return False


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

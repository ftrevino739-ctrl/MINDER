"""The local conversation engine must report only working audio capabilities."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from providers.engine_pipeline import PipelineEngine


class PipelineAudioCapabilityTests(unittest.TestCase):
    def setUp(self):
        self.llm = SimpleNamespace(caps={
            "tools": True,
            "tool_format": "openai",
            "vision": False,
        })

    def test_text_only_pipeline_does_not_claim_microphone_or_speaker(self):
        engine = PipelineEngine(self.llm)
        self.assertFalse(engine.caps["audio_in"])
        self.assertFalse(engine.caps["audio_out"])

    def test_stt_and_tts_are_reported_independently(self):
        stt = object()
        tts = object()

        input_only = PipelineEngine(self.llm, stt=stt)
        output_only = PipelineEngine(self.llm, tts=tts)
        full_voice = PipelineEngine(self.llm, stt=stt, tts=tts)

        self.assertTrue(input_only.caps["audio_in"])
        self.assertFalse(input_only.caps["audio_out"])
        self.assertFalse(output_only.caps["audio_in"])
        self.assertTrue(output_only.caps["audio_out"])
        self.assertTrue(full_voice.caps["audio_in"])
        self.assertTrue(full_voice.caps["audio_out"])


if __name__ == "__main__":
    unittest.main()

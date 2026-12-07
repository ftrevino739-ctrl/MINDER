"""TTS preflight checks do not synthesize billable cloud speech."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from providers.tts_system import SystemTTS
from providers.tts_elevenlabs import ElevenLabsTTS
from providers.tts_xkiro import XKiroTTS


class TTSWarmupPreflightTests(unittest.IsolatedAsyncioTestCase):
    async def test_system_voice_preflights_without_network_access(self):
        provider = SystemTTS({})
        logs = []
        with patch.object(provider, "probe", return_value=(True, "local voice ready")):
            self.assertTrue(await provider.warmup(logs.append))
        self.assertTrue(any("system voice ready" in line.lower() for line in logs))

    async def test_elevenlabs_preflights_key_and_voice_without_audio_generation(self):
        provider = ElevenLabsTTS({
            "api_key": "test-only",
            "voice_id": "voice-test",
        })
        logs = []
        with patch.object(provider, "probe", return_value=(True, "key and voice verified")):
            self.assertTrue(await provider.warmup(logs.append))
        self.assertTrue(any("elevenlabs voice ready" in line.lower() for line in logs))

    async def test_xkiro_preflights_account_without_audio_generation(self):
        provider = XKiroTTS({
            "api_key": "test-only",
            "voice_id": "mexican-female",
        })
        logs = []
        with patch.object(provider, "probe", return_value=(True, "account and voice verified")):
            self.assertTrue(await provider.warmup(logs.append))
        self.assertTrue(any("xkiro voice ready" in line.lower() for line in logs))

    async def test_unavailable_cloud_voice_is_reported_as_not_ready(self):
        provider = ElevenLabsTTS({"api_key": "test-only", "voice_id": "missing"})
        logs = []
        with patch.object(provider, "probe", return_value=(False, "voice not found")):
            self.assertFalse(await provider.warmup(logs.append))
        self.assertTrue(any("not ready" in line.lower() for line in logs))


if __name__ == "__main__":
    unittest.main()

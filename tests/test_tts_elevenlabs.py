"""ElevenLabs output-format fallback must not hide unrelated errors."""
from __future__ import annotations

import sys
import types
import unittest
from unittest.mock import patch

from providers.tts_elevenlabs import ElevenLabsTTS, _HttpError, _MP3, _PCM


class _FakeAsyncClient:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False


class ElevenLabsFormatFallbackTests(unittest.IsolatedAsyncioTestCase):
    def make_provider(self):
        return ElevenLabsTTS({"api_key": "test-key", "voice_id": "voice-test"})

    async def run_speak(self, provider, emit):
        fake_httpx = types.SimpleNamespace(
            AsyncClient=lambda **_kwargs: _FakeAsyncClient()
        )
        with patch.dict(sys.modules, {"httpx": fake_httpx}), \\
             patch.object(provider, "_emit", side_effect=emit):
            return [piece async for piece in provider.speak("Hello there.")]

    async def test_unsupported_pcm_format_falls_back_to_mp3_once(self):
        provider = self.make_provider()
        formats = []

        async def emit(_client, _text, fmt, _voice):
            formats.append(fmt)
            if fmt == _PCM:
                raise _HttpError(422, '{"detail":"PCM output format is not available on this plan"}')
            yield b"mp3-decoded-pcm"

        result = await self.run_speak(provider, emit)

        self.assertEqual(result, [b"mp3-decoded-pcm"])
        self.assertEqual(formats, [_PCM, _MP3])
        self.assertEqual(provider._format, _MP3)

    async def test_authentication_error_does_not_fall_back_to_mp3(self):
        provider = self.make_provider()
        formats = []

        async def emit(_client, _text, fmt, _voice):
            formats.append(fmt)
            raise _HttpError(401, '{"detail":"invalid API key"}')
            yield b""

        with self.assertRaisesRegex(RuntimeError, "401"):
            await self.run_speak(provider, emit)

        self.assertEqual(formats, [_PCM])
        self.assertIsNone(provider._format)

    async def test_invalid_voice_error_does_not_fall_back_to_mp3(self):
        provider = self.make_provider()
        formats = []

        async def emit(_client, _text, fmt, _voice):
            formats.append(fmt)
            raise _HttpError(422, '{"detail":"voice_id is invalid"}')
            yield b""

        with self.assertRaisesRegex(RuntimeError, "422"):
            await self.run_speak(provider, emit)

        self.assertEqual(formats, [_PCM])
        self.assertIsNone(provider._format)

    async def test_format_error_after_audio_does_not_restart_sentence(self):
        provider = self.make_provider()
        formats = []

        async def emit(_client, _text, fmt, _voice):
            formats.append(fmt)
            yield b"first-pcm-chunk"
            raise _HttpError(422, '{"detail":"PCM output format is not available"}')

        with self.assertRaisesRegex(RuntimeError, "422"):
            await self.run_speak(provider, emit)

        self.assertEqual(formats, [_PCM])
        self.assertIsNone(provider._format)


if __name__ == "__main__":
    unittest.main()

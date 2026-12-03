from __future__ import annotations

import asyncio
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch

from providers.tts_xkiro import XKiroTTS
from providers.tts_elevenlabs import ElevenLabsTTS


class _FakeAsyncClient:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False


class XKiroVoiceIsolationTests(unittest.IsolatedAsyncioTestCase):
    async def test_overlapping_synthesis_keeps_each_requested_voice(self):
        provider = XKiroTTS({
            "api_key": "test-key",
            "voice_id": "configured-default",
        })
        requested = []

        async def request(_client, _text, _fmt, voice_id=""):
            await asyncio.sleep(0)
            requested.append(voice_id)
            return b"wav"

        fake_httpx = types.SimpleNamespace(
            AsyncClient=lambda **_kwargs: _FakeAsyncClient()
        )

        async def collect(voice_id):
            with patch.dict(sys.modules, {"httpx": fake_httpx}), \
                 patch.object(provider, "_request_audio", side_effect=request), \
                 patch.object(provider, "_decode", new=AsyncMock(return_value=b"pcm")), \
                 patch("providers.tts_xkiro.audio.chunk", side_effect=lambda pcm: [pcm]):
                return [piece async for piece in provider.speak(
                    "Hello there.", voice=voice_id
                )]

        first, second = await asyncio.gather(
            collect("voice-one"), collect("voice-two")
        )

        self.assertEqual(first, [b"pcm"])
        self.assertEqual(second, [b"pcm"])
        self.assertCountEqual(requested, ["voice-one", "voice-two"])
        self.assertEqual(provider.voice_id, "configured-default")


    async def test_overlapping_elevenlabs_synthesis_keeps_each_requested_voice(self):
        provider = ElevenLabsTTS({
            "api_key": "test-key",
            "voice_id": "configured-default",
        })
        requested = []

        async def emit(_client, _text, _fmt, voice_id):
            await asyncio.sleep(0)
            requested.append(voice_id)
            yield b"pcm"

        fake_httpx = types.SimpleNamespace(
            AsyncClient=lambda **_kwargs: _FakeAsyncClient()
        )

        async def collect(voice_id):
            with patch.dict(sys.modules, {"httpx": fake_httpx}), \\
                 patch.object(provider, "_emit", side_effect=emit):
                return [piece async for piece in provider.speak(
                    "Hello there.", voice=voice_id
                )]

        first, second = await asyncio.gather(
            collect("voice-one"), collect("voice-two")
        )

        self.assertEqual(first, [b"pcm"])
        self.assertEqual(second, [b"pcm"])
        self.assertCountEqual(requested, ["voice-one", "voice-two"])
        self.assertEqual(provider.voice_id, "configured-default")

    def test_cache_key_is_scoped_to_the_requested_voice(self):
        provider = XKiroTTS({
            "api_key": "test-key",
            "voice_id": "configured-default",
        })

        self.assertNotEqual(
            provider._cache_key("same sentence", "voice-one"),
            provider._cache_key("same sentence", "voice-two"),
        )
        self.assertEqual(provider.voice_id, "configured-default")


if __name__ == "__main__":
    unittest.main()

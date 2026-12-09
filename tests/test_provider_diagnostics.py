from __future__ import annotations

import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from providers import diagnostics, registry


class FakeProvider:
    def __init__(self, probe=None, caps=None, **catalogues):
        self.probe_result = probe
        self.caps = caps or {}
        for name, value in catalogues.items():
            setattr(self, name, value)

    def probe(self):
        if isinstance(self.probe_result, Exception):
            raise self.probe_result
        return self.probe_result


class ProviderDiagnosticsTests(unittest.TestCase):
    def test_registry_cache_fingerprint_hashes_credentials(self):
        secret = "credential-that-must-not-live-in-cache-key"
        first = registry._fingerprint(
            "openai_compat@groq",
            {"api_key": secret, "model": "llama", "base_url": "https://api.test"},
        )
        reordered = registry._fingerprint(
            "openai_compat@groq",
            {"base_url": "https://api.test", "model": "llama", "api_key": secret},
        )
        rotated = registry._fingerprint(
            "openai_compat@groq",
            {"api_key": "rotated-test-token", "model": "llama",
             "base_url": "https://api.test"},
        )

        self.assertNotIn(secret, first)
        self.assertEqual(first, reordered)
        self.assertNotEqual(first, rotated)

    def test_probe_returns_health_and_vision_without_touching_ui(self):
        provider = FakeProvider((True, "connected"), {"vision": True})
        fake_registry = type("R", (), {
            "build": staticmethod(lambda _pid, _cfg: provider)
        })

        result = diagnostics.probe_provider(fake_registry, "test-llm", {})

        self.assertTrue(result["ok"])
        self.assertEqual(result["message"], "connected")
        self.assertIs(result["vision"], True)

    def test_probe_redacts_api_keys_from_provider_errors(self):
        secret = "super-secret-provider-token"
        provider = FakeProvider(RuntimeError(f"401 for key {secret}"))
        fake_registry = type("R", (), {
            "build": staticmethod(lambda _pid, _cfg: provider)
        })

        result = diagnostics.probe_provider(
            fake_registry, "hosted-llm", {"api_key": secret})

        self.assertFalse(result["ok"])
        self.assertIn("[redacted]", result["message"])
        self.assertNotIn(secret, result["message"])

    def test_tts_sample_synthesizes_spanish_and_uses_selected_speakers(self):
        class FakeTTS:
            async def speak(self, text, voice="", language=""):
                self.text = text
                self.language = language
                # The first sample is deliberately split at a PCM sample boundary.
                yield b"\x01"
                yield b"\x00\x02\x00"

        provider = FakeTTS()
        fake_registry = type("R", (), {
            "build": staticmethod(lambda _pid, _cfg: provider)
        })
        with patch("core.audio_devices.play_pcm",
                   return_value={"ok": True, "verdict": "sample reached speakers"}) as play:
            result = diagnostics.play_tts_sample(
                fake_registry, "fake-tts", {"voice": "mexican-female"},
                "Selected Speakers")

        self.assertTrue(result["ok"], result)
        self.assertEqual(provider.text, "Hola. Soy MINDER. Esta es una prueba de voz.")
        self.assertEqual(provider.language, "es")
        play.assert_called_once_with(b"\x01\x00\x02\x00", "Selected Speakers", 24000)
        self.assertIn("sample reached speakers", result["message"])

    def test_tts_sample_never_plays_empty_or_silent_audio(self):
        class SilentTTS:
            async def speak(self, text, voice="", language=""):
                yield b"\x00\x00" * 64

        provider = SilentTTS()
        fake_registry = type("R", (), {
            "build": staticmethod(lambda _pid, _cfg: provider)
        })
        with patch("core.audio_devices.play_pcm") as play:
            result = diagnostics.play_tts_sample(fake_registry, "silent-tts", {})

        self.assertFalse(result["ok"])
        self.assertIn("no audible PCM audio", result["message"])
        play.assert_not_called()

    def test_tts_sample_times_out_when_provider_never_finishes(self):
        import asyncio

        class StalledTTS:
            async def speak(self, text, voice="", language=""):
                await asyncio.sleep(1)
                yield b"\\x01\\x00"

        provider = StalledTTS()
        fake_registry = type("R", (), {
            "build": staticmethod(lambda _pid, _cfg: provider)
        })
        with patch.object(diagnostics, "_TTS_SAMPLE_TIMEOUT_S", 0.01):
            with patch("core.audio_devices.play_pcm") as play:
                result = diagnostics.play_tts_sample(fake_registry, "stalled-tts", {})

        self.assertFalse(result["ok"])
        self.assertIn("TimeoutError", result["message"])
        play.assert_not_called()

    def test_provider_without_probe_is_reported_as_not_checkable(self):
        provider = object()
        fake_registry = type("R", (), {
            "build": staticmethod(lambda _pid, _cfg: provider)
        })

        result = diagnostics.probe_provider(fake_registry, "plain", {})

        self.assertIsNone(result["ok"])
        self.assertIn("Nothing to check", result["message"])

    def test_model_options_keep_value_and_human_label_pairs(self):
        provider = FakeProvider(model_options=lambda: [
            ("qwen-model", "Qwen Model · FREE"),
            ("other", "Other Model"),
            ("", "invalid"),
            ("malformed",),
            None,
        ])
        fake_registry = type("R", (), {
            "build": staticmethod(lambda _pid, _cfg: provider)
        })

        result = diagnostics.list_provider_options(fake_registry, "llm", {})

        self.assertEqual(result["field"], "model")
        self.assertEqual(result["items"], [
            ("qwen-model", "Qwen Model · FREE"),
            ("other", "Other Model"),
        ])
        self.assertFalse(result["error"])

    def test_voice_catalogue_is_detected_and_errors_are_redacted(self):
        secret = "voice-secret-token"
        provider = FakeProvider(voices=lambda: (_ for _ in ()).throw(
            RuntimeError(f"request rejected: {secret}")))
        fake_registry = type("R", (), {
            "build": staticmethod(lambda _pid, _cfg: provider)
        })

        result = diagnostics.list_provider_options(
            fake_registry, "tts", {"access_token": secret})

        self.assertEqual(result["field"], "")
        self.assertTrue(result["error"])
        self.assertIn("[redacted]", result["message"])
        self.assertNotIn(secret, result["message"])

    def test_local_model_lists_are_normalised(self):
        provider = FakeProvider(models=lambda: ["qwen2.5:3b", "llama3.2"])
        fake_registry = type("R", (), {
            "build": staticmethod(lambda _pid, _cfg: provider)
        })

        result = diagnostics.list_provider_options(fake_registry, "ollama", {})

        self.assertEqual(result["items"], [
            ("qwen2.5:3b", "qwen2.5:3b"),
            ("llama3.2", "llama3.2"),
        ])

    def test_registry_reset_does_not_wait_for_a_model_factory(self):
        started = threading.Event()
        release = threading.Event()
        instance = FakeProvider(None, {})

        def slow_factory(_cfg):
            started.set()
            if not release.wait(timeout=5):
                raise TimeoutError("test factory was not released")
            return instance

        decl = {
            "id": "slow_reset_test_provider",
            "label": "Slow reset test provider",
            "factory": slow_factory,
            "caps": {},
            "_available": True,
            "requires": (),
        }
        cfg = {"model": "slow"}
        key = registry._fingerprint("slow_reset_test_provider", cfg)
        with registry._instances_lock:
            old = registry._instances.pop(key, None)
        try:
            with patch.object(registry, "get_declaration", return_value=decl):
                with ThreadPoolExecutor(max_workers=1) as pool:
                    build = pool.submit(registry.build,
                                        "slow_reset_test_provider", cfg)
                    self.assertTrue(started.wait(timeout=2))
                    began = time.monotonic()
                    registry.reset()
                    elapsed = time.monotonic() - began
                    self.assertLess(elapsed, 0.5)
                    release.set()
                    self.assertIs(build.result(timeout=3), instance)
            self.assertNotIn(key, registry._instances)
        finally:
            release.set()
            with registry._instances_lock:
                registry._instances.pop(key, None)
                if old is not None:
                    registry._instances[key] = old

    def test_concurrent_provider_build_loads_a_heavy_instance_only_once(self):
        calls = []
        instance = FakeProvider(None, {})

        def factory(_cfg):
            calls.append(threading.get_ident())
            time.sleep(0.04)
            return instance

        decl = {
            "id": "heavy_test_provider",
            "label": "Heavy test provider",
            "factory": factory,
            "caps": {},
            "_available": True,
            "requires": (),
        }
        key = registry._fingerprint("heavy_test_provider", {"model": "base"})
        with registry._instances_lock:
            old = registry._instances.pop(key, None)
        try:
            with patch.object(registry, "get_declaration", return_value=decl):
                with ThreadPoolExecutor(max_workers=10) as pool:
                    results = list(pool.map(
                        lambda _n: registry.build(
                            "heavy_test_provider", {"model": "base"}),
                        range(20),
                    ))
            self.assertTrue(all(result is instance for result in results))
            self.assertEqual(len(calls), 1)
        finally:
            with registry._instances_lock:
                registry._instances.pop(key, None)
                if old is not None:
                    registry._instances[key] = old


if __name__ == "__main__":
    unittest.main()

"""Regression tests for Whisper's per-utterance language detection."""
from __future__ import annotations

import unittest

from providers.stt_whisper import WhisperSTT


class WhisperLanguageDetectionTests(unittest.TestCase):
    def make_provider(self) -> WhisperSTT:
        return WhisperSTT({"backend": "local", "model": "tiny"})

    def test_auto_language_setting_is_passed_as_detection_not_literal_auto(self):
        for value in ("auto", "AUTO", "automatic", "detect", ""):
            with self.subTest(value=value):
                provider = WhisperSTT({"backend": "local", "language": value})
                self.assertEqual(provider.language, "")

    def test_explicit_language_code_is_preserved(self):
        provider = WhisperSTT({"backend": "local", "language": "es"})
        self.assertEqual(provider.language, "es")

    def test_empty_warmup_result_does_not_lock_in_a_language(self):
        provider = self.make_provider()
        # Whisper can return language metadata for silent warm-up audio.
        provider._accept_language("en", 0.99, "")
        provider._accept_language("en", 0.99, "   ")
        self.assertEqual(provider.detected_language, "")
        # The first real utterance, even a short one, establishes the language.
        provider._accept_language("es", 0.42, "Hola")
        self.assertEqual(provider.detected_language, "es")

    def test_short_low_confidence_guess_does_not_switch_language(self):
        provider = self.make_provider()
        provider._accept_language("es", 0.90, "Buenos días, MINDER")
        provider._accept_language("en", 0.99, "ok")
        self.assertEqual(provider.detected_language, "es")

    def test_confident_substantial_utterance_can_switch_language(self):
        provider = self.make_provider()
        provider._accept_language("es", 0.90, "Buenos días, MINDER")
        provider._accept_language("en", 0.91, "Please open the browser for me")
        self.assertEqual(provider.detected_language, "en")

    def test_missing_language_metadata_does_not_change_detection(self):
        provider = self.make_provider()
        provider._accept_language("es", 0.90, "Hola, ¿cómo estás?")
        provider._accept_language("", 0.99, "This is a longer sentence")
        self.assertEqual(provider.detected_language, "es")


if __name__ == "__main__":
    unittest.main()

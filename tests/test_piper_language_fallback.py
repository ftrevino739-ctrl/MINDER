"""Piper explains when it must use the configured voice for another language."""
from __future__ import annotations

import time
import unittest

from providers.tts_piper import PiperTTS


class PiperLanguageFallbackTests(unittest.TestCase):
    def test_missing_language_voice_is_reported_once_and_uses_configured_voice(self):
        logs = []
        voice = PiperTTS({
            "voice": "en_US-lessac-medium",
            "follow_language": "1",
            "log": logs.append,
        })
        # Keep the test independent of installed voice files and the optional
        # Piper runtime; _pick only needs the already-scanned catalogue.
        voice._scan = []
        voice._scan_at = time.monotonic()

        self.assertEqual(voice._pick("es"), "en_US-lessac-medium")
        self.assertEqual(voice._pick("es"), "en_US-lessac-medium")
        self.assertEqual(len(logs), 1)
        self.assertIn("no Piper voice for language 'es'", logs[0])
        self.assertIn("using the selected voice", logs[0])


if __name__ == "__main__":
    unittest.main()

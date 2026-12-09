"""The speech service chooser must disclose local vs hosted usage clearly."""
from __future__ import annotations

import unittest

from providers.stt_whisper import PROVIDER as WHISPER
from providers.tts_elevenlabs import PROVIDER as ELEVENLABS
from providers.tts_piper import PROVIDER as PIPER
from providers.tts_system import PROVIDER as SYSTEM_VOICE
from providers.tts_xkiro import PROVIDER as XKiro


def catalog_item(declaration: dict, service_id: str) -> dict:
    return next(
        row for row in declaration.get("catalog", ())
        if row.get("id") == service_id
    )


class SpeechProviderCatalogDisclosureTests(unittest.TestCase):
    def test_local_voice_choices_are_marked_private_and_local(self):
        piper = catalog_item(PIPER, "piper")
        system = catalog_item(SYSTEM_VOICE, "system")

        self.assertTrue(piper["local"])
        self.assertTrue(system["local"])
        self.assertIn("private", piper["note"].casefold())
        self.assertIn("nothing to download", system["note"].casefold())

    def test_hosted_recognition_discloses_account_usage(self):
        groq = catalog_item(WHISPER, "groq")
        openai = catalog_item(WHISPER, "openai")

        self.assertFalse(groq["local"])
        self.assertIn("free tier", groq["note"].casefold())
        self.assertIn("limits", groq["note"].casefold())
        self.assertFalse(openai["local"])
        self.assertIn("api key", openai["note"].casefold())
        self.assertIn("billed", openai["note"].casefold())

    def test_hosted_speech_discloses_usage_terms(self):
        elevenlabs = catalog_item(ELEVENLABS, "elevenlabs")
        xkiro = catalog_item(XKiro, "xkiro")

        self.assertFalse(elevenlabs["local"])
        self.assertIn("usage", elevenlabs["note"].casefold())
        self.assertIn("plan", elevenlabs["note"].casefold())
        self.assertFalse(xkiro["local"])
        self.assertIn("per character", xkiro["note"].casefold())
        self.assertIn("allowance", xkiro["note"].casefold())


if __name__ == "__main__":
    unittest.main()

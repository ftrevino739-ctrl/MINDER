"""Hosted Whisper language metadata must reach multilingual speech synthesis."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from providers.stt_whisper import WhisperSTT, _language_code


class FakeResponse:
    def __init__(self, payload=None, status_code=200, text=""):
        self.payload = payload or {}
        self.status_code = status_code
        self.text = text

    def json(self):
        return self.payload


class FakeHTTPClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, *, headers, data, files):
        self.calls.append({
            "url": url,
            "headers": dict(headers),
            "data": dict(data),
            "files": files,
        })
        return self.responses.pop(0)


class CaptureLanguageTTS:
    def __init__(self):
        self.languages = []

    async def speak(self, text, language=""):
        self.languages.append(language)
        yield b"\x00\x01" * 100


class HostedWhisperLanguageTests(unittest.TestCase):
    def _recognizer(self, model="whisper-1", language=""):
        return WhisperSTT({
            "backend": "api",
            "model": model,
            "language": language,
            "base_url": "http://127.0.0.1:8765/v1",
            "api_key": "test-key",
        })

    def test_whisper_verbose_json_maps_spanish_name_to_iso_code(self):
        client = FakeHTTPClient([FakeResponse({
            "text": "Abre el navegador, por favor.",
            "language": "Spanish",
        })])
        recognizer = self._recognizer("whisper-1")

        with patch("httpx.Client", return_value=client):
            result = recognizer._api_blocking(b"\x00\x00" * 16_000, 16_000)

        self.assertEqual(result, "Abre el navegador, por favor.")
        self.assertEqual(client.calls[0]["data"]["response_format"], "verbose_json")
        self.assertEqual(recognizer.detected_language, "es")

    def test_newer_json_only_model_keeps_explicit_language(self):
        client = FakeHTTPClient([FakeResponse({
            "text": "Abre el navegador.",
        })])
        recognizer = self._recognizer("gpt-4o-transcribe", "es-MX")

        with patch("httpx.Client", return_value=client):
            result = recognizer._api_blocking(b"\x00\x00" * 16_000, 16_000)

        self.assertEqual(result, "Abre el navegador.")
        self.assertEqual(client.calls[0]["data"]["response_format"], "json")
        self.assertEqual(client.calls[0]["data"]["language"], "es")
        self.assertEqual(recognizer.detected_language, "es")

    def test_gateway_that_rejects_verbose_json_retries_minimal_json(self):
        client = FakeHTTPClient([
            FakeResponse(
                status_code=400,
                text='{"error":{"message":"response_format verbose_json is not supported"}}',
            ),
            FakeResponse({"text": "Hola, MINDER.", "language": "Spanish"}),
        ])
        recognizer = self._recognizer("whisper-large-v3-turbo")

        with patch("httpx.Client", return_value=client):
            result = recognizer._api_blocking(b"\x00\x00" * 16_000, 16_000)

        self.assertEqual(result, "Hola, MINDER.")
        self.assertEqual(
            [call["data"]["response_format"] for call in client.calls],
            ["verbose_json", "json"],
        )
        self.assertEqual(recognizer.detected_language, "es")

    def test_language_labels_and_locale_codes_are_normalised(self):
        self.assertEqual(_language_code("Spanish"), "es")
        self.assertEqual(_language_code("es-MX"), "es")
        self.assertEqual(_language_code("English"), "en")
        self.assertEqual(_language_code("zh"), "zh")
        self.assertEqual(_language_code(""), "")

class HostedLanguageToSpeechTests(unittest.IsolatedAsyncioTestCase):
    async def test_detected_spanish_reaches_the_selected_tts_provider(self):
        client = FakeHTTPClient([FakeResponse({
            "text": "Abre el navegador, por favor.",
            "language": "Spanish",
        })])
        recognizer = HostedWhisperLanguageTests()._recognizer("whisper-1")
        with patch("httpx.Client", return_value=client):
            recognizer._api_blocking(b"\\x00\\x00" * 16_000, 16_000)

        from types import SimpleNamespace
        from providers.engine_pipeline import PipelineEngine

        tts = CaptureLanguageTTS()
        engine = PipelineEngine(SimpleNamespace(caps={}), stt=recognizer, tts=tts)
        try:
            await engine._speak("Claro, abriendo el navegador.")
            self.assertEqual(tts.languages, ["es"])
        finally:
            await engine.close()



class LocalWhisperTranscriptTests(unittest.TestCase):
    def test_local_transcript_preserves_spanish_words_accents_and_punctuation(self):
        from types import SimpleNamespace

        recognizer = WhisperSTT({"backend": "local", "language": "es"})
        recognizer._model = SimpleNamespace(transcribe=lambda *a, **k: (
            iter([
                SimpleNamespace(text="  ¿Qué "),
                SimpleNamespace(text=" tal? ¡Estoy aquí!  "),
            ]),
            SimpleNamespace(language="es", language_probability=0.99),
        ))
        result = recognizer._transcribe_blocking(object())
        self.assertEqual(result, "¿Qué tal? ¡Estoy aquí!")
        self.assertEqual(recognizer.detected_language, "es")

    def test_short_acknowledgement_does_not_change_established_voice_language(self):
        recognizer = WhisperSTT({"backend": "local"})
        recognizer.detected_language = "es"
        recognizer._accept_language("en", 0.99, "ok")
        self.assertEqual(recognizer.detected_language, "es")

    def test_long_confident_sentence_can_change_detected_language(self):
        recognizer = WhisperSTT({"backend": "local"})
        recognizer.detected_language = "es"
        recognizer._accept_language("en", 0.90, "Please open the browser for me.")
        self.assertEqual(recognizer.detected_language, "en")

    def test_low_confidence_language_guess_does_not_switch(self):
        recognizer = WhisperSTT({"backend": "local"})
        recognizer.detected_language = "es"
        recognizer._accept_language("en", 0.40, "Please open the browser for me.")
        self.assertEqual(recognizer.detected_language, "es")


if __name__ == "__main__":
    unittest.main()

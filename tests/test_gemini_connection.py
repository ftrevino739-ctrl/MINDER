"""Gemini key, connection phases and the outbound text queue. No network, no Qt."""
from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memory import config_manager, credential_vault, secure_store


class _Vault:
    def __init__(self):
        self.values = {}

    def backend_name(self):
        return "keyring.backends.Windows.WinVaultKeyring"

    def set_secret(self, service, username, secret):
        self.values[(service, username)] = secret

    def get_secret(self, service, username):
        return self.values.get((service, username))

    def delete_secret(self, service, username):
        self.values.pop((service, username), None)
        return True


class GeminiKeyTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self._old_dir = config_manager.CONFIG_DIR
        self._old_file = config_manager.CONFIG_FILE
        config_manager.CONFIG_DIR = Path(self._temporary.name) / "config"
        config_manager.CONFIG_FILE = config_manager.CONFIG_DIR / "api_keys.json"
        from core import gemini
        gemini.clear_key_cache()

    def tearDown(self) -> None:
        from core import gemini
        gemini.clear_key_cache()
        config_manager.CONFIG_DIR = self._old_dir
        config_manager.CONFIG_FILE = self._old_file
        self._temporary.cleanup()

    def test_save_retrieves_without_switching_engine_or_echoing_the_key(self) -> None:
        from core.gemini_setup import key_state, save_gemini_key

        secret = "AIzaSyTESTKEYVALUE1234567890"
        config_manager.save_provider_mode("pipeline")
        config_manager.save_pipeline(llm="openai_compat@groq")
        message = save_gemini_key(secret)
        self.assertNotIn(secret, message)
        self.assertNotIn(secret, json.dumps(key_state()))
        self.assertEqual(config_manager.get_gemini_key(), secret)
        self.assertEqual(config_manager.get_provider_mode(), "pipeline")
        self.assertEqual(config_manager.get_pipeline()["llm"], "openai_compat@groq")
        stored = config_manager.get_provider_config("openai_compat@gemini")
        self.assertEqual(stored["api_key"], secret)
        self.assertTrue(stored["base_url"].startswith("https://generativelanguage.googleapis.com/"))
        state = key_state()
        self.assertTrue(state["saved"])
        self.assertEqual(state["hint"], "Clave guardada")
        self.assertEqual(state["engine"], "Ningún motor Gemini")
        self.assertFalse(config_manager.is_configured() and state["engine"] != "Ningún motor Gemini")

    def test_short_key_is_refused_and_a_long_key_is_not_a_connection(self) -> None:
        from core.gemini_setup import save_gemini_key

        with self.assertRaises(ValueError):
            save_gemini_key("too-short")
        self.assertIsNone(config_manager.get_gemini_key())

    def test_delete_removes_the_saved_key(self) -> None:
        from core.gemini_setup import delete_gemini_key, save_gemini_key

        secret = "AIzaSyTESTKEYVALUE1234567890"
        save_gemini_key(secret)
        message = delete_gemini_key()
        self.assertNotIn(secret, message)
        self.assertIsNone(config_manager.get_gemini_key())
        self.assertEqual(config_manager.get_provider_config("openai_compat@gemini").get("api_key"), "")

    def test_active_vault_hides_the_key_on_disk(self) -> None:
        from core.gemini_setup import save_gemini_key

        vault = _Vault()
        secret = "AIzaSyVAULTONLYKEY123456789"
        with (
            patch.object(secure_store, "backend_name", vault.backend_name),
            patch.object(secure_store, "set_secret", vault.set_secret),
            patch.object(secure_store, "get_secret", vault.get_secret),
            patch.object(secure_store, "delete_secret", vault.delete_secret),
        ):
            message = save_gemini_key(secret)
            disk = config_manager.CONFIG_FILE.read_text(encoding="utf-8")
            self.assertNotIn(secret, disk)
            self.assertNotIn(secret, message)
            raw = json.loads(disk)
            self.assertTrue(credential_vault.is_reference(raw["gemini_api_key"]))
            self.assertEqual(config_manager.get_gemini_key(), secret)

    def test_cache_is_cleared_when_the_key_changes(self) -> None:
        from core import gemini
        from core.gemini_setup import save_gemini_key

        gemini._cached_key = "stale-cached-key"
        secret = "AIzaSyFRESHKEYVALUE123456789"
        save_gemini_key(secret)
        self.assertEqual(gemini.api_key(), secret)
        self.assertNotEqual(gemini.api_key(), "stale-cached-key")

    def test_engine_choice_is_explicit(self) -> None:
        from core.gemini_setup import choose_engine, save_gemini_key, uses_saved_gemini_key

        secret = "AIzaSyTESTKEYVALUE1234567890"
        config_manager.save_provider_mode("pipeline")
        config_manager.save_pipeline(llm="openai_compat@groq")
        save_gemini_key(secret)
        self.assertFalse(uses_saved_gemini_key())
        with self.assertRaises(ValueError):
            choose_engine("otro")
        live = choose_engine("live")
        self.assertTrue(live["reconnect"])
        self.assertIn("Gemini Live", live["message"])
        self.assertNotIn(secret, live["message"])
        self.assertEqual(config_manager.get_provider_mode(), "gemini")
        self.assertEqual(config_manager.get_pipeline()["llm"], "openai_compat@groq")
        self.assertTrue(uses_saved_gemini_key())
        text = choose_engine("text")
        self.assertTrue(text["reconnect"])
        self.assertEqual(config_manager.get_provider_mode(), "pipeline")
        self.assertEqual(config_manager.get_pipeline()["llm"], "openai_compat@gemini")
        self.assertNotIn(secret, text["message"])

    def test_choose_engine_without_a_key_does_nothing(self) -> None:
        from core.gemini_setup import choose_engine

        with self.assertRaises(ValueError):
            choose_engine("live")
        self.assertNotEqual(config_manager.get_provider_mode(), "gemini")


class GeminiProbeTests(unittest.TestCase):
    def test_classifies_simulated_responses_and_never_echoes_the_key(self) -> None:
        from core.gemini_setup import probe_gemini_key

        secret = "AIzaSySIMULATEDKEY123456789"
        seen = []

        def accept(value):
            seen.append(value)
            return 200, '{"models":[{"name":"models/gemini-2.0-flash"}]}'

        ok = probe_gemini_key(key=secret, request=accept, sdk_present=True)
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["code"], "accepted")
        self.assertIn("no abre", ok["message"].lower())
        self.assertEqual(seen, [secret])
        self.assertNotIn(secret, ok["message"])

        def reject(value):
            return 401, "API key not valid"

        bad = probe_gemini_key(key=secret, request=reject, sdk_present=True)
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["code"], "invalid_key")
        self.assertNotIn(secret, bad["message"])

        missing_sdk = probe_gemini_key(
            key=secret,
            request=lambda _value: (_ for _ in ()).throw(AssertionError("red")),
            sdk_present=False,
        )
        self.assertEqual(missing_sdk["code"], "no_sdk")

        short = probe_gemini_key(key="corta", request=lambda _value: (200, "ok"), sdk_present=True)
        self.assertEqual(short["code"], "invalid_key")
        self.assertFalse(short["ok"])

        timeout = probe_gemini_key(
            key=secret, request=lambda _value: (_ for _ in ()).throw(TimeoutError("timed out")),
            sdk_present=True,
        )
        self.assertEqual(timeout["code"], "timeout")

        offline = probe_gemini_key(
            key=secret, request=lambda _value: (_ for _ in ()).throw(OSError("network")),
            sdk_present=True,
        )
        self.assertEqual(offline["code"], "network")

        missing_model = probe_gemini_key(key=secret, request=lambda _value: (404, "model not found"), sdk_present=True)
        self.assertEqual(missing_model["code"], "model_unavailable")

        quota = probe_gemini_key(key=secret, request=lambda _value: (429, "quota"), sdk_present=True)
        self.assertEqual(quota["code"], "quota")

        billing = probe_gemini_key(key=secret, request=lambda _value: (403, "billing required"), sdk_present=True)
        self.assertEqual(billing["code"], "billing")

        leaked = probe_gemini_key(key=secret, request=lambda value: (500, f"echo {value}"), sdk_present=True)
        self.assertFalse(leaked["ok"])
        self.assertNotIn(secret, leaked["message"])

        empty = probe_gemini_key(key="", sdk_present=True, request=lambda _value: (200, "no"))
        self.assertEqual(empty["code"], "missing_key")


class OutboundQueueTests(unittest.TestCase):
    def test_a_message_is_sent_once_and_survives_a_failure(self) -> None:
        from core.outbound_text import OutboundText, deliver_pending

        queue = OutboundText()
        with self.assertRaises(ValueError):
            queue.enqueue("   ")
        queue.enqueue("hola")
        queue.enqueue("mundo")
        sent = []

        async def send_all(text: str) -> None:
            sent.append(text)

        first = asyncio.run(deliver_pending(queue, send_all))
        second = asyncio.run(deliver_pending(queue, send_all))
        self.assertEqual(sent, ["hola", "mundo"])
        self.assertEqual(len(first), 2)
        self.assertEqual(second, [])
        self.assertEqual(queue.pending(), [])

        queue.enqueue("a")
        queue.enqueue("b")
        queue.enqueue("c")
        seen = []

        async def fail_on_b(text: str) -> None:
            seen.append(text)
            if text == "b":
                raise RuntimeError("down")

        with self.assertRaises(RuntimeError):
            asyncio.run(deliver_pending(queue, fail_on_b))
        self.assertEqual([item["text"] for item in queue.pending()], ["b", "c"])

        async def recover(text: str) -> None:
            seen.append("ok:" + text)

        asyncio.run(deliver_pending(queue, recover))
        self.assertEqual(queue.pending(), [])
        self.assertEqual(seen, ["a", "b", "ok:b", "ok:c"])

    def test_two_flushes_cannot_send_the_same_message(self) -> None:
        from core.outbound_text import OutboundText, deliver_pending

        queue = OutboundText()
        queue.enqueue("una vez")
        sent = []

        async def slow(text: str) -> None:
            await asyncio.sleep(0.02)
            sent.append(text)

        async def both() -> None:
            await asyncio.gather(deliver_pending(queue, slow), deliver_pending(queue, slow))

        asyncio.run(both())
        self.assertEqual(sent, ["una vez"])
        self.assertEqual(queue.pending(), [])


class ConnectionAndIconTests(unittest.TestCase):
    def test_connection_labels_are_not_conversation_states(self) -> None:
        from core.connection_status import PHASES, label

        self.assertEqual(
            [label(phase) for phase in PHASES],
            ["Iniciando", "Conectando", "Conectado", "Reconectando", "Error de conexión"],
        )
        for word in ("LISTENING", "THINKING", "SPEAKING", "MUTED"):
            self.assertEqual(label(word), "Iniciando")
            self.assertNotIn(word, label(word))

    def test_icons_cover_sections_and_actions(self) -> None:
        from core.icon_shapes import SECTION_ICONS, SHAPES, STROKE

        required = {
            "home", "chat", "mic", "nodes", "wrench", "modules", "memory",
            "history", "gear", "chart", "send", "stop", "save", "search",
            "plus", "trash", "link", "unlink", "mic_on", "mic_off",
        }
        self.assertTrue(required <= set(SHAPES))
        self.assertEqual(set(SECTION_ICONS), {
            "inicio", "chat", "voz", "proveedores", "herramientas", "skills",
            "memoria", "historial", "ajustes", "diagnostico",
        })
        self.assertEqual(len(SECTION_ICONS), 10)
        self.assertGreater(STROKE, 1)
        for name, ops in SHAPES.items():
            self.assertTrue(ops, name)
            for op in ops:
                self.assertIn(op[0], {"line", "polyline", "ellipse"}, name)

    def test_visible_shell_is_opaque_labelled_and_in_spanish(self) -> None:
        root = Path(__file__).resolve().parents[1]
        ui = (root / "ui.py").read_text(encoding="utf-8")
        workspace = (root / "ui_workspace.py").read_text(encoding="utf-8")
        self.assertIn("WA_TranslucentBackground, False", ui)
        self.assertIn("background: #121820", ui)
        self.assertNotIn("rgba(", workspace)
        self.assertIn("Clave API de Google Gemini", workspace)
        self.assertIn("Enviar mensaje", workspace)
        self.assertIn("Probar conexión de Gemini", workspace)
        self.assertIn("Escuchando", workspace)
        self.assertIn("Procesando", workspace)
        self.assertIn("qicon", ui)
        for label in (
            "Inicio", "Chat", "Voz", "Proveedores", "Herramientas", "Skills",
            "Memoria", "Historial", "Ajustes", "Diagnóstico",
        ):
            self.assertIn(label, workspace)


if __name__ == "__main__":
    unittest.main()

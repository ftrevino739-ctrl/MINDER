import tempfile
import unittest
from pathlib import Path

from core.action_report import public_action_line
from core.conversation_store import ConversationStore
from core.transcript import classify_line, redact_secrets


class TranscriptTests(unittest.TestCase):
    def test_speech_actions_and_system_stay_separate(self):
        self.assertEqual(classify_line("You: hola", "MINDER"), "user")
        self.assertEqual(classify_line("MINDER: listo", "MINDER"), "assistant")
        self.assertEqual(classify_line("ACT: open_app — started", "MINDER"), "action")
        self.assertEqual(classify_line("SYS: Microphone muted.", "MINDER"), "system")
        self.assertEqual(classify_line("ERR: open_app — failed", "MINDER"), "system")

    def test_secrets_are_redacted_before_storage(self):
        self.assertNotIn("sk-live", redact_secrets("la clave es sk-live-secret-value"))
        self.assertIn("[redactado]", redact_secrets("la clave es sk-live-secret-value"))


class ConversationStoreTests(unittest.TestCase):
    def test_threads_survive_a_restart_and_can_continue(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "conversations.json"
            store = ConversationStore(path)
            first = store.active_id()
            self.assertIsNotNone(store.append("user", "abre el editor"))
            self.assertIsNotNone(store.append("assistant", "¿cuál proyecto?"))
            self.assertIsNotNone(store.append("action", "open_app — sin confirmar"))
            other = store.new_thread("Otra")
            self.assertNotEqual(other, first)
            reloaded = ConversationStore(path)
            self.assertEqual(reloaded.active_id(), other)
            self.assertTrue(reloaded.activate(first))
            roles = [row["role"] for row in reloaded.messages(first)]
            self.assertEqual(roles, ["user", "assistant", "action"])
            prompt = reloaded.continuation_prompt(first)
            self.assertIn("abre el editor", prompt)
            self.assertIn("Acción:", prompt)

    def test_api_keys_are_not_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "conversations.json"
            store = ConversationStore(path)
            store.append("user", "usa esta clave sk-test-abcdefghijklmnopqrstuvwxyz")
            raw = path.read_text(encoding="utf-8")
            self.assertNotIn("sk-test", raw)
            self.assertIn("[redactado]", raw)

    def test_preview_and_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "conversations.json"
            store = ConversationStore(path)
            only = store.active_id()
            store.append("user", "quiero ver esto en el historial")
            rows = store.threads()
            self.assertEqual(rows[0]["preview"], "quiero ver esto en el historial")
            self.assertTrue(store.delete_thread(only))
            reloaded = ConversationStore(path)
            self.assertNotEqual(reloaded.active_id(), only)
            self.assertEqual(reloaded.messages(), [])


class ActionReportTests(unittest.TestCase):
    def test_result_is_short_and_hides_credentials(self):
        line = public_action_line("open_app", "started notepad")
        self.assertTrue(line.startswith("ACT: open_app — "))
        hidden = public_action_line("send_message", "api_key=sk-live-not-for-the-log")
        self.assertNotIn("sk-live", hidden)
        self.assertIn("[redactado]", hidden)


if __name__ == "__main__":
    unittest.main()

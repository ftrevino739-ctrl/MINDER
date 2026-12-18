import tempfile
import unittest
from pathlib import Path

from memory.short_term import active_notes, clear_short, format_for_prompt, remember_short


class ShortTermMemoryTests(unittest.TestCase):
    def test_notes_expire_and_are_not_a_credential_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "short.json"
            self.assertIn("guardada", remember_short("revisar el borrador", ttl_seconds=60,
                                                     path=path, now=1_000))
            self.assertEqual(len(active_notes(path, now=1_030)), 1)
            self.assertEqual(active_notes(path, now=1_000 + 120), [])
            refused = remember_short("sk-live-this-is-a-secret-key", path=path, now=2_000)
            self.assertIn("credencial", refused)
            self.assertEqual(active_notes(path, now=2_000), [])
            remember_short("traer el archivo", path=path, now=3_000)
            self.assertIn("traer el archivo", format_for_prompt(path, now=3_100))
            self.assertIn("caducan", format_for_prompt(path, now=3_100))
            self.assertIn("vaciada", clear_short(path))
            self.assertEqual(format_for_prompt(path), "")


if __name__ == "__main__":
    unittest.main()

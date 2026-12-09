from __future__ import annotations

import json
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from memory import memory_manager


class MemoryPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.path = Path(self.temp_dir.name) / "long_term.json"
        self.path_patch = patch.object(memory_manager, "MEMORY_PATH", self.path)
        self.path_patch.start()
        self.addCleanup(self.path_patch.stop)

    def test_save_memory_atomically_writes_complete_utf8_json(self):
        memory_manager.save_memory({
            "identity": {"language": {"value": "Español — México"}},
            "projects": {"MINDER": {"value": "Asistente de escritorio"}},
        })

        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["identity"]["language"]["value"], "Español — México")
        self.assertEqual(saved["projects"]["MINDER"]["value"], "Asistente de escritorio")
        self.assertEqual(list(self.path.parent.glob(".long_term.json.*.tmp")), [])

    def test_replace_failure_preserves_previous_memory_and_cleans_temp_file(self):
        original = {"identity": {"display_name": {"value": "MINDER user"}}}
        memory_manager.save_memory(original)
        before = self.path.read_bytes()

        with patch.object(memory_manager.os, "replace",
                          side_effect=OSError("simulated disk/replace failure")):
            with self.assertRaises(OSError):
                memory_manager.save_memory({
                    "identity": {"display_name": {"value": "replacement"}}
                })

        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.glob(".long_term.json.*.tmp")), [])

    def test_concurrent_fact_and_session_writes_do_not_overwrite_each_other(self):
        original_update = memory_manager._recursive_update

        def slow_update(target, updates):
            # Widen the gap between the read and write so the test exercises
            # the whole transaction lock rather than depending on thread timing.
            time.sleep(0.002)
            return original_update(target, updates)

        tasks = []
        with patch.object(memory_manager, "_recursive_update", side_effect=slow_update):
            with ThreadPoolExecutor(max_workers=12) as pool:
                for index in range(24):
                    tasks.append(pool.submit(
                        memory_manager.update_memory,
                        {"projects": {f"project_{index}": f"status_{index}"}},
                    ))
                for index in range(12):
                    tasks.append(pool.submit(
                        memory_manager.save_session_summary,
                        f"Session {index} finished a MINDER development task.",
                        "es",
                    ))
                for task in tasks:
                    task.result(timeout=10)

        stored = memory_manager.load_memory()
        projects = stored.get("projects", {})
        self.assertEqual(len(projects), 24)
        for index in range(24):
            self.assertEqual(
                projects[f"project_{index}"]["value"],
                f"status_{index}",
            )

        sessions = stored.get("sessions", [])
        self.assertEqual(len(sessions), 3)
        self.assertTrue(all(item["summary"].startswith("Session ") for item in sessions))
        self.assertTrue(all(item["language"] == "es" for item in sessions))

    def test_forget_uses_the_same_atomic_persistence_path(self):
        memory_manager.remember("temporary_note", "remove me", "notes")

        result = memory_manager.forget("temporary_note", "notes")

        self.assertEqual(result, "Forgotten: notes/temporary_note")
        self.assertEqual(memory_manager.search_memory("temporary_note"), "Nothing stored about 'temporary_note'.")


    def test_remember_rejects_invalid_categories_keys_and_empty_values(self):
        self.assertIn("invalid memory category", memory_manager.remember("x", "y", "sessions"))
        self.assertIn("key is empty or invalid", memory_manager.remember("../secret", "value"))
        self.assertIn("value is empty", memory_manager.remember("empty", "  "))
        self.assertEqual(memory_manager.search_memory("", limit=50), "I have not stored anything about this person or recent sessions yet.")

    def test_forget_rejects_session_summary_and_invalid_categories(self):
        memory_manager.save_session_summary("Keep this summary", "es")
        self.assertIn("invalid memory category", memory_manager.forget("anything", "sessions"))
        self.assertEqual(memory_manager.peek_last_session()["summary"], "Keep this summary")

    def test_remember_updates_existing_key_and_forget_removes_only_that_key(self):
        memory_manager.remember("current_project", "old status", "projects")
        memory_manager.remember("current_project", "new status", "projects")
        memory_manager.remember("other_project", "keep me", "projects")
        self.assertIn("new status", memory_manager.search_memory("current_project"))
        self.assertEqual(memory_manager.forget("current_project", "projects"), "Forgotten: projects/current_project")
        self.assertIn("other_project", memory_manager.search_memory("other_project"))
        remaining = memory_manager.search_memory("current_project")
        self.assertNotIn("new status", remaining)
        self.assertIn("keep me", remaining)

    def test_memory_search_ignores_accents_and_case(self):
        memory_manager.remember("cancion_favorita", "Música para estudiar", "preferences")

        result = memory_manager.search_memory("MUSICA")

        self.assertIn("preferences/cancion favorita [saved/edited ", result)
        self.assertIn("Música para estudiar", result)

    def test_memory_search_matches_whole_words_not_substrings(self):
        memory_manager.remember("family_note", "La familia es importante", "notes")
        memory_manager.remember("sister", "Mi hermana vive cerca", "relationships")

        result = memory_manager.search_memory("mi")

        self.assertIn("relationships/sister [saved/edited ", result)
        self.assertIn("Mi hermana vive cerca", result)
        self.assertNotIn("notes/family note [saved/edited ", result)

    def test_recall_memory_searches_recent_session_summaries_without_mixing_fact_categories(self):
        memory_manager.save_session_summary(
            "We decided to continue MINDER project memory and provider improvements.",
            "Spanish",
        )

        result = memory_manager.search_memory("provider improvements")

        self.assertIn("session summaries/session ", result)
        self.assertIn("We decided to continue MINDER project memory", result)
        self.assertEqual(memory_manager.forget("session", "sessions"), "Not forgotten: invalid memory category or key.")
        self.assertEqual(memory_manager.peek_last_session()["summary"],
                         "We decided to continue MINDER project memory and provider improvements.")

    def test_peek_last_session_does_not_consume_summary(self):
        memory_manager.save_session_summary("Previous session summary", "Spanish")

        first = memory_manager.peek_last_session()
        second = memory_manager.peek_last_session()

        self.assertEqual(first, second)
        self.assertEqual(first["summary"], "Previous session summary")
        self.assertEqual(len(memory_manager.load_memory()["sessions"]), 1)

    def test_consume_last_session_removes_expected_entry_not_newer_summary(self):
        memory_manager.save_session_summary("Previous session summary", "Spanish")
        expected = memory_manager.peek_last_session()
        memory_manager.save_session_summary("Newer session summary", "Spanish")

        consumed = memory_manager.consume_last_session(expected)

        self.assertTrue(consumed)
        sessions = memory_manager.load_memory()["sessions"]
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["summary"], "Newer session summary")

    def test_consume_last_session_keeps_memory_when_entry_is_missing(self):
        memory_manager.save_session_summary("Current summary", "Spanish")

        consumed = memory_manager.consume_last_session({
            "date": "2000-01-01",
            "summary": "missing",
        })

        self.assertFalse(consumed)
        self.assertEqual(
            memory_manager.peek_last_session()["summary"],
            "Current summary",
        )

    def test_session_log_batches_cover_long_sessions_without_dropping_turns(self):
        original = [f"Turn {index}" for index in range(95)]

        batches = memory_manager.chunk_session_log(original, max_entries=40)

        self.assertEqual([len(batch) for batch in batches], [40, 40, 15])
        self.assertEqual([turn for batch in batches for turn in batch], original)
        self.assertEqual(original, [f"Turn {index}" for index in range(95)])

    def test_session_log_batch_size_is_safely_bounded(self):
        entries = [f"Turn {index}" for index in range(120)]

        batches = memory_manager.chunk_session_log(entries, max_entries=1000)

        self.assertEqual([len(batch) for batch in batches], [100, 20])

    def test_session_log_batches_handle_empty_and_invalid_size(self):
        self.assertEqual(memory_manager.chunk_session_log([]), [])
        entries = ["one", "two", "three"]

        self.assertEqual(
            memory_manager.chunk_session_log(entries, max_entries="invalid"),
            [["one", "two", "three"]],
        )

    def test_saved_session_snapshot_consumes_only_saved_prefix(self):
        session_log = ["User: first request", "MINDER: first answer"]
        saved_snapshot = list(session_log)
        session_log.extend(["User: newer request", "MINDER: newer answer"])

        consumed = memory_manager.consume_saved_session_entries(
            session_log, saved_snapshot,
        )

        self.assertTrue(consumed)
        self.assertEqual(
            session_log,
            ["User: newer request", "MINDER: newer answer"],
        )

    def test_saved_session_snapshot_keeps_log_when_prefix_changed(self):
        session_log = ["User: edited request", "MINDER: answer"]
        saved_snapshot = ["User: original request", "MINDER: answer"]

        consumed = memory_manager.consume_saved_session_entries(
            session_log, saved_snapshot,
        )

        self.assertFalse(consumed)
        self.assertEqual(
            session_log,
            ["User: edited request", "MINDER: answer"],
        )

    def test_saved_session_snapshot_does_not_consume_empty_snapshot(self):
        session_log = ["User: request"]

        consumed = memory_manager.consume_saved_session_entries(session_log, [])

        self.assertFalse(consumed)
        self.assertEqual(session_log, ["User: request"])

    def test_memory_search_limits_invalid_or_excessive_result_counts(self):
        for index in range(60):
            memory_manager.remember(f"project_{index}", "MINDER development", "projects")

        self.assertEqual(
            memory_manager.search_memory("", limit="invalid").count("projects/"),
            8,
        )
        self.assertEqual(
            memory_manager.search_memory("", limit=1000).count("projects/"),
            50,
        )



    def test_remember_records_utc_edit_timestamp_and_search_discloses_save_date(self):
        memory_manager.remember("current_project", "MINDER is being developed", "projects")

        entry = memory_manager.load_memory()["projects"]["current_project"]
        timestamp = entry.get("updated_at", "")
        self.assertTrue(timestamp.endswith("Z"))
        self.assertIn("T", timestamp)
        self.assertRegex(entry.get("updated", ""), r"^\d{4}-\d{2}-\d{2}$")

        result = memory_manager.search_memory("current_project")
        self.assertIn(f"saved/edited {entry['updated']}", result)
        self.assertIn("MINDER is being developed", result)

    def test_legacy_memory_without_timestamp_remains_searchable(self):
        memory_manager.save_memory({
            "projects": {"legacy_project": {"value": "Older project status", "updated": "2024-01-02"}}
        })

        result = memory_manager.search_memory("legacy_project")

        self.assertIn("saved/edited 2024-01-02", result)
        self.assertIn("Older project status", result)



if __name__ == "__main__":
    unittest.main()

"""Regression tests for microphone callback status feedback."""
from __future__ import annotations

import threading
import unittest

from core.audio_feedback import AudioCallbackFeedback


class AudioCallbackFeedbackTests(unittest.TestCase):
    def test_empty_status_is_ignored(self):
        messages = []
        feedback = AudioCallbackFeedback(messages.append)

        self.assertFalse(feedback.report(None))
        self.assertFalse(feedback.report(""))
        self.assertFalse(feedback.report(False))
        self.assertFalse(feedback.report(0))
        self.assertEqual(messages, [])

    def test_input_overflow_explains_that_samples_were_dropped(self):
        messages = []
        feedback = AudioCallbackFeedback(messages.append)

        self.assertTrue(feedback.report("input overflow"))
        self.assertEqual(len(messages), 1)
        self.assertIn("dropped samples", messages[0])
        self.assertIn("Microphone input overflow", messages[0])

    def test_repeated_callback_status_is_reported_only_once(self):
        messages = []
        feedback = AudioCallbackFeedback(messages.append)

        self.assertTrue(feedback.report("input overflow"))
        self.assertFalse(feedback.report("INPUT OVERFLOW"))
        self.assertFalse(feedback.report("  input   overflow  "))
        self.assertEqual(len(messages), 1)

    def test_distinct_statuses_get_distinct_actionable_messages(self):
        messages = []
        feedback = AudioCallbackFeedback(messages.append)

        self.assertTrue(feedback.report("input underflow"))
        self.assertTrue(feedback.report("device disconnected"))
        self.assertEqual(len(messages), 2)
        self.assertIn("input underflow", messages[0].lower())
        self.assertIn("device disconnected", messages[1].lower())

    def test_concurrent_duplicate_warnings_are_logged_once(self):
        messages = []
        feedback = AudioCallbackFeedback(messages.append)
        workers = [
            threading.Thread(target=feedback.report, args=("input overflow",))
            for _ in range(16)
        ]

        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=2.0)

        self.assertTrue(all(not worker.is_alive() for worker in workers))
        self.assertEqual(len(messages), 1)

    def test_logger_failure_does_not_escape_into_audio_callback(self):
        feedback = AudioCallbackFeedback(
            lambda _message: (_ for _ in ()).throw(RuntimeError("logger offline"))
        )

        self.assertFalse(feedback.report("input overflow"))


if __name__ == "__main__":
    unittest.main()

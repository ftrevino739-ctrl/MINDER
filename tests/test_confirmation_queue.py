"""Concurrency and fail-closed tests for the human confirmation queue."""

from __future__ import annotations

import threading
import time
import unittest

from core import confirm


class ConfirmationQueueTests(unittest.TestCase):
    def setUp(self):
        self.original_callbacks = (
            confirm._show_cb,
            confirm._hide_cb,
            confirm._log_cb,
            confirm._result_cb,
        )
        with confirm._lock:
            self.original_pending = confirm._pending
            self.original_executing_title = confirm._executing_title
            confirm._pending = None
            confirm._executing_title = None

        self.show_calls = []
        self.hide_calls = []
        confirm.bind(
            lambda title, detail: self.show_calls.append((title, detail)),
            lambda: self.hide_calls.append(True),
        )

    def tearDown(self):
        with confirm._lock:
            confirm._pending = self.original_pending
            confirm._executing_title = self.original_executing_title
        confirm.bind(*self.original_callbacks)

    def test_second_request_cannot_replace_the_confirmation_on_screen(self):
        first_run = lambda: "first action"
        second_run = lambda: "second action"

        first = confirm.request("first", "First operation", "Review first", first_run)
        second = confirm.request("second", "Second operation", "Review second", second_run)

        self.assertIn("[CONFIRMATION_PENDING]", first)
        self.assertIn("[CONFIRMATION_BLOCKED]", second)
        self.assertIn("First operation", second)
        self.assertEqual(confirm.pending_title(), "First operation")
        self.assertEqual(self.show_calls, [("First operation", "Review first")])

    def test_simultaneous_requests_allow_exactly_one_pending_action(self):
        count = 12
        barrier = threading.Barrier(count)
        results = [None] * count

        def request(index):
            barrier.wait()
            results[index] = confirm.request(
                f"action-{index}",
                f"Action {index}",
                f"Details {index}",
                lambda: f"ran {index}",
            )

        workers = [
            threading.Thread(target=request, args=(index,))
            for index in range(count)
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=5)

        self.assertTrue(all(not worker.is_alive() for worker in workers))
        pending = [value for value in results if "[CONFIRMATION_PENDING]" in value]
        blocked = [value for value in results if "[CONFIRMATION_BLOCKED]" in value]
        self.assertEqual(len(pending), 1)
        self.assertEqual(len(blocked), count - 1)
        self.assertEqual(len(self.show_calls), 1)

    def test_oversized_review_details_fail_closed_before_showing_hud(self):
        ran = []
        result = confirm.request(
            "large", "Large operation", "x" * (confirm.MAX_DETAIL_CHARS + 1),
            lambda: ran.append(True),
        )

        self.assertIn("exceed", result)
        self.assertIn("Nothing was done", result)
        self.assertEqual(self.show_calls, [])
        self.assertEqual(confirm.pending_title(), "")
        self.assertEqual(ran, [])

    def test_invalid_operation_callback_fails_closed(self):
        result = confirm.request("invalid", "Invalid operation", "Review", None)

        self.assertIn("not executable", result)
        self.assertEqual(self.show_calls, [])
        self.assertEqual(confirm.pending_title(), "")

    def test_failed_hud_callback_clears_its_pending_request(self):
        confirm.bind(
            lambda _title, _detail: (_ for _ in ()).throw(RuntimeError("HUD offline")),
            lambda: None,
        )

        result = confirm.request("broken", "Broken operation", "Details", lambda: "ran")

        self.assertIn("Nothing was done", result)
        self.assertEqual(confirm.pending_title(), "")

    def test_missing_hud_callback_refuses_without_queueing_action(self):
        confirm.bind(None, None)

        result = confirm.request("headless", "Headless operation", "Details", lambda: "ran")

        self.assertIn("cannot confirm", result.lower())
        self.assertEqual(confirm.pending_title(), "")


    def test_second_confirmation_is_blocked_until_approved_action_finishes(self):
        started = threading.Event()
        release = threading.Event()
        results = []

        confirm.bind(
            lambda title, detail: self.show_calls.append((title, detail)),
            lambda: self.hide_calls.append(True),
            on_result=lambda title, status, detail: results.append((title, status, detail)),
        )
        first = confirm.request(
            "slow-first",
            "First operation",
            "Review first",
            lambda: (started.set(), release.wait(timeout=3.0), "first operation completed")[-1],
        )
        self.assertIn("[CONFIRMATION_PENDING]", first)

        confirm.resolve(True)
        self.assertTrue(started.wait(timeout=2.0))

        second = confirm.request(
            "second", "Second operation", "Review second", lambda: "second ran"
        )
        self.assertIn("[CONFIRMATION_BLOCKED]", second)
        self.assertIn("still running", second)
        self.assertEqual(self.show_calls, [("First operation", "Review first")])

        release.set()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            with confirm._lock:
                if confirm._executing_title is None:
                    break
            time.sleep(0.01)

        with confirm._lock:
            self.assertIsNone(confirm._executing_title)
        self.assertEqual(
            results,
            [("First operation", "completed", "first operation completed")],
        )

        third = confirm.request(
            "third", "Third operation", "Review third", lambda: "third ran"
        )
        self.assertIn("[CONFIRMATION_PENDING]", third)
        self.assertEqual(confirm.pending_title(), "Third operation")


if __name__ == "__main__":
    unittest.main()

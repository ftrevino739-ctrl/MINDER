"""Regression tests for returning human confirmation outcomes to MINDER."""
from __future__ import annotations

import threading
import time
import unittest

from core import confirm


class ConfirmationOutcomeTests(unittest.TestCase):
    def setUp(self):
        self.original = (
            confirm._pending,
            confirm._executing_title,
            confirm._show_cb,
            confirm._hide_cb,
            confirm._log_cb,
            confirm._result_cb,
        )
        with confirm._lock:
            confirm._pending = None
            confirm._executing_title = None
        self.shown = []
        self.hidden = []
        self.logs = []
        self.results = []
        self.finished = threading.Event()

        def result(title, status, detail):
            self.results.append((title, status, detail))
            self.finished.set()

        confirm.bind(
            show=lambda title, detail: self.shown.append((title, detail)),
            hide=lambda: self.hidden.append(True),
            log=self.logs.append,
            on_result=result,
        )

    def tearDown(self):
        with confirm._lock:
            confirm._pending = self.original[0]
            confirm._executing_title = self.original[1]
        (
            confirm._show_cb,
            confirm._hide_cb,
            confirm._log_cb,
            confirm._result_cb,
        ) = self.original[2:]

    def _request(self, run):
        result = confirm.request(
            "test-operation",
            "Open test application",
            "Application: Calculator",
            run,
        )
        self.assertIn("[CONFIRMATION_PENDING]", result)
        self.assertEqual(len(self.shown), 1)

    def test_approval_returns_the_real_operation_result(self):
        executed = []
        self._request(lambda: executed.append("ran") or "status=done action=open_app")
        confirm.resolve(True)

        self.assertTrue(self.finished.wait(2.0))
        self.assertEqual(executed, ["ran"])
        self.assertEqual(
            self.results,
            [("Open test application", "completed", "status=done action=open_app")],
        )
        self.assertEqual(len(self.hidden), 1)

    def test_cancel_returns_outcome_without_running_operation(self):
        executed = []
        self._request(lambda: executed.append("ran") or "unexpected")
        confirm.resolve(False)

        self.assertEqual(executed, [])
        self.assertEqual(len(self.results), 1)
        self.assertEqual(self.results[0][1], "cancelled")
        self.assertIn("Nothing was executed", self.results[0][2])

    def test_expired_approval_does_not_run_operation(self):
        executed = []
        self._request(lambda: executed.append("ran") or "unexpected")
        with confirm._lock:
            confirm._pending.at = time.monotonic() - confirm.TIMEOUT_SECONDS - 1

        confirm.resolve(True)

        self.assertEqual(executed, [])
        self.assertEqual(len(self.results), 1)
        self.assertEqual(self.results[0][1], "expired")
        self.assertIn("Nothing was executed", self.results[0][2])

    def test_operation_exception_is_returned_as_failure(self):
        def fail():
            raise OSError("test operation failed")

        self._request(fail)
        confirm.resolve(True)

        self.assertTrue(self.finished.wait(2.0))
        self.assertEqual(self.results[0][1], "failed")
        self.assertIn("OSError", self.results[0][2])
        self.assertIn("test operation failed", self.results[0][2])


if __name__ == "__main__":
    unittest.main()

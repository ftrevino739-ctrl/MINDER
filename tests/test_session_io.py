"""Tests for the shared thread-safe text-session delivery boundary."""
from __future__ import annotations

import asyncio
import unittest

from core.session_io import submit_text


class FakeSession:
    def __init__(self, error=None):
        self.error = error
        self.calls = []
        self.finished = asyncio.Event()
        self._closed = False

    async def send_client_content(self, *, turns, turn_complete=True):
        if self.error is not None:
            raise self.error
        self.calls.append((turns, turn_complete))
        self.finished.set()


class TextMethodSession(FakeSession):
    def __init__(self):
        super().__init__()
        self.texts = []

    async def send_text(self, text):
        self.texts.append(text)
        self.finished.set()


class SessionTextDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_prefers_engine_typed_text_method_when_available(self):
        session = TextMethodSession()
        errors = []
        accepted = submit_text(
            asyncio.get_running_loop(),
            session,
            "open Calculator",
            on_error=errors.append,
            user_input=True,
        )

        self.assertTrue(accepted)
        await asyncio.wait_for(session.finished.wait(), timeout=1.0)
        self.assertEqual(session.texts, ["open Calculator"])
        self.assertEqual(session.calls, [])
        self.assertEqual(errors, [])

    async def test_app_generated_text_does_not_use_user_transcript_path(self):
        session = TextMethodSession()
        errors = []
        accepted = submit_text(
            asyncio.get_running_loop(),
            session,
            "A confirmation was completed.",
            on_error=errors.append,
        )

        self.assertTrue(accepted)
        await asyncio.wait_for(session.finished.wait(), timeout=1.0)
        self.assertEqual(session.texts, [])
        self.assertEqual(len(session.calls), 1)
        self.assertEqual(errors, [])

    async def test_sends_typed_text_through_the_active_session(self):
        session = FakeSession()
        errors = []
        accepted = submit_text(
            asyncio.get_running_loop(),
            session,
            "open Calculator",
            on_error=errors.append,
        )

        self.assertTrue(accepted)
        await asyncio.wait_for(session.finished.wait(), timeout=1.0)
        self.assertEqual(len(session.calls), 1)
        turns, complete = session.calls[0]
        self.assertEqual(turns, {
            "role": "user",
            "parts": [{"text": "open Calculator"}],
        })
        self.assertTrue(complete)
        self.assertEqual(errors, [])

    async def test_async_send_failure_is_reported(self):
        session = FakeSession(RuntimeError("provider send failed"))
        errors = []
        accepted = submit_text(
            asyncio.get_running_loop(),
            session,
            "hello",
            on_error=errors.append,
        )

        self.assertTrue(accepted)
        for _ in range(20):
            if errors:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(len(errors), 1)
        self.assertIn("could not send", errors[0].lower())
        self.assertIn("RuntimeError", errors[0])

    async def test_missing_session_or_loop_fails_without_losing_context(self):
        errors = []
        loop = asyncio.get_running_loop()

        self.assertFalse(submit_text(loop, None, "hello", on_error=errors.append))
        self.assertFalse(submit_text(None, FakeSession(), "hello", on_error=errors.append))
        self.assertEqual(len(errors), 2)
        self.assertTrue(all("not sent" in message.lower() for message in errors))

    async def test_closed_session_and_empty_message_are_not_queued(self):
        errors = []
        closed = FakeSession()
        closed._closed = True

        self.assertFalse(submit_text(
            asyncio.get_running_loop(), closed, "hello", on_error=errors.append
        ))
        self.assertFalse(submit_text(
            asyncio.get_running_loop(), FakeSession(), "  ", on_error=errors.append
        ))
        self.assertEqual(len(errors), 1)
        self.assertIn("unavailable", errors[0].lower())


if __name__ == "__main__":
    unittest.main()

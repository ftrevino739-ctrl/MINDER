"""Automatic interruption stays off by default and waits for sustained speech."""
from __future__ import annotations

import unittest

from core.barge_in import BargeInTracker


class _Guard:
    def __init__(self, *, speech=False, ready=True, needed=3):
        self._hist = [(0.0, None, 0.2)] if ready else []
        self._residuals = [0.05] * (16 if ready else 0)
        self.required_blocks = needed
        self.speech = speech
        self.calls = 0

    def is_user_speech(self, pcm, sample_rate, level):
        self.calls += 1
        self.last = (sample_rate, level)
        return self.speech


class BargeInTests(unittest.TestCase):
    def test_disabled_tracker_never_interrupts_or_consults_the_guard(self):
        guard = _Guard(speech=True)
        tracker = BargeInTracker(guard, enabled=False)
        for _ in range(6):
            self.assertFalse(tracker.observe(b"pcm", 16000, 0.4))
        self.assertEqual(guard.calls, 0)

    def test_unready_room_does_not_interrupt(self):
        guard = _Guard(speech=True, ready=False, needed=1)
        tracker = BargeInTracker(guard, enabled=True)
        self.assertFalse(tracker.observe(b"pcm", 16000, 0.4))
        self.assertEqual(guard.calls, 0)

    def test_sustained_other_voice_interrupts_once_per_run(self):
        guard = _Guard(speech=True, needed=3)
        tracker = BargeInTracker(guard, enabled=True)
        self.assertFalse(tracker.observe(b"pcm", 16000, 0.4))
        self.assertFalse(tracker.observe(b"pcm", 16000, 0.4))
        self.assertTrue(tracker.observe(b"pcm", 16000, 0.4))
        self.assertFalse(tracker.observe(b"pcm", 16000, 0.4))
        self.assertFalse(tracker.observe(b"pcm", 16000, 0.4))
        self.assertTrue(tracker.observe(b"pcm", 16000, 0.4))

    def test_echo_does_not_interrupt_and_guard_errors_fail_closed(self):
        guard = _Guard(speech=False, needed=1)
        tracker = BargeInTracker(guard, enabled=True)
        self.assertFalse(tracker.observe(b"pcm", 16000, 0.4))

        def explode(*_args, **_kwargs):
            raise RuntimeError("audio fault")

        guard.is_user_speech = explode
        self.assertFalse(tracker.observe(b"pcm", 16000, 0.4))

    def test_disabling_resets_a_partial_run(self):
        guard = _Guard(speech=True, needed=4)
        tracker = BargeInTracker(guard, enabled=True)
        self.assertFalse(tracker.observe(b"pcm", 16000, 0.4))
        tracker.set_enabled(False)
        tracker.set_enabled(True)
        self.assertFalse(tracker.observe(b"pcm", 16000, 0.4))
        self.assertFalse(tracker.observe(b"pcm", 16000, 0.4))
        self.assertFalse(tracker.observe(b"pcm", 16000, 0.4))
        self.assertTrue(tracker.observe(b"pcm", 16000, 0.4))


if __name__ == "__main__":
    unittest.main()

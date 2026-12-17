"""Opt-in interruption when the user speaks over MINDER.

The echo guard can already tell a second voice from the assistant's own
playback. Counting consecutive agreements before stopping speech keeps a
single cough or a key from cutting a sentence off. This stays off unless the
user enables it: the decision still depends on the room, the speakers and the
microphone, and it has not been certified on the target Windows PC.
"""
from __future__ import annotations


class BargeInTracker:
    """Decide when microphone audio should stop the current spoken reply."""

    def __init__(self, guard, *, enabled: bool = False) -> None:
        self.guard = guard
        self.enabled = bool(enabled)
        self._hits = 0

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        self._hits = 0

    def observe(self, pcm, sample_rate: int, level: float) -> bool:
        """Return True once, when playback should be interrupted.

        Disabled mode does not consult the guard, so push-to-talk and the
        existing echo tail keep their current behavior. Before the guard has
        heard enough of the current reply to characterize the room, speech is
        ignored rather than treated as an interruption.
        """
        if not self.enabled:
            self._hits = 0
            return False
        guard = self.guard
        history = getattr(guard, "_hist", None)
        residuals = getattr(guard, "_residuals", None)
        if not history or residuals is None or len(residuals) < 16:
            self._hits = 0
            return False
        try:
            speech = bool(guard.is_user_speech(pcm, int(sample_rate), float(level)))
        except Exception:
            self._hits = 0
            return False
        if not speech:
            self._hits = 0
            return False
        self._hits += 1
        try:
            needed = max(1, int(guard.required_blocks))
        except Exception:
            needed = 5
        if self._hits >= needed:
            self._hits = 0
            return True
        return False

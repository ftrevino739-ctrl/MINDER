"""User-facing feedback for PortAudio microphone callback warnings.

The audio driver can report dropped or incomplete input blocks while the stream
remains open. These flags do not necessarily mean the recognizer failed, but
they can explain clipped or missing words. Report each distinct warning once
per microphone stream so a persistent driver problem does not flood the HUD.
"""
from __future__ import annotations

import threading
from collections.abc import Callable


class AudioCallbackFeedback:
    """Translate callback status flags into concise, de-duplicated UI messages."""

    _MAX_DISTINCT_WARNINGS = 16

    def __init__(self, log: Callable[[str], None]) -> None:
        self._log = log
        self._lock = threading.Lock()
        self._reported: set[str] = set()

    def report(self, status) -> bool:
        """Report a non-empty PortAudio status once; return whether it was logged."""
        if status is None:
            return False
        try:
            if not status:
                return False
        except Exception:
            # Some third-party status wrappers do not implement truth testing.
            pass

        detail = " ".join(str(status).split())[:160]
        if not detail or detail.casefold() == "none":
            return False

        key = detail.casefold()
        with self._lock:
            if key in self._reported or len(self._reported) >= self._MAX_DISTINCT_WARNINGS:
                return False
            self._reported.add(key)

        lower = detail.casefold()
        if "input overflow" in lower:
            message = (
                "SYS: Microphone input overflow: the audio driver dropped samples, "
                "so words may be clipped. Check the selected microphone and close "
                "CPU-heavy applications before testing again."
            )
        elif "input underflow" in lower:
            message = (
                "SYS: Microphone input underflow reported by the audio driver. "
                "Check the selected microphone and its driver."
            )
        else:
            message = (
                f"SYS: Microphone audio callback warning ({detail}). "
                "Some speech may be incomplete; check the selected input device."
            )

        try:
            self._log(message)
        except Exception:
            # Logging must never disrupt the real-time audio callback.
            return False
        return True

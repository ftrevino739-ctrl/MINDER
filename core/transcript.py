"""Classify activity-log lines without treating a system notice as speech."""
from __future__ import annotations

import re

_SECRET = re.compile(
    r"(sk-[A-Za-z0-9_\-]{8,}"
    r"|AIza[0-9A-Za-z_\-]{16,}"
    r"|ghp_[A-Za-z0-9]{16,}"
    r"|github_pat_[A-Za-z0-9_]{16,}"
    r"|xai-[A-Za-z0-9_\-]{8,}"
    r"|Bearer\s+[A-Za-z0-9._\-]{12,}"
    r"|api[_-]?key\s*[:=]\s*\S+)",
    re.IGNORECASE,
)


def redact_secrets(text: str) -> str:
    """Replace credential-shaped fragments. The original is not kept."""
    return _SECRET.sub("[redactado]", text or "")


def classify_line(text: str, assistant_name: str = "MINDER") -> str:
    """Return user, assistant, action, or system.

    Only the first two are spoken turns. Actions are tool results the app
    verified in its own log, not sentences the model merely claimed.
    """
    raw = (text or "").strip()
    low = raw.lower()
    if low.startswith("you:"):
        return "user"
    if low.startswith("act:"):
        return "action"
    name = (assistant_name or "MINDER").strip().lower()
    if name and low.startswith(f"{name}:"):
        return "assistant"
    if low.startswith("jarvis:"):
        return "assistant"
    return "system"


def line_body(text: str) -> str:
    raw = (text or "").strip()
    if ":" not in raw:
        return raw
    return raw.split(":", 1)[1].strip()

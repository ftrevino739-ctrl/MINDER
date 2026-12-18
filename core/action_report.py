"""Turn a tool result into a short activity line that is safe to show."""
from __future__ import annotations

from core.transcript import redact_secrets

_MAX = 220


def public_action_line(name: str, result: object) -> str:
    """A verified tool outcome. This is not the model's spoken reply."""
    tool = "".join(ch for ch in str(name or "tool") if ch.isalnum() or ch in {"_", "-"}) or "tool"
    text = " ".join(str(result or "").split())
    text = redact_secrets(text)
    lowered = text.lower()
    if any(token in lowered for token in ("api_key", "authorization", "password", "secret")):
        text = "resultado oculto porque podía contener datos sensibles"
    if len(text) > _MAX:
        text = text[:_MAX - 1] + "…"
    if not text:
        text = "sin detalle"
    return f"ACT: {tool} — {text}"

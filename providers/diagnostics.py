"""Background-safe provider diagnostics shared by the settings panel.

These helpers are synchronous by design: callers must run them in a worker
thread, never on the Qt main thread. They return plain data and never touch UI
widgets. API keys are removed from provider error text before it is displayed.
"""
from __future__ import annotations

from typing import Any

_TTS_SAMPLE_TIMEOUT_S = 35.0


def _redact(message: Any, values: dict) -> str:
    text = " ".join(str(message or "").split())
    for key, value in (values or {}).items():
        if not any(part in str(key).lower() for part in ("key", "token", "secret", "password")):
            continue
        secret = str(value or "")
        if len(secret) >= 4:
            text = text.replace(secret, "[redacted]")
    return text[:180]


def probe_provider(registry, provider_id: str, values: dict) -> dict:
    """Build and probe one provider; return a UI-neutral result dictionary."""
    try:
        instance = registry.build(provider_id, dict(values or {}))
        probe = getattr(instance, "probe", None)
        if not callable(probe):
            return {"ok": None, "message": "Nothing to check for this provider.",
                    "vision": None}
        ok, message = probe()
        caps = getattr(instance, "caps", {}) or {}
        return {
            "ok": bool(ok),
            "message": _redact(message, values),
            "vision": caps.get("vision"),
        }
    except Exception as exc:
        return {
            "ok": False,
            "message": _redact(f"{type(exc).__name__}: {exc}", values),
            "vision": None,
        }


def play_tts_sample(registry, provider_id: str, values: dict,
                    output_device: str = "") -> dict:
    """Synthesize and play a short Spanish voice sample off the UI thread.

    This tests provider synthesis, 24 kHz mono PCM conversion and the selected
    speakers, not only credentials. Cloud services may count the short sample
    against the user's plan.
    """
    import asyncio
    import inspect

    sample = "Hola. Soy MINDER. Esta es una prueba de voz."
    max_bytes = audio.SPEAKER_RATE * audio.SAMPLE_WIDTH * 8

    async def collect(instance) -> bytes:
        speak = getattr(instance, "speak", None)
        if not callable(speak):
            raise RuntimeError("This provider does not support speech synthesis.")

        kwargs = {}
        try:
            if "language" in inspect.signature(speak).parameters:
                kwargs["language"] = "es"
        except (TypeError, ValueError):
            pass

        stream = speak(sample, **kwargs)
        if not hasattr(stream, "__aiter__"):
            raise RuntimeError("The voice provider did not return an audio stream.")

        result = bytearray()
        trailing = b""
        try:
            async for piece in stream:
                if piece is None or piece == b"":
                    continue
                if not isinstance(piece, (bytes, bytearray, memoryview)):
                    raise TypeError("The voice provider returned non-byte audio.")
                block = trailing + bytes(piece)
                trailing = block[-1:] if len(block) % 2 else b""
                if trailing:
                    block = block[:-1]
                if not block:
                    continue
                room = max_bytes - len(result)
                if room <= 0:
                    break
                if len(block) >= room:
                    result.extend(block[:room])
                    trailing = b""
                    break
                result.extend(block)
        finally:
            close = getattr(stream, "aclose", None)
            if callable(close):
                await close()

        if trailing:
            raise RuntimeError("The voice provider ended with an incomplete 16-bit PCM sample.")
        if not result or not any(result):
            raise RuntimeError("The voice provider returned no audible PCM audio.")
        return bytes(result)

    try:
        from providers import audio
        from core.audio_devices import play_pcm

        instance = registry.build(provider_id, dict(values or {}))
        pcm = asyncio.run(asyncio.wait_for(
            collect(instance), timeout=_TTS_SAMPLE_TIMEOUT_S))
        result = play_pcm(pcm, output_device, audio.SPEAKER_RATE)
        return {
            "ok": bool(result.get("ok")),
            "message": _redact(result.get("verdict"), values),
            "vision": None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "message": _redact(f"{type(exc).__name__}: {exc}", values),
            "vision": None,
        }


def list_provider_options(registry, provider_id: str, values: dict) -> dict:
    """Fetch model/voice choices off-thread and return normalised value-label pairs."""
    try:
        instance = registry.build(provider_id, dict(values or {}))
        if callable(getattr(instance, "model_options", None)):
            raw = instance.model_options()
            field = "model"
        elif callable(getattr(instance, "models", None)):
            raw = [(name, name) for name in instance.models()]
            field = "model"
        elif callable(getattr(instance, "voices", None)):
            raw = list(instance.voices())
            field = "voice_id"
        else:
            return {"field": "", "items": [], "message": "Nothing to list for this provider.",
                    "error": False}

        items = []
        for row in raw or []:
            if isinstance(row, (tuple, list)) and len(row) >= 2:
                value, label = row[0], row[1]
            elif isinstance(row, str):
                value = label = row
            else:
                continue
            if value is None or label is None:
                continue
            value, label = str(value).strip(), str(label).strip()
            if value and label:
                items.append((value, label))

        return {
            "field": field,
            "items": items,
            "message": f"{len(items)} available." if items else "None found.",
            "error": False,
        }
    except Exception as exc:
        return {
            "field": "",
            "items": [],
            "message": _redact(f"{type(exc).__name__}: {exc}", values),
            "error": True,
        }

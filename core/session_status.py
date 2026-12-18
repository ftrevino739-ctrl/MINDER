"""Read which providers are selected. Never returns credential values."""
from __future__ import annotations

_SECRET_HINTS = ("sk-", "AIza", "ghp_", "Bearer ", "api_key", "password")


def _safe_model(value: object) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 80:
        return ""
    if any(hint.lower() in text.lower() for hint in _SECRET_HINTS):
        return ""
    return text


def _key_state(settings: dict) -> str:
    if str(settings.get("api_key") or "").strip():
        return "clave guardada"
    url = str(settings.get("base_url") or "").lower()
    if url.startswith("http://127.0.0.1") or url.startswith("http://localhost"):
        return "endpoint local, sin clave"
    return "sin clave detectada"


def active_providers() -> dict:
    try:
        from memory.config_manager import (
            get_coding_provider, get_pipeline, get_provider_config,
            get_provider_mode, get_sidecar_provider,
        )
    except Exception as exc:
        return {"error": type(exc).__name__}

    try:
        mode = get_provider_mode()
        pipeline = get_pipeline()
        conversation = str(pipeline.get("llm") or "").strip()
        stt = str(pipeline.get("stt") or "").strip()
        tts = str(pipeline.get("tts") or "").strip()
        coding = get_coding_provider()
        tasks = get_sidecar_provider()
        settings = get_provider_config(conversation) if conversation else {}
    except Exception as exc:
        return {"error": type(exc).__name__}

    return {
        "mode": mode,
        "conversation": conversation,
        "conversation_model": _safe_model(settings.get("model")),
        "conversation_auth": _key_state(settings) if conversation else "",
        "stt": stt,
        "tts": tts,
        "coding": coding,
        "tasks": tasks,
    }


def describe_providers() -> str:
    info = active_providers()
    if info.get("error"):
        return f"No se pudo leer la configuración ({info['error']})."
    model = info.get("conversation_model") or "sin modelo elegido"
    auth = info.get("conversation_auth") or "sin proveedor"
    lines = [
        f"Modo: {info.get('mode') or 'pipeline'}",
        f"Conversación: {info.get('conversation') or 'sin elegir'}",
        f"Modelo: {model}",
        f"Acceso: {auth}",
        f"Voz a texto: {info.get('stt') or 'sin elegir'}",
        f"Texto a voz: {info.get('tts') or 'sin elegir'}",
        f"Programación: {info.get('coding') or 'usa el modelo de conversación'}",
        f"Otras tareas: {info.get('tasks') or 'sin proveedor aparte'}",
    ]
    return "\n".join(lines)

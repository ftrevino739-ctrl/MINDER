"""Connection phase, separate from listening / thinking / speaking."""
from __future__ import annotations

PHASES = ("starting", "connecting", "connected", "reconnecting", "error")

_LABELS = {
    "starting": "Iniciando",
    "connecting": "Conectando",
    "connected": "Conectado",
    "reconnecting": "Reconectando",
    "error": "Error de conexión",
}


def label(phase: str) -> str:
    return _LABELS.get((phase or "").strip(), "Iniciando")

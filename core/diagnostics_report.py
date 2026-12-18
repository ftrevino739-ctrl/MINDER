"""Local, read-only diagnostics. No network, no microphone, no credentials."""
from __future__ import annotations

import importlib.util
import platform
import sys


_MODULES = (
    ("PyQt6", "PyQt6"),
    ("NumPy", "numpy"),
    ("SoundDevice", "sounddevice"),
    ("HTTPX", "httpx"),
    ("Requests", "requests"),
    ("Playwright", "playwright"),
    ("PyAutoGUI", "pyautogui"),
    ("psutil", "psutil"),
)


def _available(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ValueError):
        return False


def snapshot() -> list[dict]:
    rows: list[dict] = [{
        "status": "OK",
        "label": "Python",
        "detail": platform.python_version(),
    }, {
        "status": "OK",
        "label": "Sistema",
        "detail": f"{platform.system()} {platform.release()} · {platform.machine()}",
    }]
    if sys.maxsize <= 2**32:
        rows.append({"status": "WARN", "label": "Arquitectura", "detail": "intérprete de 32 bits"})

    for label, module_name in _MODULES:
        present = _available(module_name)
        rows.append({
            "status": "OK" if present else "WARN",
            "label": label,
            "detail": "importable" if present else "no instalado",
        })

    try:
        import psutil
        mem = psutil.virtual_memory()
        rows.append({
            "status": "OK" if mem.percent < 90 else "WARN",
            "label": "RAM",
            "detail": f"{mem.percent:.0f}% en uso · {mem.total // (1024 * 1024)} MB totales",
        })
        rows.append({
            "status": "OK",
            "label": "CPU",
            "detail": f"{psutil.cpu_count(logical=False) or psutil.cpu_count() or 0} núcleos físicos · "
                      f"{psutil.cpu_percent(interval=None):.0f}% (lectura no bloqueante)",
        })
    except Exception as exc:
        rows.append({"status": "WARN", "label": "Recursos", "detail": type(exc).__name__})

    try:
        from core.session_status import describe_providers
        rows.append({"status": "OK", "label": "Proveedores", "detail": describe_providers()})
    except Exception as exc:
        rows.append({"status": "WARN", "label": "Proveedores", "detail": type(exc).__name__})

    rows.append({
        "status": "INFO",
        "label": "Audio",
        "detail": "Este diagnóstico no abre el micrófono ni los altavoces. "
                  "La sección Voz y el panel de dispositivos sí leen la configuración.",
    })
    rows.append({
        "status": "INFO",
        "label": "GPU",
        "detail": "No se requiere una GPU NVIDIA. El monitor de Inicio muestra "
                  "la lectura que el sistema pueda dar, o N/A.",
    })
    return rows

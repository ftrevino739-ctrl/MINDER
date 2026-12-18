"""Assign conversation, coding and task providers. No network and no secrets.

A catalog id is a known endpoint already shipped with MINDER. This module
writes that choice through config_manager. It does not invent models, call a
provider, or switch engines by itself: the returned message is what the UI
must show, and reconnect is true only when the live conversation engine changed.
"""
from __future__ import annotations

ROLES = ("conversation", "coding", "tasks")

_SECRET_HINTS = ("sk-", "api_key", "bearer ", "aiza", "ghp_", "github_pat_")


def selectable_llms() -> list[dict]:
    """Enabled conversation services. Disabled and empty custom rows stay out."""
    from providers.llm_openai import CATALOG

    rows = []
    for entry in CATALOG:
        if entry.get("enabled") is False or entry.get("id") == "custom":
            continue
        url = str((entry.get("values") or {}).get("base_url") or "").strip()
        if not url:
            continue
        rows.append({
            "id": f"openai_compat@{entry['id']}",
            "catalog": entry["id"],
            "label": entry["label"],
            "note": entry.get("note") or "",
            "local": bool(entry.get("local")),
            "needs_key": not bool(entry.get("local")),
        })
    rows.append({
        "id": "anthropic",
        "catalog": "anthropic",
        "label": "Anthropic",
        "note": "API key · Messages API nativa, distinta del adaptador OpenAI",
        "local": False,
        "needs_key": True,
    })
    return rows


def _known(service_id: str) -> dict | None:
    for row in selectable_llms():
        if row["id"] == service_id:
            return row
    return None


def _seed_endpoint(service_id: str, row: dict) -> bool:
    """Write the catalog address. Never writes or clears an API key."""
    if service_id == "anthropic":
        return False
    from memory.config_manager import get_provider_config, save_provider_config
    from providers.llm_openai import CATALOG

    stored = get_provider_config(service_id)
    entry = next(item for item in CATALOG if item["id"] == row["catalog"])
    values = {
        key: value for key, value in (entry.get("values") or {}).items()
        if key == "base_url" or key not in stored
    }
    values["catalog"] = row["catalog"]
    before = str(stored.get("base_url") or "").rstrip("/")
    save_provider_config(service_id, values)
    return before != str(values.get("base_url") or "").rstrip("/")


def _invalidate_cached_providers() -> None:
    try:
        from providers import registry
        registry.reset()
    except Exception:
        pass


def assign_role(role: str, service_id: str) -> dict:
    role = (role or "").strip()
    service_id = (service_id or "").strip()
    if role not in ROLES:
        raise ValueError("rol desconocido")
    row = _known(service_id)
    if row is None:
        raise ValueError("ese proveedor no está disponible en el catálogo")

    from memory.config_manager import (
        get_coding_provider, get_pipeline, get_provider_mode,
        get_sidecar_provider, save_coding_provider, save_pipeline,
        save_provider_mode, save_sidecar_provider,
    )

    url_changed = _seed_endpoint(service_id, row)
    _invalidate_cached_providers()
    label = row["label"]

    if role == "conversation":
        previous = str(get_pipeline().get("llm") or "")
        previous_mode = get_provider_mode()
        changed = previous != service_id or previous_mode != "pipeline" or url_changed
        if not changed:
            return {
                "reconnect": False,
                "message": f"La conversación ya usa {label}. No reconecté la sesión.",
            }
        save_provider_mode("pipeline")
        save_pipeline(llm=service_id)
        note = ""
        if previous_mode == "gemini":
            note = " Gemini Live deja de ser el motor de la conversación."
        return {
            "reconnect": True,
            "message": (
                f"Conversación cambiada a {label}.{note} "
                "Reconectando la sesión. La clave, el modelo y la prueba "
                "siguen en el panel de proveedores."
            ),
        }

    if role == "coding":
        if get_coding_provider() == service_id and not url_changed:
            return {
                "reconnect": False,
                "message": f"Programación ya usa {label}. La voz no cambia.",
            }
        save_coding_provider(service_id)
        return {
            "reconnect": False,
            "message": (
                f"Programación: {label}. Aplica en la siguiente tarea de código, "
                "sin reconectar la conversación."
            ),
        }

    if get_sidecar_provider() == service_id and not url_changed:
        return {
            "reconnect": False,
            "message": f"Las otras tareas ya usan {label}. La voz no cambia.",
        }
    save_sidecar_provider(service_id)
    return {
        "reconnect": False,
        "message": (
            f"Otras tareas: {label}. Aplica en la siguiente petición, "
            "sin cambiar la conversación."
        ),
    }


def set_model(service_id: str, model: str) -> dict:
    """Store a model name the user typed. Does not ask the provider if it exists."""
    model = " ".join((model or "").split())
    if not model or len(model) > 80:
        raise ValueError("escribe un nombre de modelo de hasta 80 caracteres")
    lowered = model.lower()
    if any(hint in lowered for hint in _SECRET_HINTS):
        raise ValueError("eso parece una clave, no un modelo")
    row = _known((service_id or "").strip())
    if row is None:
        raise ValueError("elige primero un proveedor del catálogo")

    from memory.config_manager import get_pipeline, save_provider_config

    save_provider_config(row["id"], {"model": model})
    _invalidate_cached_providers()
    current = str(get_pipeline().get("llm") or "")
    reconnect = current == row["id"]
    return {
        "reconnect": reconnect,
        "message": (
            f"Modelo guardado para {row['label']}: {model}. "
            + ("Reconectando la conversación para usarlo."
               if reconnect else
               "Se usará la próxima vez que ese proveedor trabaje. "
               "No se consultó la red.")
        ),
    }

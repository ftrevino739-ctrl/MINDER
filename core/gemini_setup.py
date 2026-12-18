"""Google Gemini key and engine choice.

Gemini Live holds the realtime conversation. The Gemini text provider is a
different engine that uses the OpenAI-compatible endpoint. Saving a key never
switches engines by itself, and a long key is not treated as a working session.
"""
from __future__ import annotations

LIVE = "live"
TEXT = "text"
_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
_MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"


def _clear_cache() -> None:
    try:
        from core.gemini import clear_key_cache
        clear_key_cache()
    except Exception:
        pass


def save_gemini_key(key: str) -> str:
    secret = "".join(str(key or "").split())
    if len(secret) < 16:
        raise ValueError("La clave está incompleta. Pega la clave de Google AI Studio.")
    from memory.config_manager import save_api_keys, save_provider_config
    save_api_keys(secret)
    save_provider_config("openai_compat@gemini", {
        "api_key": secret,
        "catalog": "gemini",
        "base_url": _GEMINI_URL,
    })
    _clear_cache()
    return "Clave de Google Gemini guardada. Elige el motor y prueba la conexión."


def delete_gemini_key() -> str:
    from memory.config_manager import save_api_keys, save_provider_config
    save_api_keys("")
    save_provider_config("openai_compat@gemini", {"api_key": ""})
    _clear_cache()
    return "Clave de Google Gemini eliminada. La sesión no volverá a usarla."


def key_state() -> dict:
    from memory.config_manager import get_gemini_key, get_pipeline, get_provider_mode
    saved = bool((get_gemini_key() or "").strip())
    mode = get_provider_mode()
    llm = str(get_pipeline().get("llm") or "")
    if mode == "gemini":
        engine = "Gemini Live"
    elif llm == "openai_compat@gemini":
        engine = "Gemini como modelo de texto"
    else:
        engine = "Ningún motor Gemini"
    return {
        "saved": saved,
        "engine": engine,
        "hint": "Clave guardada" if saved else "Sin clave guardada",
    }


def uses_saved_gemini_key() -> bool:
    """True when the live conversation already depends on the saved Gemini key."""
    return key_state()["engine"] != "Ningún motor Gemini"


def choose_engine(which: str) -> dict:
    which = (which or "").strip()
    from memory.config_manager import get_gemini_key, save_provider_mode
    if not (get_gemini_key() or "").strip():
        raise ValueError("Primero guarda la clave de Google Gemini.")
    if which == LIVE:
        save_provider_mode("gemini")
        _clear_cache()
        return {
            "reconnect": True,
            "message": "Motor de conversación: Gemini Live. Reconectando. No se cambió a otro proveedor.",
        }
    if which == TEXT:
        from core.provider_roles import assign_role
        result = assign_role("conversation", "openai_compat@gemini")
        result["message"] = (
            "Motor de conversación: Gemini como modelo de texto. "
            + result["message"]
        )
        return result
    raise ValueError("Elige Gemini Live o Gemini como modelo de texto.")


def classify_http(status: int | None, body: str) -> dict:
    low = (body or "").lower()
    if status == 200:
        return {
            "ok": True,
            "code": "accepted",
            "message": (
                "Google aceptó la clave y respondió la lista de modelos. "
                "Eso no abre la sesión de voz hasta que elijas el motor."
            ),
        }
    if status is None:
        if "timeout" in low or "timed out" in low:
            return {"ok": False, "code": "timeout",
                    "message": "Tiempo de espera agotado. Revisa la red e inténtalo otra vez."}
        return {"ok": False, "code": "network",
                "message": "No hay conexión con Google. Revisa la red o la VPN."}
    if status in (400, 401, 403) and any(
        token in low for token in ("api key", "api_key", "invalid", "unauthenticated")
    ):
        return {"ok": False, "code": "invalid_key",
                "message": "Google rechazó la clave. Comprueba que sea de AI Studio y que esté completa."}
    if "billing" in low or "payment" in low:
        return {"ok": False, "code": "billing",
                "message": "Google pide facturación activa para este uso."}
    if status == 403:
        return {"ok": False, "code": "permission",
                "message": "La clave no tiene permiso para esta API."}
    if status == 404 or "not found" in low or "not supported" in low:
        return {"ok": False, "code": "model_unavailable",
                "message": "El modelo no está disponible para esta clave."}
    if status == 429 or "quota" in low or "resource_exhausted" in low:
        return {"ok": False, "code": "quota",
                "message": "La cuota de Gemini está agotada."}
    if status >= 500:
        return {"ok": False, "code": "provider",
                "message": "Google tuvo un error interno. Inténtalo más tarde."}
    return {"ok": False, "code": "provider",
            "message": f"Google respondió con el código {status}."}


def _http_models(secret: str) -> tuple[int, str]:
    import httpx
    try:
        response = httpx.get(
            _MODELS_URL,
            headers={"x-goog-api-key": secret},
            timeout=12.0,
        )
    except httpx.TimeoutException as exc:
        raise TimeoutError("timeout") from exc
    except httpx.HTTPError as exc:
        raise OSError("network") from exc
    return response.status_code, response.text[:4000]


def probe_gemini_key(*, request=None, sdk_present=None, key: str | None = None) -> dict:
    """Check the saved key. `request` is injected in tests and must not be logged."""
    if key is None:
        from memory.config_manager import get_gemini_key
        secret = (get_gemini_key() or "").strip()
    else:
        secret = str(key or "").strip()
    if not secret:
        return {"ok": False, "code": "missing_key",
                "message": "No hay una clave de Google Gemini guardada."}
    if sdk_present is None:
        import importlib.util
        sdk_present = importlib.util.find_spec("google.genai") is not None
    if sdk_present is False:
        return {"ok": False, "code": "no_sdk",
                "message": "El SDK de Google no está instalado. Vuelve a ejecutar la instalación."}
    if len(secret) < 16:
        return {"ok": False, "code": "invalid_key",
                "message": "La clave está incompleta. No se intentó la conexión."}
    caller = request or _http_models
    try:
        status, body = caller(secret)
    except TimeoutError:
        result = classify_http(None, "timeout")
    except OSError:
        result = classify_http(None, "network")
    except Exception as exc:
        name = type(exc).__name__.lower()
        result = classify_http(None, "timeout" if "timeout" in name else "network")
    else:
        result = classify_http(status, body)
    if secret and secret in result.get("message", ""):
        result["message"] = "Resultado oculto porque incluía la clave."
        result["ok"] = False
    return result
